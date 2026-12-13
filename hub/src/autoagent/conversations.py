"""Conversations: split everything captured into conversations and write notes and actions for each one,
once, after it is over. Speech and text messages go through the same steps.

A conversation is a stretch of talk in one stream (the room microphones, one call, or one message thread)
with no silence longer than the quiet window (10 minutes by default). Its notes are written only after the
quiet window has passed, measured both from the last words spoken and from the last upload (phones
send audio late), so picking a conversation back up after 5 minutes keeps it one conversation and
nothing is written twice. If the talk picks back up within the quiet window after notes were
written, the notes are rewritten once it goes quiet again, but only when enough new words were
said; a few stray late words just mark the notes stale. Jack can always ask for a rewrite.

    open ──quiet window──▶ queued ──▶ writing ──▶ noted ──more words──▶ open
      │                       ▲          │
      └─too few words─▶ short │          └─error─▶ queued (retry later) ─3rd error─▶ failed
                              └── more words arrive before writing starts: back to open
"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from autoagent import catalog, settings
from autoagent.classifier import OWNER_NAME, default_backend, spoken_to
from autoagent.models import ActionFields
from autoagent.redact import redact
from autoagent.segmenting import Segmenter
from autoagent.speakers import Speakers
from autoagent.store import Store
from autoagent.worker import SPEECH_SOURCES

log = logging.getLogger("autoagent.conversations")

MAX_ATTEMPTS = 3
RETRY_AFTER_S = 300
PREVIOUS_WITHIN_S = 2 * 3600       # an earlier conversation this close is shown to the notes writer
EARLIER_MESSAGES = 15              # a message thread's lines before this conversation, shown as context
EARLIER_MESSAGES_S = 24 * 3600
RECENT_ACTIONS_S = 7 * 86400       # open actions this recent are shown, numbered, so a restatement merges into one
MAX_LOGGED = 60
MAX_TRANSCRIPT_CHARS = 300_000     # ~75k tokens; longer transcripts keep their start and end
NOTES_TIMEOUT_S = 900
ASSIGN_EVERY_S = 2.0               # how soon a new line shows in its live conversation


def stream_of(thread_id: str) -> str:
    """Room threads are per day; one room conversation can run past midnight."""
    for place in ("room", "phone_room"):
        if thread_id.startswith(place + ":"):
            return place
    return thread_id


def spoken(stream: str) -> bool:
    return stream.split(":", 1)[0] in SPEECH_SOURCES


SPOKEN_SQL = "(" + " or ".join(f"stream='{p}' or stream like '{p}:%'" for p in sorted(SPEECH_SOURCES)) + ")"


def words(text: str) -> int:
    return len(text.split())


def app_name(to: str) -> str:
    """'Claude Code' from ' (to Claude Code in Ghostty, via Vowen)'."""
    return to.strip(" ()").removeprefix("to ").split(", via ")[0].split(" in ")[0] or "an AI assistant"


class Highlight(BaseModel):
    quote: str = Field(description="What was said at the moment Jack flagged, close to verbatim")
    why: str = Field(description="What he wanted remembered, in a few words")


class ConversationAction(ActionFields):
    at: str = Field(description="HH:MM:SS of the transcript line where it was said")


class NotesResult(BaseModel):
    title: str = Field(description="Short, specific title, e.g. 'Sam: pricing for the camp app'")
    kind: Literal["conversation", "meeting", "call", "media", "dictation", "noise"] = Field(
        description="media = TV, video or podcast audio; dictation = Jack talking to an AI tool; noise = fragments")
    summary: str = Field(description="One or two sentences")
    notes: str = Field(description="Markdown notes; empty for media, dictation or noise")
    highlights: list[Highlight] = Field(default_factory=list)
    people: list[str] = Field(default_factory=list, description="Names of people who took part or were discussed")
    actions: list[ConversationAction] = Field(default_factory=list, description="See ACTIONS in the instructions")


FRAME = f"""You write notes on one conversation for {OWNER_NAME}, from a transcript his own devices captured
or a stretch of one of his text message threads.
Return the fields of the schema. {OWNER_NAME}'s instructions for how to write the notes follow these, and
they win over anything else here about the notes.

