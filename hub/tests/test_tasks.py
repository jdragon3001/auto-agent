import json

from autoagent.classifier import ClassifyResult, build_user_prompt
from autoagent.models import Detection, Event, Resolution, WindowResult
from autoagent.store import Store
from autoagent.worker import Classifier


def ev(i, text, thread="imessage:dana", speaker="Dana", ts=None):
    return Event(source="imessage", external_id=f"e{i}", thread_id=thread, thread_name=thread.split(":")[1],
                 speaker=speaker, text=text, ts=ts or 1000 + i * 60)


def det(ref, kws=("PS5", "Xbox")):
    return Detection(event_ref=ref, intent_type="research_question", owner="me", quote="look for ps5",
                     interpreted_intent="Jack needs to look for the PS5 or Xbox for Dana", ai_can_help="no",
                     action="add_todo", action_summary="Add a to-do to look for the PS5 or Xbox", tools_needed=[], agent_prompt="", urgency="today", confidence=0.8,
                     watch_keywords=list(kws))


class Scripted:
    """Backend returning pre-scripted results in order, recording prompts."""
    name, model = "scripted", "scripted"

    def __init__(self, *results):
        self.results, self.prompts = list(results), []

    def classify(self, prompt):
        self.prompts.append(prompt)
        return ClassifyResult(self.results.pop(0), {}, 1, self.name)


def run(s, c, thread, now):
    return c.classify_window(thread, s.pending_events(thread, 20), now=now)


def setup_task(tmp_path):
    s = Store(tmp_path / "a.db")
    s.add_events([ev(1, "Can u look for ps5 or Xbox")])
    b = Scripted(WindowResult(detections=[det(1)]))
    run(s, Classifier(s, b), "imessage:dana", 1100)
    t = s.list_tasks("open")
    assert len(t) == 1 and t[0]["watch"] == ["PS5", "Xbox"]
    return s, t[0]["id"]


def test_detection_creates_task(tmp_path):
    setup_task(tmp_path)


def test_reply_resolves_task_with_outcome(tmp_path):
    s, tid = setup_task(tmp_path)
    s.add_events([ev(2, "Found ps5, it's in the basement closet", speaker="me")])
    b = Scripted(WindowResult(detections=[], resolved=[Resolution(task_id=tid, event_ref=1,
                 evidence="Found ps5", outcome="The PS5 is in the basement closet")]))
    run(s, Classifier(s, b), "imessage:dana", 1300)
    assert f"[T{tid}]" in b.prompts[0] and "OPEN TASKS" in b.prompts[0]
    done = s.list_tasks("done")[0]
    assert done["outcome"] == "The PS5 is in the basement closet" and done["resolved_by"] == "classifier"
    assert done["resolved_text"].startswith("Found ps5")


def test_hallucinated_task_or_ref_is_ignored(tmp_path):
    s, tid = setup_task(tmp_path)
    s.add_events([ev(2, "lol ok", speaker="me")])
    b = Scripted(WindowResult(detections=[], resolved=[
        Resolution(task_id=tid + 99, event_ref=1, evidence="x", outcome="x"),   # never offered
        Resolution(task_id=tid, event_ref=7, evidence="x", outcome="x"),        # no such NEW item
    ]))
    run(s, Classifier(s, b), "imessage:dana", 1300)
    assert len(s.list_tasks("open")) == 1 and s.list_tasks("done") == []


def test_cross_thread_completion_by_keyword(tmp_path):
    s, tid = setup_task(tmp_path)
    s.add_events([ev(3, "found the ps5 in the basement", thread="phone_mic:2026", speaker="mic")])
    b = Scripted(WindowResult(detections=[], resolved=[Resolution(task_id=tid, event_ref=1,
                 evidence="found the ps5", outcome="PS5 found in the basement")]))
    run(s, Classifier(s, b), "phone_mic:2026", 1400)
    assert "from dana" in b.prompts[0]          # offered as a task from another conversation
    assert s.list_tasks("done")[0]["id"] == tid


def test_unrelated_thread_not_offered(tmp_path):
    s, _ = setup_task(tmp_path)
    s.add_events([ev(4, "what time is dinner", thread="imessage:mom", speaker="Mom")])
    b = Scripted(WindowResult(detections=[]))
    run(s, Classifier(s, b), "imessage:mom", 1500)
    assert "OPEN TASKS" not in b.prompts[0]


def test_resolve_is_one_shot(tmp_path):
    s, tid = setup_task(tmp_path)
    assert s.resolve_task(tid, "user", outcome="done by hand")
    assert not s.resolve_task(tid, "classifier", outcome="again")
    assert s.list_tasks("done")[0]["outcome"] == "done by hand"


