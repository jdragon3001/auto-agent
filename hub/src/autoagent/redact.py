"""Mask secrets in captured text before it is sent to a model or shown in prompts."""

from __future__ import annotations

import re

_PATTERNS: list[tuple[re.Pattern, str]] = [
    # "pw is X", "password: X", "password for gmail is X", "pin is 1234"
    (re.compile(r"(?i)\b(pw|pwd|password|passcode|passwd|pin)\b((?:\s+for\s+\S+)?\s*(?:is|:|=|-)?\s*)(\S+)"), r"\1\2[REDACTED]"),
    # one-time codes, keyword before or after: "code is 482913", "login code: 4821",
    # "482913 is your verification code", "Use 482913 to sign in"
    (re.compile(r"(?i)\b(code|otp|verification|2fa)\b([^0-9\n]{0,20})(\d[\d\- ]{2,8}\d)"), r"\1\2[CODE]"),
    (re.compile(r"(?i)\b\d{4,8}\b(?=\s+(?:is\s+)?(?:your|the)\b[^.\n]{0,40}\b(?:code|pin|passcode|otp)\b)"), "[CODE]"),
    (re.compile(r"(?i)\b(use|enter)\s+\d{4,8}\b(?=\s+(?:to|as|for))"), r"\1 [CODE]"),
    (re.compile(r"\bG-\d{6}\b"), "[CODE]"),
    # bank account / routing numbers
    (re.compile(r"(?i)\b(account|acct|routing|iban)\b([^0-9\n]{0,15})(\d[\d\- ]{5,20}\d)"), r"\1\2[NUMBER]"),
    # payment cards (13-19 digits, optional spaces/dashes)
    (re.compile(r"\b(?:\d[ -]?){12,18}\d\b"), "[NUMBER]"),
    # US SSN
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[SSN]"),
    # API keys / tokens that look like secrets
    (re.compile(r"\b(sk-[A-Za-z0-9_\-]{16,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AIza[0-9A-Za-z_\-]{30,}|xox[abp]-[A-Za-z0-9\-]{10,}|AKIA[0-9A-Z]{16})\b"), "[SECRET]"),
]


def redact(text: str) -> str:
    for pat, rep in _PATTERNS:
        text = pat.sub(rep, text)
    return text
