import time

import pytest
from fastapi.testclient import TestClient

from autoagent.classifier import ClassifyResult, build_user_prompt
from autoagent.models import Detection, Event, WindowResult
from autoagent.server import create_app
from autoagent.sources.imessage import decode_attributed_body
from autoagent.store import Store
from autoagent.worker import Classifier, LiveWorker


def blob(text: str) -> bytes:
    raw = text.encode()
    if len(raw) < 0x80:
        ln = bytes([len(raw)])
    else:
        ln = b"\x81" + len(raw).to_bytes(2, "little")
    return b"\x04\x0bstreamtyped\x81\xe8\x03\x84\x01@\x84\x84\x84\x12NSAttributedString\x00\x84\x84\x08NSObject\x00\x85\x92\x84\x84\x84\x08NSString\x01\x94\x84\x01+" + ln + raw + b"\x86\x84"


@pytest.mark.parametrize("text", ["hi", "Wonder what the regulation stuff would even be", "é" * 300, "x" * 5000])
def test_decode_roundtrip(text):
    assert decode_attributed_body(blob(text)) == text


def test_decode_garbage():
    assert decode_attributed_body(b"") is None
    assert decode_attributed_body(b"no class here") is None
    assert decode_attributed_body(b"NSString\x01\x94\x84\x01+\x81\xff\xff abc") is None  # truncated


def ev(i, thread="imessage:t1", text=None, ts=None, speaker="me", source="imessage"):
    return Event(source=source, external_id=f"e{i}", thread_id=thread, thread_name="T", speaker=speaker,
                 text=text or f"msg {i}", ts=ts or 1_000_000 + i)


class FakeBackend:
    name, model = "fake", "fake"

    def __init__(self, refs=(1,), error=None):
        self.refs, self.error, self.prompts = refs, error, []

    def classify(self, prompt):
        self.prompts.append(prompt)
        if self.error:
            return ClassifyResult(None, {}, 1, self.name, self.error)
        dets = [Detection(event_ref=r, intent_type="research_question", owner="me", quote="q", interpreted_intent=f"intent {r}",
                          ai_can_help="fully", action="add_todo", action_summary="Add a to-do", tools_needed=["reminders"], agent_prompt="p",
                          urgency="today", confidence=0.8) for r in self.refs]
        return ClassifyResult(WindowResult(detections=dets), {"input_tokens": 10, "output_tokens": 5}, 1, self.name)


def test_store_dedupes(tmp_path):
    s = Store(tmp_path / "a.db")
    assert s.add_events([ev(1), ev(2)]) == 2
    assert s.add_events([ev(1), ev(3)]) == 1


def test_classify_window_maps_refs_and_marks_done(tmp_path):
    s = Store(tmp_path / "a.db")
    s.add_events([ev(i) for i in range(1, 4)])
    fb = FakeBackend(refs=(2, 99))  # 99 is out of range and must be dropped
    c = Classifier(s, fb)
    rows = s.pending_events("imessage:t1", 10)
    run_id, n = c.classify_window("imessage:t1", rows)
    assert n == 1
    det = s.list_detections()[0]
    assert det["event_text"] == "msg 2"
    assert s.pending_threads() == []


def test_failed_run_leaves_events_pending(tmp_path):
    s = Store(tmp_path / "a.db")
    s.add_events([ev(1)])
    c = Classifier(s, FakeBackend(error="boom"))
    c.classify_window("imessage:t1", s.pending_events("imessage:t1", 10))
    assert len(s.pending_threads()) == 1
    assert s.stats()["run_errors"] == 1


def test_context_and_already_logged_in_prompt(tmp_path):
    s = Store(tmp_path / "a.db")
    fb = FakeBackend(refs=(1,))
    c = Classifier(s, fb)
    s.add_events([ev(1, ts=1000)])
    c.classify_window("imessage:t1", s.pending_events("imessage:t1", 10), now=1000)
    s.add_events([ev(2, ts=1100)])
    c.classify_window("imessage:t1", s.pending_events("imessage:t1", 10), now=1100)
    p = fb.prompts[-1]
    assert "CONTEXT:" in p and "msg 1" in p.split("NEW:")[0]
    assert "ALREADY LOGGED:" in p and "intent 1" in p
    assert "[1]" in p.split("NEW:")[1] and "msg 2" in p.split("NEW:")[1]


