"""Command line: `autoagent serve | replay | gold | score | stats`."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from autoagent.store import DEFAULT_DB, Store


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="autoagent")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="run the hub: iMessage watcher, ingest API, classifier, review UI")
    s.add_argument("--host", default="auto", help="auto = localhost + Tailscale IP only")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--no-imessage", action="store_true")
    s.add_argument("--no-context", action="store_true", help="don't run the context agent on detections")
    s.add_argument("--public-url", help="URL the phone uses; default: detected from `tailscale serve`")
    s.add_argument("--backfill-minutes", type=float, default=0, help="on first start, also read this much iMessage history")

    r = sub.add_parser("replay", help="load iMessage history into --db and classify it")
    r.add_argument("--days", type=float, default=7)
    r.add_argument("--chat", type=int, action="append", help="chat ROWID(s); default all chats")
    r.add_argument("--parallel", type=int, default=6)

    g = sub.add_parser("gold", help="label sampled windows with a stronger model")
    g.add_argument("--negatives", type=int, default=120)
    g.add_argument("--model", default="claude-opus-5-5")
    g.add_argument("--parallel", type=int, default=4)

    sc = sub.add_parser("score", help="compare detections with gold labels")
    sc.add_argument("--min-conf", type=float, default=0.0)
    sc.add_argument("--show", type=int, default=30)

    rs = sub.add_parser("rescore", help="re-run a prompt on all gold windows and compare")
    rs.add_argument("--system-file", help="system prompt file to test (default: current prompt)")
    rs.add_argument("--parallel", type=int, default=8)

    ph = sub.add_parser("phone", help="control/inspect the paired iPhone over USB/Wi-Fi (needs it unlocked for start/stop)")
    ph.add_argument("action", choices=["start", "stop", "status"])
    ph.add_argument("--device", default=None, help="devicectl device id (default: first paired iPhone)")

    sub.add_parser("index", help="build/refresh the full-text history index (all iMessage history)")
    pr = sub.add_parser("projects", help="show or (re)seed the project registry")
    pr.add_argument("action", choices=["show", "seed"])
    ar = sub.add_parser("areas", help="show the areas of your life, or refresh their briefs from your connected accounts")
    ar.add_argument("action", choices=["show", "refresh"])

    sub.add_parser("stats")
    sub.add_parser("links", help="print the review UI and phone pairing links (contain the token)")

    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if a.verbose else logging.WARNING,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    store = Store(Path(a.db).expanduser())

    if a.cmd == "serve":
        from autoagent.server import serve

        serve(store, a.host, a.port, imessage=not a.no_imessage, backfill_minutes=a.backfill_minutes, public_url=a.public_url, context=not a.no_context)
    elif a.cmd == "replay":
        if Path(a.db).expanduser() == DEFAULT_DB:
            ap.error("replay writes into --db; point it at a separate file (e.g. --db ~/.autoagent/replay/x.db) "
                     "so it never races the live hub over the same events")
        from autoagent.replay import load_imessage, run_replay
        from autoagent.sources.imessage import IMessageSource
        from autoagent.worker import Classifier

        chats = a.chat
        if not chats:
            with IMessageSource()._conn() as c:
                chats = [r[0] for r in c.execute("select ROWID from chat")]
        print("loaded", load_imessage(store, chats, a.days), "new events")
        print(run_replay(store, Classifier(store), a.parallel, progress=print))
    elif a.cmd == "gold":
        from autoagent.evaluate import label_gold, sample_runs

        ids = sample_runs(store, a.negatives)
        print(f"labelling {len(ids)} windows with {a.model}")
        label_gold(store, ids, a.model, a.parallel)
    elif a.cmd == "score":
        from autoagent.evaluate import score

        print(json.dumps(score(store, a.min_conf, show=a.show), indent=2))
    elif a.cmd == "rescore":
        from autoagent.evaluate import rescore

        system = Path(a.system_file).read_text() if a.system_file else None
        print(json.dumps(rescore(store, system, parallel=a.parallel), indent=2))
    elif a.cmd == "links":
        from autoagent.server import LINKS_FILE

        print(LINKS_FILE.read_text() if LINKS_FILE.exists() else "start `autoagent serve` first")
    elif a.cmd == "phone":
        import subprocess
        import time as _t

        if a.action == "status":
            print(json.dumps(store.devices(), indent=2))
            return
        from autoagent.server import load_token

        dev = a.device
        if not dev:
            out = subprocess.run(["xcrun", "devicectl", "list", "devices"], capture_output=True, text=True).stdout
            ids = [w for ln in out.splitlines() if "iPhone" in ln for w in ln.split() if len(w) == 36 and w.count("-") == 4]
            if not ids:
                ap.error("no paired iPhone found (xcrun devicectl list devices)")
            dev = ids[0]
        link = f"autoagent://control?action={a.action}&token={load_token()}&n={int(_t.time() * 1000)}"
        r = subprocess.run(["xcrun", "devicectl", "device", "process", "launch", "--device", dev,
                            "--payload-url", link, "com.jdragon3001.autoagent"], capture_output=True, text=True)
        print("sent" if r.returncode == 0 else ("failed: phone locked?" if "Locked" in r.stdout + r.stderr else "failed"))
    elif a.cmd == "index":
        from autoagent.index import Index

        ix = Index()
        print("imessage:", ix.backfill_imessage(), "new; store:", ix.sync_from_store(store), "new")
        print(json.dumps(ix.stats(), indent=2))
    elif a.cmd == "projects":
        from autoagent import projects as P
        from autoagent.index import Index

        if a.action == "seed":
            if P.PROJECTS_FILE.exists():
                ap.error(f"{P.PROJECTS_FILE} exists; move it aside first so your edits aren't overwritten")
            P.save(P.seed(Index()))
        for p in P.load():
            print(f"- {p.name}: {p.description}")
    elif a.cmd == "areas":
        from autoagent import catalog

        catalog.seed(store)
        if a.action == "refresh":
            catalog.refresh_areas(store)
        for e in catalog.entries(store, catalog.AREA):
            print(f"- [{e['status']}] {e['name']}: {e['description']}")
    elif a.cmd == "stats":
        print(json.dumps(store.stats(), indent=2))


if __name__ == "__main__":
    main()
