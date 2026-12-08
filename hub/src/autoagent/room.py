"""Merge the iPhone and Mac microphones into one room stream.

Both devices can hear the same moment. Their transcripts land in one `room:<day>` thread, and a
phrase one device already delivered is marked as a duplicate at ingest, before the classifier
ever sees it, so overlapping audio costs one model call, not two. Phrases only one device heard
(phone in the kitchen, Mac asleep) pass through untouched. When both heard it, the Mac's copy is
preferred while neither has been classified yet (a desk mic beats a phone in a pocket).

When the phone is in another room, both devices hear different conversations at once. That is
noticed from the words themselves: while both are hearing speech, the phone's phrases stop
showing up in the Mac's. The phone's words then go to their own `phone_room:<day>` thread, so
each place gets its own conversation, context and notes. The phone rejoins the room stream as
soon as the two hear the same words again. With only one device hearing speech there is no
evidence either way, so the phone stays where its last words went.
"""

from __future__ import annotations

import re
import time

ROOM_SOURCES = {"phone_mic": 1, "mac_mic": 2}  # higher = preferred transcript when both heard it
ROOM_THREAD_NAME = "Room microphones (iPhone + Mac)"
AWAY_THREAD_NAME = "iPhone microphone (away from the Mac)"
PLACE_WINDOW_S = 180.0   # how far back the two devices' words are compared
PLACE_MIN_LINES = 3      # each device needs this many substantive phrases before judging
APART_BELOW = 0.2        # share of the phone's phrases the Mac also heard: below = different rooms
TOGETHER_ABOVE = 0.5     # above = same room (in between: no change, so it doesn't flap)
WINDOW_S = 30.0    # clocks and segment boundaries differ between devices
THRESHOLD = 0.6    # share of a phrase's words the other device's nearby text must contain

_WORD = re.compile(r"[a-z0-9']+")


def room_thread(ts: float) -> str:
    return "room:" + time.strftime("%Y-%m-%d", time.localtime(ts))


def away_thread(ts: float) -> str:
    return "phone_room:" + time.strftime("%Y-%m-%d", time.localtime(ts))


def together(phone: list[tuple[float, str]], mac: list[tuple[float, str]]) -> bool | None:
    """Are the phone and the Mac hearing the same room? Lines are (ts, text) from the last few
    minutes. True / False, or None when there isn't enough speech on both to tell."""
    phone = [p for p in phone if len(words(p[1])) >= 3]
    mac = [m for m in mac if len(words(m[1])) >= 3]
    if len(phone) < PLACE_MIN_LINES or len(mac) < PLACE_MIN_LINES:
        return None
    heard = sum(1 for ts, text in phone
                if is_covered(text, [t for mts, t in mac if abs(mts - ts) <= WINDOW_S]))
    share = heard / len(phone)
    if share < APART_BELOW:
        return False
    if share > TOGETHER_ABOVE:
        return True
    return None


def words(text: str) -> list[str]:
    return _WORD.findall(text.lower().replace("’", "'"))


def coverage(text: str, others: list[str]) -> float:
    """Fraction of `text`'s words that appear somewhere in `others`."""
    w = words(text)
    if not w:
        return 1.0
    pool = set(words(" ".join(others)))
    return sum(1 for x in w if x in pool) / len(w)


def is_covered(text: str, others: list[str]) -> bool:
    w = words(text)
    need = 1.0 if len(w) <= 2 else THRESHOLD  # "yeah"/"okay" only count as heard if exactly heard
    return coverage(text, others) >= need


def decide(new: dict, others: list[dict]) -> tuple[str, list[int], int | None]:
    """Given a new room event and nearby events from the other device(s), return
    ("keep", ids_of_others_now_duplicates, None) or ("drop", [], id_it_duplicates).
    Events are dicts with id, source, text, run_id (None = not yet classified)."""
    if not others:
        return "keep", [], None
    texts = [o["text"] for o in others]
    pending = [o for o in others if o["run_id"] is None]
    superseded = [o for o in pending if is_covered(o["text"], [new["text"]])]
    if is_covered(new["text"], texts):
        pref = ROOM_SOURCES.get(new["source"], 0)
        if superseded and all(pref > ROOM_SOURCES.get(o["source"], 0) for o in superseded):
            return "keep", [o["id"] for o in superseded], None
        best = max(others, key=lambda o: coverage(new["text"], [o["text"]]))
        return "drop", [], best["id"]
    return "keep", [o["id"] for o in superseded], None
