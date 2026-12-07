"""Consent checked in code (agent audit G12, PRD: "the approval check applies before send, publish or commit actions").

The coordinator's model may ASK for a decision (approve and send, approve, reject) or for paid work to start, but only the
owner's own latest message can authorise it. This module reads that message, and the Agent's previous reply, and says whether
the decision is authorised. The model's arguments, uploaded documents, web pages and records never count as consent.

Two ways to authorise:
- explicit: the owner's latest message says it ("approve and send the Greenfield invoice", "reject it", "start the plan").
- reply: a short yes or no ("yes", "go ahead", "no thanks") to the Agent's previous reply, when that reply asked about this
  kind of decision (it mentioned sending or approving, or it stated a price).

A message that also holds back ("not yet", "don't send", "wait") never authorises a send or a start.
"""
from __future__ import annotations

import re

_NEGATED = re.compile(r"\b(?:don'?t|do not|not yet|not now|never|wait|hold (?:on|off|it)|stop|no(?:pe)?,|cancel(?! the)|later)\b", re.I)
_SHORT_YES = re.compile(r"^\s*(?:yes|yeah|yep|yup|ok(?:ay)?|sure|fine|go ahead|go for it|do it|please do|confirm(?:ed)?|approved?|"
                        r"sounds good|perfect|great|correct|that'?s right|y)\b[\w\s,.!']{0,40}$", re.I)
_SHORT_NO = re.compile(r"^\s*(?:no|nope|nah|reject(?: it)?|decline(?: it)?|discard(?: it)?|bin it|delete it)\b[\w\s,.!']{0,40}$", re.I)
_SEND_WORDS = re.compile(r"\b(?:send|email|e-mail|dispatch|deliver)\b", re.I)
_APPROVE_WORDS = re.compile(r"\b(?:approve|approved|accept|ok it|sign off|confirm)\b", re.I)
_KEEP_WORDS = re.compile(r"\b(?:without sending|don'?t send|do not send|not send|keep it|save it|just approve|approve only)\b", re.I)
_REJECT_WORDS = re.compile(r"\b(?:reject|decline|discard|delete|bin|throw away|remove|cancel)\b", re.I)
_START_WORDS = re.compile(r"\b(?:start|begin|run|go ahead|proceed|do it|yes|confirm|book|buy|pay|spend|use (?:the )?credits)\b", re.I)
# What the Agent's previous reply asked about
_ASKED_SEND = re.compile(r"\b(?:send|email|approv|review|ready for (?:you|your)|waiting for your)\w*", re.I)
_ASKED_PRICE = re.compile(r"\b(?:credits?|costs?|price|£|\$|€|₦|charge|start)\b", re.I)


def _clean(text: str | None) -> str:
    return " ".join(str(text or "").split())


def decision(decision_kind: str, owner_text: str | None, previous_reply: str | None) -> tuple[bool, str]:
    """May the pending-item decision ``decision_kind`` be carried out on the strength of the owner's latest message?"""
    text, before = _clean(owner_text), _clean(previous_reply)
    asked = bool(_ASKED_SEND.search(before))
    if decision_kind == "reject":
        if _REJECT_WORDS.search(text) or (asked and _SHORT_NO.match(text)):
            return True, "the owner asked to reject it"
        return False, "The owner's latest message doesn't ask to reject this. Ask them first."
    if decision_kind == "approve_without_sending":
        if _KEEP_WORDS.search(text) or (_APPROVE_WORDS.search(text) and not _SEND_WORDS.search(text) and not _NEGATED.search(text.replace("without sending", ""))):
            return True, "the owner approved it without sending"
        if asked and _SHORT_YES.match(text) and not _NEGATED.search(text):
            return True, "the owner said yes to approving it"
        return False, "The owner's latest message doesn't approve this. Show it and ask whether to approve it."
    if decision_kind == "approve_and_send":
        if _NEGATED.search(text) or _KEEP_WORDS.search(text):
            return False, "The owner's latest message holds this back. Nothing was sent. Ask before sending."
        if _SEND_WORDS.search(text) and (_APPROVE_WORDS.search(text) or re.search(r"\b(?:send|email)\s+(?:it|this|that|them|the|my|our)\b", text, re.I)
                                         or _SHORT_YES.match(text)):
            return True, "the owner asked to send it"
        if asked and _SEND_WORDS.search(before) and _SHORT_YES.match(text):
            return True, "the owner said yes when asked whether to send it"
        return False, ("The owner's latest message doesn't clearly ask to send this. Nothing was sent. "
                       "Show the item and ask whether to send it now or approve it without sending.")
    return False, "Unknown decision."


def paid_start(owner_text: str | None, previous_reply: str | None) -> tuple[bool, str]:
    """May paid work start? Only after its price was stated in the Agent's previous reply, and the owner's latest message agrees."""
    text, before = _clean(owner_text), _clean(previous_reply)
    if not _ASKED_PRICE.search(before):
        return False, "The price hasn't been stated to the owner yet. Say the price first and ask."
    if _NEGATED.search(text):
        return False, "The owner's latest message holds this back. Nothing was started or charged."
    if _SHORT_YES.match(text) or _START_WORDS.search(text):
        return True, "the owner agreed after the price was stated"
    return False, "The owner hasn't agreed to the stated price in their latest message. Ask them."


def previous_reply(turns: list[dict] | None, history: list | None) -> str:
    """The Agent's last reply before the owner's latest message: the one the owner was answering."""
    for h in reversed(history or []):
        role = h.get("role") if isinstance(h, dict) else getattr(h, "role", None)
        if role == "assistant":
            return str((h.get("content") if isinstance(h, dict) else getattr(h, "content", "")) or "")
    for t in reversed(turns or []):
        if t.get("role") in ("agent", "assistant"):
            return str(t.get("text") or t.get("content") or "")
    return ""