def test_prompt_lists_tasks_with_watch_words():
    p = build_user_prompt("dana", "imessage", [], [{"ts": 0, "speaker": "me", "text": "found it"}], [],
                          [{"id": 5, "title": "look for PS5", "owner": "me", "watch": ["PS5"], "same_thread": True}])
    assert "[T5] look for PS5 (owner: me; this conversation; watch: PS5)" in p


def test_task_api(tmp_path):
    from fastapi.testclient import TestClient

    from autoagent.server import create_app

    s, tid = setup_task(tmp_path)
    c = TestClient(create_app(s, "tok"))
    h = {"Authorization": "Bearer tok"}
    assert c.get("/api/tasks").status_code == 401
    assert [t["id"] for t in c.get("/api/tasks?status=open", headers=h).json()] == [tid]
    assert c.post(f"/api/tasks/{tid}", json={"status": "done", "outcome": "found it"}, headers=h).status_code == 200
    done = c.get("/api/tasks?status=done", headers=h).json()[0]
    assert done["resolved_by"] == "user" and done["outcome"] == "found it"
    assert c.post(f"/api/tasks/{tid}", json={"status": "open"}, headers=h).status_code == 200
    assert c.get("/api/tasks?status=open", headers=h).json()[0]["id"] == tid
    assert c.post("/api/tasks/999", json={"status": "done"}, headers=h).status_code == 404
    assert c.post(f"/api/tasks/{tid}", json={"status": "deleted"}, headers=h).status_code == 422
    assert c.get("/api/briefs/1", headers=h).status_code == 404


def test_actions_are_open_ended_and_rated(tmp_path):
    from fastapi.testclient import TestClient

    from autoagent.server import create_app
    s = Store(tmp_path / "a.db")
    s.add_events([ev(1, "Can u look for ps5 or Xbox")])
    d = det(1)
    d.action, d.action_summary = "compare_console_prices", "Compare PS5 and Xbox prices at nearby stores and send the cheapest in stock"
    Classifier(s, Scripted(WindowResult(detections=[d]))).classify_window("imessage:dana", s.pending_events("imessage:dana", 5), now=2000)
    c, h = TestClient(create_app(s, "tok")), {"Authorization": "Bearer tok"}
    t = c.get("/api/tasks?status=open", headers=h).json()[0]
    assert (t["action"], t["action_summary"], t["rating"]) == ("compare_console_prices", d.action_summary, None)
    assert t["agent_prompt"] == d.agent_prompt
    assert c.post(f"/api/tasks/{t['id']}/rate", headers=h, json={"rating": "want"}).status_code == 200
    assert c.get("/api/actions/summary", headers=h).json() == [{"action": "compare_console_prices", "n": 1, "want": 1, "dont_want": 0}]
    assert c.post(f"/api/tasks/{t['id']}/rate", headers=h, json={"rating": "maybe"}).status_code == 422


def test_an_action_carries_what_the_ai_understood_and_jacks_notes(tmp_path):
    from fastapi.testclient import TestClient

    from autoagent.server import create_app
    s = Store(tmp_path / "a.db")
    s.add_events([ev(1, "Can u look for ps5 or Xbox"), ev(2, "lol nice")])
    chatter = det(2)
    chatter.action, chatter.confidence = "none", 0.6
    Classifier(s, Scripted(WindowResult(detections=[det(1), chatter]))).classify_window(
        "imessage:dana", s.pending_events("imessage:dana", 5), now=2000)
    c, h = TestClient(create_app(s, "tok")), {"Authorization": "Bearer tok"}
    t = c.get("/api/tasks?status=open", headers=h).json()[0]
    assert c.post(f"/api/tasks/{t['id']}/rate", headers=h, json={"rating": "dont_want", "note": "I'd just do it myself"}).status_code == 200
    assert c.post(f"/api/detections/{t['detection_id']}/label", headers=h, json={"verdict": "partly", "note": "Xbox was a joke"}).status_code == 200
    t = c.get("/api/tasks?status=open", headers=h).json()[0]
    assert (t["rating"], t["rating_note"]) == ("dont_want", "I'd just do it myself")
    assert (t["verdict"], t["label_note"]) == ("partly", "Xbox was a joke")
    assert t["det_data"]["interpreted_intent"].startswith("Jack needs to look")
    # what was noticed but never became an action is listed apart from the actions
    rest = c.get("/api/detections?untasked=true", headers=h).json()
    assert [r["event_text"] for r in rest] == ["lol nice"]
