"""Ending a conversation when the subject changes, not only when the room goes quiet.

A busy room rarely has 10 silent minutes, so talk about presents, then dinner, then a work call
would be one conversation. While a conversation is open, every 10 minutes of new talk Haiku
reads the new stretch (with a little of what came before) and says where, if anywhere, a new
conversation began. The conversation is cut there: the part before is over and gets its notes
(once, as always), and the rest carries on as a new conversation.

Coming back to an earlier subject ("back to Dad's Christmas present") starts a new conversation
that is marked as continuing the earlier one: each keeps its own notes, the later notes are told
what was already said, and the dashboard links the two.

A cut must leave at least a few minutes of talk on each side, so a quick tangent never splits a
conversation.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime

from pydantic import BaseModel, Field

from autoagent import settings
from autoagent.classifier import MODEL, OWNER_NAME, default_backend, spoken_to
from autoagent.redact import redact
from autoagent.store import Store

log = logging.getLogger("autoagent.segmenting")

CONTEXT_LINES = 40         # earlier lines shown for continuity; never cut
TODAY_S = 16 * 3600        # earlier conversations a new one may continue
LINE_CHARS = 400


class Boundary(BaseModel):
    line: int = Field(description="Number of the NEW line where a different conversation starts")
    title: str = Field(description="Short title of the conversation that starts there")
    continues: int | None = Field(default=None, description="Id from EARLIER TODAY when it returns to that conversation's subject")
    why: str = Field(description="What changed, in a few words")


class SegmentResult(BaseModel):
    title: str = Field(description="Short title of the conversation running at the first NEW line")
    boundaries: list[Boundary] = Field(default_factory=list)


SYSTEM = f"""You split a live transcript into conversations for {OWNER_NAME}'s notes. Each conversation becomes one
entry with its own notes, so a conversation is one coherent exchange: the same people on the same
subject or activity. Mark a boundary only where the subject clearly changes for good, such as from
Christmas presents to a work call, from dinner plans to a TV show, or when different people start a
separate discussion. Do NOT mark a boundary for a quick aside, a joke, someone ordering food, or a
subject that comes back within a minute or two: those stay inside the conversation.

Input: EARLIER TODAY lists conversations already recorded (id, time, title). CONTEXT lines came
before and are not yours to split. NEW lines are numbered; boundaries go on NEW lines only.
The transcript is speech recognition from a room microphone: errors, no punctuation, TV audio and
dictation to AI tools (marked "(to ...)") are normal. Dictation to an AI is not a new conversation
by itself.

