"""Full-text index over everything the user has said and received: the complete iMessage
history plus every event the hub captures (speech, typed notes, call transcripts...).

Used by the context agent's tools to search beyond the classifier's small window.
"""

from __future__ import annotations

import difflib
import re
import sqlite3
import threading
import time
from pathlib import Path

from autoagent.contacts import ContactBook
from autoagent.redact import redact
from autoagent.sources.imessage import IMessageSource
from autoagent.store import Store

DEFAULT_INDEX = Path.home() / ".autoagent" / "index.db"

SCHEMA = """
create table if not exists docs (
    id integer primary key,
    source text not null,
    ref text not null unique,          -- source-specific id (message guid, event external id)
    thread_id text not null,
    thread_name text,
    speaker text not null,
    ts real not null,
    text text not null
);
create index if not exists docs_thread_ts on docs(thread_id, ts);
create index if not exists docs_ts on docs(ts);
create virtual table if not exists docs_fts using fts5(
    text, speaker, thread_name, content='docs', content_rowid='id',
    tokenize='porter unicode61 remove_diacritics 2'
);
create trigger if not exists docs_ai after insert on docs begin
    insert into docs_fts(rowid, text, speaker, thread_name) values (new.id, new.text, new.speaker, new.thread_name);
end;
create table if not exists index_cursors (name text primary key, value integer not null);
"""

_WORD = re.compile(r"[\w'’-]+", re.UNICODE)


def fts_query(q: str, mode: str = "AND") -> str | None:
    """Turn free text into a safe FTS5 query (every term quoted, so no syntax injection)."""
    terms = [t.strip("'’-") for t in _WORD.findall(q)]
    terms = [t for t in terms if len(t) > 1][:12]
    if not terms:
        return None
    return f" {mode} ".join('"' + t.replace('"', '') + '"' for t in terms)


