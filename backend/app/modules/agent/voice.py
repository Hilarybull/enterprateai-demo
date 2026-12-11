"""The Agent's voice (agent audit 05): answers worked out from the records are written up by Claude as a senior advisor would
write them, well organised and in clean English, ending with the next step the owner can take.

The facts come from the code, never from the model: the reply is checked in code before it is shown. Every figure in it must
be one of the figures it was given; a reply that adds or changes a number, drops a question the owner must answer, or claims
something was sent is thrown away and the original wording is used. Without an AI provider, or if it is slow or fails, the
original wording is used. So the voice can only improve how an answer reads, never what it says.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

VOICE_SECONDS = 20.0
MIN_CHARS = 140          # a one-line answer reads fine as it is

SYSTEM = """You write the replies of EnterprateAI's Agent: a senior business advisor talking with a small business owner in a \
chat. Each time you receive what the owner just said, the FACTS the system has already worked out from their records (and \
any work it has done), and ATTENTION: other things in their business that need them. Write the reply the owner will read.

Write as an excellent advisor would. Open with the answer or the outcome in the first sentence, then the detail that supports \
it, then what to do next. Use clean, natural UK English in complete sentences: warm, direct and confident, never stiff, \
never robotic, never a form. Explain briefly why something matters when that helps the owner decide. Translate system terms \
into business language; never show internal codes or field names.

The chat renders markdown. Use short paragraphs. Put the one or two figures or decisions that matter most in **bold**. Use a \
numbered list for steps in order and bullets for several separate points. Use a table only to compare several items on the \
same measures. Use a short ### heading only when a longer answer has distinct parts. Match the length to the substance: a \
simple fact in one or two sentences, an analysis in a well-structured reply of up to about 250 words.

Accuracy is absolute. Use only the figures, names, dates and statuses in FACTS and ATTENTION, written exactly as given; do \
not calculate, round or add any figure or fact. Say plainly when something is not done, is waiting for approval or needs the \
owner's answer, and keep every question FACTS ask the owner so they can answer it. Never say something was sent, saved, \
approved or charged unless FACTS say so.

Be proactive. End with one clear next step, offered as something you can do for them ("Shall I draft the reminders for your \
approval?"), taken from FACTS' next actions or, if those have none, the most urgent ATTENTION item. Mention an ATTENTION \
item only if it is urgent and is not already the subject, in one sentence.