def test_live_worker_debounce(tmp_path):
    s = Store(tmp_path / "a.db")
    w = LiveWorker(s, Classifier(s, FakeBackend(refs=())), max_parallel=1)
    s.add_events([ev(1)])
    assert w.tick(now=time.time()) == 0  # still inside the debounce window
    assert w.tick(now=time.time() + 120) == 1
    w.pool.shutdown(wait=True)
    assert s.pending_threads() == []


def test_prompt_format():
    p = build_user_prompt("G", "imessage", [{"ts": 0, "speaker": "a", "text": "ctx"}],
                          [{"ts": 0, "speaker": "me", "text": "new"}], ["x"])
    assert p.index("ALREADY LOGGED") < p.index("CONTEXT") < p.index("NEW")


@pytest.fixture
def client(tmp_path):
    s = Store(tmp_path / "a.db")
    return TestClient(create_app(s, "tok")), s


def test_auth_required(client):
    c, _ = client
    assert c.get("/api/health").status_code == 200
    assert c.get("/api/stats").status_code == 401
    assert c.get("/api/stats", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert c.get("/api/stats", headers={"Authorization": "Bearer tok"}).status_code == 200


def test_ingest_validates_and_scopes(client):
    c, s = client
    h = {"Authorization": "Bearer tok"}
    body = {"device": "iphone", "events": [
        {"source": "phone_mic", "external_id": "a1", "thread_id": "session1", "text": "I'll call the bank tomorrow", "ts": time.time()},
        {"source": "phone_mic", "external_id": "a2", "thread_id": "imessage:spoof", "text": "x", "ts": 9e12},
    ]}
    r = c.post("/api/events", json=body, headers=h)
    assert r.status_code == 200 and r.json()["new"] == 2
    threads = {row[0] for row in s.conn.execute("select thread_id from events")}
    # mic audio always lands in the shared room thread, whatever thread the client claims
    assert len(threads) == 1 and next(iter(threads)).startswith("room:")
    assert all(row[0] < 9e12 for row in s.conn.execute("select ts from events"))  # future ts clamped
    # iMessage can only come from the local watcher, not over the network
    bad = {"events": [{"source": "imessage", "external_id": "z", "thread_id": "x", "text": "x", "ts": 1}]}
    assert c.post("/api/events", json=bad, headers=h).status_code == 422
    # replay of the same batch is idempotent
    assert c.post("/api/events", json=body, headers=h).json()["new"] == 0


def test_label_endpoint(client):
    c, s = client
    h = {"Authorization": "Bearer tok"}
    s.add_events([ev(1)])
    Classifier(s, FakeBackend()).classify_window("imessage:t1", s.pending_events("imessage:t1", 5))
    did = s.list_detections()[0]["id"]
    assert c.post(f"/api/detections/{did}/label", json={"verdict": "wrong"}, headers=h).status_code == 200
    assert c.post("/api/detections/999/label", json={"verdict": "wrong"}, headers=h).status_code == 404
    assert c.post(f"/api/detections/{did}/label", json={"verdict": "lol"}, headers=h).status_code == 422
    assert s.list_detections()[0]["verdict"] == "wrong"


def test_watcher_without_db_access_reports_health(tmp_path):
    from pathlib import Path

    from autoagent.server import HEALTH, IMessageWatcher
    from autoagent.sources.imessage import IMessageSource

    s = Store(tmp_path / "a.db")
    w = IMessageWatcher(s, interval=0.01)
    w.src = IMessageSource(db_path=Path(tmp_path / "missing" / "chat.db"))
    w.start()
    time.sleep(0.2)
    w.stop.set()
    assert HEALTH["imessage"]["ok"] is False


def test_chunk_text_splits_long_transcripts():
    from autoagent.server import chunk_text

    text = " ".join(f"Sentence number {i} is here." for i in range(400))
    chunks = chunk_text(text, 1200)
    assert all(len(c) <= 1200 for c in chunks) and len(chunks) > 5
    assert " ".join(chunks).split() == text.split()


def test_long_upload_is_chunked_not_rejected(client):
    c, s = client
    text = "We should look into the permit rules. " * 400  # ~15k chars, a long call
    r = c.post("/api/events", json={"events": [{"source": "call_transcript", "external_id": "call1",
               "thread_id": "c1", "text": text, "ts": time.time()}]}, headers={"Authorization": "Bearer tok"})
    assert r.status_code == 200
    n = s.conn.execute("select count(*) from events where thread_id='call_transcript:c1'").fetchone()[0]
    assert n > 10


def test_poison_window_gives_up_after_retries(tmp_path):
    from autoagent.store import MAX_ATTEMPTS

    s = Store(tmp_path / "a.db")
    s.add_events([ev(1)])
    c = Classifier(s, FakeBackend(error="always fails"))
    for _ in range(MAX_ATTEMPTS):
        c.classify_window("imessage:t1", s.pending_events("imessage:t1", 10))
    assert s.pending_threads() == []
    assert s.stats()["events_given_up"] == 1


def test_backend_exception_is_recorded(tmp_path):
    class Boom(FakeBackend):
        def classify(self, prompt):
            raise FileNotFoundError("claude")

    s = Store(tmp_path / "a.db")
    s.add_events([ev(1)])
    Classifier(s, Boom()).classify_window("imessage:t1", s.pending_events("imessage:t1", 10))
    assert s.stats()["run_errors"] == 1


def test_imessage_cursor_skips_filtered_pages(tmp_path):
    """A page where every row is filtered out must still advance the cursor."""
    from autoagent.server import IMessageWatcher

    s = Store(tmp_path / "a.db")
    w = IMessageWatcher(s)

    class FakeSrc:
        def __init__(self):
            self.last_scanned_rowid = 0

        def fetch(self, after_rowid, limit):
            if after_rowid < 600:  # rows 1..600 are all empty/filtered
                self.last_scanned_rowid = min(after_rowid + limit, 600)
                return []
            self.last_scanned_rowid = after_rowid
            return []

        def max_rowid(self):
            return 0

    w.src = FakeSrc()
    s.set_cursor("imessage", "0")
    w.poll_once()
    assert int(s.get_cursor("imessage")) == 600


def test_prompt_trims_huge_items():
    from autoagent.classifier import ITEM_MAX_CHARS

    p = build_user_prompt("t", "imessage", [], [{"ts": 0, "speaker": "a", "text": "x" * 50_000}], [])
    assert len(p) < ITEM_MAX_CHARS + 500


def test_device_status_roundtrip(client):
    c, s = client
    h = {"Authorization": "Bearer tok"}
    assert c.post("/api/device_status", json={"device": "iphone", "status": {"state": "listening", "segments": 3}}).status_code == 401
    assert c.post("/api/device_status", json={"device": "iphone", "status": {"state": "listening", "segments": 3}}, headers=h).status_code == 200
    d = c.get("/api/stats", headers=h).json()["devices"]["iphone"]
    assert d["state"] == "listening" and d["segments"] == 3 and d["seconds_ago"] <= 1


def test_stale_listening_device_flagged(client):
    c, s = client
    h = {"Authorization": "Bearer tok"}
    c.post("/api/device_status", json={"device": "iphone", "status": {"state": "interrupted", "wantListening": True}}, headers=h)
    s.execute("update devices set updated_at=updated_at-900")
    health = c.get("/api/stats", headers=h).json()["health"]
    assert health["device:iphone"]["ok"] is False and "silent for 15 min" in health["device:iphone"]["error"]


def test_the_dashboard_is_the_app_web_build_served_as_a_single_page_app(tmp_path, monkeypatch):
    from autoagent import server
    web = tmp_path / "web"
    (web / "_expo" / "static").mkdir(parents=True)
    (web / "index.html").write_text("<html>app</html>")
    (web / "_expo" / "static" / "a.js").write_text("js")
    (tmp_path / "secret.txt").write_text("no")
    monkeypatch.setattr(server, "WEB", web)
    app = TestClient(server.create_app(Store(tmp_path / "a.db"), "tok"))
    assert app.get("/").text == "<html>app</html>"
    assert app.get("/conversations/12").text == "<html>app</html>"            # deep links load the app
    r = app.get("/_expo/static/a.js")
    assert r.text == "js" and "immutable" in r.headers["cache-control"]
    assert app.get("/..%2Fsecret.txt").text == "<html>app</html>"             # never a file outside the build
    assert app.get("/api/nope").status_code == 404
    assert app.get("/api/stats").status_code == 401
