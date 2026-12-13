"""Shared data shapes: captured events and the classifier's detections."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Source = Literal[
    "imessage", "phone_mic", "mac_mic", "mac_typed", "slack", "gmail", "call_transcript", "manual"
]


class Event(BaseModel):
    """One unit of captured text: a message, a transcript segment, a typed paragraph."""

    source: Source
    external_id: str = Field(description="Stable id from the source, for dedupe")
    thread_id: str = Field(description="Conversation this belongs to; context is drawn from it")
    thread_name: str | None = None
    speaker: str = Field(description="'me', a person's name, or 'unknown'")
    text: str
    ts: float = Field(description="Unix seconds")
    meta: dict = Field(default_factory=dict)


IntentType = Literal[
    "research_question",
    "fact_check",
    "commitment",
    "reminder",
    "request_to_other",
    "curiosity",
    "decision",
    "scheduling",
    "idea",
]



class ActionFields(BaseModel):
    """What the AI would do about one moment, and why: shared by live detections and the actions
    pulled from a whole conversation once it is over."""

    intent_type: IntentType
    owner: str = Field(description="'me', the other person's name, or 'group'")
    quote: str = Field(description="The exact words that carry the intent, copied from the input")
    interpreted_intent: str = Field(description="One sentence: what the person actually wants or committed to, with the context filled in")
    ai_can_help: Literal["fully", "partially", "no"]
    action: str = Field(description="The kind of action, in snake_case: one from ACTION KINDS when it fits, otherwise "
                                    "a new general kind (it is proposed to Jack); 'none' only if nothing should happen")
    area: str = Field(default="", description="Which of AREAS this belongs to (Personal or a project), by its exact name; "
                                              "a new name only for a clearly new project")
    action_summary: str = Field(description="One line, starting with a verb: exactly what the AI would do, "
                                "e.g. 'Research Stripe's international card fees and send Jack a 3-line summary'")
    tools_needed: list[str] = Field(description="Tools an agent would need, e.g. web_search, gmail, calendar, imessage_send, notion, github, browser")
    agent_prompt: str = Field(description="The self-contained prompt you would hand an agent to do it; empty if action is none")
    urgency: Literal["now", "today", "this_week", "someday"]
    confidence: float = Field(ge=0, le=1)
    watch_keywords: list[str] = Field(
        default_factory=list,
        description="2-5 distinctive words or names likely to appear when this gets done or comes up again (e.g. ['PS5', 'Xbox'])")
    due: str = Field(default="", description="YYYY-MM-DD: the day to check back or deliver, for follow_up (and any action with a "
                                             "stated or clear deadline), resolved from the words relative to the day they were said; "
                                             "empty when no time was given")
    same_as: int | None = Field(default=None, description="The T-number of an item in ALREADY ON HIS LIST that this is the same "
                                                          "commitment as (same person and thing); null for a new one")
    horizon: Literal["short_term", "mid_term", "long_term"] | None = Field(
        default=None, description="Only when action is 'idea', else null. When acting on it makes sense: short_term = the next "
                                  "few weeks, mid_term = the next few months, long_term = a year or more out")
    effort: Literal["low", "medium", "high"] | None = Field(
        default=None, description="Only when action is 'idea', else null. Rough work to build or try it: low = hours to a "
                                  "couple of days, medium = a week or a few, high = months")


class Detection(ActionFields):
    """One actionable intent the classifier found in a window of events."""

    event_ref: int = Field(description="The [n] number of the message/segment the intent is in")


class Resolution(BaseModel):
    """An OPEN TASK that a NEW item shows is done, or no longer needed."""

    task_id: int = Field(description="The T-number of the open task")
    event_ref: int = Field(description="The [n] of the NEW item that completes it")
    evidence: str = Field(description="Exact words from that item showing it is done")
    outcome: str = Field(description="The result worth remembering, e.g. 'The PS5 was found (in the basement closet)'; for answered questions, the answer")
    kind: Literal["done", "not_needed"] = Field(
        default="done", description="not_needed = things changed so the task no longer applies (someone else took it on, plan changed)")


class TopicUpdate(BaseModel):
    """Where an ongoing matter stands now: a running thread of work across conversations and channels."""

    topic_id: int | None = Field(description="Number of the OPEN TOPIC this moves forward, or null to start a new topic")
    title: str = Field(description="Short name for the matter, e.g. \"Kitchen leak repair\"")
    status: str = Field(description="1-2 sentences: where things stand right now (not the history)")
    state: Literal["active", "waiting", "closed"] = Field(
        description="waiting = the next move is someone else's; closed = resolved or dropped")
    waiting_on: str = Field(default="", description="When waiting: who, and on what (\"Landlord: to approve the plumber's quote\")")
    nudge_after_days: float | None = Field(
        default=None, description="When waiting: how long until a follow-up makes sense (use any time they gave)")
    nudge_action: str = Field(default="", description="When waiting: the follow-up the AI would offer, starting with a verb")
    outcome: str = Field(default="", description="When closed: the result worth remembering")
    people: list[str] = Field(default_factory=list, description="People involved besides the owner")
    keywords: list[str] = Field(default_factory=list, description="2-6 distinctive words that signal this matter")
    event_refs: list[int] = Field(default_factory=list, description="The [n] NEW items that are about this matter")


class WindowResult(BaseModel):
    detections: list[Detection] = Field(description="Empty when nothing in the NEW items is actionable")
    topics: list[TopicUpdate] = Field(default_factory=list, description="Ongoing matters the NEW items move forward")
    resolved: list[Resolution] = Field(default_factory=list, description="Open tasks that NEW items complete. Usually empty")
