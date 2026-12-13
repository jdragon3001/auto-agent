"""SQLite persistence: events, classifier runs, detections, human labels, source cursors."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from datetime import date
from pathlib import Path

from autoagent import room
from autoagent.models import Detection, Event

DEFAULT_DB = Path.home() / ".autoagent" / "autoagent.db"
TASK_MIN_CONFIDENCE = 0.6  # detections below this stay in the activity log but don't become tasks
MERGE_WITHIN_S = 7 * 86400  # an action restated within this long is the same action (see _merge)
# How specific a kind is: when two sightings of one commitment differ, the more specific kind is kept.
KIND_RANK = {"todo": 0, "reminder": 1, "waiting_on": 2, "follow_up": 2}
SPECIFIC = 3  # every other kind (calendar_hold, shopping_list, a kind the AI proposed, ...)
MAX_ATTEMPTS = 3  # after this many failed classifier runs, an event is given up on (no infinite paid retries)

# Jack's latest "did the AI hear this right?" verdict on a detection `d`, and his note on it.
LATEST_LABEL = """(select verdict from labels l where l.detection_id=d.id order by l.id desc limit 1) as verdict,
                  (select note from labels l where l.detection_id=d.id order by l.id desc limit 1) as label_note"""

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

-- Later sightings of a commitment that already had an action: they add their words to it (see Store._merge).
create table if not exists task_mentions (
    id integer primary key,
    task_id integer not null references tasks(id),
    detection_id integer not null unique references detections(id),
    created_at real not null
);

create table if not exists topics (
    id integer primary key,
    title text not null,
    state text not null default 'active',  -- active | waiting | closed
    status text not null default '',       -- where things stand now
    waiting_on text not null default '',
    waiting_since real,
    nudge_at real,                         -- when a follow-up becomes worth suggesting
    nudge_action text not null default '',
    nudge_rating text,                     -- want | dont_want
    outcome text not null default '',
    people text not null default '[]',
    keywords text not null default '[]',
    threads text not null default '[]',    -- every conversation it has come up in
    created_at real not null,
    updated_at real not null,
    closed_at real,
    closed_by text
);
create table if not exists topic_events (
    topic_id integer not null references topics(id),
    event_id integer not null references events(id),
    primary key (topic_id, event_id)
);

-- A stretch of speech in one stream (the room, or one call) with no silence longer than the quiet window.
create table if not exists conversations (
    id integer primary key,
    stream text not null,                  -- 'room' or a call thread id
    start_ts real not null,
    end_ts real not null,                  -- when the last words were spoken
    last_received real not null,           -- when the last words reached the hub (phones upload late)
    state text not null default 'open',    -- open | short | queued | writing | noted | failed
    notes_id integer,                      -- the notes currently shown
    noted_upto integer,                    -- newest event those notes were written from
    stale integer not null default 0,      -- words arrived after the notes were written
    attempts integer not null default 0,
    next_try real,
    error text,
    created_at real not null,
    closed_at real
);
create index if not exists conversations_stream on conversations(stream, end_ts);
-- The kinds of action and the areas of Jack's life the AI picks from (see catalog.py).
create table if not exists catalog (
    type text not null,                    -- action | area
    name text not null,
    description text not null default '',
    status text not null,                  -- approved | proposed | rejected
    created_at real not null,
    primary key (type, name)
);

create table if not exists conversation_notes (
    id integer primary key,
    conversation_id integer not null references conversations(id),
    prompt_id integer,                     -- the notes prompt version that wrote these (null = built-in default)
    model text,
    created_at real not null,
    title text not null,
    kind text not null,
    summary text not null,
    notes text not null,
    highlights text not null default '[]',
    people text not null default '[]',
    latency_ms integer,
    input_tokens integer,
    output_tokens integer
);

-- Every editable prompt, one row per saved version; the newest row of a name is the one in use.
create table if not exists prompts (
    id integer primary key,
    name text not null,
    body text not null,
    note text not null default '',
    created_at real not null
);

-- Jack's verdict on anything the AI produced, the raw material for tuning it.
create table if not exists grades (
    id integer primary key,
    subject text not null,                 -- notes | ...
    subject_id integer not null,
    verdict text not null,                 -- good | bad
    note text not null default '',         -- why, in his words
    created_at real not null,
    unique (subject, subject_id)
);

-- People whose voices are known, and the voiceprints that identify them.
create table if not exists voices (
    id integer primary key,
    name text not null,
    is_me integer not null default 0,
    created_at real not null
);
create table if not exists voiceprints (
    id integer primary key,
    voice_id integer not null references voices(id) on delete cascade,
    embedding text not null,               -- JSON unit vector
    seconds real not null,
    conversation_id integer,
    source text not null,                  -- jack (named in the dashboard) | dictation (learned from his dictation)
    created_at real not null
);
-- The voices heard in one conversation; events.speaker_cluster points here.
create table if not exists conversation_speakers (
    conversation_id integer not null references conversations(id),
    cluster text not null,
    seconds real not null,
    embedding text not null,
    voice_id integer references voices(id) on delete set null,
    score real,                            -- similarity to the matched (or nearest) person
    named_by text,                         -- auto | jack | dictation | call
    primary key (conversation_id, cluster)
);

create table if not exists settings (
    key text primary key,
    value text not null
);

create table if not exists cursors (
    source text primary key,
    value text not null,
    updated_at real not null
);
"""


