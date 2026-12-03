"""Compare classifier detections against a stronger "gold" model on sampled windows.

Gold labels come from a stronger model (default Opus) given the same spec. They are a
proxy, not ground truth: disagreements get printed for a human to read.
"""

from __future__ import annotations

import json
import random
from concurrent.futures import ThreadPoolExecutor

from autoagent.classifier import ClaudeCLIBackend, build_user_prompt, default_backend
from autoagent.store import Store
from autoagent.worker import policy_for

GOLD_SCHEMA = """
create table if not exists gold (
    run_id integer primary key,
    model text,
    detections text,     -- JSON list of {event_id, intent_type, quote, interpreted_intent, confidence}
    error text
);
"""


def _window(store: Store, run_id: int):
    run = store.query("select * from runs where id=?", (run_id,))[0]
    new = store.query("select * from events where run_id=? order by ts, id", (run_id,))
    pol = policy_for(run["thread_id"])
    first_ts = new[0]["ts"]
    ctx = store.context_events(run["thread_id"], first_ts, first_ts - pol.context_span_s, pol.context_items)
    return run, new, ctx


def sample_runs(store: Store, n_negative: int, seed: int = 7) -> list[int]:
    """All runs with detections, plus a random sample of runs without any."""
    pos = [r[0] for r in store.conn.execute(
        "select distinct run_id from detections")]
    neg = [r[0] for r in store.conn.execute(
        "select id from runs where error is null and id not in (select run_id from detections)"
        " and exists (select 1 from events e where e.run_id = runs.id)")]
    random.Random(seed).shuffle(neg)
    return sorted(pos + neg[:n_negative])


def label_gold(store: Store, run_ids: list[int], model: str = "claude-opus-5-5", parallel: int = 4, progress=print) -> None:
    store.conn.executescript(GOLD_SCHEMA)
    done = {r[0] for r in store.conn.execute("select run_id from gold where error is null")}
    todo = [r for r in run_ids if r not in done]
    backend = ClaudeCLIBackend(model) if default_backend().name == "claude_cli" else default_backend(model)

    def one(run_id: int):
        run, new, ctx = _window(store, run_id)
        prompt = build_user_prompt(new[-1]["thread_name"], new[-1]["source"], [dict(r) for r in ctx], [dict(r) for r in new], [])
        res = backend.classify(prompt)
        dets = []
        if res.result:
            for d in res.result.detections:
                if 1 <= d.event_ref <= len(new):
                    dets.append({"event_id": new[d.event_ref - 1]["id"], **d.model_dump(include={"intent_type", "quote", "interpreted_intent", "confidence"})})
        return run_id, dets, res.error

    with ThreadPoolExecutor(parallel) as pool:
        for i, (run_id, dets, err) in enumerate(pool.map(one, todo), 1):
            store.execute(
                "insert or replace into gold (run_id, model, detections, error) values (?,?,?,?)",
                (run_id, model, json.dumps(dets), err),
            )
            if i % 10 == 0 or i == len(todo):
                progress(f"  gold {i}/{len(todo)}")


