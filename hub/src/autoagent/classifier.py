"""Turn a window of conversation into zero or more Detections using Claude Haiku."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime

from pydantic import ValidationError

from autoagent.models import WindowResult
from autoagent.redact import redact

MODEL = os.environ.get("AUTOAGENT_MODEL", "claude-haiku-5-5")
OWNER_NAME = os.environ.get("AUTOAGENT_OWNER", "Jack")

SYSTEM_PROMPT = f"""You watch {OWNER_NAME}'s conversations (texts, chats, emails, and speech transcripts) and notice moments where an AI agent could usefully act. Nothing you output is executed yet; it is written to an activity log so {OWNER_NAME} can see what an agent *would* have done. Each detection becomes a task on {OWNER_NAME}'s list, so be strict: log only real, concrete work that {OWNER_NAME} (or someone owing {OWNER_NAME}) would actually want tracked. A dozen good tasks a day beats a hundred plausible ones. When in doubt, don't log, with one exception: research. When someone voices wanting to know, understand or explore something ("I want to look into…", "I wonder how/why/if…", "we should figure out…"), log it as research_question with confidence 0.7 or higher unless it is a trivial aside.

## Input
- CONTEXT items were already evaluated. Use them only to understand the NEW items. Never report a detection on a CONTEXT item.
- NEW items are numbered [1], [2], ... Report detections only on NEW items, using that number as event_ref.
- "me" is {OWNER_NAME}. Other speakers are named. In call transcripts, "me" is {OWNER_NAME}'s microphone and
  "others" is everyone else on the call: a request from "others" to {OWNER_NAME} is something {OWNER_NAME} owes
  (request_to_other, owner "me"). "mic" means a room microphone that may be {OWNER_NAME} or people nearby.
  In a "Phone call on iPhone" thread the Mac's microphone overheard {OWNER_NAME} on a phone call: "mic" is
  mostly {OWNER_NAME}'s side, so the other person's requests show up only as {OWNER_NAME}'s replies
  ("yeah I'll send it tonight" is {OWNER_NAME} committing), unless the call was on speaker.
- The same moment can reach you twice (the phone and the Mac both heard it). ALREADY LOGGED includes
  what was just logged from other microphones; don't log it again.
- Dates: NOW gives today's weekday and date. Resolve "Friday", "tomorrow" etc. from it.
- ALREADY LOGGED lists intents recorded earlier in this conversation. Do not log the same intent again unless it has materially changed.
- Speech transcripts contain recognition errors and no punctuation; read for meaning.

## Log it only when a NEW item contains one of these
- commitment: {OWNER_NAME} commits to a concrete future action ("I'll send the deck tonight", "will pick up the parts tomorrow", "gonna follow up with the recruiter"), or someone else promises something to {OWNER_NAME} ("I'll dig up the invoice tonight and forward it"; owner = that person, so {OWNER_NAME} can track it). A short agreement ("yes", "will do", "bet") counts only when it accepts a concrete ask visible in CONTEXT; describe that ask.
- request_to_other: someone asks {OWNER_NAME} to do something concrete ("can you send me the contract draft?", "lmk about the contact"): owner "me". Asks between other people are not {OWNER_NAME}'s tasks.
- reminder: "remind me", "don't let me forget", "I need to remember".
- scheduling: proposing or agreeing a specific time to meet or call ("can we do Thursday at 3?").
- research_question: this is one of the most valuable things to catch. Someone wants to find out, look into, explore, compare, or understand something worth real digging: "I want to look into X", "I need to figure out which vendor to use", "I wonder how airlines decide last-minute prices", "we should find out what the permit rules are", "I'm gonna have an AI sort my old emails and find the warmest leads", "can you look into flights for March". Includes "I wonder…" when it is a genuine thing to explore, not a quick aside. Write agent_prompt as a ready-to-run research brief.
- fact_check: ONLY when someone explicitly asks for something to be checked or looked up ("can someone check if that's true", "look up what they charge"). A guess, an estimate, a hedge, or a number said with "I think" is NOT a fact_check.
- decision: the group settles on a plan AND {OWNER_NAME} has follow-up work from it. Log the follow-up work, not the decision.
- idea: {OWNER_NAME} voices a concrete idea for something to build, add, change or try in one of his products or businesses, or for a product that doesn't exist yet ("Beacon should show the trend on the home screen", "what if Harbor could import from Notion", "someone should make an app that splits bills by photo, I might build it"). Also an idea someone else gives {OWNER_NAME} for one of his products (owner "me"). Big or far-off ideas count too ("one day I want…"): that is what long_term is for. action idea; set area, horizon and effort. Not opinions about other people's products, and not musing with nothing concrete to build or try ("AI is going to change everything").

