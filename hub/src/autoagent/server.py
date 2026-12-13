"""The hub: ingest API for phone/Mac capture, iMessage watcher, classifier loop, review UI."""

from __future__ import annotations

import json
import os
import re
import logging
import secrets
import subprocess
import sys
import threading
import time
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, field_validator

from autoagent.models import Event
from autoagent import catalog, mcp_tools, room, settings
from autoagent.conversations import DEFAULT_NOTES_PROMPT, ConversationLoop, Conversations
from autoagent.index import Index
from autoagent.sources.imessage import IMessageSource
from autoagent.speakers import AUDIO_ROOT, Speakers
from autoagent.store import Store, iso_date
from autoagent.worker import Classifier, LiveWorker

log = logging.getLogger("autoagent.server")
# Background-thread health, surfaced in /api/stats so the phone and web UI can show problems.
HEALTH: dict[str, dict] = {}
TOKEN_FILE = Path.home() / ".autoagent" / "token"
LINKS_FILE = Path.home() / ".autoagent" / "links.txt"
# The dashboard is the app's web build (app/ in this repo, `npm run build:web`), served as a
# single-page app: any path that isn't a file in it gets its index.html.
WEB = Path(os.environ.get("AUTOAGENT_WEB", Path(__file__).resolve().parents[3] / "app" / "dist"))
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


class TaskUpdate(BaseModel):
    """Any of: status (with outcome), due (YYYY-MM-DD, or null to clear it). Fields left out stay as they are."""
    status: Literal["done", "dismissed", "open"] | None = None
    outcome: str | None = Field(default=None, max_length=2000)
    due: str | None = None

    @field_validator("due")
    @classmethod
    def _real_date(cls, v):
        if v is not None and iso_date(v) is None:
            raise ValueError("due must be a calendar date like 2026-12-17")
        return v


class ContextIn(BaseModel):
    """about: the general context; areas: area name -> its context. Either may be left out; '' clears."""
    about: str | None = Field(default=None, max_length=catalog.ABOUT_CAP)
    areas: dict[str, str] | None = None


class CatalogIn(BaseModel):
    type: Literal["action", "area"]
    name: str = Field(min_length=1, max_length=80)
    status: Literal["approved", "proposed", "rejected"]
    description: str | None = Field(default=None, max_length=400)


class RatingIn(BaseModel):
    rating: Literal["want", "dont_want"] | None
    note: str = Field(default="", max_length=2000)


class TopicStateIn(BaseModel):
    state: Literal["closed", "active"]


class GradeIn(BaseModel):
    subject: Literal["notes"]
    subject_id: int
    verdict: Literal["good", "bad"] | None
    note: str = Field(default="", max_length=4000)


