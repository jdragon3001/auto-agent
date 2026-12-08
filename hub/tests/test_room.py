import time

from fastapi.testclient import TestClient

from autoagent import room
from autoagent.models import Event, WindowResult
from autoagent.server import create_app, phone_call
from autoagent.store import Store
from autoagent.worker import Classifier, policy_for

from test_tasks import Scripted

T0 = time.mktime((2026, 12, 3, 15, 0, 0, 0, 0, -1))
TID = room.room_thread(T0)


def mic(i, source, text, ts):
    return Event(source=source, external_id=f"{source}-{i}", thread_id=TID, thread_name=room.ROOM_THREAD_NAME,
                 speaker="mic", text=text, ts=ts)


def live(s):
    return [(r["source"], r["text"]) for r in s.pending_events(TID, 50)]


def test_mac_copy_replaces_pending_phone_copy(tmp_path):
    s = Store(tmp_path / "a.db")
    s.add_events([mic(1, "phone_mic", "can you send me the pricing sheet before monday", T0)])
    s.add_events([mic(1, "mac_mic", "Can you send me the pricing sheet before Monday?", T0 + 1.5)])
    assert live(s) == [("mac_mic", "Can you send me the pricing sheet before Monday?")]


def test_phone_copy_dropped_when_mac_came_first(tmp_path):
    s = Store(tmp_path / "a.db")
    s.add_events([mic(1, "mac_mic", "Remind me to call the dentist tomorrow", T0)])
    s.add_events([mic(1, "phone_mic", "remind me to call the dentist tomorrow", T0 + 2)])
    assert live(s) == [("mac_mic", "Remind me to call the dentist tomorrow")]


def test_late_copy_of_classified_words_is_not_classified_again(tmp_path):
    s = Store(tmp_path / "a.db")
    s.add_events([mic(1, "phone_mic", "I'll book the flights for Denver tonight", T0)])
    c = Classifier(s, Scripted(WindowResult(detections=[])))
    c.classify_window(TID, s.pending_events(TID, 20), now=T0 + 20)
    s.add_events([mic(1, "mac_mic", "I'll book the flights for Denver tonight.", T0 + 1)])
    assert live(s) == []  # no second model call for the same words


def test_copy_of_words_mid_classification_is_dropped(tmp_path):
    s = Store(tmp_path / "a.db")
    s.add_events([mic(1, "phone_mic", "I'll book the flights for Denver tonight", T0)])
    ids = [r["id"] for r in s.pending_events(TID, 20)]
    s.start_run(TID, ids, "m", "b")  # classifier is running on the phone copy right now
    s.add_events([mic(1, "mac_mic", "I'll book the flights for Denver tonight.", T0 + 1)])
    assert [r["source"] for r in s.pending_events(TID, 20)] == ["phone_mic"]


def test_words_only_one_device_heard_are_kept(tmp_path):
    s = Store(tmp_path / "a.db")
    s.add_events([mic(1, "mac_mic", "Let's get the deck to Sam by Friday", T0)])
    s.add_events([mic(1, "phone_mic", "I need to pick up dog food on the way home", T0 + 4)])
    s.add_events([mic(2, "phone_mic", "let's get the deck to Sam by Friday", T0 + 600)])  # far apart in time
    assert [x[0] for x in live(s)] == ["mac_mic", "phone_mic", "phone_mic"]


def test_fuller_transcript_supersedes_a_fragment(tmp_path):
    s = Store(tmp_path / "a.db")
    s.add_events([mic(1, "phone_mic", "send the contract", T0 + 3)])
    s.add_events([mic(1, "mac_mic", "Could you send the contract to Nora after lunch", T0)])
    assert live(s) == [("mac_mic", "Could you send the contract to Nora after lunch")]


def test_phone_hearing_more_keeps_its_extra_words(tmp_path):
    s = Store(tmp_path / "a.db")
    s.add_events([mic(1, "mac_mic", "Could you send", T0)])
    s.add_events([mic(1, "phone_mic", "could you send the contract to Nora after lunch", T0 + 1)])
    assert live(s) == [("phone_mic", "could you send the contract to Nora after lunch")]


def test_short_filler_must_match_exactly():
    assert room.is_covered("yeah", ["yeah okay"])
    assert not room.is_covered("no way", ["way to go"])


def test_dups_stay_out_of_context(tmp_path):
    s = Store(tmp_path / "a.db")
    s.add_events([mic(1, "phone_mic", "we should repaint the fence", T0)])
    s.add_events([mic(1, "mac_mic", "We should repaint the fence.", T0 + 1)])
    ctx = s.context_events(TID, T0 + 100, T0 - 100, 10)
    assert [r["source"] for r in ctx] == ["mac_mic"]


