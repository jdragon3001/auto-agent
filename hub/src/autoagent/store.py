"""SQLite persistence: events, classifier runs, detections, human labels, source cursors."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path

from autoagent import room
from autoagent.models import Detection, Event

DEFAULT_DB = Path.home() / ".autoagent" / "autoagent.db"
TASK_MIN_CONFIDENCE = 0.6  # detections below this stay in the activity log but don't become tasks
MAX_ATTEMPTS = 3  # after this many failed classifier runs, an event is given up on (no infinite paid retries)

SCHEMA = """
create table if not exists events (
    id integer primary key,
    source text not null,
    external_id text not null,
    thread_id text not null,
    thread_name text,
    speaker text not null,
    text text not null,
    ts real not null,
    meta text not null default '{}',
    received_at real not null,
    run_id integer,                 -- set once this event has been evaluated as NEW in a classifier run
    unique (source, external_id)
);
create index if not exists events_thread_ts on events(thread_id, ts);
create index if not exists events_pending on events(run_id) where run_id is null;

create table if not exists runs (
    id integer primary key,
    thread_id text not null,
    started_at real not null,
    model text,
    backend text,
    input_tokens integer,
    output_tokens integer,
    latency_ms integer,
    error text,
    first_event_id integer,
    last_event_id integer
);

create table if not exists detections (
    id integer primary key,
    run_id integer not null references runs(id),
    event_id integer not null references events(id),
    thread_id text not null,
    created_at real not null,
    intent_type text not null,
    action text not null,
    confidence real not null,
    data text not null              -- full Detection JSON
);
create index if not exists detections_created on detections(created_at);

create table if not exists labels (
    id integer primary key,
    detection_id integer references detections(id),
    event_id integer references events(id),   -- for "missed" labels on events with no detection
    verdict text not null,                     -- correct | wrong | missed | partly
    note text,
    corrected text,
    created_at real not null
);

create table if not exists devices (
    device text primary key,
    status text not null,            -- JSON reported by the device (state, segments, queue, errors)
    updated_at real not null
);

create table if not exists tasks (
    id integer primary key,
    detection_id integer not null unique references detections(id),
    thread_id text not null,
    thread_name text,
    title text not null,                 -- the detection's interpreted intent
    owner text not null,
    intent_type text not null,
    watch text not null default '[]',    -- JSON list of keywords/names
    people text not null default '[]',   -- speakers involved
    status text not null default 'open', -- open | done | dismissed
    created_at real not null,
    resolved_at real,
    resolved_event_id integer references events(id),
    evidence text,
    outcome text,
    resolved_by text                     -- classifier | context_agent | user
);
create index if not exists tasks_status on tasks(status, created_at);