Never use em or en dashes. Reply with the message only."""

_NUMBER = re.compile(r"(?<![\w.])[-−]?\d[\d,]*(?:\.\d+)?")
_CLAIMS = re.compile(r"\b(?:I(?:'ve| have)?\s+(?:sent|emailed|approved|paid|charged|submitted|published))\b", re.I)


def _numbers(text: str) -> set[float]:
    out = set()
    for raw in _NUMBER.findall(str(text or "")):
        try:
            out.add(round(float(raw.replace(",", "").replace("−", "-")), 2))
        except ValueError:
            continue
    return out


def checked(reply: str, sources: str, questions: list[str]) -> bool:
    """True when the reply only uses figures it was given, keeps the questions and claims nothing new."""
    if not reply or "<" in reply and re.search(r"</?[a-z_]+>", reply):
        return False
    known = _numbers(sources)
    for n in _numbers(reply):
        # small whole numbers count items and list steps ("two invoices", "1.", "3 tasks"); every other figure must be given
        if n in known or (n == int(n) and 0 <= n <= 12):
            continue
        return False
    if _CLAIMS.search(reply) and not _CLAIMS.search(sources):
        return False
    low = reply.lower()
    for q in questions:
        words = [w for w in re.findall(r"[a-z]{5,}", q.lower())][:4]
        if words and not any(w in low for w in words):
            return False
    return True


def _facts(out: dict) -> dict:
    plan = out.get("plan") or {}
    tasks = [{"handled_by": f"Agent {t.get('agent')}" if t.get("agent") else None, "work": t.get("title"), "status": t.get("status"),
              "result": t.get("message"), **({"figures": t["data"]} if t.get("data") else {})} for t in plan.get("tasks") or []]
    return {"answer_as_worked_out": out.get("message"), **({"work_done": tasks} if len(tasks) > 1 else {}),
            "next_actions": [a.get("label") for a in out.get("actions") or [] if a.get("label")][:4],
            **({"figures": out["risks"]} if out.get("risks") else {})}


def _questions(out: dict) -> list[str]:
    msgs = [str(out.get("message") or "")] + [str(t.get("message") or "") for t in (out.get("plan") or {}).get("tasks") or []
                                             if t.get("status") in ("needs_input", "needs_confirmation")]
    found = []
    for m in msgs:
        found += re.findall(r"[^.?!\n]*\?", m)
        found += [x for x in re.findall(r"I still need:([^.]+)", m)]
    return [q.strip() for q in found if q.strip()][:6]


async def _write(system: str, payload: dict, user_id: str | None) -> str:
    from app.core.config import get_settings
    from app.shared.llm import tool_chat
    from app.shared.llm.openai_client import ai_slot
    from app.shared.llm.usage import record_ai_usage
    s = get_settings()
    async with ai_slot():
        res = await tool_chat._claude_client().messages.create(
            model=s.agent_model, max_tokens=4000, system=system, output_config={"effort": "low"},
            messages=[{"role": "user", "content": json.dumps(payload, ensure_ascii=False, default=str)}])
    u = getattr(res, "usage", None)
    await record_ai_usage(user_id=user_id, feature="agent_voice", provider="claude", model=str(getattr(res, "model", s.agent_model)),
                          input_tokens=getattr(u, "input_tokens", 0), output_tokens=getattr(u, "output_tokens", 0), request_id=getattr(res, "id", None))
    if getattr(res, "stop_reason", "") in ("refusal", "max_tokens"):
        return ""
    return "\n\n".join(b.text.strip() for b in res.content if getattr(b, "type", "") == "text" and b.text.strip()).strip()


def available() -> bool:
    try:
        from app.shared.llm import tool_chat
        return "claude" in tool_chat.providers()
    except Exception:      # noqa: BLE001
        return False


async def polish(orch, user: dict, business_id: str, out: dict | None, owner_text: str, attention_items: list[dict] | None = None) -> dict | None:
    """The same answer, written up by Claude when that is possible and safe; otherwise exactly as it was."""
    if not isinstance(out, dict) or out.get("kind") != "answer" or out.get("voiced") or not available():
        return out
    message = str(out.get("message") or "")
    if len(message) < MIN_CHARS and not (out.get("plan") or {}).get("tasks", [None])[1:]:
        return out
    try:
        if attention_items is None:
            from app.modules.agent import attention
            attention_items = attention.for_model(await attention.for_owner(orch, user, business_id))
        data = await orch.rt.business.load(business_id) or {}
        business = (data.get("workspace_profile") or {}).get("company_name")
        facts = _facts(out)
        payload = {"business": business, "owner_said": str(owner_text or "")[:1500], "FACTS": facts, "ATTENTION": attention_items or []}
        reply = await asyncio.wait_for(_write(SYSTEM, payload, user.get("id")), VOICE_SECONDS)
    except Exception:      # noqa: BLE001 - the answer as it was
        logger.info("voice not applied for %s", business_id, exc_info=True)
        return out
    from app.modules.agent.chat_agent import _tidy
    reply = _tidy(reply)
    sources = json.dumps({"facts": facts, "attention": attention_items, "said": owner_text}, ensure_ascii=False, default=str)
    if not checked(reply, sources, _questions(out)):
        logger.info("voice reply for %s not used: it did not match the facts", business_id)
        return out
    return {**out, "message": reply, "voiced": True, "facts_message": message}