def test_ingest_routes_both_mics_into_one_room_thread(tmp_path):
    s = Store(tmp_path / "a.db")
    c = TestClient(create_app(s, "tok"))
    h = {"Authorization": "Bearer tok"}
    for src, tid, dev in (("phone_mic", "phone:2026-12-03", "iphone"), ("mac_mic", "mac:2026-12-03", "mac")):
        r = c.post("/api/events", headers=h, json={"device": dev, "events": [
            {"source": src, "external_id": f"{dev}-1", "thread_id": tid, "speaker": "mic",
             "text": "Text Sam the gate code", "ts": T0}]})
        assert r.status_code == 200
    rows = s.query("select thread_id, thread_name, source, dup_of from events order by id")
    assert {r["thread_id"] for r in rows} == {TID}
    assert rows[0]["thread_name"] == room.ROOM_THREAD_NAME
    assert [r["dup_of"] is None for r in rows] == [False, True]  # Mac copy kept, phone copy withdrawn
    assert policy_for(TID).debounce_s == 15


def test_phone_call_signal(tmp_path):
    s = Store(tmp_path / "a.db")
    c = TestClient(create_app(s, "tok"))
    h = {"Authorization": "Bearer tok"}
    assert c.get("/api/signals", headers=h).json() == {"phone_call": None}
    assert c.get("/api/signals").status_code == 401
    now = time.time()
    c.post("/api/device_status", headers=h, json={"device": "iPhone", "status": {
        "state": "interrupted", "on_call": True, "call_started": now - 5}})
    sig = c.get("/api/signals", headers=h).json()["phone_call"]
    assert sig["device"] == "iPhone" and abs(sig["since"] - (now - 5)) < 1
    c.post("/api/device_status", headers=h, json={"device": "iPhone", "status": {"state": "listening", "on_call": False}})
    assert c.get("/api/signals", headers=h).json() == {"phone_call": None}
    # a phone that went silent mid-call stops counting after a few hours
    assert phone_call({"p": {"on_call": True, "call_started": now - 4 * 3600, "updated_at": now}}) is None


def test_words_said_to_an_ai_are_context_not_tasks(tmp_path):
    s = Store(tmp_path / "a.db")
    told = mic(1, "mac_mic", "Can you pull exactly what's on the remote", T0)
    told.meta = {"to_agent": "true"}
    s.add_events([told, mic(2, "mac_mic", "I'll call the landlord tomorrow about the lease", T0 + 60)])
    assert [r["text"] for r in s.pending_events(TID, 20)] == ["I'll call the landlord tomorrow about the lease"]
    assert [r["skip"] for r in s.context_events(TID, T0 + 30, T0 - 30, 10)] == ["to_agent"]  # still context
    # the phone's copy of the dictation is withdrawn too, not classified
    s.add_events([mic(3, "phone_mic", "can you pull exactly what's on the remote", T0 + 1)])
    assert len(s.pending_events(TID, 20)) == 1


def test_only_owned_confident_detections_become_tasks(tmp_path):
    from test_tasks import det
    s = Store(tmp_path / "a.db")
    s.add_events([mic(1, "mac_mic", "a", T0), mic(2, "mac_mic", "b", T0 + 60), mic(3, "mac_mic", "c", T0 + 120)])
    group, weak, mine = det(1), det(2), det(3)
    group.owner, weak.confidence = "group", 0.4
    for d in (group, weak, mine):
        d.intent_type = "research_question"
    c = Classifier(s, Scripted(WindowResult(detections=[group, weak, mine])))
    c.classify_window(TID, s.pending_events(TID, 20), now=T0 + 200)
    assert len(s.query("select * from detections")) == 3   # all still in the activity log
    assert len(s.list_tasks()) == 1


def test_live_speech_logs_only_research_the_rest_waits_for_the_end(tmp_path):
    from test_tasks import det
    s = Store(tmp_path / "a.db")
    s.add_events([mic(1, "mac_mic", "i wonder how airlines price seats", T0), mic(2, "mac_mic", "ill send the deck", T0 + 60)])
    wonder, promise = det(1), det(2)
    wonder.intent_type, promise.intent_type = "research_question", "commitment"
    b = Scripted(WindowResult(detections=[wonder, promise]))
    Classifier(s, b).classify_window(TID, s.pending_events(TID, 20), now=T0 + 200)
    assert [r["intent_type"] for r in s.query("select intent_type from detections")] == ["research_question"]
    assert "ONLY RESEARCH HERE" in b.prompts[0] and "ACTION KINDS" in b.prompts[0]


def test_dictation_is_labelled_with_the_ai_it_was_for(tmp_path):
    from autoagent.classifier import build_user_prompt
    s = Store(tmp_path / "a.db")
    told = mic(1, "mac_mic", "make the tests pass", T0)
    told.meta = {"to_agent": "true", "agent": "Claude Code in Ghostty, via Vowen"}
    plain = mic(2, "mac_mic", "should we get pizza", T0 + 5)
    plain.meta = {"to_agent": "true"}   # older recorder builds sent no target
    s.add_events([told, plain, mic(3, "mac_mic", "I'll call mom tonight", T0 + 60)])
    ctx = [dict(r) for r in s.context_events(TID, T0 + 30, T0 - 30, 10)]
    p = build_user_prompt("Room", "mac_mic", ctx, [dict(r) for r in s.pending_events(TID, 5)], [])
    assert "mic (to Claude Code in Ghostty, via Vowen): make the tests pass" in p
    assert "mic (to an AI assistant): should we get pizza" in p
