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
]



class Detection(BaseModel):
    """One actionable intent the classifier found in a window of events."""

    event_ref: int = Field(description="The [n] number of the message/segment the intent is in")
    intent_type: IntentType
    owner: str = Field(description="'me', the other person's name, or 'group'")
    quote: str = Field(description="The exact words that carry the intent, copied from the input")
    interpreted_intent: str = Field(description="One sentence: what the person actually wants or committed to, with the context filled in")
    ai_can_help: Literal["fully", "partially", "no"]
    action: str = Field(description="Short snake_case name for the action an AI agent would take, any action you can "
                                    "imagine an agent doing (e.g. research, add_todo, draft_email, order_on_amazon, "
                                    "book_table, compare_prices, build_lead_list); 'none' only if nothing should happen")
    action_summary: str = Field(description="One line, starting with a verb: exactly what the AI would do, "
                                "e.g. 'Research Stripe's international card fees and send Jack a 3-line summary'")
    tools_needed: list[str] = Field(description="Tools an agent would need, e.g. web_search, gmail, calendar, imessage_send, notion, github, browser")
    agent_prompt: str = Field(description="The self-contained prompt you would hand an agent to do it; empty if action is none")
    urgency: Literal["now", "today", "this_week", "someday"]
    confidence: float = Field(ge=0, le=1)
    watch_keywords: list[str] = Field(
        default_factory=list,
        description="2-5 distinctive words or names likely to appear when this gets done or comes up again (e.g. ['PS5', 'Xbox'])")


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