Return the title of the conversation running at NEW line 1 and every boundary, in order. When a
boundary returns to the subject of a conversation in EARLIER TODAY, give its id as continues.
Most stretches have no boundary."""


def _line(i: str, r, voices: dict) -> str:
    who = voices.get(r["speaker_cluster"], {}).get("label") if voices else None
    text = redact(r["text"])[:LINE_CHARS]
    return f"[{i}] {datetime.fromtimestamp(r['ts']).strftime('%H:%M:%S')} {who or r['speaker']}{spoken_to(r)}: {text}"


def build_input(earlier: list[dict], context: list, new: list) -> str:
    out = []
    if earlier:
        out.append("EARLIER TODAY:")
        out += [f"[{e['id']}] {datetime.fromtimestamp(e['start_ts']).strftime('%H:%M')} {e['title']}"
                f"{': ' + e['summary'] if e.get('summary') else ''}" for e in earlier]
    if context:
        out.append("\nCONTEXT:")
        out += [_line("c", r, {}) for r in context]
    out.append("\nNEW:")
    out += [_line(str(i), r, {}) for i, r in enumerate(new, 1)]
    return "\n".join(out)


def keep_long_parts(cuts: list[tuple[float, Boundary]], start: float, end: float, minimum: float,
                    final: bool) -> tuple[list[tuple[float, Boundary]], float | None]:
    """Drop cuts that would leave a part shorter than `minimum`. A short part between two long ones
    is an aside: both of its cuts go, so the talk around it stays one conversation. A short part
    next to another short one is a run of quick changes: it joins the part after it, so the run
    still ends up as parts of at least `minimum`. The last part may be short only once the room has
    gone quiet; until then its cut is held back (returned) to be looked at again with more talk."""
    cuts = sorted(cuts, key=lambda x: x[0])
    held = None
    while cuts:
        edges = [start] + [t for t, _ in cuts] + [end]
        long = lambda i: edges[i + 1] - edges[i] >= minimum or (final and i == len(edges) - 2)
        short = next((i for i in range(len(edges) - 1) if not long(i)), None)
        if short is None:
            break
        if short == 0:
            cuts.pop(0)
        elif short == len(edges) - 2:
            held = cuts.pop()[0]
        elif long(short - 1) and long(short + 1):
            del cuts[short - 1:short + 1]
        else:
            del cuts[short]
    return cuts, held


def _backend():
    return default_backend(MODEL, system=SYSTEM, out=SegmentResult, timeout=180)


class Segmenter:
    def __init__(self, store: Store, backend_factory=_backend):
        self.store, self.backend_factory = store, backend_factory

    def due(self, c, now: float, final: bool = False) -> bool:
        """Enough new talk since the last check to look for a change of subject."""
        every = int(settings.get(self.store, "split_check_minutes")) * 60
        minimum = int(settings.get(self.store, "split_min_minutes")) * 60
        upto = c["checked_upto"] or c["start_ts"]
        span = c["end_ts"] - upto
        return span >= every or (final and span >= minimum and c["end_ts"] - c["start_ts"] >= 2 * minimum)

    def earlier(self, c) -> list[dict]:
        rows = self.store.query(
            """select c.id, c.start_ts, coalesce(c.title, n.title) title, coalesce(n.summary, '') summary from conversations c
               left join conversation_notes n on n.id=c.notes_id
               where c.stream=? and c.id != ? and c.start_ts < ? and c.start_ts > ? and coalesce(c.title, n.title) is not null
               order by c.start_ts""", (c["stream"], c["id"], c["start_ts"], c["start_ts"] - TODAY_S))
        return [dict(r) for r in rows]

    def check(self, cid: int, now: float, final: bool = False) -> list[int]:
        """Look for changes of subject in conversation `cid`'s unchecked talk; cut there.
        Returns the ids of conversations that were split off (the newest is still open unless final)."""
        s = self.store
        c = s.query("select * from conversations where id=?", (cid,))[0]
        upto = c["checked_upto"] or c["start_ts"] - 1
        rows = s.query("""select id, ts, speaker, text, skip, meta, speaker_cluster from events
                          where conversation_id=? and dup_of is null order by ts, id""", (cid,))
        new = [r for r in rows if r["ts"] > upto]
        context = [r for r in rows if r["ts"] <= upto][-CONTEXT_LINES:]
        if len(new) < 2:
            return []
        earlier = self.earlier(c)
        res = self.backend_factory().classify(build_input(earlier, context, new))
        if res.result is None:
            log.warning("subject check on conversation %s failed: %s", cid, res.error)
            # don't hammer the model: try again after the next stretch of talk
            s.execute("update conversations set checked_upto=? where id=?", (new[-1]["ts"] - 60, cid))
            return []
        out = res.result
        if not c["title"]:
            s.execute("update conversations set title=? where id=?", (out.title[:200], cid))
        valid_ids = {e["id"] for e in earlier}
        cuts, held = keep_long_parts([(new[b.line - 1]["ts"], b) for b in out.boundaries if 1 <= b.line <= len(new)],
                               c["start_ts"], c["end_ts"], int(settings.get(s, "split_min_minutes")) * 60, final)
        made = []
        current = cid
        with s._lock, s.conn:
            for at, b in cuts:
                n = s.conn.execute(
                    """insert into conversations(stream, start_ts, end_ts, last_received, state, title, continues_id,
                       checked_upto, created_at) values(?,?,?,?, 'open', ?,?,?,?)""",
                    (c["stream"], at, c["end_ts"], c["last_received"], b.title[:200],
                     b.continues if b.continues in valid_ids else None, at, now)).lastrowid
                s.conn.execute("update events set conversation_id=? where conversation_id=? and ts >= ?", (n, current, at))
                kept_end = s.conn.execute("select max(ts) from events where conversation_id=?", (current,)).fetchone()[0]
                # the part before the cut is over: notes now (or no notes if it was too little)
                s.conn.execute("""update conversations set end_ts=?, state='closing', closed_by='topic', closed_at=?,
                                  checked_upto=? where id=?""", (kept_end, now, kept_end, current))
                log.info("conversation %s: new subject at %s (%s) -> %s", current,
                         datetime.fromtimestamp(at).strftime("%H:%M"), b.why, n)
                made.append(n)
                current = n
            # a change of subject too close to the end to judge yet is read again with the next stretch of talk
            checked = new[-1]["ts"] if held is None else max(upto, held - 60)
            s.conn.execute("update conversations set checked_upto=? where id=?", (checked, current))
        return made
