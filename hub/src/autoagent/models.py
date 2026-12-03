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

Action = Literal[
    "web_research",
    "fact_check",
    "add_todo",
    "set_reminder",
    "draft_message",
    "calendar_hold",
    "code_task",
    "summarize",
    "none",
]


class Detection(BaseModel):
    """One actionable intent the classifier found in a window of events."""

    event_ref: int = Field(description="The [n] number of the message/segment the intent is in")
    intent_type: IntentType
    owner: str = Field(description="'me', the other person's name, or 'group'")
    quote: str = Field(description="The exact words that carry the intent, copied from the input")
    interpreted_intent: str = Field(description="One sentence: what the person actually wants or committed to, with the context filled in")
    ai_can_help: Literal["fully", "partially", "no"]
    action: Action
    tools_needed: list[str] = Field(description="Tools an agent would need, e.g. web_search, gmail, calendar, imessage_send, notion, github, browser")
    agent_prompt: str = Field(description="The self-contained prompt you would hand an agent to do it; empty if action is none")
    urgency: Literal["now", "today", "this_week", "someday"]
    confidence: float = Field(ge=0, le=1)


class WindowResult(BaseModel):
    detections: list[Detection] = Field(description="Empty when nothing in the NEW items is actionable")
