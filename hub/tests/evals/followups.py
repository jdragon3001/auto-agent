"""Live eval of the follow_up kind and its due date: run the real notes prompt on one-message conversations.

    PYTHONPATH=src python tests/evals/followups.py [model]

Scores every held-out phrase in tests/data/followups.json: the action must be follow_up (not waiting_on) with a due
date inside the accepted range. The controls must keep their usual kind. Uses default_backend (the Claude CLI login).
"""
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from autoagent import catalog
from autoagent.conversations import DEFAULT_NOTES_PROMPT, FRAME, NotesResult, build_notes_input
from autoagent.classifier import default_backend
from autoagent.store import Store

DATA = json.loads((Path(__file__).parent.parent / "data" / "followups.json").read_text())
MODEL = sys.argv[1] if len(sys.argv) > 1 else "claude-sonnet-5-5"


def run(case, block):
    ts = datetime.strptime(case["said"], "%Y-%m-%d %H:%M").timestamp()
    rows = [{"id": 1, "ts": ts, "speaker": case["speaker"], "text": case["text"], "speaker_cluster": None, "skip": None, "meta": "{}"}]
    prompt = build_notes_input("imessage:+1", case["speaker"], rows, None, catalog_block=block)
    res = default_backend(MODEL, system=FRAME + DEFAULT_NOTES_PROMPT, out=NotesResult, timeout=300).classify(prompt)
    if res.result is None:
        return {"error": res.error, "actions": []}
    return {"actions": [(a.action, a.due, a.owner) for a in res.result.actions]}


def main():
    import tempfile
    store = Store(Path(tempfile.mkdtemp()) / "e.db")
    block = catalog.prompt_block(store)
    cases = [("fu", c) for c in DATA["follow_ups"]] + [("ctl", c) for c in DATA["controls"]]
    t = time.time()
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(lambda kc: run(kc[1], block), cases))
    ok_kind = ok_both = ok_ctl = 0
    for (kind, c), r in zip(cases, results):
        acts = r["actions"]
        if kind == "fu":
            hit = next((a for a in acts if a[0] == "follow_up"), None)
            kind_ok = hit is not None
            due_ok = kind_ok and bool(hit[1]) and c["due_min"] <= hit[1] <= c["due_max"]
            ok_kind += kind_ok
            ok_both += kind_ok and due_ok
            print(("PASS" if due_ok else "FAIL"), c["said"], c["speaker"], "|", c["text"], "->", acts, "want", c["due_min"], c["due_max"], r.get("error") or "")
        else:
            ok = bool(acts) and all(a[0] in c["kinds"] for a in acts)
            ok_ctl += ok
            print(("PASS" if ok else "FAIL"), "control", c["text"], "->", acts, r.get("error") or "")
    n = len(DATA["follow_ups"])
    print(f"\nfollow_up kind {ok_kind}/{n}; kind AND due date {ok_both}/{n} = {ok_both / n:.0%}; controls {ok_ctl}/{len(DATA['controls'])}; "
          f"{time.time() - t:.0f}s on {MODEL}")


main()
