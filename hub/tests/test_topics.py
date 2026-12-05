from fastapi.testclient import TestClient

from autoagent.models import Event, TopicUpdate, WindowResult
from autoagent.server import create_app
from autoagent.store import Store
from autoagent.worker import Classifier

from test_tasks import Scripted, det


def msg(i, text, thread="imessage:+1555", who="Sam", ts=None):
    return Event(source="imessage", external_id=f"m{i}", thread_id=thread, thread_name=who, speaker=who, text=text,
                 ts=ts or 1000 + i * 60)


def run(s, backend, thread, now):
    c = Classifier(s, backend)
    return c.classify_window(thread, s.pending_events(thread, 20), now=now)


def test_topic_is_created_then_moved_forward_then_closed(tmp_path):
    s = Store(tmp_path / "a.db")
    s.add_events([msg(1, "my landlord wants a quote before the plumber comes")])
    d = det(1, ("plumber", "quote")); d.action, d.action_summary = "draft_message", "Draft a text to the landlord"
    run(s, Scripted(WindowResult(detections=[d], topics=[TopicUpdate(
        topic_id=None, title="Kitchen leak repair", status="Plumber needs a quote approved by the landlord.",
        state="waiting", waiting_on="Landlord: to approve the quote", nudge_after_days=1,
        nudge_action="Draft a text to the landlord asking about the quote", people=["Sam"], keywords=["plumber", "quote"],
        event_refs=[1])])), "imessage:+1555", now=2000)
    t = s.list_topics("open")[0]
    assert (t["title"], t["state"], t["waiting_since"], t["nudge_at"]) == ("Kitchen leak repair", "waiting", 2000, 2000 + 86400)
    assert [a["action_summary"] for a in t["actions"]] == ["Draft a text to the landlord"]   # the action is linked

    # the same matter comes up in a different chat: offered there, and updated rather than duplicated
    s.add_events([msg(2, "landlord ok'd the plumber quote", thread="imessage:+1666", who="Alex", ts=90000)])
    b = Scripted(WindowResult(detections=[], topics=[TopicUpdate(
        topic_id=t["id"], title="Kitchen leak repair", status="Quote approved; plumber can be booked.", state="active",
        event_refs=[1])]))
    run(s, b, "imessage:+1666", now=90060)
    assert f"[topic {t['id']}] Kitchen leak repair (waiting, another conversation)" in b.prompts[0]
    [t2] = s.list_topics("open")
    assert (t2["state"], t2["waiting_on"], t2["nudge_at"]) == ("active", "", None)
    assert t2["threads"] == ["imessage:+1555", "imessage:+1666"]

    s.add_events([msg(3, "plumber fixed it, all good", ts=95000)])
    run(s, Scripted(WindowResult(detections=[], topics=[TopicUpdate(
        topic_id=t["id"], title="Kitchen leak repair", status="Fixed.", state="closed", outcome="Leak fixed by the plumber",
        event_refs=[1])])), "imessage:+1555", now=95060)
    assert s.list_topics("open") == []
    assert s.list_topics("closed")[0]["outcome"] == "Leak fixed by the plumber"


def test_unknown_topic_number_starts_a_new_topic_instead_of_editing_another(tmp_path):
    s = Store(tmp_path / "a.db")
    s.add_events([msg(1, "hi")])
    run(s, Scripted(WindowResult(detections=[], topics=[TopicUpdate(topic_id=None, title="A", status="a", state="active")])),
        "imessage:+1555", now=2000)
    s.add_events([msg(2, "unrelated", thread="imessage:+1999", who="Kim")])
    run(s, Scripted(WindowResult(detections=[], topics=[TopicUpdate(topic_id=1, title="B", status="b", state="active")])),
        "imessage:+1999", now=3000)  # topic 1 wasn't offered for this chat
    assert sorted(t["title"] for t in s.list_topics("open")) == ["A", "B"]


def test_nudge_due_and_topic_api(tmp_path):
    s = Store(tmp_path / "a.db")
    s.add_events([msg(1, "will check and get back to you")])
    run(s, Scripted(WindowResult(detections=[], topics=[TopicUpdate(
        topic_id=None, title="Sam's answer", status="Waiting for Sam.", state="waiting", waiting_on="Sam: to check",
        nudge_after_days=0, nudge_action="Draft a follow-up to Sam")])), "imessage:+1555", now=2000)
    c, h = TestClient(create_app(s, "tok")), {"Authorization": "Bearer tok"}
    [t] = c.get("/api/topics?state=open", headers=h).json()
    assert t["nudge_due"] and t["nudge_action"] == "Draft a follow-up to Sam"
    assert c.post(f"/api/topics/{t['id']}/nudge_rating", headers=h, json={"rating": "want"}).status_code == 200
    assert c.post(f"/api/topics/{t['id']}", headers=h, json={"state": "closed"}).status_code == 200
    assert c.get("/api/topics?state=closed", headers=h).json()[0]["closed_by"] == "user"
    assert c.post(f"/api/topics/{t['id']}", headers=h, json={"state": "active"}).status_code == 200
    assert c.get("/api/topics?state=open", headers=h).json()[0]["state"] == "active"