VIA = {"imessage": "iMessage", "slack": "Slack", "gmail": "Email", "mac_typed": "Typed", "manual": "Manual",
       "mac_mic": "Room", "phone_mic": "Phone", "call_transcript": "Call", "room": "Room", "phone_room": "Room"}


def who_via(task: dict) -> tuple[str | None, str, str]:
    """Who an action came from and through what, for the Actions list: ('Riley', 'iMessage', 'Riley · iMessage').
    The chat's name is the person in a one-to-one text; failing that, whoever wrote the line."""
    via = VIA.get(task["source"], task["source"])
    spoken = task["source"] in ("mac_mic", "phone_mic", "call_transcript", "room", "phone_room")
    person = None if spoken else (task.get("thread_name") or task.get("source_speaker") or None)
    if person in ("me", "mic", "unknown"):
        person = None
    return person, via, f"{person} · {via}" if person else via


def iso_date(v: str | None) -> str | None:
    """'2026-12-17' as is; anything that isn't a real calendar date is None."""
    try:
        return date.fromisoformat(v.strip()).isoformat() if v and len(v.strip()) == 10 else None
    except ValueError:
        return None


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
        for col in ("action", "action_summary", "agent_prompt", "rating", "topic_id", "rating_note", "area", "conversation_id", "due"):  # actions: what the AI would do, and Jack's verdict
            if tcols and col not in tcols:
                self.conn.execute(f"alter table tasks add column {col} {'integer' if col.endswith('_id') else 'text'}")
        if tcols and "action" not in tcols:
            self.conn.execute("""update tasks set action=(select d.action from detections d where d.id=tasks.detection_id),
                                 agent_prompt=(select json_extract(d.data,'$.agent_prompt') from detections d where d.id=tasks.detection_id)""")
        if "speaker_cluster" not in cols:
            self.conn.execute("alter table events add column speaker_cluster text")
        ccols = {r[1] for r in self.conn.execute("pragma table_info(conversations)")}
        for col, typ in (("speakers_error", "text"), ("diarized_at", "real"), ("title", "text"), ("continues_id", "integer"),
                         ("checked_upto", "real"), ("closed_by", "text")):
            if col not in ccols:
                self.conn.execute(f"alter table conversations add column {col} {typ}")
        if "conversation_id" not in cols:
            self.conn.execute("alter table events add column conversation_id integer")
            self.conn.execute("create index if not exists events_conversation on events(conversation_id)")
        # notes interrupted by a restart are written again
        self.conn.execute("update conversations set state='queued' where state='writing'")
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
                    if e.source == "phone_mic" and e.thread_id.startswith("room:") and not self._phone_with_mac(cur.lastrowid):
                        continue  # the phone is in another room: its words are their own conversation
                    if e.source in room.ROOM_SOURCES:
                        self._dedupe_room(cur.lastrowid)
            return n

    def _phone_with_mac(self, event_id: int) -> bool:
        """Place a new phone phrase: in the shared room thread (True), or, when the phone is
        hearing a different conversation than the Mac, in the phone's own thread (False)."""
        e = self.conn.execute("select id, ts from events where id=?", (event_id,)).fetchone()
        since = e["ts"] - room.PLACE_WINDOW_S
        lines = self.conn.execute(
            """select id, source, text, ts, thread_id from events where source in ('phone_mic','mac_mic')
               and ts between ? and ? and coalesce(skip,'') != 'to_agent'""", (since, e["ts"])).fetchall()
        verdict = room.together([(r["ts"], r["text"]) for r in lines if r["source"] == "phone_mic"],
                                [(r["ts"], r["text"]) for r in lines if r["source"] == "mac_mic"])
        if verdict is None:  # no evidence: the phone stays where its last words went
            last = self.conn.execute("""select thread_id from events where source='phone_mic' and id != ?
                                        and ts between ? and ? order by ts desc limit 1""",
                                     (event_id, e["ts"] - 15 * 60, e["ts"])).fetchone()
            verdict = not (last and last["thread_id"].startswith("phone_room:"))
        if verdict:
            return True
        # also move the phone's recent words that were heard only by the phone: they started this conversation
        moved = [r["id"] for r in lines if r["source"] == "phone_mic" and r["thread_id"].startswith("room:")]
        for i in moved + [event_id]:
            ts = self.conn.execute("select ts from events where id=?", (i,)).fetchone()["ts"]
            self.conn.execute("""update events set thread_id=?, thread_name=?, conversation_id=null
                                 where id=? and dup_of is null""", (room.away_thread(ts), room.AWAY_THREAD_NAME, i))
        return False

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
            self._insert_detections(run_id, thread, detections, now)

    def _insert_detections(self, run_id: int, thread: str, detections: list, now: float,
                           conversation_id: int | None = None) -> None:
        """Log each detection; the confident ones become actions. Kinds and areas the catalog doesn't
        have yet are proposed for Jack to review. Call inside a transaction."""
        for eid, d in detections:
            cur = self.conn.execute(
                """insert into detections (run_id, event_id, thread_id, created_at, intent_type, action, confidence, data)
                   values (?,?,?,?,?,?,?,?)""",
                (run_id, eid, thread, now, d.intent_type, d.action, d.confidence, d.model_dump_json()),
            )
            if d.action != "none" and d.owner.lower() != "group" and d.confidence >= TASK_MIN_CONFIDENCE:
                ev = self.conn.execute("select thread_name, speaker from events where id=?", (eid,)).fetchone()
                if d.same_as is not None and self._merge(d.same_as, d, cur.lastrowid, ev["speaker"], now):
                    continue
                self.conn.execute(
                    """insert or ignore into tasks (detection_id, thread_id, thread_name, title, owner, intent_type,
                       watch, people, created_at, action, action_summary, agent_prompt, area, conversation_id, due)
                       values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (cur.lastrowid, thread, ev["thread_name"], d.interpreted_intent, d.owner, d.intent_type,
                     json.dumps(d.watch_keywords[:8]), json.dumps([ev["speaker"]]), now,
                     d.action, d.action_summary, d.agent_prompt, d.area or None, conversation_id, iso_date(d.due)),
                )
                for type_, name in (("action", d.action), ("area", d.area)):
                    if name:
                        self.conn.execute("""insert or ignore into catalog(type, name, status, created_at)
                                             values(?,?,'proposed',?)""", (type_, name, now))

    def _merge(self, task_id: int, d, detection_id: int, speaker: str, now: float) -> bool:
        """One commitment, one action: when the AI says this restates an open action from the last 7 days (same
        area), the new words are added to that action instead of making a second. The more specific kind wins and
        brings its owner and wording with it. False when the target doesn't qualify (then it is a new action).
        Call inside a transaction."""
        t = self.conn.execute("select * from tasks where id=? and status='open' and created_at>=?",
                              (task_id, now - MERGE_WITHIN_S)).fetchone()
        if t is None or (t["area"] and d.area and t["area"] != d.area):
            return False
        rank = lambda k: KIND_RANK.get(k, SPECIFIC)  # noqa: E731
        if rank(d.action) > rank(t["action"]):
            self.conn.execute("""update tasks set action=?, action_summary=?, agent_prompt=?, owner=?, title=?, intent_type=?
                                 where id=?""", (d.action, d.action_summary, d.agent_prompt, d.owner, d.interpreted_intent,
                                                 d.intent_type, task_id))
        people = list(dict.fromkeys([*json.loads(t["people"]), speaker]))
        watch = list(dict.fromkeys([*json.loads(t["watch"]), *d.watch_keywords]))[:8]
        self.conn.execute("update tasks set people=?, watch=?, due=coalesce(due, ?), area=coalesce(area, ?) where id=?",
                          (json.dumps(people), json.dumps(watch), iso_date(d.due), d.area or None, task_id))
        self.conn.execute("insert into task_mentions(task_id, detection_id, created_at) values(?,?,?)",
                          (task_id, detection_id, now))
        return True

    def add_conversation_actions(self, conversation_id: int, thread: str, model: str,
                                 detections: list, now: float) -> int:
        """Actions pulled from a whole conversation once it was over (see conversations.py)."""
        with self._lock, self.conn:
            run_id = self.conn.execute(
                """insert into runs (thread_id, started_at, model, backend, latency_ms) values (?,?,?,'conversation',0)""",
                (thread, now, model)).lastrowid
            self._insert_detections(run_id, thread, detections, now, conversation_id)
        return run_id

    def list_detections(self, limit: int = 200, min_conf: float = 0.0, untasked: bool = False) -> list[dict]:
        """Detections, newest first. `untasked`: only those that did not become an action."""
        with self._lock:
            rows = self.conn.execute(
                f"""select d.*, e.text as event_text, e.speaker, e.thread_name, e.source, e.ts as event_ts, {LATEST_LABEL}
                   from detections d join events e on e.id=d.event_id
                   where d.confidence >= ? {"and not exists (select 1 from tasks t where t.detection_id=d.id) and not exists (select 1 from task_mentions m where m.detection_id=d.id)" if untasked else ""}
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

    # ---- topics: ongoing matters ------------------------------------------
    def topics_for(self, thread_id: str, texts: list[str], speakers: list[str], now: float,
                   limit: int = 8, closed_within_days: float = 2) -> list[dict]:
        """Topics a new batch might move forward: open ones from this conversation first, then ones from
        anywhere whose people or keywords show up (a matter can move from a text to a call to Slack).
        Recently closed ones from this conversation too, so they can be reopened."""
        rows = self.query("""select * from topics where state != 'closed' or closed_at >= ?
                             order by updated_at desc limit 300""", (now - closed_within_days * 86400,))
        blob = " ".join(texts).lower() + " " + thread_id.lower()
        who = {x.lower().split()[0] for x in speakers if x and x not in ("me", "mic", "others")}
        same, other = [], []
        for r in rows:
            t = self._topic(r)
            if thread_id in t["threads"]:
                same.append({**t, "same_thread": True})
            elif t["state"] != "closed":
                kws = [k.lower() for k in t["keywords"] if len(k) > 2]
                ppl = {p.lower().split()[0] for p in t["people"] if p}
                if any(k in blob for k in kws) or (who & ppl) or any(p in blob for p in ppl if len(p) > 2):
                    other.append({**t, "same_thread": False})
        return (same + other)[:limit]

    @staticmethod
    def _topic(r) -> dict:
        t = dict(r)
        for k in ("people", "keywords", "threads"):
            t[k] = json.loads(t[k])
        return t

    def apply_topic(self, u, thread_id: str, event_ids: list[int], offered: set[int], now: float) -> int:
        """Create or update a topic from a classifier TopicUpdate. Returns its id."""
        with self._lock, self.conn:
            old = None
            if u.topic_id in offered:
                old = self.conn.execute("select * from topics where id=?", (u.topic_id,)).fetchone()
            waiting = u.state == "waiting"
            nudge_at = now + u.nudge_after_days * 86400 if waiting and u.nudge_after_days is not None else None
            if old is None:
                cur = self.conn.execute(
                    """insert into topics (title, state, status, waiting_on, waiting_since, nudge_at, nudge_action, outcome,
                       people, keywords, threads, created_at, updated_at, closed_at, closed_by)
                       values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (u.title, u.state, u.status, u.waiting_on if waiting else "", now if waiting else None, nudge_at,
                     u.nudge_action if waiting else "", u.outcome, json.dumps(u.people[:12]), json.dumps(u.keywords[:8]),
                     json.dumps([thread_id]), now, now, now if u.state == "closed" else None,
                     "classifier" if u.state == "closed" else None))
                tid = cur.lastrowid
            else:
                t = self._topic(old)
                still_waiting = waiting and old["state"] == "waiting" and old["waiting_on"] == u.waiting_on
                self.conn.execute(
                    """update topics set title=?, state=?, status=?, waiting_on=?, waiting_since=?, nudge_at=?,
                       nudge_action=?, nudge_rating=?, outcome=?, people=?, keywords=?, threads=?, updated_at=?,
                       closed_at=?, closed_by=? where id=?""",
                    (u.title or old["title"], u.state, u.status, u.waiting_on if waiting else "",
                     (old["waiting_since"] if still_waiting else now) if waiting else None,
                     nudge_at, u.nudge_action if waiting else "", old["nudge_rating"] if still_waiting else None,
                     u.outcome or old["outcome"], json.dumps(list(dict.fromkeys(t["people"] + u.people))[:12]),
                     json.dumps(list(dict.fromkeys(t["keywords"] + u.keywords))[:10]),
                     json.dumps(list(dict.fromkeys(t["threads"] + [thread_id]))), now,
                     now if u.state == "closed" else None, "classifier" if u.state == "closed" else None, old["id"]))
                tid = old["id"]
            for eid in event_ids:
                self.conn.execute("insert or ignore into topic_events (topic_id, event_id) values (?,?)", (tid, eid))
                self.conn.execute("""update tasks set topic_id=? where topic_id is null and detection_id in
                                     (select id from detections where event_id=?)""", (tid, eid))
            return tid

    def list_topics(self, state: str | None = None, limit: int = 200) -> list[dict]:
        sql, args = "select * from topics", []
        if state == "open":
            sql += " where state != 'closed'"
        elif state:
            sql += " where state=?"
            args.append(state)
        sql += " order by updated_at desc limit ?"
        args.append(limit)
        out = []
        for r in self.query(sql, args):
            t = self._topic(r)
            t["actions"] = [dict(a) for a in self.query(
                "select id, action, action_summary, title, status, rating from tasks where topic_id=? order by created_at",
                (t["id"],))]
            t["nudge_due"] = bool(t["state"] == "waiting" and t["nudge_at"] and t["nudge_at"] <= time.time())
            out.append(t)
        return out

    def set_topic_state(self, topic_id: int, state: str) -> bool:
        with self._lock, self.conn:
            if state == "closed":
                cur = self.conn.execute("update topics set state='closed', closed_at=?, closed_by='user', updated_at=? where id=?",
                                        (time.time(), time.time(), topic_id))
            else:
                cur = self.conn.execute("update topics set state='active', closed_at=null, closed_by=null, updated_at=? where id=?",
                                        (time.time(), topic_id))
            return cur.rowcount > 0

    def resolve_task(self, task_id: int, by: str, event_id: int | None = None, evidence: str | None = None,
                     outcome: str | None = None, status: str = "done", at: float | None = None) -> bool:
        with self._lock, self.conn:
            cur = self.conn.execute(
                """update tasks set status=?, resolved_at=?, resolved_event_id=?, evidence=?, outcome=?, resolved_by=?
                   where id=? and status='open'""",
                (status, at or time.time(), event_id, evidence, outcome, by, task_id))
            return cur.rowcount == 1

    def list_tasks(self, status: str | None = None, limit: int = 200, where: str = "", args: tuple = (),
                   order: str = "coalesce(t.resolved_at, t.created_at) desc") -> list[dict]:
        """Actions, each with `quotes`: the words that made it, first sighting first (later ones were merged in)."""
        sql = f"""select t.*, e.text as source_text, e.speaker as source_speaker, e.source as source, e.ts as source_ts,
                        e.id as event_id,
                        re.text as resolved_text, d.data as det_data, {LATEST_LABEL}
                 from tasks t join detections d on d.id=t.detection_id join events e on e.id=d.event_id
                 left join events re on re.id=t.resolved_event_id where 1=1"""
        params: list = []
        if status:
            sql += " and t.status=?"
            params.append(status)
        if where:
            sql += f" and ({where})"
            params += list(args)
        sql += f" order by {order} limit ?"
        params.append(limit)
        out = []
        for r in self.query(sql, params):
            item = dict(r)
            item["watch"], item["people"] = json.loads(item["watch"]), json.loads(item["people"])
            item["det_data"] = json.loads(item["det_data"])
            item["person"], item["via"], item["from_label"] = who_via(item)
            item["quotes"] = [{"detection_id": item["detection_id"], "quote": item["det_data"].get("quote") or item["source_text"],
                               "speaker": item["source_speaker"], "source": item["source"], "ts": item["source_ts"],
                               "thread_name": item["thread_name"]}]
            out.append(item)
        by_id = {i["id"]: i for i in out}
        if by_id:
            for m in self.query(
                    f"""select m.task_id, m.detection_id, d.data, e.speaker, e.source, e.ts, e.text, e.thread_name from task_mentions m
                        join detections d on d.id=m.detection_id join events e on e.id=d.event_id
                        where m.task_id in ({",".join("?" * len(by_id))}) order by e.ts, m.id""", list(by_id)):
                by_id[m["task_id"]]["quotes"].append({
                    "detection_id": m["detection_id"], "quote": json.loads(m["data"]).get("quote") or m["text"],
                    "speaker": m["speaker"], "source": m["source"], "ts": m["ts"], "thread_name": m["thread_name"]})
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
    # settings, prompts, grades: the knobs Jack tunes and the verdicts he gives

    def setting(self, key: str, default: str) -> str:
        r = self.query("select value from settings where key=?", (key,))
        return r[0]["value"] if r else default

    def set_setting(self, key: str, value: str) -> None:
        self.execute("insert into settings(key, value) values(?,?) on conflict(key) do update set value=excluded.value",
                     (key, value))

    def prompt(self, name: str) -> sqlite3.Row | None:
        r = self.query("select * from prompts where name=? order by id desc limit 1", (name,))
        return r[0] if r else None

    def save_prompt(self, name: str, body: str, note: str = "") -> int:
        with self._lock, self.conn:
            return self.conn.execute("insert into prompts(name, body, note, created_at) values(?,?,?,?)",
                                     (name, body, note, time.time())).lastrowid

    def prompt_versions(self, name: str) -> list[dict]:
        return [dict(r) for r in self.query("select * from prompts where name=? order by id desc", (name,))]

    def set_grade(self, subject: str, subject_id: int, verdict: str | None, note: str = "") -> None:
        if verdict is None:
            self.execute("delete from grades where subject=? and subject_id=?", (subject, subject_id))
        else:
            self.execute("""insert into grades(subject, subject_id, verdict, note, created_at) values(?,?,?,?,?)
                            on conflict(subject, subject_id) do update set verdict=excluded.verdict, note=excluded.note,
                            created_at=excluded.created_at""", (subject, subject_id, verdict, note, time.time()))

    def grade(self, subject: str, subject_id: int) -> dict | None:
        r = self.query("select verdict, note from grades where subject=? and subject_id=?", (subject, subject_id))
        return dict(r[0]) if r else None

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
