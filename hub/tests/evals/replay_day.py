"""Replay one day's conversations through the notes writer on a COPY of the database, to see how many actions
the day would have made with merging (one commitment = one action).

    PYTHONPATH=src python tests/evals/replay_day.py COPY.db 2026-12-09 [only_with_actions]

Never point it at ~/.autoagent itself. Real model calls (default_backend); conversations are written in the order
they ended, as the hub would have, with `now` set to when each one went quiet.
"""
import json
import sqlite3
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from autoagent.conversations import Conversations
from autoagent.segmenting import Segmenter
from autoagent.speakers import Speakers
from autoagent.store import Store


def no_audio(*a, **k):
    raise RuntimeError("no kept audio in a replay")


def main(path: str, day: str, only_with_actions: bool):
    assert "/.autoagent/" not in str(Path(path).resolve()), "replay on a copy, never the live database"
    lo = datetime.strptime(day, "%Y-%m-%d").timestamp()
    hi = (datetime.strptime(day, "%Y-%m-%d") + timedelta(days=1)).timestamp()
    s = Store(path)
    convs = s.query("select * from conversations where start_ts>=? and start_ts<? and state='noted' order by end_ts", (lo, hi))
    ids = [c["id"] for c in convs
           if not only_with_actions or s.query("""select 1 from tasks t join detections d on d.id=t.detection_id
                                                  join events e on e.id=d.event_id where e.conversation_id=?""", (c["id"],))]
    before = s.query("select count(*) from tasks where created_at>=? and created_at<? and status='open'", (lo, hi))[0][0]
    marks = ",".join("?" * len(ids))
    with s._lock, s.conn:
        # forget what the day's conversations produced, and everything made after the day (it would not exist yet)
        gone = [r[0] for r in s.conn.execute(
            f"""select t.id from tasks t join detections d on d.id=t.detection_id join events e on e.id=d.event_id
                where e.conversation_id in ({marks}) or t.created_at>=?""", (*ids, hi))]
        for t in gone:
            s.conn.execute("delete from task_mentions where task_id=?", (t,))
        det = [r[0] for r in s.conn.execute(f"select detection_id from tasks where id in ({','.join('?' * len(gone))})", gone)] if gone else []
        s.conn.execute(f"delete from tasks where id in ({','.join('?' * len(gone))})", gone) if gone else None
        for table in ("labels", "briefs"):
            if det and s.conn.execute("select 1 from sqlite_master where name=?", (table,)).fetchone():
                s.conn.execute(f"delete from {table} where detection_id in ({','.join('?' * len(det))})", det)
        s.conn.execute(f"delete from detections where id in ({','.join('?' * len(det))})", det) if det else None
        s.conn.execute(f"update conversations set state='queued', attempts=0, next_try=null, error=null where id in ({marks})", ids)
    c = Conversations(s, speakers=Speakers(s, no_audio), segmenter=Segmenter(s))
    quiet = c.quiet_s()
    print(f"replaying {len(ids)} conversations of {day}; open actions that day before: {before}", flush=True)
    t0 = time.time()
    for n, cid in enumerate(sorted(ids, key=lambda i: s.query("select end_ts from conversations where id=?", (i,))[0][0]), 1):
        end = s.query("select end_ts from conversations where id=?", (cid,))[0][0]
        ok = c.write(cid, end + quiet + 1)
        print(f"[{n}/{len(ids)}] conversation {cid} ok={ok} {time.time() - t0:.0f}s", flush=True)
    rows = s.list_tasks("open", 5000, "t.created_at>=? and t.created_at<?", (lo, hi), "t.id")
    print(f"\nopen actions that day after: {len(rows)}; merged (more than one quote): {sum(len(r['quotes']) > 1 for r in rows)}")
    json.dump([{k: r[k] for k in ("id", "action", "area", "owner", "action_summary", "due", "quotes")} for r in rows],
              open(path + ".after.json", "w"), indent=1, default=str)


main(sys.argv[1], sys.argv[2], len(sys.argv) > 3)