class SpeakerIn(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    me: bool = False


class PromptIn(BaseModel):
    body: str = Field(min_length=20, max_length=50_000)
    note: str = Field(default="", max_length=500)


class LabelIn(BaseModel):
    verdict: Literal["correct", "wrong", "partly", "missed"]
    note: str | None = Field(default=None, max_length=2000)


PHONE_CALL_MAX_S = 3 * 3600  # a phone that never reports again (suspended) stops counting as on a call


def phone_call(devices: dict, now: float | None = None) -> dict | None:
    now = now or time.time()
    for dev, st in devices.items():
        if st.get("on_call") in (True, 1, "true") and now - float(st.get("call_started") or st["updated_at"]) < PHONE_CALL_MAX_S:
            return {"device": dev, "since": float(st.get("call_started") or st["updated_at"])}
    return None


AUDIO_NAME = re.compile(r"^\d{13}\.caf$")   # <unix ms of the first sample>.caf
MAX_AUDIO_BYTES = 4 * 1024 * 1024        # a minute of the phone's compressed audio is ~0.2 MB


class _BearerOnly:
    """Lets a request through to the wrapped ASGI app only with the hub's token."""

    def __init__(self, app, token: str, before=None):
        self.app, self.token, self.before = app, token, before

    async def __call__(self, scope, receive, send):
        got = dict(scope.get("headers") or []).get(b"authorization", b"").decode("latin-1")
        if not secrets.compare_digest(got, f"Bearer {self.token}"):
            await JSONResponse({"error": "bad token"}, status_code=401)(scope, receive, send)
            return
        if self.before:
            self.before()
        await self.app(scope, receive, send)


def _mount_mcp(app: FastAPI, index: Index, conv: Conversations, token: str) -> None:
    """The MCP server at /mcp (Streamable HTTP), behind the same token as the API."""
    from mcp.server.transport_security import TransportSecuritySettings
    from starlette.routing import Route

    server = mcp_tools.build_server(index, conv=conv)
    # DNS-rebinding protection only admits localhost Host headers, which would turn away the tailnet name; the
    # token already stops a web page from using the endpoint, since a browser can't attach it for that page.
    inner = server.streamable_http_app(streamable_http_path="/mcp", stateless_http=True, json_response=True,
                                       transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    app.router.routes.insert(0, Route("/mcp", endpoint=_BearerOnly(
        inner.routes[0].endpoint, token,   # Jack's context can change any time: each request reads it fresh
        lambda: setattr(server._lowlevel_server, "instructions", mcp_tools.instructions(conv)))))

    @asynccontextmanager
    async def lifespan(_app):
        async with server.session_manager.run():
            yield

    app.router.lifespan_context = lifespan


def create_app(store: Store, token: str, audio_root: Path = AUDIO_ROOT, index: Index | None = None,
               speakers: Speakers | None = None) -> FastAPI:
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
            name = e.thread_name
            if e.source in room.ROOM_SOURCES:  # iPhone + Mac mics share one stream, deduped at insert
                tid, name = room.room_thread(ts), room.ROOM_THREAD_NAME
            for k, chunk in enumerate(chunk_text(e.text.strip(), CHUNK_CHARS)):
                events.append(Event(source=e.source, external_id=e.external_id if k == 0 else f"{e.external_id}#{k}",
                                    thread_id=tid, thread_name=name, speaker=e.speaker, text=chunk,
                                    ts=ts + k * 0.001, meta=meta))
        new = store.add_events([e for e in events if e.text])
        return {"accepted": len(events), "new": new}

    @app.post("/api/audio/phone/{name}", dependencies=[Depends(auth)])
    async def phone_audio(name: str, request: Request):
        """A minute of the iPhone's microphone audio, kept so its conversations can be told apart by voice.
        Deleted with the Mac's own audio once no open conversation needs it (see speakers.py)."""
        if not AUDIO_NAME.match(name):
            raise HTTPException(400, "name must be <unix ms>.caf")
        body = await request.body()
        if not body or len(body) > MAX_AUDIO_BYTES:
            raise HTTPException(413, "empty or too large")
        folder = audio_root / "phone"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = folder / f".{name}.part"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(body)
        tmp.replace(folder / name)
        return {"ok": True}

    @app.post("/api/device_status", dependencies=[Depends(auth)])
    def device_status(body: DeviceStatusIn):
        allowed = {k: body.status[k] for k in list(body.status)[:30] if isinstance(k, str) and len(k) <= 40}
        store.set_device_status(body.device, allowed)
        return {"ok": True}

    @app.get("/api/signals", dependencies=[Depends(auth)])
    def signals():
        """What other devices should react to. phone_call: a paired iPhone reported that a call has
        its microphone, so the Mac should record the room mic as that call."""
        return {"phone_call": phone_call(store.devices())}

    @app.get("/api/detections", dependencies=[Depends(auth)])
    def detections(limit: int = Query(200, le=2000), min_conf: float = 0.0, untasked: bool = False):
        return store.list_detections(limit, min_conf, untasked)

    @app.post("/api/detections/{det_id}/label", dependencies=[Depends(auth)])
    def label(det_id: int, body: LabelIn):
        if not store.query("select 1 from detections where id=?", (det_id,)):
            raise HTTPException(404)
        return {"id": store.add_label(body.verdict, detection_id=det_id, note=body.note)}

    @app.get("/api/tasks", dependencies=[Depends(auth)])
    def tasks(status: Literal["open", "done", "dismissed"] | None = None, limit: int = Query(200, le=1000)):
        return store.list_tasks(status, limit)

    @app.get("/api/tasks/{task_id}/context", dependencies=[Depends(auth)])
    def task_context(task_id: int, before: int = Query(10, le=50), after: int = Query(10, le=50)):
        """The message thread an action came from, around the line it was said on."""
        r = store.query("""select e.id, e.thread_id, e.thread_name, e.ts from tasks t join detections d on d.id=t.detection_id
                           join events e on e.id=d.event_id where t.id=?""", (task_id,))
        if not r:
            raise HTTPException(404)
        e, cols = r[0], "id, speaker, text, ts, source"
        older = store.query(f"select {cols} from events where thread_id=? and dup_of is null and (ts<? or (ts=? and id<=?)) "
                            "order by ts desc, id desc limit ?", (e["thread_id"], e["ts"], e["ts"], e["id"], before + 1))[::-1]
        newer = store.query(f"select {cols} from events where thread_id=? and dup_of is null and (ts>? or (ts=? and id>?)) "
                            "order by ts, id limit ?", (e["thread_id"], e["ts"], e["ts"], e["id"], after))
        return {"thread_id": e["thread_id"], "thread_name": e["thread_name"], "highlight_id": e["id"],
                "messages": [dict(m) for m in older + newer]}

    def _today(today: str | None) -> str:
        if today and iso_date(today) is None:
            raise HTTPException(422, "today must look like 2026-12-11")
        return today or datetime.now().strftime("%Y-%m-%d")

    @app.get("/api/tasks/due", dependencies=[Depends(auth)])
    def tasks_due(today: str | None = None):
        """Open actions due today or earlier: {today, overdue: [...], due_today: [...]}; the "Due" group."""
        today = _today(today)
        rows = store.list_tasks("open", 1000, "t.due is not null and t.due <= ?", (today,), "t.due, t.id")
        return {"today": today, "overdue": [t for t in rows if t["due"] < today], "due_today": [t for t in rows if t["due"] == today]}

    @app.get("/api/tasks/upcoming", dependencies=[Depends(auth)])
    def tasks_upcoming(today: str | None = None, days: int = Query(60, ge=1, le=366)):
        """Open actions due after today and within `days`, soonest first: what the iPhone schedules notifications from."""
        today = _today(today)
        end = (date.fromisoformat(today) + timedelta(days=days)).isoformat()
        return store.list_tasks("open", 1000, "t.due > ? and t.due <= ?", (today, end), "t.due, t.id")

    @app.get("/api/actions/ideas", dependencies=[Depends(auth)])
    def ideas(status: Literal["open", "done", "dismissed"] = "open"):
        """Ideas by project: each project's ideas split into soon (short_term, or no horizon yet) and future
        (mid_term, long_term); ideas for products that don't exist yet (area 'New product') in their own list."""
        rows = [t for t in store.list_tasks(status, 5000, "t.action='idea'", (), "t.created_at desc")]
        future = lambda t: (t["det_data"].get("horizon") or "short_term") != "short_term"  # noqa: E731
        projects: dict[str | None, dict] = {}
        new_products = [t for t in rows if t["area"] == catalog.NEW_PRODUCT[0]]
        for t in rows:
            if t["area"] != catalog.NEW_PRODUCT[0]:
                p = projects.setdefault(t["area"], {"area": t["area"], "soon": [], "future": []})
                p["future" if future(t) else "soon"].append(t)
        rest = [t for t in rows if t["area"] != catalog.NEW_PRODUCT[0]]
        return {"projects": sorted(projects.values(), key=lambda p: (p["area"] is None, p["area"] or "")),
                "new_products": new_products,
                "counts": {"total": len(rows), "soon": sum(not future(t) for t in rest),
                           "future": sum(future(t) for t in rest), "new_products": len(new_products)}}

    @app.get("/api/context", dependencies=[Depends(auth)])
    def get_context():
        """What Jack told the AI: the general context and one per area, with the length caps."""
        catalog.seed(store)
        return {"about": catalog.get_context(store, "about"),
                "areas": {r["name"]: catalog.get_context(store, r["name"]) for r in catalog.entries(store, catalog.AREA)
                          if r["status"] != "rejected"},
                "caps": {"about": catalog.ABOUT_CAP, "area": catalog.AREA_CAP}}

    @app.post("/api/context", dependencies=[Depends(auth)])
    def set_context(body: ContextIn):
        known = {r["name"] for r in catalog.entries(store, catalog.AREA)}
        for name, text in (body.areas or {}).items():
            if name not in known:
                raise HTTPException(404, f"no area named {name!r}")
            if len(text) > catalog.AREA_CAP:
                raise HTTPException(422, f"context for an area is at most {catalog.AREA_CAP} characters")
        if body.about is not None:
            catalog.set_context(store, "about", body.about)
        for name, text in (body.areas or {}).items():
            catalog.set_context(store, name, text)
        return get_context()

    @app.post("/api/tasks/{task_id}", dependencies=[Depends(auth)])
    def update_task(task_id: int, body: TaskUpdate):
        if not store.query("select 1 from tasks where id=?", (task_id,)):
            raise HTTPException(404)
        if "due" in body.model_fields_set:
            store.execute("update tasks set due=? where id=?", (iso_date(body.due), task_id))
        if body.status is None:
            pass
        elif body.status == "open":
            store.execute("update tasks set status='open', resolved_at=null, resolved_by=null where id=?", (task_id,))
        else:
            store.execute("update tasks set status=?, resolved_at=?, outcome=coalesce(?, outcome), resolved_by='user' where id=?",
                          (body.status, time.time(), body.outcome, task_id))
        return {"ok": True}

    @app.post("/api/tasks/{task_id}/rate", dependencies=[Depends(auth)])
    def rate_task(task_id: int, body: RatingIn):
        """Would Jack want the AI to take this action? Used to decide which actions to build."""
        if not store.query("select 1 from tasks where id=?", (task_id,)):
            raise HTTPException(404)
        store.execute("update tasks set rating=?, rating_note=? where id=?", (body.rating, body.note, task_id))
        return {"ok": True}

    @app.get("/api/topics", dependencies=[Depends(auth)])
    def topics(state: Literal["open", "active", "waiting", "closed"] | None = None, limit: int = Query(200, le=1000)):
        return store.list_topics(state, limit)

    @app.post("/api/topics/{topic_id}", dependencies=[Depends(auth)])
    def update_topic(topic_id: int, body: TopicStateIn):
        if not store.set_topic_state(topic_id, body.state):
            raise HTTPException(404)
        return {"ok": True}

    @app.post("/api/topics/{topic_id}/nudge_rating", dependencies=[Depends(auth)])
    def rate_nudge(topic_id: int, body: RatingIn):
        if not store.query("select 1 from topics where id=?", (topic_id,)):
            raise HTTPException(404)
        store.execute("update topics set nudge_rating=? where id=?", (body.rating, topic_id))
        return {"ok": True}

    conv = Conversations(store, speakers=speakers or Speakers(store, audio_root=audio_root))
    if index is not None:
        _mount_mcp(app, index, conv, token)

    @app.get("/api/conversations", dependencies=[Depends(auth)])
    def conversations(limit: int = Query(60, le=500)):
        return conv.list(limit)

    @app.get("/api/conversations/live", dependencies=[Depends(auth)])
    def conversations_live():
        return {"live": conv.live()}

    @app.get("/api/conversations/{cid}/lines", dependencies=[Depends(auth)])
    def conversation_lines(cid: int, after: int = 0):
        d = conv.lines(cid, after)
        if d is None:
            raise HTTPException(404)
        return d

    @app.get("/api/conversations/{cid}", dependencies=[Depends(auth)])
    def conversation(cid: int):
        d = conv.detail(cid)
        if d is None:
            raise HTTPException(404)
        return d

    @app.post("/api/conversations/{cid}/rewrite", dependencies=[Depends(auth)])
    def rewrite(cid: int):
        if not conv.rewrite(cid):
            raise HTTPException(409, "notes are being written or the conversation isn't over yet")
        return {"ok": True}

    @app.post("/api/conversations/{cid}/speakers/{cluster}", dependencies=[Depends(auth)])
    def name_speaker(cid: int, cluster: str, body: SpeakerIn):
        if not conv.speakers.set_name(cid, cluster, body.name, body.me):
            raise HTTPException(404)
        conv.speakers.name_voices(cid)  # other voices here may now be told apart from this one
        return {"ok": True}

    @app.get("/api/conversations/{cid}/speakers/{cluster}/clip", dependencies=[Depends(auth)])
    def speaker_clip(cid: int, cluster: str):
        known = store.query("select 1 from conversation_speakers where conversation_id=? and cluster=?", (cid, cluster))
        path = conv.speakers.clip(cid, cluster)
        if not known or not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, media_type="audio/mp4")

    @app.get("/api/voices", dependencies=[Depends(auth)])
    def voices():
        return [dict(r) for r in store.query("""select v.id, v.name, v.is_me, count(p.id) prints, coalesce(sum(p.seconds),0) seconds
                                                 from voices v left join voiceprints p on p.voice_id=v.id group by v.id order by v.is_me desc, v.name""")]

    @app.delete("/api/voices/{vid}", dependencies=[Depends(auth)])
    def forget_voice(vid: int):
        store.execute("update conversation_speakers set voice_id=null, named_by=null where voice_id=?", (vid,))
        store.execute("delete from voiceprints where voice_id=?", (vid,))
        store.execute("delete from voices where id=?", (vid,))
        return {"ok": True}

    @app.post("/api/grades", dependencies=[Depends(auth)])
    def grade(body: GradeIn):
        if not store.query("select 1 from conversation_notes where id=?", (body.subject_id,)):
            raise HTTPException(404)
        store.set_grade(body.subject, body.subject_id, body.verdict, body.note)
        return {"ok": True}

    @app.get("/api/prompts/notes", dependencies=[Depends(auth)])
    def notes_prompt():
        cur = store.prompt("notes")
        return {"body": cur["body"] if cur else DEFAULT_NOTES_PROMPT, "id": cur["id"] if cur else None,
                "default": DEFAULT_NOTES_PROMPT, "versions": store.prompt_versions("notes")}

    @app.post("/api/prompts/notes", dependencies=[Depends(auth)])
    def save_notes_prompt(body: PromptIn):
        return {"id": store.save_prompt("notes", body.body, body.note)}

    @app.get("/api/settings", dependencies=[Depends(auth)])
    def get_settings():
        return settings.all_settings(store)

    @app.post("/api/settings", dependencies=[Depends(auth)])
    def set_settings(body: dict[str, str | int]):
        try:
            for k, v in body.items():
                settings.update(store, k, str(v))
        except KeyError as e:
            raise HTTPException(400, f"unknown setting {e}")
        except ValueError as e:
            raise HTTPException(400, str(e))
        return settings.all_settings(store)

    @app.get("/api/catalog", dependencies=[Depends(auth)])
    def catalog_list():
        """Kinds of action and areas, with how often each was used and how Jack rated those actions."""
        catalog.seed(store)
        use = {(r["type"], r["name"]): dict(r) for r in store.query(
            """select 'action' type, action name, count(*) n, sum(rating='want') want, sum(rating='dont_want') dont_want
               from tasks group by action union all
               select 'area', area, count(*), sum(rating='want'), sum(rating='dont_want') from tasks
               where area is not null group by area""")}
        return [{**e, **{k: use.get((e["type"], e["name"]), {}).get(k) or 0 for k in ("n", "want", "dont_want")}}
                for e in catalog.entries(store)]

    @app.post("/api/catalog", dependencies=[Depends(auth)])
    def catalog_decide(body: CatalogIn):
        catalog.decide(store, body.type, body.name.strip(), body.status, body.description)
        return {"ok": True}

    @app.get("/api/actions/summary", dependencies=[Depends(auth)])
    def actions_summary():
        """Every kind of action the AI has imagined, how often, and how Jack rated them."""
        rows = store.query("""select coalesce(action,'?') action, count(*) n, sum(rating='want') want,
                                     sum(rating='dont_want') dont_want from tasks where status != 'dismissed' or rating is not null
                              group by 1 order by n desc""")
        return [dict(r) for r in rows]

    @app.get("/api/briefs/{det_id}", dependencies=[Depends(auth)])
    def brief(det_id: int):
        rows = store.query("select * from briefs where detection_id=?", (det_id,)) if _has_briefs() else []
        if not rows:
            raise HTTPException(404)
        r = dict(rows[0])
        r["data"] = json.loads(r["data"]) if r["data"] else None
        r["meta"] = json.loads(r["meta"]) if r["meta"] else None
        return r

    def _has_briefs() -> bool:
        return bool(store.query("select 1 from sqlite_master where name='briefs'"))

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
        devices = store.devices()
        health = dict(HEALTH)
        for name, d in devices.items():
            # A phone that should be listening but went quiet was likely suspended by iOS after an
            # interruption (call, dictation). Heartbeats come every minute while it runs.
            if d.get("wantListening") and d.get("seconds_ago", 0) > 300:
                health[f"device:{name}"] = {"ok": False, "error": f"{name} silent for {d['seconds_ago'] // 60} min "
                                            f"(last state: {d.get('state')})", "hint": "open autoagent on the phone to resume"}
        return {**store.stats(), "health": health, "devices": devices}

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    def no_such_api(rest: str):
        raise HTTPException(404)

    @app.get("/{path:path}", include_in_schema=False)
    def web(path: str):
        root = WEB.resolve()
        f = (root / path).resolve()
        if path and f.is_file() and f.is_relative_to(root):
            # built files have content hashes in their names, so they never change
            cache = "public, max-age=31536000, immutable" if path.startswith("_expo/") else "no-cache"
            return FileResponse(f, headers={"Cache-Control": cache})
        if not (root / "index.html").is_file():
            return JSONResponse({"error": "dashboard not built: run `npm run build:web` in app/"}, status_code=503)
        return FileResponse(root / "index.html", headers={"Cache-Control": "no-store"})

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
          public_url: str | None = None, context: bool = True) -> None:
    token = load_token()
    ix = Index()
    speakers = Speakers(store)   # shared: the loop follows who is talking, the app shows it
    app = create_app(store, token, index=ix, speakers=speakers)
    threads = []
    if imessage:
        threads.append(IMessageWatcher(store, backfill_minutes=backfill_minutes))
    threads.append(WorkerLoop(LiveWorker(store, Classifier(store))))
    threads.append(ConversationLoop(Conversations(store, speakers=speakers), HEALTH))
    if context:
        from autoagent.context import FALLBACK_MODEL, ContextRunner, ContextWorker
        cw = ContextWorker(store, ContextRunner(), ix, fallback=ContextRunner(model=FALLBACK_MODEL))
        HEALTH["context"] = {"ok": True, "model": cw.runner.model}
        threads.append(cw)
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
