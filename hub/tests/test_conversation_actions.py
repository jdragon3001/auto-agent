"""Actions are pulled from a whole conversation once it is over, sorted into the catalog's kinds and areas."""
import time
from datetime import datetime

from autoagent import catalog
from autoagent.conversations import ConversationAction, Conversations
from autoagent.segmenting import Segmenter
from autoagent.speakers import Speakers
from autoagent.store import Store
from test_conversations import MIN, NoSplit, Writer, no_audio, say, talk

T0 = time.mktime((2026, 12, 6, 20, 0, 0, 0, 0, -1))


def act(at, kind, summary, area="Personal", owner="me", confidence=0.8):
    return ConversationAction(at=datetime.fromtimestamp(at).strftime("%H:%M:%S"), intent_type="commitment", owner=owner,
                              quote="q", interpreted_intent=summary, ai_can_help="partially", action=kind,
                              action_summary=summary, area=area, tools_needed=[], agent_prompt="", urgency="this_week",
                              confidence=confidence)


def setup(tmp_path, **kw):
    s = Store(tmp_path / "a.db")
    w = Writer(**kw)
    return s, Conversations(s, w.factory, Speakers(s, no_audio, tmp_path / "audio"), Segmenter(s, NoSplit)), w


def test_actions_come_after_the_conversation_ends_sorted_into_kinds_and_areas(tmp_path):
    gift = act(T0 + 5 * MIN, "gift_idea", "Note Fly By Jing spice recipe as a gift idea for Mom")
    plex = act(T0 + 8 * MIN, "send_password", "Get the Plex password from Dad", owner="Dad")
    s, c, w = setup(tmp_path, actions=[gift, plex])
    end = talk(s, T0, 10)
    c.tick(now=end + 5 * MIN)
    assert s.list_tasks() == []                                   # still talking (quiet window not over)
    c.tick(now=end + 11 * MIN)
    prompt = w.calls[-1]
    assert "ACTION KINDS" in prompt and "- gift_idea:" in prompt and "AREAS" in prompt and "- Personal:" in prompt
    tasks = {t["action"]: t for t in s.list_tasks("open")}
    assert set(tasks) == {"gift_idea", "send_password"}
    assert tasks["gift_idea"]["area"] == "Personal" and tasks["send_password"]["owner"] == "Dad"
    assert tasks["gift_idea"]["source_ts"] == T0 + 5 * MIN        # linked to the line it was said on
    assert tasks["gift_idea"]["conversation_id"] == s.query("select id from conversations")[0][0]
    status = {(r["type"], r["name"]): r["status"] for r in catalog.entries(s)}
    assert status[("action", "send_password")] == "proposed" and status[("action", "gift_idea")] == "approved"


def test_what_was_logged_live_is_not_logged_again(tmp_path):
    from autoagent.models import WindowResult
    from autoagent.worker import Classifier
    from test_tasks import Scripted, det
    s, c, w = setup(tmp_path)
    end = talk(s, T0, 10)
    c.assign()
    wonder = det(1)
    wonder.intent_type, wonder.action_summary = "research_question", "Research how airlines price last-minute seats"
    tid = s.query("select thread_id from events limit 1")[0][0]
    Classifier(s, Scripted(WindowResult(detections=[wonder]))).classify_window(tid, s.pending_events(tid, 5), now=T0 + 60)
    c.tick(now=end + 11 * MIN)
    assert "ALREADY LOGGED from this conversation" in w.calls[-1] and "airlines price" in w.calls[-1]


def test_tv_audio_gets_no_actions(tmp_path):
    s, c, w = setup(tmp_path, actions=[act(T0 + MIN, "todo", "Watch season 3")], kind="media")
    end = talk(s, T0, 10)
    c.tick(now=end + 11 * MIN)
    assert s.list_tasks() == []


def test_jack_approves_or_turns_down_a_new_kind(tmp_path):
    s = Store(tmp_path / "a.db")
    catalog.seed(s)
    catalog.propose(s, "action", "send_password")
    catalog.decide(s, "action", "send_password", "rejected")
    block = catalog.prompt_block(s)
    assert "turned these kinds down" in block and "send_password" in block
    catalog.decide(s, "area", "Gravity", "approved", "Gravity Fitness: tablet app for gyms")
    assert "- Gravity: Gravity Fitness" in catalog.prompt_block(s)


def test_dashboard_lists_and_decides_the_catalog(tmp_path):
    from fastapi.testclient import TestClient

    from autoagent.server import create_app
    s, c, w = setup(tmp_path, actions=[act(T0 + MIN, "send_password", "Get the Plex password from Dad", owner="Dad")])
    end = talk(s, T0, 10)
    c.tick(now=end + 11 * MIN)
    app, h = TestClient(create_app(s, "tok")), {"Authorization": "Bearer tok"}
    got = {e["name"]: e for e in app.get("/api/catalog", headers=h).json()}
    assert (got["send_password"]["status"], got["send_password"]["n"]) == ("proposed", 1)
    assert app.post("/api/catalog", headers=h, json={"type": "action", "name": "send_password", "status": "approved"}).status_code == 200
    assert {e["name"]: e for e in app.get("/api/catalog", headers=h).json()}["send_password"]["status"] == "approved"
    assert app.post("/api/catalog", headers=h, json={"type": "kind", "name": "x", "status": "approved"}).status_code == 422