class Index:
    def __init__(self, path: Path | str = DEFAULT_INDEX):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("pragma journal_mode=wal")
        self.conn.executescript(SCHEMA)
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    # ---- writing --------------------------------------------------------
    def add(self, rows: list[tuple]) -> int:
        """rows: (source, ref, thread_id, thread_name, speaker, ts, text). Returns docs actually inserted."""
        with self._lock, self.conn:
            before = self.conn.execute("select count(*) from docs").fetchone()[0]
            self.conn.executemany(
                "insert or ignore into docs (source, ref, thread_id, thread_name, speaker, ts, text) values (?,?,?,?,?,?,?)",
                rows,
            )
            return self.conn.execute("select count(*) from docs").fetchone()[0] - before

    def _cursor(self, name: str) -> int:
        r = self.conn.execute("select value from index_cursors where name=?", (name,)).fetchone()
        return r[0] if r else 0

    def _set_cursor(self, name: str, value: int) -> None:
        with self._lock, self.conn:
            self.conn.execute("insert into index_cursors (name, value) values (?,?) "
                              "on conflict(name) do update set value=excluded.value", (name, value))

    def backfill_imessage(self, src: IMessageSource | None = None, progress=None) -> int:
        """Index the entire Messages history (resumable)."""
        src = src or IMessageSource()
        cursor, total = self._cursor("imessage"), 0
        while True:
            batch = src.fetch(after_rowid=cursor, limit=5000)
            scanned = src.last_scanned_rowid
            if batch:
                total += self.add([("imessage", e.external_id, e.thread_id, e.thread_name, e.speaker, e.ts, e.text)
                                   for _, e in batch])
            if scanned <= cursor:
                break
            cursor = scanned
            self._set_cursor("imessage", cursor)
            if progress:
                progress(cursor, total)
        return total

    def sync_from_store(self, store: Store) -> int:
        """Index hub events (all sources) added since the last sync."""
        cursor = self._cursor("store")
        rows = store.query(
            "select id, source, external_id, thread_id, thread_name, speaker, ts, text from events where id>? and dup_of is null order by id limit 5000",
            (cursor,),
        )
        if not rows:
            return self.sync_task_outcomes(store)
        n = self.add([(r["source"], r["external_id"], r["thread_id"], r["thread_name"], r["speaker"], r["ts"], r["text"])
                      for r in rows])
        self._set_cursor("store", rows[-1]["id"])
        return n + self.sync_task_outcomes(store)

    def sync_task_outcomes(self, store: Store) -> int:
        """Finished tasks become searchable facts ('PS5 is in the basement closet')."""
        rows = store.query("""select id, thread_id, thread_name, title, outcome, resolved_at from tasks
                              where status='done' and outcome is not null""")
        n = self.add([("task", f"task:{r['id']}", r["thread_id"], r["thread_name"], "outcome", r["resolved_at"],
                       f"DONE: {r['title']} -> {r['outcome']}") for r in rows])
        closed = store.query("select id, title, outcome, status, threads, closed_at from topics where state='closed' and closed_at is not null")
        return n + self.add([("topic", f"topic:{r['id']}:{int(r['closed_at'])}", "topic:" + str(r["id"]), r["title"], "outcome",
                              r["closed_at"], f"CLOSED: {r['title']} -> {r['outcome'] or r['status']}") for r in closed])

    # ---- reading ---------------------------------------------------------
    def _row(self, r: sqlite3.Row, snippet: str | None = None) -> dict:
        return {
            "ref": r["ref"], "source": r["source"], "thread_id": r["thread_id"], "thread": r["thread_name"],
            "speaker": r["speaker"], "when": time.strftime("%Y-%m-%d %H:%M", time.localtime(r["ts"])), "ts": r["ts"],
            "text": redact(snippet if snippet is not None else r["text"])[:600],
        }

    def search(self, query: str, person: str | None = None, thread_id: str | None = None,
               since_days: float | None = None, source: str | None = None, limit: int = 15) -> list[dict]:
        """Ranked full-text search. Tries all terms first, then any term."""
        limit = max(1, min(limit, 50))
        for mode in ("AND", "OR"):
            q = fts_query(query, mode)
            if not q:
                return []
            where, args = ["docs_fts match ?"], [q]
            if person:
                where.append("(d.speaker like ? or d.thread_name like ?)")
                args += [f"%{person}%", f"%{person}%"]
            if thread_id:
                where.append("d.thread_id = ?")
                args.append(thread_id)
            if since_days:
                where.append("d.ts >= ?")
                args.append(time.time() - since_days * 86400)
            if source:
                where.append("d.source = ?")
                args.append(source)
            sql = f"""select d.*, snippet(docs_fts, 0, '[', ']', '…', 24) as snip
                      from docs_fts join docs d on d.id = docs_fts.rowid
                      where {' and '.join(where)}
                      order by bm25(docs_fts) - (d.ts / 86400.0) * 0.02 limit ?"""
            # recency nudge: ~0.02 rank per day, so recent matches win ties
            args.append(limit)
            with self._lock:
                rows = self.conn.execute(sql, args).fetchall()
            if rows:
                return [self._row(r, r["snip"]) for r in rows]
        return []

    def read_thread(self, thread_id: str, around_ts: float | None = None, before: int = 20, after: int = 10) -> list[dict]:
        """Messages in one conversation around a moment (default: the latest)."""
        before, after = max(0, min(before, 80)), max(0, min(after, 80))
        with self._lock:
            if around_ts is None:
                rows = self.conn.execute("select * from docs where thread_id=? order by ts desc limit ?",
                                         (thread_id, before + after)).fetchall()[::-1]
            else:
                older = self.conn.execute("select * from docs where thread_id=? and ts<=? order by ts desc limit ?",
                                          (thread_id, around_ts, before)).fetchall()[::-1]
                newer = self.conn.execute("select * from docs where thread_id=? and ts>? order by ts limit ?",
                                          (thread_id, around_ts, after)).fetchall()
                rows = older + newer
        return [self._row(r) for r in rows]

    def threads_with(self, name: str, limit: int = 10) -> list[dict]:
        with self._lock:
            rows = self.conn.execute(
                """select thread_id, thread_name, count(*) n, max(ts) last from docs
                   where speaker like ? or thread_name like ? group by thread_id order by last desc limit ?""",
                (f"%{name}%", f"%{name}%", limit)).fetchall()
        return [{"thread_id": r["thread_id"], "thread": r["thread_name"], "messages": r["n"],
                 "last": time.strftime("%Y-%m-%d", time.localtime(r["last"]))} for r in rows]

    def find_person(self, name: str, contacts: ContactBook | None = None, limit: int = 6) -> list[dict]:
        """Fuzzy match a (possibly misheard) name against contacts, chat speakers, and names that
        appear in message text (people who aren't contacts). Best matches first."""
        contacts = contacts or ContactBook.load()
        with self._lock:
            speakers = [r[0] for r in self.conn.execute(
                "select speaker from docs where speaker not in ('me','mic','unknown','call') group by speaker")]
        people = sorted(set(contacts.mapping.values()) | set(speakers))
        target = name.lower().strip()
        tfirst = target.split()[0] if target else target

        def score(cand: str) -> float:
            c = cand.lower()
            return max(difflib.SequenceMatcher(None, target, c).ratio(),
                       difflib.SequenceMatcher(None, tfirst, c.split()[0]).ratio() if c else 0)

        scored = [(score(p), p, False) for p in people]
        scored += [(score(w), w, True) for w in self._mentioned_words()]
        scored = sorted((x for x in scored if x[0] >= 0.6), key=lambda x: -x[0])
        out, seen = [], set()
        for sc, cand, mentioned in scored:
            key = cand.lower().split()[0]
            if key in seen:
                continue
            seen.add(key)
            item = {"name": cand, "match": round(sc, 2)}
            if mentioned:
                item["mentioned_in_messages"] = True
                item["recent_mentions"] = self.search(cand, limit=4)
            else:
                item["threads"] = self.threads_with(cand.split()[0], limit=4)
            out.append(item)
            if len(out) >= limit:
                break
        return out

    def _mentioned_words(self) -> list[str]:
        """Capitalized words people type a lot (names of non-contacts like 'Harold')."""
        if getattr(self, "_mw_cache", None) and time.time() - self._mw_cache[0] < 3600:
            return self._mw_cache[1]
        with self._lock:
            rows = self.conn.execute(
                "select term from docs_fts_vocab where cnt >= 3 limit 200000").fetchall() if self._has_vocab() else []
        words = [r[0] for r in rows if r[0].isalpha() and len(r[0]) > 3]
        self._mw_cache = (time.time(), words)
        return words

    def _has_vocab(self) -> bool:
        with self._lock, self.conn:
            self.conn.execute("create virtual table if not exists docs_fts_vocab using fts5vocab(docs_fts, 'row')")
        return True

    def stats(self) -> dict:
        with self._lock:
            n = self.conn.execute("select count(*), min(ts), max(ts) from docs").fetchone()
            by = dict(self.conn.execute("select source, count(*) from docs group by source").fetchall())
        return {"docs": n[0], "by_source": by,
                "from": time.strftime("%Y-%m-%d", time.localtime(n[1])) if n[1] else None,
                "to": time.strftime("%Y-%m-%d", time.localtime(n[2])) if n[2] else None}
