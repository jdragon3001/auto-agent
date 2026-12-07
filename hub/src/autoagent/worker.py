"""Batch pending events per thread and run the classifier on them."""

from __future__ import annotations

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from autoagent import catalog
from autoagent.classifier import ClassifyResult, build_user_prompt, default_backend
from autoagent.store import Store

log = logging.getLogger("autoagent.worker")

SPEECH_SOURCES = {"phone_mic", "mac_mic", "call_transcript", "room", "phone_room"}  # thread prefixes
# Everything, spoken or typed, is read live only for research, which should start while people are still
# talking; the live read also moves topics along and closes finished tasks. Every other action is pulled from
# the whole conversation once it is over (conversations.py), when backtracking and context are known.
LIVE_INTENTS = {"research_question", "fact_check"}
LIVE_ONLY = ("ONLY RESEARCH HERE: this is read live. Log only research_question and fact_check; every other "
             "action is pulled from the whole conversation after it ends.")


@dataclass
class WindowPolicy:
    debounce_s: float      # wait this long after the last new item before classifying
    max_new: int           # classify immediately once this many new items pile up
    context_items: int     # how many earlier items to include as context
    context_span_s: float  # ...but only from this far back


MESSAGE_POLICY = WindowPolicy(debounce_s=45, max_new=12, context_items=15, context_span_s=6 * 3600)
SPEECH_POLICY = WindowPolicy(debounce_s=12, max_new=8, context_items=10, context_span_s=10 * 60)
# a little longer, so the other device's copy of the same words arrives (and is deduped) before classifying
ROOM_POLICY = WindowPolicy(debounce_s=15, max_new=8, context_items=10, context_span_s=10 * 60)
TYPED_POLICY = WindowPolicy(debounce_s=5, max_new=6, context_items=6, context_span_s=30 * 60)


def policy_for(thread_id: str) -> WindowPolicy:
    src = thread_id.split(":", 1)[0]
    if src in ("room", "phone_room"):
        return ROOM_POLICY
    if src in SPEECH_SOURCES:
        return SPEECH_POLICY
    if src == "mac_typed":
        return TYPED_POLICY
    return MESSAGE_POLICY


