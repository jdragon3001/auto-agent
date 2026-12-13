"""The Conversations surface is spoken streams only, an open one can be followed line by line, and the app can tell
which one is live. Texts still become actions that name the person and the app and open their thread."""
from fastapi.testclient import TestClient

from autoagent.models import Event
from autoagent.server import create_app
from test_conversation_actions import T0, act, setup
from test_conversations import MIN, say, talk

H = {"Authorization": "Bearer tok"}


def client(s):
    return TestClient(create_app(s, "tok"))


def test_open_conversation_lines_arrive_incrementally_and_closed_ones_are_unchanged(tmp_path):
    s, c, w = setup(tmp_path)
    end = talk(s, T0, 10)
    c.assign()
    app = client(s)
    [conv] = app.get("/api/conversations", headers=H).json()
    first = app.get(f"/api/conversations/{conv['id']}/lines", headers=H).json()
    assert len(first["lines"]) == 20 and first["state"] == "open"
    say(s, 900, end + 20, "testing live words one two")
    c.assign()
    new = app.get(f"/api/conversations/{conv['id']}/lines?after={first['last_id']}", headers=H).json()
    assert [l["text"] for l in new["lines"]] == ["testing live words one two"]
    assert new["lines"][0].keys() == first["lines"][0].keys()
    assert app.get(f"/api/conversations/{conv['id']}/lines?after={new['last_id']}", headers=H).json()["lines"] == []
    assert len(app.get(f"/api/conversations/{conv['id']}", headers=H).json()["transcript"]) == 21


def test_live_endpoint_names_the_open_conversation_then_notes_then_nothing(tmp_path):
    s, c, w = setup(tmp_path)
    app = client(s)
    assert app.get("/api/conversations/live", headers=H).json() == {"live": []}
    end = talk(s, T0, 7)
    c.assign()
    [live] = app.get("/api/conversations/live", headers=H).json()["live"]
    assert live["state"] == "live" and live["title"] is None
    assert live["length_s"] == end - T0 and live["stream"] == "room"
    c.close_quiet(end + 11 * MIN)                                   # over: notes queued
    [wr] = app.get("/api/conversations/live", headers=H).json()["live"]
    assert wr["id"] == live["id"] and wr["state"] == "notes"
    c.tick(now=end + 11 * MIN)
    assert app.get("/api/conversations/live", headers=H).json() == {"live": []}


def test_texts_stay_out_of_conversations_but_still_become_actions_with_person_and_thread(tmp_path):
    s, c, w = setup(tmp_path, actions=[act(T0 + MIN, "todo", "Switch the card to Jack's", owner="me")])
    s.add_events([Event(source="imessage", external_id="m1", thread_id="imessage:riley", thread_name="Riley", speaker="Riley",
                        text="I'll switch the card to mine today", ts=T0 + MIN),
                  Event(source="imessage", external_id="m2", thread_id="imessage:riley", thread_name="Riley", speaker="me",
                        text="thanks", ts=T0 + MIN + 30)])
    s.execute("update events set received_at=ts+2 where source='imessage'")
    talk(s, T0, 10)
    for _ in range(3):                                              # one conversation is written per tick
        c.tick(now=T0 + 60 * MIN)
    app = client(s)
    convs = app.get("/api/conversations", headers=H).json()
    assert [x["stream"] for x in convs] == ["room"]
    text_cid = s.query("select id from conversations where stream='imessage:riley'")[0][0]
    assert app.get(f"/api/conversations/{text_cid}", headers=H).status_code == 404
    assert app.get(f"/api/conversations/{text_cid}/lines", headers=H).status_code == 404
    [t] = [t for t in app.get("/api/tasks", headers=H).json() if t["thread_id"] == "imessage:riley"]
    assert t["person"] == "Riley" and t["via"] == "iMessage" and t["from_label"] == "Riley · iMessage"
    ctx = app.get(f"/api/tasks/{t['id']}/context", headers=H).json()
    assert [m["text"] for m in ctx["messages"]] == ["I'll switch the card to mine today", "thanks"]
    assert ctx["thread_id"] == "imessage:riley" and ctx["highlight_id"] == t["event_id"]


def test_new_words_join_their_conversation_while_notes_are_being_written(tmp_path):
    """A notes write can take minutes; a new line must still reach its live conversation within seconds."""
    import threading
    import time as _t
    from autoagent import conversations as C, room
    from test_conversations import setup as conv_setup

    class Slow:
        def __init__(self, c): self.c, self.gate = c, threading.Event()
        def tick(self): self.gate.wait(5)           # stands in for a long notes write
        def assign(self): return self.c.assign()

    s, conv, _ = conv_setup(tmp_path)
    slow = Slow(conv)
    old = C.ASSIGN_EVERY_S
    C.ASSIGN_EVERY_S = 0.1
    loop = C.ConversationLoop(slow, {}, interval=60)
    loop.start()
    try:
        ts = _t.time()
        s.add_events([Event(source="mac_mic", external_id="live-1", thread_id=room.room_thread(ts), speaker="mic",
                            thread_name=room.ROOM_THREAD_NAME, text="testing live words one two", ts=ts)])
        deadline = _t.time() + 3
        while _t.time() < deadline and not s.query("select conversation_id from events where external_id='live-1'")[0][0]:
            _t.sleep(0.05)
        assert s.query("select conversation_id from events where external_id='live-1'")[0][0]
    finally:
        loop.stop.set(); slow.gate.set(); C.ASSIGN_EVERY_S = old
