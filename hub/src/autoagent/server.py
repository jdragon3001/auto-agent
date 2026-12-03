"""The hub: ingest API for phone/Mac capture, iMessage watcher, classifier loop, review UI."""

from __future__ import annotations

import logging
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from autoagent.models import Event
from autoagent.sources.imessage import IMessageSource
from autoagent.store import Store
from autoagent.worker import Classifier, LiveWorker

log = logging.getLogger("autoagent.server")
# Background-thread health, surfaced in /api/stats so the phone and web UI can show problems.
HEALTH: dict[str, dict] = {}
TOKEN_FILE = Path.home() / ".autoagent" / "token"
LINKS_FILE = Path.home() / ".autoagent" / "links.txt"
STATIC = Path(__file__).parent / "static"
REMOTE_SOURCES = {"phone_mic", "mac_mic", "mac_typed", "call_transcript", "manual", "slack", "gmail"}
MAX_TEXT = 200_000   # whole call transcripts are accepted, then split into chunks
CHUNK_CHARS = 1200
MAX_BATCH = 500


def load_token() -> str:
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not TOKEN_FILE.exists():
        TOKEN_FILE.write_text(secrets.token_urlsafe(24))
        TOKEN_FILE.chmod(0o600)
    return TOKEN_FILE.read_text().strip()


def chunk_text(text: str, size: int) -> list[str]:
    """Split long text (e.g. a call transcript) at sentence/word boundaries into <= size pieces."""
    if len(text) <= size:
        return [text]
    out, rest = [], text
    while len(rest) > size:
        cut = max(rest.rfind(". ", 0, size), rest.rfind("? ", 0, size), rest.rfind("! ", 0, size))
        cut = cut + 1 if cut > size // 2 else rest.rfind(" ", 0, size)
        if cut <= 0:
            cut = size
        out.append(rest[:cut].strip())
        rest = rest[cut:].strip()
    if rest:
        out.append(rest)
    return out


class IngestEvent(BaseModel):
    source: Literal["phone_mic", "mac_mic", "mac_typed", "call_transcript", "manual", "slack", "gmail"]
    external_id: str = Field(min_length=1, max_length=200)
    thread_id: str = Field(min_length=1, max_length=200)
    thread_name: str | None = Field(default=None, max_length=200)
    speaker: str = Field(default="me", max_length=100)
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    ts: float
    meta: dict = Field(default_factory=dict)


class IngestBatch(BaseModel):
    events: list[IngestEvent] = Field(max_length=MAX_BATCH)
    device: str | None = Field(default=None, max_length=100)


class DeviceStatusIn(BaseModel):
    device: str = Field(min_length=1, max_length=100)
    status: dict


class LabelIn(BaseModel):
    verdict: Literal["correct", "wrong", "partly", "missed"]
    note: str | None = Field(default=None, max_length=2000)


def create_app(store: Store, token: str) -> FastAPI:
    app = FastAPI(title="autoagent hub", docs_url=None, redoc_url=None, openapi_url=None)

    def auth(authorization: str | None = Header(default=None)) -> None:
        if not authorization or not secrets.compare_digest(authorization, f"Bearer {token}"):
            raise HTTPException(401, "bad token")

    @app.get("/api/health")
    def health():
        return {"ok": True, "time": time.time()}

    @app.post("/api/events", dependencies=[Depends(auth)])
    def ingest(batch: IngestBatch):
        now = time.time()
        events = []
        for e in batch.events:
            # Namespace threads by source so a client can't write into another source's thread.
            tid = e.thread_id if e.thread_id.startswith(f"{e.source}:") else f"{e.source}:{e.thread_id}"
            meta = {**e.meta, "device": batch.device}
            ts = e.ts if 0 < e.ts <= now + 300 else now
            for k, chunk in enumerate(chunk_text(e.text.strip(), CHUNK_CHARS)):
                events.append(Event(source=e.source, external_id=e.external_id if k == 0 else f"{e.external_id}#{k}",
                                    thread_id=tid, thread_name=e.thread_name, speaker=e.speaker, text=chunk,
                                    ts=ts + k * 0.001, meta=meta))
        new = store.add_events([e for e in events if e.text])
        return {"accepted": len(events), "new": new}

    @app.post("/api/device_status", dependencies=[Depends(auth)])
    def device_status(body: DeviceStatusIn):
        allowed = {k: body.status[k] for k in list(body.status)[:30] if isinstance(k, str) and len(k) <= 40}
        store.set_device_status(body.device, allowed)
        return {"ok": True}

    @app.get("/api/detections", dependencies=[Depends(auth)])
    def detections(limit: int = Query(200, le=2000), min_conf: float = 0.0):
        return store.list_detections(limit, min_conf)

    @app.post("/api/detections/{det_id}/label", dependencies=[Depends(auth)])
    def label(det_id: int, body: LabelIn):
        if not store.query("select 1 from detections where id=?", (det_id,)):
            raise HTTPException(404)
        return {"id": store.add_label(body.verdict, detection_id=det_id, note=body.note)}

    @app.get("/api/events", dependencies=[Depends(auth)])
    def events(limit: int = Query(100, le=1000), source: str | None = None):
        sql = "select id, source, thread_name, speaker, text, ts, run_id from events"
        args: list = []
        if source:
            sql += " where source=?"
            args.append(source)
        sql += " order by ts desc, id desc limit ?"
        args.append(limit)
        with store._lock:
            return [dict(r) for r in store.conn.execute(sql, args)]

    @app.get("/api/stats", dependencies=[Depends(auth)])
    def stats():
        return {**store.stats(), "health": HEALTH, "devices": store.devices()}

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})

    @app.exception_handler(Exception)
    def err(_, exc):  # never leak stack traces to clients
        log.exception("unhandled", exc_info=exc)
        return JSONResponse({"error": "internal"}, status_code=500)

    return app


