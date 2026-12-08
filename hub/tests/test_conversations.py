import time

from fastapi.testclient import TestClient

from autoagent import room
from autoagent.classifier import ClassifyResult
from autoagent.conversations import Conversations, NotesResult
from autoagent.models import Event
from autoagent.server import create_app
from autoagent.segmenting import Segmenter, SegmentResult
from autoagent.speakers import Speakers
from autoagent.store import Store

T0 = time.mktime((2026, 12, 3, 20, 0, 0, 0, 0, -1))
MIN = 60
SENTENCE = "we should price the camp app at forty dollars a month and offer a free week first"  # 17 words


class Writer:
    """Notes backend stand-in: records every call, can fail on demand, can run a hook mid-write."""

    def __init__(self, fail=0, during=None, actions=(), kind="conversation"):
        self.calls, self.systems, self.fail, self.during = [], [], fail, during
        self.actions, self.kind = list(actions), kind
        self.model = "scripted"

    def factory(self, system, model):
        self.systems.append(system)
        return self

    def classify(self, prompt):
        self.calls.append(prompt)
        if self.during:
            self.during()
        if self.fail:
            self.fail -= 1
            return ClassifyResult(None, {}, 1, "scripted", "boom")
        return ClassifyResult(NotesResult(title=f"notes {len(self.calls)}", kind=self.kind, summary="s",
                                          notes="n", actions=self.actions), {}, 1, "scripted")


def say(s, i, ts, text=SENTENCE, source="mac_mic", received=None, thread=None, **meta):
    tid = thread or room.room_thread(ts)
    s.add_events([Event(source=source, external_id=f"{source}-{i}", thread_id=tid, thread_name=None if thread else room.ROOM_THREAD_NAME,
                        speaker="mic", text=text, ts=ts, meta=meta)])
    s.execute("update events set received_at=? where external_id=?", (received or ts + 2, f"{source}-{i}"))


def talk(s, start, minutes, every=30, first=0, **kw):
    """Continuous speech: one line every `every` seconds for `minutes`."""
    n = int(minutes * 60 / every)
    for k in range(n):
        say(s, first + k, start + k * every, **kw)
    return start + (n - 1) * every


class NoSplit:
    """Subject checker stand-in: never finds a change of subject."""
    def classify(self, prompt):
        return ClassifyResult(SegmentResult(title="talk"), {}, 1, "scripted")


def no_audio(start, end, audio_dir=None):
    raise RuntimeError("no kept audio")


def setup(tmp_path, **kw):
    s = Store(tmp_path / "a.db")
    w = Writer(**kw)
    return s, Conversations(s, w.factory, Speakers(s, no_audio, tmp_path / "audio"), Segmenter(s, NoSplit)), w


def states(s):
    return [r["state"] for r in s.query("select state from conversations order by start_ts")]


def test_a_short_pause_keeps_one_conversation_and_a_long_one_splits_it(tmp_path):
    s, c, w = setup(tmp_path)
    end = talk(s, T0, 10)
    end = talk(s, end + 5 * MIN, 10, first=100)           # back to it after 5 minutes: same conversation
    talk(s, end + 12 * MIN, 10, first=200)                # 12 minutes of silence: a new one
    c.assign()
    assert len(states(s)) == 2


def test_notes_wait_for_the_quiet_window_and_are_written_once(tmp_path):
    s, c, w = setup(tmp_path)
    end = talk(s, T0, 20)
    for t in (end + 1 * MIN, end + 9 * MIN):              # still inside the 10 quiet minutes
        c.tick(now=t)
    assert w.calls == [] and states(s) == ["open"]
    for t in (end + 10 * MIN + 5, end + 11 * MIN, end + 60 * MIN, end + 600 * MIN):
        c.tick(now=t)
    assert len(w.calls) == 1 and states(s) == ["noted"]


def test_a_late_upload_holds_the_notes_back(tmp_path):
    s, c, w = setup(tmp_path)
    end = talk(s, T0, 20)
    say(s, 999, end - 30, received=end + 8 * MIN)         # the phone sent its last minutes late
    c.tick(now=end + 11 * MIN)
    assert w.calls == []                                   # quiet since the upload is only 3 minutes
    c.tick(now=end + 19 * MIN)
    assert len(w.calls) == 1


def test_a_brief_exchange_gets_a_transcript_but_no_notes(tmp_path):
    s, c, w = setup(tmp_path)
    say(s, 1, T0, "yeah okay sounds good")
    c.tick(now=T0 + 30 * MIN)
    assert states(s) == ["short"] and w.calls == []