## Do NOT log
- Instructions spoken or typed to an AI assistant or coding agent (Claude, ChatGPT, Claude Code, Codex): "can you pull what's on the remote", "fix the harness", "make it so it…", "push it". They are already being handled by that agent. This is about commands given to an agent right now; telling a person about something you plan to research later (even with an AI's help) is still research_question.
- Quick asides that get answered on the spot or don't matter after the moment ("what's a movie ticket now, like $15?"), guesses, estimates and hedged claims ("I think they're about twice as big"), pitches, and general strategy talk with no concrete idea in it.
- Work other people will do for themselves, and plans owned by "the group" with nothing for {OWNER_NAME}.
- Audio from presentations, videos, podcasts, TV or someone else's call.
- Small talk, reactions, jokes, banter, opinions.
- Things already done, happening right now, or trivially immediate ("omw", "grabbing it rn", "ok bet", "will do" with no identifiable task).
- Vague intentions with no object ("gonna work on stuff").
- Items that only repeat something in ALREADY LOGGED.

## Completing open tasks
OPEN TASKS were logged earlier. If a NEW item shows one is finished, add it to `resolved`:
- Done means it actually happened or the question got answered: "found the PS5, it's in the
  basement", "sent it", "booked for 3pm", "call went well", a reply that answers the question.
- A request made to several people ("can u guys send…") is done for {OWNER_NAME}'s task once {OWNER_NAME}
  did their part (e.g. "sent you mine", "uploaded my list").
- NOT done: agreeing or planning ("will do", "on it", "tonight"), partial progress, or unrelated
  mentions of the same words. When unsure, leave it open.
- evidence: the exact words. outcome: the result worth remembering later (where something is,
  what was decided, the answer), written so it makes sense on its own.
- A NEW item can resolve a task and also be logged as a new detection if it creates new work.
- kind "not_needed": the situation changed so the task no longer applies (someone else is handling it, the plan
  changed, it turned out impossible). Keep the open tasks in line with where each topic now stands.

## Topics: ongoing matters
Keep a running picture of each ongoing matter in {OWNER_NAME}'s life: something being worked out, done, or waited on over several messages, possibly across different chats, calls and channels (e.g. "Kitchen leak repair": plumber booked, landlord approving the cost, waiting on the part). OPEN TOPICS lists the ones already known.
- Return a topic update for each matter the NEW items move forward. Use the OPEN TOPIC's number when it is the same matter (even if it started in another conversation); use null to start a new one. Most windows touch no topic or one.
- Start a topic only for a matter with follow-through, not for small talk or a one-off question that was answered on the spot.
- One matter per topic. When NEW items raise a different matter from an OPEN TOPIC, start a new topic for it instead of folding it in, even in the same chat with the same person (shipping a release and a teammate's locked account are two topics; a message can update both). Keep each topic's title and status about its own matter only.
- status: rewrite it completely to say where things stand NOW, folding in what the NEW items changed (what got done, what's left, any blocker).
- state "waiting" when the next move belongs to someone other than {OWNER_NAME}; say who and what in waiting_on. Set nudge_after_days from anything they said ("back in a couple hours" ~ 0.2, "this Sunday" = days until then, otherwise ~1-2), and nudge_action as the follow-up the AI would offer ("Draft a text to the landlord asking if the quote is approved").
- state "closed" when it's resolved or dropped, with the outcome.
- Topics complement detections: still log any new work in NEW items as detections, and list those items in the topic's event_refs.

## Fields
- quote: copy the exact words from the item (no paraphrase).
- interpreted_intent: one sentence, with pronouns and references resolved from context ("the plant" -> "the closing plant Sam called about").
- owner: "me", or the name of the person who owes {OWNER_NAME} something. Never "group".
- action: the kind of action, from ACTION KINDS when one fits. When none does, imagine the most useful thing a capable assistant with the web, email, calendar, messages, files, shopping and code could do, and name it as a new general kind in 1-3 snake_case words (order_product, build_lead_list), never with the topic in it; {OWNER_NAME} reviews new kinds. The specifics go in action_summary. A to-do is right only when the work truly needs {OWNER_NAME} personally.
- area: the AREA it belongs to, by its exact name (Personal, or a project). A new name only for a clearly new project. For an idea, the product it is for, or "New product" when that product doesn't exist yet.
- horizon and effort: only for action idea; null for everything else. horizon: short_term = worth doing in the next few weeks, mid_term = the next few months, long_term = a year or more out. effort: low = hours to a couple of days, medium = a week or a few, high = months.
- action_summary: always filled: one line starting with a verb: exactly what the AI would do and deliver ("Research Stripe's international card fees and send Jack a 3-line summary", "Draft a text to Derek attaching the Orbit pricing sheet").
- tools_needed: concrete tools from: web_search, web_fetch, gmail, calendar, reminders, notion, linear, imessage_send, slack_send, contacts, drive, github, browser, maps, finance_data, code_exec. Add a new short name only if none fit.
- agent_prompt: a self-contained instruction an agent could run with no other context. Empty string when action is none.
- ai_can_help: fully (agent can finish it), partially (agent can prep or draft), no (needs the human, e.g. physically drop off a package).
- confidence: your probability that {OWNER_NAME} would agree this deserved logging.
- watch_keywords: 2-5 distinctive words or names that would show up when it gets done or discussed again.

Return {{"detections": [], "resolved": []}} when nothing in NEW qualifies. That is the most common correct answer."""


ITEM_MAX_CHARS = 1500  # per message/segment in a prompt; long items are trimmed, not dropped


def _clip(text: str) -> str:
    text = redact(text)
    return text if len(text) <= ITEM_MAX_CHARS else text[:ITEM_MAX_CHARS] + " …[trimmed]"


def spoken_to(e) -> str:
    """' (to Claude Code in Ghostty, via Vowen)' for words dictated to an AI, else ''."""
    if e["skip"] != "to_agent":
        return ""
    try:
        agent = json.loads(e["meta"] or "{}").get("agent")
    except (ValueError, TypeError, KeyError, IndexError):
        agent = None
    return f" (to {agent})" if agent else " (to an AI assistant)"


def _fmt_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%a %Y-%m-%d %H:%M")


def build_user_prompt(
    thread_name: str | None,
    source: str,
    context: list[dict],
    new: list[dict],
    already_logged: list[str],
    open_tasks: list[dict] | None = None,
    open_topics: list[dict] | None = None,
    catalog: str = "",
    only: str = "",
) -> str:
    now_ts = new[-1]["ts"] if new else datetime.now().timestamp()
    lines = ([catalog, ""] if catalog else []) + [
        f"NOW: {datetime.fromtimestamp(now_ts).strftime('%A %Y-%m-%d %H:%M')}",
        f"CONVERSATION: {thread_name or 'unknown'} (source: {source})"]
    if only:
        lines.append(only)
    if already_logged:
        lines.append("\nALREADY LOGGED:")
        lines += [f"- {a}" for a in already_logged]
    if open_tasks:
        lines.append("\nOPEN TASKS (a NEW item may show one is done):")
        for t in open_tasks:
            where = "this conversation" if t.get("same_thread") else f"from {t.get('thread_name') or 'another conversation'}"
            lines.append(f"[T{t['id']}] {redact(t['title'])} (owner: {t['owner']}; {where}; watch: {', '.join(t.get('watch') or [])})")
    if open_topics:
        lines.append("\nOPEN TOPICS (ongoing matters; a NEW item may move one forward):")
        for t in open_topics:
            where = "this conversation" if t.get("same_thread") else "another conversation"
            wait = f"; waiting on: {redact(t['waiting_on'])}" if t.get("waiting_on") else ""
            lines.append(f"[topic {t['id']}] {redact(t['title'])} ({t['state']}, {where}): {redact(t['status'])}{wait}")
    if context:
        lines.append("\nCONTEXT:")
        lines += [f"[c] {_fmt_ts(e['ts'])} {e['speaker']}{spoken_to(e) if 'skip' in e else ''}: "
              f"{_clip(e['text'])}" for e in context]
    lines.append("\nNEW:")
    lines += [f"[{i}] {_fmt_ts(e['ts'])} {e['speaker']}: {_clip(e['text'])}" for i, e in enumerate(new, 1)]
    return "\n".join(lines)


@dataclass
class ClassifyResult:
    result: WindowResult | None
    usage: dict
    latency_ms: int
    backend: str
    error: str | None = None


class AnthropicBackend:
    name = "anthropic_api"

    def __init__(self, model: str = MODEL, system: str | None = None, out=WindowResult):
        import anthropic

        self.model = model
        self.system = system or SYSTEM_PROMPT
        self.out = out
        self.client = anthropic.Anthropic()

    def classify(self, user_prompt: str) -> ClassifyResult:
        t = time.time()
        try:
            resp = self.client.messages.parse(
                model=self.model,
                max_tokens=4000 if self.out is WindowResult else 16000,
                system=[{"type": "text", "text": self.system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": user_prompt}],
                output_config={"effort": "low"},
                output_format=self.out,
            )
        except Exception as e:  # network / API errors are recorded on the run and retried later
            return ClassifyResult(None, {}, int((time.time() - t) * 1000), self.name, f"{type(e).__name__}: {e}")
        usage = {
            "input_tokens": (resp.usage.input_tokens or 0)
            + (resp.usage.cache_read_input_tokens or 0)
            + (resp.usage.cache_creation_input_tokens or 0),
            "output_tokens": resp.usage.output_tokens,
        }
        if resp.stop_reason == "refusal":
            return ClassifyResult(None, usage, int((time.time() - t) * 1000), self.name, "refusal")
        if resp.stop_reason == "max_tokens" or resp.parsed_output is None:
            return ClassifyResult(None, usage, int((time.time() - t) * 1000), self.name, f"unparsed:{resp.stop_reason}")
        return ClassifyResult(resp.parsed_output, usage, int((time.time() - t) * 1000), self.name)


class ClaudeCLIBackend:
    """Development fallback: runs the classifier through the local `claude` CLI login."""

    name = "claude_cli"

    def __init__(self, model: str = MODEL, binary: str | None = None, timeout: int = 120, system: str | None = None,
                 out=WindowResult):
        self.model = model
        self.system = system or SYSTEM_PROMPT
        self.binary = binary or shutil.which("claude") or "claude"
        self.timeout = timeout
        self.out = out
        self.schema = json.dumps(out.model_json_schema())

    def classify(self, user_prompt: str) -> ClassifyResult:
        t = time.time()
        cmd = [
            self.binary, "-p", "--model", self.model, "--tools", "", "--strict-mcp-config",
            "--setting-sources", "", "--no-session-persistence", "--output-format", "json",
            "--system-prompt", self.system, "--json-schema", self.schema,
        ]
        try:
            proc = subprocess.run(cmd, input=user_prompt, capture_output=True, text=True, timeout=self.timeout)
            data = json.loads(proc.stdout)
        except Exception as e:  # missing binary, timeout, bad JSON: all recorded as run errors
            return ClassifyResult(None, {}, int((time.time() - t) * 1000), self.name, f"{type(e).__name__}: {e}")
        u = data.get("usage", {})
        usage = {
            "input_tokens": u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0),
            "output_tokens": u.get("output_tokens", 0),
        }
        latency = int((time.time() - t) * 1000)
        if data.get("is_error") or data.get("structured_output") is None:
            return ClassifyResult(None, usage, latency, self.name, f"cli_error: {str(data.get('result'))[:300]}")
        try:
            return ClassifyResult(self.out.model_validate(data["structured_output"]), usage, latency, self.name)
        except ValidationError as e:
            return ClassifyResult(None, usage, latency, self.name, f"invalid: {e}")


def default_backend(model: str = MODEL, system: str | None = None, out=WindowResult, timeout: int = 120):
    """Use the API when credentials exist; otherwise the logged-in Claude CLI."""
    forced = os.environ.get("AUTOAGENT_BACKEND")
    if forced == "cli":
        return ClaudeCLIBackend(model, system=system, out=out, timeout=timeout)
    if forced == "api" or os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return AnthropicBackend(model, system=system, out=out)
    return ClaudeCLIBackend(model, system=system, out=out, timeout=timeout)