class IMessageWatcher(threading.Thread):
    def __init__(self, store: Store, interval: float = 2.0, backfill_minutes: float = 0):
        super().__init__(daemon=True, name="imessage-watcher")
        self.store, self.interval = store, interval
        self.src = IMessageSource()
        self.backfill_minutes = backfill_minutes
        self.stop = threading.Event()

    def _init_cursor(self) -> None:
        if self.store.get_cursor("imessage") is not None:
            return
        start = self.src.max_rowid()
        if self.backfill_minutes:
            rows = self.src.fetch(0, limit=1, since_unix=time.time() - self.backfill_minutes * 60)
            start = rows[0][0] - 1 if rows else start
        self.store.set_cursor("imessage", str(start))

    OVERLAP = 50  # re-read recent rows: a message's chat link can be committed after a later row

    def poll_once(self) -> int:
        cursor = int(self.store.get_cursor("imessage") or 0)
        start = max(0, cursor - self.OVERLAP)
        total = 0
        while True:
            batch = self.src.fetch(after_rowid=start, limit=500)
            scanned = self.src.last_scanned_rowid
            if batch:
                total += self.store.add_events([e for _, e in batch])  # duplicates ignored
            if scanned <= start:
                break
            # Advance past everything scanned, including rows that produced no event,
            # so a page of filtered-out rows can't stall the cursor.
            start = scanned
            if scanned > cursor:
                self.store.set_cursor("imessage", str(scanned))
                cursor = scanned
        return total

    def run(self):
        while not self.stop.is_set():
            try:
                self._init_cursor()
                n = self.poll_once()
                HEALTH["imessage"] = {"ok": True, "last_poll": time.time(), "cursor": self.store.get_cursor("imessage")}
                if n:
                    log.info("imessage: %d new", n)
            except Exception as e:
                hint = "grant Full Disk Access to the program running the hub" if "unable to open" in str(e) or "authorization" in str(e).lower() else ""
                HEALTH["imessage"] = {"ok": False, "error": f"{type(e).__name__}: {e}", "hint": hint, "at": time.time()}
                log.exception("imessage poll failed")
            self.stop.wait(self.interval)


class WorkerLoop(threading.Thread):
    def __init__(self, worker: LiveWorker, interval: float = 2.0):
        super().__init__(daemon=True, name="classifier-loop")
        self.worker, self.interval = worker, interval
        self.stop = threading.Event()

    def run(self):
        while not self.stop.is_set():
            try:
                self.worker.tick()
                recent_fail = any(time.time() - t < 300 for t in self.worker.failed_at.values())
                HEALTH["classifier"] = {"ok": not recent_fail, "backend": self.worker.classifier.backend.name,
                                        "model": self.worker.classifier.backend.model, "last_tick": time.time(),
                                        **({"error": self.worker.last_error} if recent_fail else {})}
            except Exception as e:
                HEALTH["classifier"] = {"ok": False, "error": f"{type(e).__name__}: {e}", "at": time.time()}
                log.exception("worker tick failed")
            self.stop.wait(self.interval)


def tailscale_ip() -> str | None:
    try:
        out = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=5)
        ip = out.stdout.strip().splitlines()[0] if out.returncode == 0 and out.stdout.strip() else None
        return ip
    except (OSError, subprocess.TimeoutExpired, IndexError):
        return None


def tailscale_https_url(port: int) -> str | None:
    """The tailnet HTTPS URL if `tailscale serve --https=<port>` is set up for this hub."""
    try:
        out = subprocess.run(["tailscale", "serve", "status", "--json"], capture_output=True, text=True, timeout=5)
        import json as _json

        cfg = _json.loads(out.stdout or "{}")
        for hostport in (cfg.get("Web") or {}):
            name, _, p = hostport.rpartition(":")
            if p == str(port):
                return f"https://{name}:{p}"
    except (OSError, subprocess.TimeoutExpired, ValueError):
        pass
    return None


def pairing_link(public_url: str, token: str) -> str:
    from urllib.parse import urlencode

    return "autoagent://pair?" + urlencode({"url": public_url, "token": token})


def serve(store: Store, host: str, port: int, imessage: bool = True, backfill_minutes: float = 0,
          public_url: str | None = None) -> None:
    token = load_token()
    app = create_app(store, token)
    threads = []
    if imessage:
        threads.append(IMessageWatcher(store, backfill_minutes=backfill_minutes))
    threads.append(WorkerLoop(LiveWorker(store, Classifier(store))))
    for t in threads:
        t.start()

    hosts = [host] if host not in ("auto", "") else ["127.0.0.1"]
    public = public_url or tailscale_https_url(port)
    lines = [f"review UI (this Mac): http://127.0.0.1:{port}/#token={token}"]
    if public:
        lines += [f"review UI (tailnet):  {public}/#token={token}", f"phone pairing link:   {pairing_link(public, token)}"]
    else:
        lines.append(f"for the phone, run:   tailscale serve --bg --https={port} http://127.0.0.1:{port}  (then restart)")
    LINKS_FILE.write_text("\n".join(lines) + "\n")
    LINKS_FILE.chmod(0o600)
    if sys.stdout.isatty():
        print("\n".join(lines))
    else:  # running under launchd: keep the token out of the log file
        print(f"hub running on 127.0.0.1:{port}; links (with token) are in {LINKS_FILE}  (or run: autoagent links)")
    servers = [uvicorn.Server(uvicorn.Config(app, host=h, port=port, log_level="warning")) for h in hosts]
    for s in servers[1:]:
        threading.Thread(target=s.run, daemon=True).start()
    servers[0].run()