def test_words_dictated_to_an_ai_do_not_count_toward_notes(tmp_path):
    s, c, w = setup(tmp_path)
    talk(s, T0, 10, to_agent="true", agent="Claude Code in Ghostty, via Vowen")  # dictated into Claude, nothing said to a person
    c.tick(now=T0 + 40 * MIN)
    assert states(s) == ["short"] and w.calls == []
    row = c.list()[0]
    assert row["dictated_to"] == ["Claude Code"] and row["dictated_words"] == row["words"] > 0


def test_room_talk_past_midnight_is_one_conversation(tmp_path):
    s, c, w = setup(tmp_path)
    midnight = time.mktime((2026, 12, 4, 0, 0, 0, 0, 0, -1))
    talk(s, midnight - 10 * MIN, 20)
    assert room.room_thread(midnight - 60) != room.room_thread(midnight + 60)
    c.assign()
    assert len(states(s)) == 1


def test_picking_the_talk_back_up_rewrites_the_notes_once(tmp_path):
    s, c, w = setup(tmp_path)
    end = talk(s, T0, 20)
    c.tick(now=end + 10 * MIN + 5)
    assert len(w.calls) == 1
    # a late phone line lands inside the window, then the talk really does pick back up
    end = talk(s, end + 9 * MIN, 15, first=500, received=None)
    for t in (end + 5 * MIN, end + 10 * MIN + 1, end + 30 * MIN):
        c.tick(now=t)
    assert len(w.calls) == 2 and states(s) == ["noted"]
    assert len(s.query("select * from conversation_notes")) == 2   # the first version is kept


def test_a_few_stray_late_words_only_mark_the_notes_stale(tmp_path):
    s, c, w = setup(tmp_path)
    end = talk(s, T0, 20)
    c.tick(now=end + 10 * MIN + 5)
    say(s, 900, end + 2 * MIN, "right", received=end + 12 * MIN)
    c.tick(now=end + 30 * MIN)
    row = s.query("select state, stale from conversations")[0]
    assert len(w.calls) == 1 and (row["state"], row["stale"]) == ("noted", 1)


def test_words_arriving_while_notes_are_written_mark_them_stale(tmp_path):
    s, c, w = setup(tmp_path)
    end = talk(s, T0, 20)
    w.during = lambda: say(s, 901, end + 60)
    c.tick(now=end + 11 * MIN)
    c.assign()
    assert s.query("select stale from conversations")[0]["stale"] == 1


def test_failed_notes_retry_later_then_give_up(tmp_path):
    s, c, w = setup(tmp_path, fail=5)
    end = talk(s, T0, 20)
    now = end + 11 * MIN
    c.tick(now=now)
    c.tick(now=now + 60)                                   # too soon to retry
    assert len(w.calls) == 1
    for k in range(1, 6):
        c.tick(now=now + k * 3600)
    assert len(w.calls) == 3 and states(s) == ["failed"]


def test_calls_are_their_own_conversations(tmp_path):
    s, c, w = setup(tmp_path)
    talk(s, T0, 10)
    talk(s, T0 + 2 * MIN, 5, first=300, source="call_transcript", thread="call_transcript:mac-1")
    c.assign()
    assert sorted(r["stream"] for r in s.query("select stream from conversations")) == ["call_transcript:mac-1", "room"]


def test_dashboard_grading_prompt_versions_and_rewrite(tmp_path):
    s, c, w = setup(tmp_path)
    end = talk(s, T0, 20)
    c.tick(now=end + 11 * MIN)
    app = TestClient(create_app(s, "tok"))
    h = {"Authorization": "Bearer tok"}
    [conv] = app.get("/api/conversations", headers=h).json()
    assert conv["notes"]["title"] == "notes 1" and conv["words"] == 40 * 17
    d = app.get(f"/api/conversations/{conv['id']}", headers=h).json()
    assert len(d["transcript"]) == 40
    nid = d["versions"][0]["id"]
    assert app.post("/api/grades", headers=h, json={"subject": "notes", "subject_id": nid, "verdict": "bad",
                                                     "note": "missed the pricing decision"}).status_code == 200
    assert app.get(f"/api/conversations/{conv['id']}", headers=h).json()["versions"][0]["grade"]["verdict"] == "bad"
    # a new prompt version is used for the rewrite, and the notes record which version wrote them
    pid = app.post("/api/prompts/notes", headers=h, json={"body": "Always lead with decisions made, then everything else."}).json()["id"]
    assert app.post(f"/api/conversations/{conv['id']}/rewrite", headers=h).status_code == 200
    c.tick(now=end + 20 * MIN)
    assert w.systems[-1].endswith("Always lead with decisions made, then everything else.")
    assert s.query("select prompt_id from conversation_notes order by id desc")[0][0] == pid
    assert app.post("/api/settings", headers=h, json={"notes_quiet_minutes": 15}).json()["notes_quiet_minutes"] == "15"
    assert app.post("/api/settings", headers=h, json={"research_delivery": "email"}).status_code == 400
    assert app.get("/api/conversations", headers={}).status_code == 401
