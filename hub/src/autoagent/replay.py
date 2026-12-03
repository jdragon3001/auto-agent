"""Replay historical conversations through the classifier, as if it had been live."""

from __future__ import annotations

import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

from autoagent.models import Event
from autoagent.sources.imessage import IMessageSource
from autoagent.store import Store
from autoagent.worker import Classifier, policy_for


def load_imessage(store: Store, chat_rowids: list[int], days: float, until: float | None = None) -> int:
    src = IMessageSource()
    until = until or time.time()
    since = until - days * 86400
    cursor, total = 0, 0
    while True:
        batch = src.fetch(after_rowid=cursor, limit=2000, chat_ids=chat_rowids, since_unix=since, until_unix=until)
        if not batch:
            break
        cursor = batch[-1][0]
        total += store.add_events([e for _, e in batch])
    return total


def windows_for_thread(rows: list, thread_id: str) -> list[list]:
    """Split a thread's events into the batches the live worker would have formed."""
    pol = policy_for(thread_id)
    out, cur = [], []
    for r in rows:
        if cur and (r["ts"] - cur[-1]["ts"] > pol.debounce_s or len(cur) >= pol.max_new):
            out.append(cur)
            cur = []
        cur.append(r)
    if cur:
        out.append(cur)
    return out


def run_replay(store: Store, classifier: Classifier, parallel: int = 6, progress=print) -> dict:
    """Classify every unprocessed event. Days run in parallel; windows within a day run in order."""
    rows = store.conn.execute("select * from events where run_id is null order by thread_id, ts, id").fetchall()
    by_thread_day: dict[tuple[str, str], list] = defaultdict(list)
    for r in rows:
        day = datetime.fromtimestamp(r["ts"]).strftime("%Y-%m-%d")
        by_thread_day[(r["thread_id"], day)].append(r)
    jobs = {k: windows_for_thread(v, k[0]) for k, v in by_thread_day.items()}
    n_windows = sum(len(w) for w in jobs.values())
    progress(f"{len(rows)} events -> {n_windows} windows across {len(jobs)} thread-days")
    done = dets = 0
    t0 = time.time()

    def do(key):
        nd = 0
        for w in jobs[key]:
            _, n = classifier.classify_window(key[0], w, now=w[-1]["ts"])
            nd += n
        return len(jobs[key]), nd

    with ThreadPoolExecutor(parallel) as pool:
        futs = [pool.submit(do, k) for k in sorted(jobs, key=lambda k: k[1])]
        for f in as_completed(futs):
            w, n = f.result()
            done += w
            dets += n
            progress(f"  {done}/{n_windows} windows, {dets} detections, {time.time() - t0:.0f}s")
    return {"events": len(rows), "windows": n_windows, "detections": dets, "seconds": round(time.time() - t0)}