ACTIONS: the conversation is over, so you can see where each thread of it ended up. List in `actions`
everything {OWNER_NAME} would want on his list because of it. He would rather cross off a few extras than
lose something he said, so read the whole transcript for these:
- things he said he'd do, or that someone asked him to do ("I'll send it", "can you grab...")
- things someone else said they'd send or hand over to him (owner = that person, kind waiting_on), e.g.
  "I'll send you the password"
- someone (him or another person) saying they will START or DO something later, with no thing owed to him yet
  ("I'll start the interviews next week once the fair ends", "I'll look at the lease after the holidays"): kind
  follow_up, owner the one who said it, so he can check back. Set `due` for it, see DUE DATES below
- things that ran out or need buying ("we're out of frozen ginger") -> shopping_list
- subscriptions or bills to cancel or check ("I should stop my PS Plus", "I think I'm paying for their
  Google Workspace")
- something a person loves or misses that would make a present ("they don't make those spices anymore,
  they were so good") -> gift_idea, naming who it's for
- dates to hold ("Jan 4 would be a good day for an all-hands") -> calendar_hold
- "we should" / "I want to" plans for his own projects that need a next step from him: a doc or guide to
  write, a post to draft, a dashboard or process to set up -> todo or draft_message
- things he or others wondered about and wanted dug into -> research
- ideas for something to build, add or try in one of his products, or for a new product, whether his or
  offered to him -> idea, with area set to the product ("New product" if it doesn't exist yet), horizon and effort
- favours he offered or was asked for at home ("help me bring the pillows down this week")
Take the final word: when something was walked back or settled later, log where it ended up, or nothing.
Skip only: what was done on the spot, plans that belong to other people with nothing for {OWNER_NAME},
pure opinion or banter, TV or video audio, and anything in ALREADY ON HIS LIST that the words add nothing to.
ONE COMMITMENT IS ONE ACTION: ALREADY ON HIS LIST numbers each open action [T12]. When something said here is the
same commitment as one of them (same person, same thing; e.g. he plans to change a card and later the other
person says they'll do it today), still return it, with same_as = that number, so the words are added to the
existing action; its kind should be the most specific that fits. Use same_as only for the same commitment,
never for a similar one about something else; otherwise leave it null. Write each action_summary so it
makes sense on its own. confidence: 0.6 or more for anything he would plausibly want on his list (only
those become actions); lower only when you doubt he'd want it. Use ACTION KINDS and AREAS from the input.
`at` is the time of the line it was said on. owner is who has to act: {OWNER_NAME} ('me') or the person's name.
When speakers aren't separated, work out who from what is said (e.g. "Dad, send me the Plex password" ->
owner Dad); use 'group' only for something everyone present will do together. No actions for media, dictation
or noise.

DUE DATES: `due` is YYYY-MM-DD, worked out from the day the line was said (the WHEN line and the time of the
line), never from today's date. Always set it for follow_up; set it for any other action only when a deadline
was said or is plain ("by Monday", "tonight", "this week"). "today", "tonight" and "this evening" = the very
day the line was said (not the next one); "tomorrow" = the next day; a weekday = its next
occurrence after the day said; "next week" with no day = the Thursday of the following week; "this weekend" =
that Saturday; "in a couple of days" = +2; "end of the month" = the last day; "after X" with no date = your best
estimate of when X is over. Leave it empty when no time was given or implied.

"""

DEFAULT_NOTES_PROMPT = f"""Write notes {OWNER_NAME} will actually reread. He wants the substance in his own terms, not a meeting template.

Reading the transcript
- It is speech recognition: expect misheard words, no punctuation and, in room audio, no speaker names. Fix obvious mishearings from context; never invent content.
- Room audio can include TV, videos and people nearby. If most of it is media or background, set kind to media or noise, write a one-line summary and leave notes empty.
- Lines marked "(to ...)" , e.g. "(to Claude Code in Ghostty, via Vowen)", are {OWNER_NAME} dictating to that AI tool, not talking to a person. Mention them only where they matter to the conversation, and say which tool when you do.

What to write
- summary: one or two sentences: who (if known), what it was about, and what came out of it.
- notes: markdown. Group by subject in the order discussed, with a short heading per subject when there is more than one. Under each: the points made, ideas and opinions worth keeping, numbers, names, links and decisions. Keep {OWNER_NAME}'s own phrasing for ideas he cares about.
- Finish the notes with "Follow-ups" (who said they'd do what, by when) and "Open questions" (things wondered about or left unresolved). Leave a section out when it would be empty.
- highlights: every moment {OWNER_NAME} explicitly flags ("highlight this", "note that", "remember this", "make sure we capture..."), with what he flagged.
- Be specific. No filler like "they discussed various topics".
"""


def source_line(stream: str, thread_name: str | None, separated: bool = False) -> str:
    unseparated = "" if separated else f" Speakers are not separated: every line says 'mic' and may be {OWNER_NAME} or anyone nearby."
    if stream == "phone_room":
        return f"{OWNER_NAME}'s iPhone microphone, in a different room from his Mac." + unseparated
    if stream == "room":
        return "Room microphones (iPhone and Mac merged)." + unseparated
    name = thread_name or "call"
    if "Phone call on iPhone" in name:
        return (f"Phone call on {OWNER_NAME}'s iPhone, overheard by the Mac microphone: mostly {OWNER_NAME}'s side, "
                "unless the call was on speaker.")
    if stream.startswith("call_transcript:"):
        return f"Call ({name}). 'me' is {OWNER_NAME}'s microphone; 'others' is everyone else on the call."
    if not spoken(stream):
        kind = {"slack": "Slack messages", "gmail": "Email", "mac_typed": f"What {OWNER_NAME} typed on his Mac"}
        return (f"{kind.get(stream.split(':', 1)[0], 'Text messages')} with {name}. 'me' is {OWNER_NAME}. A short "
                "exchange needs only a line or two of notes.")
    return f"{name}. Speakers are not separated."


VOICES_NOTE = (f"Speakers were told apart by voice on this Mac: names are recognized voices, 'Speaker N' are voices "
               f"not recognized, and 'mic' lines couldn't be matched to a voice. Voice matching can be wrong, so "
               f"trust the content when it clearly contradicts a label.")


def side(r) -> str:
    """Which end of a call a told-apart voice was on: the voice alone doesn't say."""
    return f" [{r['speaker']}]" if r["source"] == "call_transcript" and r["speaker"] in ("me", "others") else ""


def build_notes_input(stream: str, thread_name: str | None, rows: list, previous: dict | None,
                      voices: dict[str, dict] | None = None, continues: dict | None = None,
                      catalog_block: str = "", logged: list[str] = (), earlier: list = ()) -> str:
    voices = voices or {}
    start, end = rows[0]["ts"], rows[-1]["ts"]
    lines = ([catalog_block, ""] if catalog_block else []) + [
             f"SOURCE: {source_line(stream, thread_name, bool(voices))}" + (f" {VOICES_NOTE}" if voices else ""),
             f"WHEN: {datetime.fromtimestamp(start).strftime('%A %Y-%m-%d %H:%M')} to "
             f"{datetime.fromtimestamp(end).strftime('%H:%M')} ({max(1, round((end - start) / 60))} min)"]
    if previous:
        gap = round((start - previous["end_ts"]) / 60)
        lines.append(f"EARLIER IN THE SAME PLACE (ended {gap} min before; may be the same people or subject): "
                     f"{previous['title']}: {previous['summary']}")
    if continues:
        lines.append(f"PICKS UP AN EARLIER CONVERSATION from {datetime.fromtimestamp(continues['start_ts']).strftime('%H:%M')} "
                     f"(write these notes on what is new here, and say it continues that one): "
                     f"{continues['title']}: {continues['summary']}")
    if earlier:
        lines.append("EARLIER IN THE THREAD (already read, context only: log nothing from these lines):\n" + "\n".join(
            f"[{datetime.fromtimestamp(r['ts']).strftime('%a %H:%M')}] {r['speaker']}: {redact(r['text'])}" for r in earlier))
    if logged:
        lines.append("ALREADY ON HIS LIST (from this conversation or lately from anywhere; don't log again):\n" + "\n".join(f"- {a}" for a in logged))
    body = [f"[{datetime.fromtimestamp(r['ts']).strftime('%H:%M:%S')}] "
            f"{voices[r['speaker_cluster']]['label'] + side(r) if r['speaker_cluster'] in voices else r['speaker']}"
            f"{spoken_to(r)}: {redact(r['text'])}" for r in rows]
    text = "\n".join(body)
    if len(text) > MAX_TRANSCRIPT_CHARS:
        half = MAX_TRANSCRIPT_CHARS // 2
        text = text[:half] + "\n[... middle of a very long transcript left out ...]\n" + text[-half:]
    return "\n".join(lines) + "\n\nTRANSCRIPT:\n" + text


def line_at(rows: list, at: str) -> int:
    """The event an action was said in, from the HH:MM:SS the notes writer gave (nearest line)."""
    try:
        h, m, sec = (int(x) for x in at.split(":"))
    except ValueError:
        return rows[-1]["id"]
    day = datetime.fromtimestamp(rows[0]["ts"])
    want = day.replace(hour=h, minute=m, second=sec).timestamp()
    if want < rows[0]["ts"] - 43200:     # the conversation ran past midnight
        want += 86400
    return min(rows, key=lambda r: abs(r["ts"] - want))["id"]


def _backend(system: str, model: str):
    return default_backend(model, system=system, out=NotesResult, timeout=NOTES_TIMEOUT_S)


class Conversations:
    def __init__(self, store: Store, backend_factory=_backend, speakers: Speakers | None = None,
                 segmenter: Segmenter | None = None):
        self.store = store
        self.backend_factory = backend_factory
        self.speakers = speakers or Speakers(store)
        self.segmenter = segmenter or Segmenter(store)

    def quiet_s(self) -> float:
        return int(settings.get(self.store, "notes_quiet_minutes")) * 60

    # --- splitting speech into conversations ---------------------------------------------

    def assign(self) -> int:
        """Put every new event into the conversation it continues, or start a new one."""
        q = self.quiet_s()
        rows = self.store.query(
            """select id, thread_id, ts, received_at from events where conversation_id is null and dup_of is null
               order by ts, id limit 5000""")
        s = self.store
        with s._lock, s.conn:
            for r in rows:
                stream = stream_of(r["thread_id"])
                c = s.conn.execute(
                    """select * from conversations where stream=? and start_ts - ? <= ? and end_ts + ? >= ?
                       order by max(start_ts - ?, ? - end_ts, 0) limit 1""",
                    (stream, q, r["ts"], q, r["ts"], r["ts"], r["ts"])).fetchone()
                if c is None:
                    cid = s.conn.execute(
                        """insert into conversations(stream, start_ts, end_ts, last_received, created_at)
                           values(?,?,?,?,?)""", (stream, r["ts"], r["ts"], r["received_at"], time.time())).lastrowid
                else:
                    cid = c["id"]
                    state = c["state"]
                    # it wasn't over after all: wait for quiet again (unless it ended because the subject changed)
                    if state in ("short", "queued", "noted") and c["closed_by"] != "topic":
                        state = "open"
                    s.conn.execute(
                        """update conversations set start_ts=min(start_ts,?), end_ts=max(end_ts,?),
                           last_received=max(last_received,?), state=?,
                           closed_at=case when ?='open' then null else closed_at end,
                           stale=case when state in ('noted','failed','writing') then 1 else stale end where id=?""",
                        (r["ts"], r["ts"], r["received_at"], state, state, cid))
                s.conn.execute("update events set conversation_id=? where id=?", (cid, r["id"]))
        return len(rows)

    def split_by_subject(self, now: float) -> int:
        """While talk goes on, cut a conversation where the subject changed (see segmenting.py). Message
        threads aren't cut: their quiet gaps already separate one exchange from the next."""
        made = 0
        for c in self.store.query("select * from conversations where state='open'"):
            if spoken(c["stream"]) and self.segmenter.due(c, now):
                made += len(self.segmenter.check(c["id"], now))
        return made

    def close_quiet(self, now: float) -> int:
        """Conversations nobody has added to for the quiet window, or cut off by a change of
        subject, are over: queue their notes."""
        q = self.quiet_s()
        min_words = int(settings.get(self.store, "notes_min_words"))
        quiet = "state='open' and end_ts <= ? and last_received <= ?"
        for c in self.store.query(f"select * from conversations where {quiet}", (now - q, now - q)):
            if spoken(c["stream"]) and self.segmenter.due(c, now, final=True):   # the last stretch may hold a change of subject too
                self.segmenter.check(c["id"], now, final=True)
        self.store.execute(f"update conversations set state='closing', closed_at=? where {quiet}", (now, now - q, now - q))
        closed = 0
        for c in self.store.query("""select id, stream, notes_id, coalesce(noted_upto, 0) upto from conversations
                                     where state='closing'"""):
            texts = self.store.query("""select text from events where conversation_id=? and dup_of is null and id > ?
                                        and coalesce(skip,'') != 'to_agent'""", (c["id"], c["upto"]))
            n = sum(words(t["text"]) for t in texts)
            # the word floor keeps stray mic fragments out; every typed message was meant
            if n >= (min_words if spoken(c["stream"]) else 1):
                state = "queued"
            else:  # too little to write notes on, or too little new since the notes were written
                state = "noted" if c["notes_id"] else "short"
            self.store.execute("update conversations set state=? where id=? and state='closing'", (state, c["id"]))
            closed += 1
        return closed

    # --- notes ---------------------------------------------------------------------------

    def transcript(self, cid: int) -> list:
        return self.store.query("""select id, thread_id, thread_name, source, speaker, text, ts, skip, meta, speaker_cluster from events
                                   where conversation_id=? and dup_of is null order by ts, id""", (cid,))

    def write_next(self, now: float) -> int | None:
        c = next(iter(self.store.query(
            """select * from conversations where state='queued' and coalesce(next_try, 0) <= ?
               order by end_ts limit 1""", (now,))), None)
        if c is None:
            return None
        self.write(c["id"], now)
        return c["id"]

    def write(self, cid: int, now: float | None = None) -> bool:
        s = self.store
        c = s.query("select * from conversations where id=?", (cid,))[0]
        rows = self.transcript(cid)
        if not rows:
            s.execute("update conversations set state='short' where id=?", (cid,))
            return False
        s.execute("update conversations set state='writing' where id=?", (cid,))
        voices = None
        if self.speakers.applies(rows):  # who said what, before the notes are written
            self.speakers.label(cid, rows, now)
            rows = self.transcript(cid)
            voices = self.speakers.labels(cid) or None
        prev = next(iter(s.query(
            """select c.end_ts, n.title, n.summary from conversations c join conversation_notes n on n.id=c.notes_id
               where c.stream=? and c.end_ts < ? and c.end_ts >= ? order by c.end_ts desc limit 1""",
            (c["stream"], c["start_ts"], c["start_ts"] - PREVIOUS_WITHIN_S))), None)
        cont = next(iter(s.query(
            """select c.start_ts, coalesce(n.title, c.title) title, coalesce(n.summary, '') summary from conversations c
               left join conversation_notes n on n.id=c.notes_id where c.id=?""", (c["continues_id"] or -1,))), None)
        prompt = s.prompt("notes")
        model = settings.get(s, "notes_model")
        backend = self.backend_factory(FRAME + (prompt["body"] if prompt else DEFAULT_NOTES_PROMPT), model)
        # what is already on his list: this conversation's actions, and anything opened lately from any
        # thread or microphone (the same plan often turns up in a room and in a text)
        logged = [f"[T{r['id']}] {r['s']} ({r['action']}; owner: {r['owner']}; {r['area'] or 'no area'})" for r in s.query(
            """select t.id, t.action, t.owner, t.area, coalesce(t.action_summary, t.title) s from tasks t join detections d on d.id=t.detection_id
               join events e on e.id=d.event_id where e.conversation_id=?
                 or (t.status='open' and t.created_at >= ?) order by t.id desc limit ?""",
            (cid, (now or time.time()) - RECENT_ACTIONS_S, MAX_LOGGED))][::-1]
        earlier = [] if spoken(c["stream"]) else list(reversed(s.query(
            """select speaker, text, ts from events where thread_id=? and dup_of is null and ts < ? and ts >= ?
               order by ts desc, id desc limit ?""",
            (rows[0]["thread_id"], rows[0]["ts"], rows[0]["ts"] - EARLIER_MESSAGES_S, EARLIER_MESSAGES))))
        user = build_notes_input(c["stream"], rows[-1]["thread_name"], rows, dict(prev) if prev else None, voices,
                                 dict(cont) if cont else None, catalog.prompt_block(s), logged, earlier)
        try:
            res = backend.classify(user)
            err, out = res.error, res.result
        except Exception as e:  # any backend crash is a recorded, retry-limited failure
            res, err, out = None, f"{type(e).__name__}: {e}", None
        newest = max(r["id"] for r in rows)
        with s._lock, s.conn:
            # words that arrived while this was being written make the new notes stale straight away
            later = s.conn.execute("select count(*) from events where conversation_id=? and dup_of is null and id > ?",
                                   (cid, newest)).fetchone()[0]
            if out is not None:
                nid = s.conn.execute(
                    """insert into conversation_notes(conversation_id, prompt_id, model, created_at, title, kind, summary,
                       notes, highlights, people, latency_ms, input_tokens, output_tokens) values(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (cid, prompt["id"] if prompt else None, backend.model, time.time(), out.title, out.kind, out.summary,
                     out.notes, json.dumps([h.model_dump() for h in out.highlights]), json.dumps(out.people),
                     res.latency_ms, res.usage.get("input_tokens"), res.usage.get("output_tokens"))).lastrowid
                s.conn.execute("""update conversations set state='noted', notes_id=?, noted_upto=?, stale=?, attempts=0,
                                  next_try=null, error=null where id=?""", (nid, newest, 1 if later else 0, cid))
                log.info("notes for conversation %s: %s", cid, out.title)
            else:
                attempts = c["attempts"] + 1
                s.conn.execute("update conversations set state=?, attempts=?, next_try=?, error=? where id=?",
                               ("failed" if attempts >= MAX_ATTEMPTS else "queued", attempts,
                                (now or time.time()) + RETRY_AFTER_S * attempts, err, cid))
                log.warning("notes for conversation %s failed (attempt %s): %s", cid, attempts, err)
                return False
        if out.kind not in ("media", "dictation", "noise") and out.actions:
            found = [(line_at(rows, a.at), a) for a in out.actions]
            s.add_conversation_actions(cid, rows[-1]["thread_id"], backend.model, found, now or time.time())
            log.info("conversation %s: %d actions", cid, len(found))
        return True

    def rewrite(self, cid: int) -> bool:
        """Jack asked for fresh notes (new prompt, or words arrived late)."""
        with self.store._lock, self.store.conn:
            n = self.store.conn.execute(
                """update conversations set state='queued', attempts=0, next_try=null, error=null
                   where id=? and state in ('noted','failed','short')""", (cid,)).rowcount
        return n > 0

    def tick(self, now: float | None = None) -> None:
        now = now or time.time()
        self.assign()
        self.split_by_subject(now)
        self.close_quiet(now)
        self.write_next(now)
        self.speakers.sweep(now, self.quiet_s())

    def follow_speakers(self, now: float) -> None:
        """Keep up with who is talking in the conversations still going on."""
        going = self.store.query("select id, stream, state from conversations where state in ('open','closing','queued','writing')")
        self.speakers.forget_live({c["id"] for c in going})
        for c in going:
            if c["state"] == "open" and spoken(c["stream"]):
                self.speakers.follow(c["id"], self.transcript(c["id"]), now)

    # --- reading ---------------------------------------------------------------------------

    def _notes(self, r) -> dict:
        d = dict(r)
        d["highlights"], d["people"] = json.loads(d["highlights"]), json.loads(d["people"])
        d["grade"] = self.store.grade("notes", d["id"])
        return d

    def _link(self, cid: int | None) -> dict | None:
        r = self.store.query("""select c.id, c.start_ts, coalesce(n.title, c.title) title from conversations c
                                left join conversation_notes n on n.id=c.notes_id where c.id=?""", (cid or -1,))
        return dict(r[0]) if r else None

    def _label(self, c) -> str:
        if c["stream"] == "room":
            return "Room"
        if c["stream"] == "phone_room":
            return "iPhone, away from the Mac"
        r = self.store.query("select thread_name from events where conversation_id=? limit 1", (c["id"],))
        return (r[0]["thread_name"] if r else None) or "Call"

    def _words(self, cid: int) -> dict:
        """All words said, and how many of them were dictated to an AI app, and to which."""
        texts = self.store.query("select text, skip, meta from events where conversation_id=? and dup_of is null", (cid,))
        told = [t for t in texts if t["skip"] == "to_agent"]
        return {"words": sum(words(t["text"]) for t in texts), "dictated_words": sum(words(t["text"]) for t in told),
                "dictated_to": list(dict.fromkeys(app_name(spoken_to(t)) for t in told))}

    def list(self, limit: int = 100) -> list[dict]:
        q = self.quiet_s()
        out = []
        for c in self.store.query(f"select * from conversations where {SPOKEN_SQL} order by start_ts desc limit ?", (limit,)):
            d = dict(c)
            d |= self._words(c["id"])
            d["label"] = self._label(c)
            d["closes_at"] = max(c["end_ts"], c["last_received"]) + q if c["state"] == "open" else None
            n = self.store.query("select * from conversation_notes where id=?", (c["notes_id"],)) if c["notes_id"] else []
            d["notes"] = self._notes(n[0]) if n else None
            d["continues"] = self._link(c["continues_id"])
            d["n_actions"] = self.store.query(
                """select count(*) from tasks t join detections dt on dt.id=t.detection_id join events e on e.id=dt.event_id
                   where e.conversation_id=?""", (c["id"],))[0][0]
            out.append(d)
        return out

    def _line(self, r, voices: dict, live: dict[int, str]) -> dict:
        cluster = r["speaker_cluster"] or live.get(r["id"])
        return {"id": r["id"], "ts": r["ts"], "text": r["text"], "cluster": cluster,
                "speaker": voices[cluster]["label"] if cluster in voices else r["speaker"],
                "to_agent": spoken_to(r).strip(" ()") or None}

    def lines(self, cid: int, after: int = 0) -> dict | None:
        """Transcript lines ingested after event `after` (the `last_id` of the previous call), for following a
        conversation as it goes. Same line shape as detail()["transcript"]; sort by ts when merging, since a
        phone can upload older words late."""
        c = self.store.query(f"select state from conversations where id=? and {SPOKEN_SQL}", (cid,))
        if not c:
            return None
        voices, live = self.speakers.view(cid, c[0]["state"])
        rows = self.store.query("""select id, thread_id, thread_name, source, speaker, text, ts, skip, meta, speaker_cluster
                                   from events where conversation_id=? and dup_of is null and id > ? order by id""", (cid, after))
        return {"state": c[0]["state"], "last_id": rows[-1]["id"] if rows else after,
                "lines": [self._line(r, voices, live) for r in rows]}

    def live(self) -> list[dict]:
        """Spoken conversations still being listened to ('live') or being written up ('notes'). One small query;
        polled every few seconds by the app header."""
        out = []
        for c in self.store.query(
                f"""select c.id, c.stream, c.state, c.start_ts, c.end_ts, coalesce(n.title, c.title) title
                    from conversations c left join conversation_notes n on n.id=c.notes_id
                    where c.state in ('open','closing','queued','writing') and {SPOKEN_SQL.replace('stream', 'c.stream')}
                    order by c.start_ts desc"""):
            out.append({"id": c["id"], "stream": c["stream"], "state": "live" if c["state"] == "open" else "notes",
                        "title": c["title"] or None, "started": c["start_ts"], "length_s": c["end_ts"] - c["start_ts"]})
        return out

    def detail(self, cid: int) -> dict | None:
        c = self.store.query(f"select * from conversations where id=? and {SPOKEN_SQL}", (cid,))
        if not c:
            return None
        d = dict(c[0])
        d["label"] = self._label(c[0])
        d |= self._words(cid)
        d["continues"] = self._link(c[0]["continues_id"])
        d["continued_by"] = [self._link(r["id"]) for r in self.store.query(
            "select id from conversations where continues_id=? order by start_ts", (cid,))]
        voices, live = self.speakers.view(cid, d["state"])
        d["speakers"] = sorted(voices.values(), key=lambda v: v["label"])
        d["transcript"] = [self._line(r, voices, live) for r in self.transcript(cid)]
        d["versions"] = [self._notes(n) for n in self.store.query(
            "select * from conversation_notes where conversation_id=? order by id desc", (cid,))]
        d["actions"] = [dict(r) for r in self.store.query(
            """select t.id, t.title, t.action, t.action_summary, t.status, t.rating from tasks t
               join detections dt on dt.id=t.detection_id join events e on e.id=dt.event_id
               where e.conversation_id=? order by t.created_at""", (cid,))]
        d["topics"] = [dict(r) for r in self.store.query(
            """select distinct tp.id, tp.title, tp.state, tp.status from topics tp join topic_events te on te.topic_id=tp.id
               join events e on e.id=te.event_id where e.conversation_id=?""", (cid,))]
        return d


class ConversationLoop(threading.Thread):
    def __init__(self, conversations: Conversations, health: dict, interval: float = 15.0):
        super().__init__(daemon=True, name="conversations")
        self.c, self.health, self.interval = conversations, health, interval
        self.stop = threading.Event()

    def _assign_often(self):
        # a tick can spend minutes writing notes; new words still join their conversation within seconds
        while not self.stop.wait(ASSIGN_EVERY_S):
            try:
                self.c.assign()
            except Exception:
                log.exception("assigning new words failed")

    def _follow_speakers(self):
        # on its own thread: telling voices apart takes seconds, and must not hold up new words or notes
        while not self.stop.wait(self.interval):
            try:
                self.c.follow_speakers(time.time())
            except Exception:
                log.exception("following speakers failed")

    def run(self):
        threading.Thread(target=self._assign_often, daemon=True, name="conversations-assign").start()
        threading.Thread(target=self._follow_speakers, daemon=True, name="conversations-speakers").start()
        while not self.stop.is_set():
            try:
                self.c.tick()
                self.health["conversations"] = {"ok": True, "last_tick": time.time()}
            except Exception as e:
                self.health["conversations"] = {"ok": False, "error": f"{type(e).__name__}: {e}", "at": time.time()}
                log.exception("conversation tick failed")
            self.stop.wait(self.interval)
