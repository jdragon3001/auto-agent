"""The knobs Jack can change from the dashboard, with their defaults and allowed values."""

from __future__ import annotations

from autoagent.store import Store

# key: (default, check). A check returns the cleaned value or raises ValueError.
SPEC = {
    # a conversation is over once nobody has spoken for this long; only then are its notes written
    "notes_quiet_minutes": ("10", lambda v: str(min(120, max(2, int(v))))),
    # below this many words a conversation keeps its transcript but gets no notes
    "notes_min_words": ("120", lambda v: str(min(5000, max(0, int(v))))),
    "notes_model": ("claude-sonnet-5-5", lambda v: _one_of(v, ("claude-sonnet-5-5", "claude-haiku-5-5", "claude-opus-5-5"))),
    # while people keep talking, look for a change of subject after this much new talk
    "split_check_minutes": ("10", lambda v: str(min(60, max(3, int(v))))),
    # never cut off a piece of conversation shorter than this
    "split_min_minutes": ("3", lambda v: str(min(30, max(1, int(v))))),
    # how alike a voice must sound to a known person's before it is named after them (cosine, 0-1)
    "speaker_match_threshold": ("0.65", lambda v: str(min(0.95, max(0.3, float(v))))),
    # where finished research will go once actions are switched on (stored now, used later)
    "research_delivery": ("dashboard_push", lambda v: _one_of(v, ("dashboard_push", "imessage_self"))),
}


def _one_of(v: str, allowed: tuple[str, ...]) -> str:
    if v not in allowed:
        raise ValueError(f"must be one of {', '.join(allowed)}")
    return v


def get(store: Store, key: str) -> str:
    return store.setting(key, SPEC[key][0])


def all_settings(store: Store) -> dict[str, str]:
    return {k: get(store, k) for k in SPEC}


def update(store: Store, key: str, value: str) -> str:
    if key not in SPEC:
        raise KeyError(key)
    clean = SPEC[key][1](str(value))
    store.set_setting(key, clean)
    return clean
