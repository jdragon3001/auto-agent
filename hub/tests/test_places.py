"""The phone and the Mac in different rooms: each place gets its own conversation."""
import time

from autoagent import room
from autoagent.conversations import Conversations
from autoagent.models import Event
from autoagent.store import Store

T0 = time.mktime((2026, 12, 3, 19, 0, 0, 0, 0, -1))
KITCHEN = ["did you preheat the oven already", "the lasagna needs another twenty minutes", "can you grab the parmesan from the fridge",
           "we are out of basil again", "put the salad bowl on the table please", "dinner should be ready by seven thirty"]
DESK = ["the migration failed on the staging database", "we need to rerun the seed script first", "check whether the webhook secret changed",
        "the deploy logs show a timeout at the edge", "let's roll back the last release tonight", "I'll message the team about the outage"]
n = 0


def say(s, source, text, ts):
    global n
    n += 1
    s.add_events([Event(source=source, external_id=f"{source}-{n}", thread_id=room.room_thread(ts), thread_name=room.ROOM_THREAD_NAME,
                        speaker="mic", text=text, ts=ts)])


def threads(s, source):
    return {r["thread_id"].split(":")[0] for r in s.query("select thread_id from events where source=? and dup_of is null", (source,))}


def test_same_room_merges_and_dedupes(tmp_path):
    s = Store(tmp_path / "a.db")
    for k, line in enumerate(DESK):
        say(s, "mac_mic", line, T0 + 10 * k)
        say(s, "phone_mic", line.lower(), T0 + 10 * k + 1)
    assert threads(s, "mac_mic") == {"room"}
    assert s.query("select count(*) from events where source='phone_mic' and dup_of is null")[0][0] == 0


def test_different_rooms_become_separate_conversations(tmp_path):
    s = Store(tmp_path / "a.db")
    for k in range(6):  # both talking at once, about different things
        say(s, "mac_mic", DESK[k], T0 + 10 * k)
        say(s, "phone_mic", KITCHEN[k], T0 + 10 * k + 3)
    assert threads(s, "mac_mic") == {"room"}
    assert threads(s, "phone_mic") == {"phone_room"}        # even the first kitchen lines moved over
    c = Conversations(s, lambda *a: None)
    c.assign()
    assert sorted(r["stream"] for r in s.query("select stream from conversations")) == ["phone_room", "room"]


def test_the_phone_stays_away_while_only_it_hears_speech_then_rejoins(tmp_path):
    s = Store(tmp_path / "a.db")
    for k in range(6):
        say(s, "mac_mic", DESK[k], T0 + 10 * k)
        say(s, "phone_mic", KITCHEN[k], T0 + 10 * k + 3)
    say(s, "phone_mic", "the garlic bread is burning", T0 + 400)   # desk went quiet: no evidence either way
    assert s.query("select thread_id from events order by id desc limit 1")[0][0].startswith("phone_room:")
    t = T0 + 1200                                                     # later, back at the desk together
    for k in range(5):
        say(s, "mac_mic", KITCHEN[k] + " for sure", t + 10 * k)
        say(s, "phone_mic", KITCHEN[k] + " for sure", t + 10 * k + 1)
    last = s.query("select thread_id, dup_of from events where source='phone_mic' order by id desc limit 1")[0]
    assert last["thread_id"].startswith("room:") and last["dup_of"] is not None


def test_one_device_alone_is_not_judged_away(tmp_path):
    s = Store(tmp_path / "a.db")
    for k in range(6):
        say(s, "phone_mic", KITCHEN[k], T0 + 10 * k)
    assert threads(s, "phone_mic") == {"room"}


def test_together_needs_speech_on_both():
    assert room.together([(0, "a b c")] * 5, []) is None
    assert room.together([(i, DESK[i]) for i in range(4)], [(i, KITCHEN[i]) for i in range(4)]) is False
    assert room.together([(i, DESK[i]) for i in range(4)], [(i, DESK[i]) for i in range(4)]) is True