class Classifier:
    def __init__(self, store: Store, backend=None):
        self.store = store
        self.backend = backend or default_backend()

    def classify_window(self, thread_id: str, new_rows: list, now: float | None = None) -> tuple[int, int]:
        """Classify one batch of NEW events. Returns (run_id, detection count)."""
        if not new_rows:
            return 0, 0
        pol = policy_for(thread_id)
        first_ts = new_rows[0]["ts"]
        context = self.store.context_events(thread_id, first_ts, first_ts - pol.context_span_s, pol.context_items)
        created_at = now if now is not None else time.time()
        prior = self.store.recent_detections(thread_id, created_at - 24 * 3600, created_at)
        already = [json.loads(d["data"])["interpreted_intent"] for d in prior][-15:]
        if thread_id.split(":", 1)[0] in SPEECH_SOURCES:
            # phone + Mac + call capture can hear the same moment: show what other mics just logged
            others = self.store.query(
                """select d.data from detections d join events e on e.id=d.event_id
                   where e.source in ('phone_mic','mac_mic','call_transcript') and d.thread_id != ?
                     and d.created_at >= ? and d.created_at <= ? order by d.id""",
                (thread_id, created_at - 900, created_at))
            already += [f"(from another microphone) {json.loads(r['data'])['interpreted_intent']}" for r in others][-8:]
        candidates = self.store.open_tasks_for(thread_id, [r["text"] for r in new_rows],
                                               [r["speaker"] for r in new_rows], created_at)
        open_tasks = [{"id": t["id"], "title": t["title"], "owner": t["owner"], "thread_name": t["thread_name"],
                       "watch": json.loads(t["watch"]), "same_thread": t["thread_id"] == thread_id} for t in candidates]
        topics = self.store.topics_for(thread_id, [r["text"] for r in new_rows] + [new_rows[-1]["thread_name"] or ""],
                                       [r["speaker"] for r in new_rows], created_at)
        prompt = build_user_prompt(
            new_rows[-1]["thread_name"],
            new_rows[-1]["source"],
            [dict(r) for r in context],
            [dict(r) for r in new_rows],
            already,
            open_tasks,
            topics,
            catalog.prompt_block(self.store),
            LIVE_ONLY,
        )
        ids = [r["id"] for r in new_rows]
        run_id = self.store.start_run(thread_id, ids, self.backend.model, self.backend.name)
        try:
            res = self.backend.classify(prompt)
        except Exception as e:  # any backend crash is a recorded, retry-limited failure
            res = ClassifyResult(None, {}, 0, self.backend.name, f"{type(e).__name__}: {e}")
        dets = []
        if res.result is not None:
            for d in res.result.detections:
                if d.intent_type not in LIVE_INTENTS:
                    continue
                if 1 <= d.event_ref <= len(new_rows):
                    dets.append((new_rows[d.event_ref - 1]["id"], d))
                else:
                    log.warning("dropping detection with out-of-range ref %s", d.event_ref)
        self.store.finish_run(run_id, ids, dets, res.usage, res.latency_ms, res.error, created_at=created_at)
        if res.result is not None:
            offered = {t["id"] for t in open_tasks}
            for r in res.result.resolved:
                # only tasks we actually showed, and only real NEW items, can close a task
                if r.task_id in offered and 1 <= r.event_ref <= len(new_rows):
                    ev = new_rows[r.event_ref - 1]
                    if self.store.resolve_task(r.task_id, "classifier", ev["id"], r.evidence, r.outcome, at=ev["ts"],
                                               status="dismissed" if r.kind == "not_needed" else "done"):
                        log.info("task %s resolved by event %s: %s", r.task_id, ev["id"], r.outcome)
                else:
                    log.warning("ignoring resolution of task %s (not offered or bad ref %s)", r.task_id, r.event_ref)
        if res.result is not None:
            offered_topics = {t["id"] for t in topics}
            for u in res.result.topics:
                refs = [new_rows[i - 1]["id"] for i in u.event_refs if 1 <= i <= len(new_rows)]
                tid = self.store.apply_topic(u, thread_id, refs, offered_topics, created_at)
                log.info("topic %s %s: %s", tid, u.state, u.title)
        if res.error:
            log.warning("run %s on %s failed: %s", run_id, thread_id, res.error)
        return run_id, len(dets)


class LiveWorker:
    """Polls the store and classifies threads whose new items have gone quiet."""

    def __init__(self, store: Store, classifier: Classifier, max_parallel: int = 4, retry_after_s: float = 60):
        self.store = store
        self.classifier = classifier
        self.pool = ThreadPoolExecutor(max_parallel)
        self.inflight: set[str] = set()
        self.failed_at: dict[str, float] = {}
        self.retry_after_s = retry_after_s
        self.last_error: str | None = None

    def tick(self, now: float | None = None) -> int:
        now = now or time.time()
        started = 0
        for row in self.store.pending_threads():
            tid = row["thread_id"]
            if tid in self.inflight or now - self.failed_at.get(tid, 0) < self.retry_after_s:
                continue
            pol = policy_for(tid)
            quiet = now - row["last_received"] >= pol.debounce_s
            if quiet or row["n"] >= pol.max_new:
                self.inflight.add(tid)
                self.pool.submit(self._run, tid)
                started += 1
        return started

    def _run(self, tid: str) -> None:
        try:
            pol = policy_for(tid)
            rows = self.store.pending_events(tid, pol.max_new)
            run_id, n = self.classifier.classify_window(tid, rows)
            err = next(iter(self.store.query("select error from runs where id=?", (run_id,))), None)
            if err and err[0]:
                self.failed_at[tid] = time.time()
                raise RuntimeError(err[0])
            else:
                self.failed_at.pop(tid, None)
            log.info("classified %d new in %s -> %d detections", len(rows), tid, n)
        except Exception as e:
            log.warning("classification failed on %s: %s", tid, e)
            self.failed_at[tid] = time.time()
            self.last_error = f"{type(e).__name__}: {e}"
        finally:
            self.inflight.discard(tid)