def score(store: Store, min_conf: float = 0.0, gold_min_conf: float = 0.5, show: int = 25) -> dict:
    """Event-level agreement. An event is positive if it carries >=1 detection."""
    store.conn.executescript(GOLD_SCHEMA)
    runs = [r[0] for r in store.conn.execute("select run_id from gold where error is null")]
    n_pos_runs = store.conn.execute("select count(distinct run_id) from detections").fetchone()[0]
    n_neg_runs_total = store.conn.execute(
        "select count(*) from runs where error is null and id not in (select run_id from detections)").fetchone()[0]
    tp = fp = fn = tn = 0
    fn_from_neg_sample = 0
    neg_sampled = 0
    disagreements = []
    type_match = type_total = 0
    for run_id in runs:
        events = [r[0] for r in store.conn.execute("select id from events where run_id=?", (run_id,))]
        pred = {}
        for r in store.conn.execute("select event_id, data from detections where run_id=? and confidence>=?", (run_id, min_conf)):
            pred.setdefault(r[0], json.loads(r[1]))
        gold_rows = json.loads(store.conn.execute("select detections from gold where run_id=?", (run_id,)).fetchone()[0])
        gold = {}
        for g in gold_rows:
            if g["confidence"] >= gold_min_conf:
                gold.setdefault(g["event_id"], g)
        had_any_pred = store.conn.execute("select 1 from detections where run_id=? limit 1", (run_id,)).fetchone()
        if not had_any_pred:
            neg_sampled += 1
        for e in events:
            p, g = e in pred, e in gold
            if p and g:
                tp += 1
                type_total += 1
                type_match += pred[e]["intent_type"] == gold[e]["intent_type"]
            elif p and not g:
                fp += 1
                disagreements.append(("FP", e, pred[e]))
            elif g and not p:
                fn += 1
                if not had_any_pred:
                    fn_from_neg_sample += 1
                disagreements.append(("FN", e, gold[e]))
            else:
                tn += 1
    # Misses found in the random negative sample are scaled up to all negative runs.
    scale = (n_neg_runs_total / neg_sampled) if neg_sampled else 1
    est_fn = (fn - fn_from_neg_sample) + fn_from_neg_sample * scale
    precision = tp / (tp + fp) if tp + fp else 0
    recall = tp / (tp + est_fn) if tp + est_fn else 0
    out = {
        "gold_runs": len(runs), "positive_runs": n_pos_runs, "negative_runs_sampled": neg_sampled,
        "tp": tp, "fp": fp, "fn_observed": fn, "fn_in_negative_sample": fn_from_neg_sample,
        "estimated_fn": round(est_fn, 1), "precision": round(precision, 3), "recall_est": round(recall, 3),
        "intent_type_agreement": round(type_match / type_total, 3) if type_total else None,
    }
    rows = []
    for kind, eid, d in disagreements[:show]:
        ev = store.conn.execute("select speaker, text, thread_name from events where id=?", (eid,)).fetchone()
        rows.append(f"{kind} [{d['intent_type']} {d['confidence']:.2f}] {ev['thread_name'][:25]} | {ev['speaker']}: {ev['text'][:120]}")
    out["examples"] = rows
    return out


def rescore(store: Store, system: str | None = None, model: str | None = None, parallel: int = 8,
            gold_min_conf: float = 0.5, pred_min_conf: float = 0.0) -> dict:
    """Re-run a classifier prompt on every gold window (without ALREADY LOGGED, like the gold
    labels) and compare event-level against gold. Unweighted: the gold set over-represents
    windows the original classifier flagged, so use it to compare prompt versions, not as an
    absolute recall figure."""
    from autoagent.classifier import MODEL

    store.conn.executescript(GOLD_SCHEMA)
    backend = default_backend(model or MODEL, system=system)
    runs = [r[0] for r in store.query("select run_id from gold where error is null order by run_id")]

    def one(run_id: int):
        run, new, ctx = _window(store, run_id)
        prompt = build_user_prompt(new[-1]["thread_name"], new[-1]["source"], [dict(r) for r in ctx], [dict(r) for r in new], [])
        res = backend.classify(prompt)
        pred = set()
        if res.result:
            for d in res.result.detections:
                if 1 <= d.event_ref <= len(new) and d.confidence >= pred_min_conf:
                    pred.add(new[d.event_ref - 1]["id"])
        gold = {g["event_id"] for g in json.loads(store.query("select detections from gold where run_id=?", (run_id,))[0][0])
                if g["confidence"] >= gold_min_conf}
        events = {r["id"] for r in new}
        return pred & events, gold & events, res.error

    tp = fp = fn = errors = 0
    with ThreadPoolExecutor(parallel) as pool:
        for pred, gold, err in pool.map(one, runs):
            errors += bool(err)
            tp += len(pred & gold)
            fp += len(pred - gold)
            fn += len(gold - pred)
    p = tp / (tp + fp) if tp + fp else 0
    r = tp / (tp + fn) if tp + fn else 0
    return {"windows": len(runs), "errors": errors, "tp": tp, "fp": fp, "fn": fn,
            "precision": round(p, 3), "recall": round(r, 3), "f1": round(2 * p * r / (p + r), 3) if p + r else 0}
