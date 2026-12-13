"""Conversations end when the subject changes, and a return to an earlier subject is linked to it."""
import re
import time

from autoagent import room
from autoagent.classifier import ClassifyResult
from autoagent.conversations import Conversations
from autoagent.models import Event
from autoagent.segmenting import Boundary, Segmenter, SegmentResult
from autoagent.speakers import Speakers
from autoagent.store import Store
from test_conversations import Writer, no_audio

T0 = time.mktime((2026, 12, 6, 19, 0, 0, 0, 0, -1))
MIN = 60
SUBJECTS = {"gifts": "what should we get dad for christmas maybe a new grill or a watch",
            "hulu": "do we still have hulu because that is where we watch snowfall",
            "work": "the deploy failed again so we need to roll back the release tonight"}


class Reader:
    """Stands in for Haiku: a boundary wherever the NEW lines change subject. Returning to a subject
    that an EARLIER TODAY conversation was titled after is reported as continuing it."""

    def __init__(self, fail=False):
        self.prompts, self.fail = [], fail

    def __call__(self):
        return self

    def classify(self, prompt):
        self.prompts.append(prompt)
        if self.fail:
            return ClassifyResult(None, {}, 1, "scripted", "boom")
        earlier = dict((t, int(i)) for i, t in re.findall(r"^\[(\d+)\] \d\d:\d\d (\w+)(?::|$)", prompt, re.M))
        new = prompt.split("\nNEW:\n")[1].splitlines()
        context = [l for l in prompt.split("\nNEW:\n")[0].splitlines() if l.startswith("[c]")]
        subj = lambda line: next(k for k, v in SUBJECTS.items() if v in line)
        bounds, cur = [], subj(context[-1] if context else new[0])
        for i, line in enumerate(new, 1):
            if subj(line) != cur:
                cur = subj(line)
                bounds.append(Boundary(line=i, title=cur, continues=earlier.get(cur), why="new subject"))
        return ClassifyResult(SegmentResult(title=subj(new[0]), boundaries=bounds), {}, 1, "scripted")


def talk(s, subject, start, minutes, every=20):
    for k in range(int(minutes * 60 / every)):
        ts = start + k * every
        s.add_events([Event(source="mac_mic", external_id=f"{subject}-{ts}", thread_id=room.room_thread(ts), speaker="mic",
                            thread_name=room.ROOM_THREAD_NAME, text=SUBJECTS[subject], ts=ts)])
    s.execute("update events set received_at=ts+2")
    return start + minutes * 60


def setup(tmp_path, reader=None):
    s = Store(tmp_path / "a.db")
    w = Writer()
    r = reader or Reader()
    return s, Conversations(s, w.factory, Speakers(s, no_audio, tmp_path / "audio"), Segmenter(s, r)), w, r


def convs(s):
    return [dict(r) for r in s.query("select id, state, title, continues_id, closed_by from conversations order by start_ts")]


def test_a_change_of_subject_ends_the_conversation_without_any_silence(tmp_path):
    s, c, w, r = setup(tmp_path)
    t = talk(s, "gifts", T0, 6)
    t = talk(s, "hulu", t, 6)                                # no pause at all
    c.tick(now=t)
    got = convs(s)
    assert [x["title"] for x in got] == ["gifts", "hulu"]
    assert [x["state"] for x in got] == ["noted", "open"]   # the gifts talk is over: its notes are written now
    assert len(w.calls) == 1 and "christmas" in w.calls[0] and "hulu" not in w.calls[0]
    t = talk(s, "hulu", t, 2)                                # more talk joins the running conversation
    c.tick(now=t)
    assert len(convs(s)) == 2


def test_a_quick_tangent_does_not_split(tmp_path):
    s, c, w, r = setup(tmp_path)
    t = talk(s, "gifts", T0, 5)
    t = talk(s, "hulu", t, 1)                                # a one-minute aside
    t = talk(s, "gifts", t, 5)
    c.tick(now=t)
    assert len(convs(s)) == 1 and w.calls == []


def test_coming_back_to_a_subject_continues_the_earlier_conversation(tmp_path):
    s, c, w, r = setup(tmp_path)
    t = talk(s, "gifts", T0, 6)
    t = talk(s, "work", t, 5)
    c.tick(now=t)
    t = talk(s, "gifts", t, 6)                               # back to dad's present
    c.tick(now=t)
    t = talk(s, "hulu", t, 4)
    for k in range(4):                                       # everyone goes quiet; one set of notes per tick
        c.tick(now=t + 11 * MIN + k * 15)
    got = convs(s)
    assert [x["title"] for x in got] == ["gifts", "work", "gifts", "hulu"]
    assert got[2]["continues_id"] == got[0]["id"] and got[1]["continues_id"] is None
    assert "PICKS UP AN EARLIER CONVERSATION from 19:00" in w.calls[2] and "notes 1" in w.calls[2]
    assert [x["state"] for x in got] == ["noted"] * 4 and len(w.calls) == 4   # each written once


def test_late_words_from_before_a_cut_do_not_reopen_it(tmp_path):
    s, c, w, r = setup(tmp_path)
    t = talk(s, "gifts", T0, 6)
    t = talk(s, "hulu", t, 6)
    c.tick(now=t)
    first = convs(s)[0]["id"]
    s.add_events([Event(source="phone_mic", external_id="late", thread_id=room.room_thread(T0), speaker="mic",
                        thread_name=room.ROOM_THREAD_NAME, text="a grill sounds good", ts=T0 + 5 * MIN)])
    c.tick(now=t + 30)
    row = s.query("select state, stale from conversations where id=?", (first,))[0]
    assert (row["state"], row["stale"]) == ("noted", 1) and len(w.calls) == 1


def test_a_failed_check_waits_for_more_talk_instead_of_retrying(tmp_path):
    r = Reader(fail=True)
    s, c, w, _ = setup(tmp_path, r)
    t = talk(s, "gifts", T0, 11)
    for k in range(5):
        c.tick(now=t + k)
    assert len(r.prompts) == 1 and len(convs(s)) == 1


def test_a_run_of_quick_changes_still_splits_into_parts(tmp_path):
    """A busy room hops subject every couple of minutes; that must not erase every cut."""
    s, c, w, r = setup(tmp_path)
    t = talk(s, "gifts", T0, 6)
    for subject in ["hulu", "work", "gifts", "hulu", "work"]:
        t = talk(s, subject, t, 2)
    t = talk(s, "gifts", t, 4)
    c.tick(now=t)
    assert len(convs(s)) >= 3


def test_a_change_near_the_end_is_looked_at_again_later(tmp_path):
    s, c, w, r = setup(tmp_path)
    t = talk(s, "gifts", T0, 9)
    t = talk(s, "hulu", t, 1.5)                              # too little hulu yet to call it a new conversation
    c.tick(now=t)
    assert len(convs(s)) == 1
    t = talk(s, "hulu", t, 9)
    c.tick(now=t)
    assert [x["title"] for x in convs(s)] == ["gifts", "hulu"]