create table if not exists cursors (
    source text primary key,
    value text not null,
    updated_at real not null
);
"""


class Store:
    def __init__(self, path: Path | str = DEFAULT_DB):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        os.umask(0o077)  # db, -wal and -shm files: owner-only
        try:
            self.path.parent.chmod(0o700)
        except OSError:
            pass
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("pragma journal_mode=wal")
        self.conn.execute("pragma foreign_keys=on")
        self.conn.executescript(SCHEMA)
        cols = {r[1] for r in self.conn.execute("pragma table_info(events)")}
        if "attempts" not in cols:
            self.conn.execute("alter table events add column attempts integer not null default 0")
        if "dup_of" not in cols:  # set when another microphone already delivered the same words
            self.conn.execute("alter table events add column dup_of integer")
        tcols = {r[1] for r in self.conn.execute("pragma table_info(tasks)")}
        for col in ("action", "action_summary", "agent_prompt", "rating"):  # actions: what the AI would do, and Jack's verdict
            if tcols and col not in tcols:
                self.conn.execute(f"alter table tasks add column {col} text")
        if tcols and "action" not in tcols:
            self.conn.execute("""update tasks set action=(select d.action from detections d where d.id=tasks.detection_id),
                                 agent_prompt=(select json_extract(d.data,'$.agent_prompt') from detections d where d.id=tasks.detection_id)""")
        if "skip" not in cols:  # kept for context and search, never classified (e.g. 'to_agent': dictated to an AI)
            self.conn.execute("alter table events add column skip text")
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def query(self, sql: str, args: tuple | list = ()) -> list[sqlite3.Row]:
        """Thread-safe read. Every multi-threaded caller must go through this or hold _lock."""
        with self._lock:
            return self.conn.execute(sql, args).fetchall()

    def execute(self, sql: str, args: tuple | list = ()) -> None:
        with self._lock, self.conn:
            self.conn.execute(sql, args)

    # ---- events -------------------------------------------------------
    def add_events(self, events: list[Event]) -> int:
        """Insert events, ignoring duplicates. Returns how many were new.
        Room-microphone events are checked against the other device's recent words (see room.py)."""
        now = time.time()
        n = 0
        with self._lock, self.conn:
            for e in events:
                cur = self.conn.execute(
                    """insert or ignore into events
                       (source, external_id, thread_id, thread_name, speaker, text, ts, meta, received_at, skip)
                       values (?,?,?,?,?,?,?,?,?,?)""",
                    (e.source, e.external_id, e.thread_id, e.thread_name, e.speaker, e.text, e.ts,
                     json.dumps(e.meta), now, "to_agent" if e.meta.get("to_agent") in (True, "true", "1") else None),
                )
                if cur.rowcount:
                    n += 1
                    if e.source in room.ROOM_SOURCES:
                        self._dedupe_room(cur.lastrowid)
            return n

    def _dedupe_room(self, event_id: int) -> None:
        e = self.conn.execute("select id, source, thread_id, text, ts, run_id from events where id=?",
                              (event_id,)).fetchone()
        others = self.conn.execute(
            # an event inside a run still in flight counts as classified: it can't be withdrawn now
            """select id, source, text,
                      case when run_id is not null or exists (
                          select 1 from runs r where r.thread_id=events.thread_id and r.latency_ms is null
                            and r.error is null and r.started_at > ? and events.id between r.first_event_id and r.last_event_id)
                      then 1 end as run_id
               from events
               where thread_id=? and id!=? and source!=? and dup_of is null and ts between ? and ?
               order by ts""",
            (time.time() - 600, e["thread_id"], e["id"], e["source"], e["ts"] - room.WINDOW_S, e["ts"] + room.WINDOW_S)).fetchall()
        verdict, superseded, dup_of = room.decide(dict(e), [dict(o) for o in others])
        if verdict == "drop":
            self.conn.execute("update events set dup_of=? where id=?", (dup_of, e["id"]))
        for oid in superseded:
            self.conn.execute("update events set dup_of=? where id=? and run_id is null", (e["id"], oid))

    def pending_threads(self) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(
                """select thread_id, count(*) n, max(ts) last_ts, max(received_at) last_received
                   from events where run_id is null and dup_of is null and skip is null group by thread_id"""
            ).fetchall()

    def pending_events(self, thread_id: str, limit: int) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(
                "select * from events where thread_id=? and run_id is null and dup_of is null and skip is null order by ts, id limit ?",
                (thread_id, limit),
            ).fetchall()

    def context_events(self, thread_id: str, before_ts: float, since_ts: float, limit: int) -> list[sqlite3.Row]:
        with self._lock:
            rows = self.conn.execute(
                """select * from events where thread_id=? and ts < ? and ts >= ? and dup_of is null
                   order by ts desc, id desc limit ?""",
                (thread_id, before_ts, since_ts, limit),
            ).fetchall()
        return list(reversed(rows))

    def recent_detections(self, thread_id: str, since_ts: float, until_ts: float | None = None) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(
                "select * from detections where thread_id=? and created_at >= ? and created_at <= ? order by created_at, id",
                (thread_id, since_ts, until_ts if until_ts is not None else float("inf")),
            ).fetchall()

    # ---- runs / detections --------------------------------------------
    def start_run(self, thread_id: str, event_ids: list[int], model: str, backend: str) -> int:
        with self._lock, self.conn:
            cur = self.conn.execute(
                "insert into runs (thread_id, started_at, model, backend, first_event_id, last_event_id) values (?,?,?,?,?,?)",
                (thread_id, time.time(), model, backend, min(event_ids), max(event_ids)),
            )
            return cur.lastrowid

    def finish_run(
        self,
        run_id: int,
        event_ids: list[int],
        detections: list[tuple[int, Detection]],
        usage: dict,
        latency_ms: int,
        error: str | None = None,
        created_at: float | None = None,
    ) -> None:
        now = created_at or time.time()
        with self._lock, self.conn:
            self.conn.execute(
                "update runs set input_tokens=?, output_tokens=?, latency_ms=?, error=? where id=?",
                (usage.get("input_tokens"), usage.get("output_tokens"), latency_ms, error, run_id),
            )
            if error is None:
                self.conn.executemany(
                    "update events set run_id=? where id=?", [(run_id, i) for i in event_ids]
                )
            else:
                self.conn.executemany("update events set attempts=attempts+1 where id=?", [(i,) for i in event_ids])
                # Poison window: stop retrying events that keep failing, so the thread isn't blocked forever.
                self.conn.executemany(
                    "update events set run_id=? where id=? and attempts>=?",
                    [(run_id, i, MAX_ATTEMPTS) for i in event_ids],
                )
            thread = self.conn.execute("select thread_id from runs where id=?", (run_id,)).fetchone()[0]
            for eid, d in detections:
                cur = self.conn.execute(
                    """insert into detections (run_id, event_id, thread_id, created_at, intent_type, action, confidence, data)
                       values (?,?,?,?,?,?,?,?)""",
                    (run_id, eid, thread, now, d.intent_type, d.action, d.confidence, d.model_dump_json()),
                )
                if d.action != "none" and d.owner.lower() != "group" and d.confidence >= TASK_MIN_CONFIDENCE:
                    ev = self.conn.execute("select thread_name, speaker from events where id=?", (eid,)).fetchone()
                    self.conn.execute(
                        """insert or ignore into tasks (detection_id, thread_id, thread_name, title, owner, intent_type,
                           watch, people, created_at, action, action_summary, agent_prompt) values (?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (cur.lastrowid, thread, ev["thread_name"], d.interpreted_intent, d.owner, d.intent_type,
                         json.dumps(d.watch_keywords[:8]), json.dumps([ev["speaker"]]), now,
                         d.action, d.action_summary, d.agent_prompt),
                    )

    def list_detections(self, limit: int = 200, min_conf: float = 0.0) -> list[dict]:
        with self._lock:
            rows = self.conn.execute(
                """select d.*, e.text as event_text, e.speaker, e.thread_name, e.source, e.ts as event_ts,
                          (select verdict from labels l where l.detection_id=d.id order by l.id desc limit 1) as verdict
                   from detections d join events e on e.id=d.event_id
                   where d.confidence >= ?
                   order by d.id desc limit ?""",
                (min_conf, limit),
            ).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            item["data"] = json.loads(item["data"])
            out.append(item)
        return out

    def add_label(self, verdict: str, detection_id: int | None = None, event_id: int | None = None,
                  note: str | None = None, corrected: dict | None = None) -> int:
        with self._lock, self.conn:
            cur = self.conn.execute(
                "insert into labels (detection_id, event_id, verdict, note, corrected, created_at) values (?,?,?,?,?,?)",
                (detection_id, event_id, verdict, note, json.dumps(corrected) if corrected else None, time.time()),
            )
            return cur.lastrowid

    def stats(self) -> dict:
        with self._lock:
            q = lambda s: self.conn.execute(s).fetchone()[0]  # noqa: E731
            by_source = {
                r[0]: r[1] for r in self.conn.execute("select source, count(*) from events group by source")
            }
            by_action = {
                r[0]: r[1] for r in self.conn.execute("select action, count(*) from detections group by action order by 2 desc")
            }
            tools: dict[str, int] = {}
            for (data,) in self.conn.execute("select data from detections"):
                for t in json.loads(data).get("tools_needed", []):
                    tools[t] = tools.get(t, 0) + 1
            return {
                "events": q("select count(*) from events"),
                "pending": q("select count(*) from events where run_id is null"),
                "detections": q("select count(*) from detections"),
                "runs": q("select count(*) from runs"),
                "run_errors": q("select count(*) from runs where error is not null"),
                "events_given_up": q(f"select count(*) from events where attempts>={MAX_ATTEMPTS}"),
                "input_tokens": q("select coalesce(sum(input_tokens),0) from runs"),
                "output_tokens": q("select coalesce(sum(output_tokens),0) from runs"),
                "events_by_source": by_source,
                "detections_by_action": by_action,
                "tools_needed": dict(sorted(tools.items(), key=lambda kv: -kv[1])),
                "labels": {r[0]: r[1] for r in self.conn.execute("select verdict, count(*) from labels group by verdict")},
                "tasks": {r[0]: r[1] for r in self.conn.execute("select status, count(*) from tasks group by status")},
            }

    # ---- tasks ---------------------------------------------------------
    def open_tasks_for(self, thread_id: str, texts: list[str], speakers: list[str], now: float,
                       limit: int = 8, max_age_days: float = 21) -> list[sqlite3.Row]:
        """Open tasks a new batch might complete: same conversation first, then tasks elsewhere whose
        watch keywords or people appear in the batch (a task asked in one chat can be done in another)."""
        rows = self.query(
            "select * from tasks where status='open' and created_at>=? and created_at<=? order by created_at desc limit 300",
            (now - max_age_days * 86400, now))
        blob = " ".join(texts).lower()
        who = {s.lower().split()[0] for s in speakers if s and s not in ("me", "mic")}
        same, other = [], []
        for r in rows:
            if r["thread_id"] == thread_id:
                same.append(r)
                continue
            kws = [k.lower() for k in json.loads(r["watch"]) if len(k) > 2]
            ppl = {p.lower().split()[0] for p in json.loads(r["people"]) if p and p not in ("me", "mic")}
            if any(k in blob for k in kws) or (who & ppl):
                other.append(r)
        return (same + other)[:limit]

    def resolve_task(self, task_id: int, by: str, event_id: int | None = None, evidence: str | None = None,
                     outcome: str | None = None, status: str = "done", at: float | None = None) -> bool:
        with self._lock, self.conn:
            cur = self.conn.execute(
                """update tasks set status=?, resolved_at=?, resolved_event_id=?, evidence=?, outcome=?, resolved_by=?
                   where id=? and status='open'""",
                (status, at or time.time(), event_id, evidence, outcome, by, task_id))
            return cur.rowcount == 1

    def list_tasks(self, status: str | None = None, limit: int = 200) -> list[dict]:
        sql = """select t.*, e.text as source_text, e.speaker as source_speaker, e.source as source, e.ts as source_ts,
                        re.text as resolved_text
                 from tasks t join detections d on d.id=t.detection_id join events e on e.id=d.event_id
                 left join events re on re.id=t.resolved_event_id"""
        args: list = []
        if status:
            sql += " where t.status=?"
            args.append(status)
        sql += " order by coalesce(t.resolved_at, t.created_at) desc limit ?"
        args.append(limit)
        out = []
        for r in self.query(sql, args):
            item = dict(r)
            item["watch"], item["people"] = json.loads(item["watch"]), json.loads(item["people"])
            out.append(item)
        return out

    # ---- devices -------------------------------------------------------
    def set_device_status(self, device: str, status: dict) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                "insert into devices (device, status, updated_at) values (?,?,?) "
                "on conflict(device) do update set status=excluded.status, updated_at=excluded.updated_at",
                (device, json.dumps(status), time.time()),
            )

    def devices(self) -> dict:
        rows = self.query("select device, status, updated_at from devices")
        return {r["device"]: {**json.loads(r["status"]), "updated_at": r["updated_at"],
                              "seconds_ago": round(time.time() - r["updated_at"])} for r in rows}

    # ---- cursors -------------------------------------------------------
    def get_cursor(self, source: str) -> str | None:
        with self._lock:
            row = self.conn.execute("select value from cursors where source=?", (source,)).fetchone()
            return row[0] if row else None

    def set_cursor(self, source: str, value: str) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                "insert into cursors (source, value, updated_at) values (?,?,?) "
                "on conflict(source) do update set value=excluded.value, updated_at=excluded.updated_at",
                (source, value, time.time()),
            )
