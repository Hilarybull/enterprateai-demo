"""Agent API (s19). Endpoint names follow the PRD's conceptual contracts.

Every route resolves the caller's authority inside the business first; a user
with no access gets 404 for that business, never data.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from functools import lru_cache
from typing import Any

from fastapi import Request, File, UploadFile, APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from app.modules.agent.reply_billing import shared_reply

from app.modules.agent import config as agent_config
from app.modules.agent import summary as summary_mod
from app.modules.agent.models import AgentRequest, new_id
from app.modules.agent.orchestrator import AccessDenied, Conflict, Orchestrator, Runtime
from app.modules.agent.tools import describe_tools
from app.modules.agent.workflows import INVENTORY, WORKFLOWS
from app.shared.auth.deps import get_current_user

logger = logging.getLogger(__name__)
router = APIRouter(tags=["agent"])


@lru_cache(maxsize=1)
def get_orchestrator() -> Orchestrator:
    from app.modules.agent.business import SupabaseBusiness
    from app.modules.agent.services import CreditMeter, LLMClassifier, ModuleStudio, ResendComms
    from app.modules.agent.store import SupabaseStore
    return Orchestrator(Runtime(store=SupabaseStore(), business=SupabaseBusiness(), comms=ResendComms(),
                                meter=CreditMeter(), classifier=LLMClassifier(), studio=ModuleStudio()))


def _known_id(*values: str) -> None:
    """Run and approval ids are UUIDs: anything else can't exist, so it's a 404, not a database error."""
    for value in values:
        try:
            uuid.UUID(str(value))
        except ValueError:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")


# Channels a signed-in user may use. "business_event" and "api" are reserved for trusted
# system and service actors (scheduler, integrations), which call the orchestrator
# directly rather than through this user-authenticated endpoint (s8).
USER_CHANNELS = {"text", "ui_action", "voice"}


def _conflict(e: Conflict) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": e.code, "message": e.message})


def _denied(e: Exception) -> HTTPException:
    msg = str(e) or "Not found."
    if "role" in msg or "plan" in msg:
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=msg)
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")


_AUDIT_TEXT = {
    "workflow_started": "Task started",
    "approval_requested": "Approval requested",
    "approval_granted": "Approved",
    "approval_rejected": "Declined",
    "approval_invalidated": "Earlier approval cancelled because the action changed",
    "approval_expired": "Approval expired",
    "input_provided": "Information provided",
    "tool_executed": "Action completed",
    "duplicate_prevented": "Duplicate action prevented",
    "guardrail_stop": "Paused",
    "workflow_retried": "Retried",
    "workflow_succeeded": "Completed",
    "workflow_failed": "Stopped",
    "workflow_cancelled": "Cancelled",
    "items_priced": "Items priced",
    "draft_edited": "Draft edited",
    "duplicate_request": "Repeated request recognised (no new task started)",
}
_TOOL_TEXT = {
    "create_customer_draft": "Customer record created", "create_quotation_draft": "Quotation draft prepared",
    "send_quotation": "Quotation sent", "record_quotation_acceptance": "Quotation acceptance confirmed",
    "create_contract_draft": "Contract draft prepared", "send_contract": "Contract sent",
    "record_contract_acceptance": "Contract marked as signed", "create_invoice_draft": "Invoice draft prepared",
    "send_invoice": "Invoice sent", "send_payment_reminder": "Payment reminder sent",
    "create_receipt": "Receipt created", "send_receipt": "Receipt sent",
}


_SPEND_TEXT = {
    "agent_classify": "Reading the enquiry", "agent_quote_draft": "Preparing the quotation", "agent_contract_draft": "Preparing the contract",
    "agent_invoice_draft": "Preparing the invoice", "agent_send": "Sending the document", "agent_reminder": "Sending the reminder",
    "agent_receipt": "Issuing the receipt", "agent_analyse": "Risk or scenario analysis", "rfq_response": "Replying to the marketplace request",
}


_PREPARED = {"receipt_send": "receipt", "payment_followup": "reminder", "enquiry_to_quote": "quotation", "quote_to_cash": "invoice"}


def _what_happened(run: dict) -> str | None:
    """A task that stopped and has since got further may still hold the text of the stop as its
    summary (tasks retried before that text was replaced on retry). It is never shown as what
    happened once the task has moved on."""
    text = run.get("summary")
    stale = isinstance(text, str) and any(m in text for m in ("stopped part-way", "Retry to carry on", "It's safe to retry", "have another go shortly"))
    if not stale or run.get("status") in ("failed", "cancelled"):
        return text
    state = run.get("state") or {}
    thing = _PREPARED.get(run.get("workflow_key"), "work")
    ref = state.get("receipt_number") or state.get("invoice_reference") or state.get("quote_reference") or ""
    named = f"{thing} {ref}".strip() if thing == "receipt" and state.get("receipt_number") else (f"{thing} for {ref}" if ref else f"the {thing}")
    if run.get("status") == "awaiting_approval":
        return f"Prepared {named} after a retry. Waiting for your approval."
    if run.get("status") == "succeeded":
        return f"Finished {named} after a retry."
    return "Picked up again after a retry and carrying on."


_DOING = {
    ("enquiry_to_quote", "classify"): "Reading the request…", ("enquiry_to_quote", "customer"): "Matching the customer…",
    ("enquiry_to_quote", "items"): "Pricing items…", ("enquiry_to_quote", "draft"): "Drafting the quotation…",
    ("enquiry_to_quote", "send"): "Sending the quotation…",
    ("new_invoice", "details"): "Matching the customer and pricing items…", ("new_invoice", "draft"): "Drafting the invoice…",
    ("new_invoice", "send"): "Getting the invoice ready to send…",
    ("new_contract", "details"): "Matching the customer…", ("new_contract", "draft"): "Drafting the contract…",
    ("new_contract", "send"): "Getting the contract ready to send…",
    ("receipt_send", "payment"): "Recording the payment…", ("receipt_send", "send"): "Preparing the receipt…",
    ("payment_followup", "check"): "Checking the invoice…", ("payment_followup", "send"): "Drafting the reminder…",
    ("quote_to_cash", "invoice_draft"): "Drafting the invoice…", ("quote_to_cash", "contract_draft"): "Drafting the contract…",
    ("new_proposal", "details"): "Matching the customer…", ("new_proposal", "draft"): "Drafting the proposal…", ("new_proposal", "send"): "Getting the proposal ready to send…",
    ("new_purchase_order", "details"): "Matching the supplier…", ("new_purchase_order", "draft"): "Drafting the purchase order…",
    ("new_purchase_order", "send"): "Getting the purchase order ready to send…",
    ("credit_note", "details"): "Checking the invoice…", ("credit_note", "draft"): "Drafting the credit note…", ("credit_note", "send"): "Getting the credit note ready to send…",
}


def _step_of(run: dict) -> dict | None:
    """Where the task is in its plan: "Step 2 of 5"."""
    wf = WORKFLOWS.get(run.get("workflow_key"))
    keys = [s.key for s in wf.steps] if wf else []
    if run.get("current_step") not in keys:
        return None
    at = keys.index(run["current_step"])
    title = wf.steps[at].title
    return {"index": at + 1, "total": len(keys), "title": title,
            # What the Agent is doing at this step, for the line shown while it works.
            "doing": _DOING.get((run["workflow_key"], run["current_step"])) or f"{title}…"}


def charges_of(run: dict) -> list[dict]:
    """What a task was charged, and for what: listed on the Credits page only, never with the task itself."""
    return [{"what": _SPEND_TEXT.get(c.get("feature"), "Agent work"), "credits": int(c.get("credits") or 0), "at": c.get("at")}
            for c in (run.get("state") or {}).get("credits") or []]


def credits_of(run: dict) -> int:
    return sum(c["credits"] for c in charges_of(run))


def _public_run(run: dict) -> dict:
    """User-facing view of a run. Internal working state is not exposed (s18.3)."""
    from app.shared.copy_rules import owner_copy
    out = _public_run_body(run, owner_copy)
    out["next_action"] = owner_copy(out.get("next_action"))
    return out


def run_label(run: dict) -> str:
    """The task named for what it is about (the owner, 28 Oct: two rows called just "Business Plan Draft", two "Receipt
    Sending"): the plan's subject, or the document's number and customer."""
    state = run.get("state") or {}
    title = str(run.get("title") or "Task")
    out = state.get("outcome") or {}
    plan = out.get("plan") if isinstance(out.get("plan"), dict) else {}
    answers = state.get("answers") or {}
    what = str(plan.get("title") or answers.get("description") or answers.get("idea") or "").strip()
    if what:
        what = re.sub(r"^business plan\s*(?:for|:)?\s*", "", what, flags=re.I).strip()
        return f"{title}: {what[:60]}" if what and what.lower() not in title.lower() else title
    ref = str(state.get("invoice_reference") or state.get("quote_reference") or state.get("receipt_number") or "").strip()
    who = str(state.get("customer_name") or answers.get("customer_name") or (state.get("rfq") or {}).get("company") or "").strip()
    if ref and who:
        return f"{title}, {ref} for {who}"
    if ref or who:
        return f"{title}, {ref}" if ref else f"{title} for {who}"
    return title


def _public_run_body(run: dict, no_dashes) -> dict:
    state = run.get("state") or {}
    return {
        "label": no_dashes(run_label(run)),
        **{k: run.get(k) for k in ("id", "business_id", "workflow_key", "workflow_version", "capability", "family", "title",
                                   "status", "substatus", "reason_code", "goal", "source_channel", "source_reference",
                                   "recommendation_id", "current_step", "summary", "next_action", "pending_question",
                                   "error", "created_at", "updated_at", "completed_at", "requester_id")},
        "summary": no_dashes(_what_happened(run)),      # the owner's rule: no em or en dashes in what they read
        "step": _step_of(run),
        "bucket": summary_mod.bucket_of(run),
        "retrying": run.get("status") == "failed" and summary_mod.bucket_of(run) == "active",      # the Agent is trying again itself
        "next_attempt_at": (lambda due: due.isoformat() if due else None)(get_orchestrator().next_attempt_at(run)),
        **({"question_title": summary_mod.question_title(run)["title"], "question_detail": summary_mod.question_title(run)["detail"]} if run.get("pending_question") else {}),
        "email_needed": state.get("email_needed") if run.get("reason_code") == "invalid_customer_destination" or (
            run.get("status") == "running" and any(f.get("key") == "customer_email" for f in (run.get("pending_question") or {}).get("fields") or [])) or (
            run.get("status") == "awaiting_approval" and state.get("email_needed")) else None,
        # The last change made to the draft while it waited: who, which version, and what changed.
        "last_edit": state.get("last_edit") if run.get("status") == "awaiting_approval" else None,
        "outcome": state.get("outcome") or {},
        **({"review":{"draft_id":state["draft"]["id"],"run_id":run["id"],"title":run_label(run),"open":True}}
           if (state.get("draft") or {}).get("status") == "pending" and (state.get("draft") or {}).get("id") else {}),
        # C2: a task that ended with nothing to do (refused, or no data to work from) is its own state, never "Completed".
        # P2.18: what an automatic task spent, said in Recently Completed ("… · 2 credits"); a task the owner asked for is priced up front.
        **({"credits_used": _auto_spent(run)} if _auto_spent(run) else {}),
        # Agent audit G7: a task skipped because the data it needs is missing is "not done: needs information", never "Completed"
        "needs_information": bool(run.get("status") == "succeeded" and (state.get("outcome") or {}).get("skipped")
                                  and (state.get("outcome") or {}).get("reason") in NEEDS_INFORMATION),
        "display_status": "nothing_to_do" if run.get("status") == "succeeded" and (state.get("outcome") or {}).get("skipped")
        else "waiting_for_review" if run.get("status") == "succeeded" and (state.get("draft") or {}).get("status") == "pending" else run.get("status"),
        "delivery_question": {k: (state.get("delivery_question") or {}).get(k) for k in ("tool", "to", "first_attempt_at")}
        if state.get("delivery_question") else None,
        "refs": {k: state.get(k) for k in ("enquiry_id", "quote_id", "quote_reference", "contract_id", "invoice_id", "invoice_reference") if state.get(k)},
        "steps_planned": [{"key": s.key, "title": s.title} for s in WORKFLOWS[run["workflow_key"]].steps] if run["workflow_key"] in WORKFLOWS else [],
    }


OFFER_TOOLS = ("send_invoice", "send_quotation", "send_receipt", "send_proposal")
# Skipped because something the task needs isn't on record (its outcome's reason): the owner can supply it
NEEDS_INFORMATION = {"no_costs", "no_revenue", "customer_not_found", "no_data", "insufficient_data", "no_invoices", "no_expenses"}


def _catalogue_offer(run: dict, approval: dict | None, record: dict) -> list[dict]:
    """The draft's items not in the catalogue yet ("Flower · £200"), offered ONCE: answered (Add or Not now), never again."""
    if not approval or approval.get("tool_id") not in OFFER_TOOLS or (run.get("state") or {}).get("catalogue_offer_done"):
        return []
    from app.modules.agent import answer_memory
    from app.modules.agent import business as bz
    listed = [str(p.get("name") or "") for p in (record.get("catalogue") or {}).get("products") or [] if isinstance(p, dict) and not p.get("archived")]
    payload = approval.get("payload") or {}
    out, seen = [], set()
    for i in payload.get("items") or []:
        name = " ".join(str(i.get("description") or i.get("product_name") or i.get("name") or "").split())
        if not name or any(answer_memory.same_offering(name, existing) for existing in [*listed, *seen]):
            continue
        seen.add(name)
        out.append({"name": name, "unit_price": bz.money(i.get("unit_price")), "currency": payload.get("currency") or bz.currency_of(record)})
    return out


def _public_audit(a: dict) -> dict:
    d = a.get("detail") or {}
    text = _AUDIT_TEXT.get(a["event_type"], a["event_type"].replace("_", " ").capitalize())
    if a["event_type"] == "tool_executed":
        text = _TOOL_TEXT.get(d.get("tool"), text)
    return {"id": a["id"], "type": a["event_type"], "text": text, "actor": a.get("actor_id"), "at": a.get("created_at"),
            "note": d.get("message") or d.get("summary") or None}


def _auto_spent(run: dict) -> int:
    """What a task the Agent started by itself spent (said in Recently Completed); 0 for one the owner asked for."""
    if run.get("source_channel") not in ("business_event", "marketplace_rfq"):
        return 0
    return sum(int(c.get("credits") or 0) for c in (run.get("state") or {}).get("credits") or [])


async def _subjects_with_summary(user: dict, business_id: str, kind: str) -> list[dict]:
    """This business's open funding cases or launch plans, newest first, each with its data and its one summary."""
    from app.modules.readiness import rules as _rr
    from app.modules.readiness.service import service_for
    svc = service_for(get_orchestrator())
    which = _rr.FUNDING if kind == "funding" else _rr.LAUNCH
    listed = await svc.list_subjects(user["id"], business_id, which, user.get("email"), include_archived=False)
    rows = {r["id"]: r for r in await svc.store.list("subjects", business_id, kind=which, limit=50)}
    out = [{"id": x["id"], "title": x.get("title"), "data": (rows.get(x["id"]) or {}).get("data") or {}, "summary": x.get("summary") or {},
            "created_at": x.get("created_at")} for x in listed.get("items") or [] if x.get("status") not in ("archived", "cancelled")]
    return sorted(out, key=lambda x: str(x.get("created_at") or ""), reverse=True)


def _result(res: dict) -> dict:
    out = dict(res)
    if out.get("run"):
        out["run"] = _public_run(out["run"])
    if out.get("runs"):
        out["runs"] = [_public_run(r) for r in out["runs"]]
    if out.get("results"):      # several requests in one message: each result in the same public shape
        out["results"] = [_result(r) for r in out["results"]]
    return out


# ── Requests (canonical AgentRequest intake) ─────────────────────────────────

class TurnIn(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=8000)


class AgentRequestIn(BaseModel):
    # The conversation so far in this business, oldest first. It gives a written answer its
    # context ("and what about last month?"); it never starts or authorises anything by itself.
    history: list[TurnIn] = Field(default_factory=list, max_length=40)
    business_id: str
    text: str | None = Field(default=None, max_length=8000)
    capability: str | None = Field(default=None, max_length=64)
    source_channel: str = Field(default="text", max_length=32)
    source_reference: str | None = Field(default=None, max_length=200)
    recommendation_id: str | None = Field(default=None, max_length=200)
    params: dict[str, Any] = Field(default_factory=dict)
    transcript_confidence: float | None = None
    confirmed: bool = False
    locale: str = "en-GB"
    background: bool = False      # return as soon as the task exists; the caller watches it
    defer_reply: bool = False
    client_request_id: str | None = Field(default=None, max_length=80)
    chat_id: str | None = Field(default=None, max_length=100)
    # Sent from a module's own Assistant (a funding case, a launch plan, the idea): its conversation answers, never another's
    page: str | None = Field(default=None, pattern="^(funding|launch|idea|customers|risks|pricing|procurement)$")
    case_id: str | None = Field(default=None, max_length=80)      # the plan's page it was sent from: the plan it is about (28 Oct)


async def _pending_business_plan_purpose(body: AgentRequestIn, user: dict) -> str | None:
    """If the latest message answers an open business-plan reader question, keep it in that task.

    The words "investors" or "a bank" also look like funding goals when read on their own. The
    recent exchange decides whether they are a purpose answer or a new request.
    """
    history = body.history or []
    if not history or history[-1].role != "assistant":
        return None
    from app.modules.agent import goals
    previous_plan_request = any(
        (goals.resolve(text=turn.content) or {}).get("goal_key") == "create_business_plan"
        for turn in history[-8:] if turn.role == "user"
    )
    if not previous_plan_request:
        return None
    classifier = get_orchestrator().rt.classifier
    if not classifier.available:
        return None
    exchange = "\n".join(f"{turn.role}: {turn.content}" for turn in history[-8:])
    try:
        choice = await asyncio.wait_for(classifier.choose(
            task=(
                "Read the conversation. The user previously asked for a business plan. Decide whether their latest message "
                "answers the assistant's still-open question about who will read/use that plan. Interpret their meaning "
                "in context, including natural paraphrases. Return investors, lender, partners, planning, or "
                "not_a_purpose_answer. Do not treat an answer to the plan question as a new funding-readiness request."
            ),
            text=f"Conversation:\n{exchange}\nLatest user message:\n{body.text or ''}",
            options=["investors", "lender", "partners", "planning", "not_a_purpose_answer"],
            user_id=user["id"],
        ), timeout=6.0)
        return choice if choice in {"investors", "lender", "partners", "planning"} else None
    except Exception:      # noqa: BLE001 - normal routing remains available if semantic context is unavailable
        logger.info("business-plan follow-up classification unavailable", exc_info=True)
        return None


class ReadinessAskIn(BaseModel):
    business_id: str = Field(..., max_length=80)
    text: str = Field(..., max_length=2000)


# ── The Agent panel's conversations, kept (the owner, 27 Oct: "hope it stores history conversations too") ──────────
CHATS_KEPT, MESSAGES_KEPT = 30, 60


class ChatIn(BaseModel):
    title: str = Field(default="", max_length=120)
    messages: list[dict] = Field(default_factory=list)
    client_at: float | None = None      # when the page made this save: an older one never overwrites a newer one


def _small(value, limit: int = 6000):
    """A bit of a task kept with its message, only when it is plain data of a small size."""
    try:
        return value if isinstance(value, dict) and len(json.dumps(value, default=str)) <= limit else None
    except (TypeError, ValueError):
        return None


def _chat_message(m: dict) -> dict | None:
    """What is kept of a message: who said it, the words, its buttons, and what it is waiting on (a task's price or question, a
    run being followed), so these still work after a reload (the owner, 1 Nov: "no response"); never anything else the page held."""
    role = m.get("role") if m.get("role") in ("user", "assistant") else None
    text = str(m.get("content") or "").strip()[:4000]
    if not role or not text:
        return None
    links = [{"label": str(x.get("label") or "")[:80], "to": str(x.get("to") or "")[:300]} for x in m.get("links") or [] if isinstance(x, dict) and x.get("to")][:4]
    prompts = [{"label": str(x.get("label") or "")[:80], "prompt": str(x.get("prompt") or "")[:300],
                **({"reason": x["reason"][:240]} if isinstance(x.get("reason"), str) and x["reason"] else {}),
                **({"value": x["value"]} if isinstance(x.get("value"), (str, int, float)) else {})}
               for x in m.get("prompts") or [] if isinstance(x, dict) and x.get("prompt")][:12]
    # The Assistant tab's cards, by type only: drawn again from the live case and records when the conversation is opened
    cards = [_card_kept(x) for x in m.get("cards") or [] if isinstance(x, dict) and x.get("type") in _CARD_TYPES][:4]
    at = str(m.get("at") or "")[:32]
    # An idea validation still running: kept, so the chat goes on checking after a reload or a visit elsewhere (30 Oct)
    w = m.get("wait") if isinstance(m.get("wait"), dict) else None
    wait = {k: (bool(w[k]) if k == "done" else str(w[k])[:64]) for k in ("kind", "history_id", "since", "done") if w.get(k) is not None} if w else None
    f = m.get("follow") if isinstance(m.get("follow"), dict) else None
    follow = {"run_id": str(f["run_id"])[:64], **({"done": True} if f.get("done") else {})} if f and f.get("run_id") else None
    held = {k: _small(m.get(k)) for k in ("confirm", "task", "asks", "answers")}
    job = m.get("replyJob") if isinstance(m.get("replyJob"),dict) else {}
    reply_job = {key:str(job[key])[:128] for key in ("job_id","request_id") if job.get(key)}
    return {"role": role, "content": text, **({"links": links} if links else {}), **({"prompts": prompts} if prompts else {}),
            **({"cards": cards} if cards else {}), **({"at": at} if at else {}), **({"wait": wait} if wait and wait.get("history_id") else {}),
            **({"follow": follow} if follow else {}), **({"recoverReply":True,"replyJob":reply_job} if reply_job else {}), **({"announced": True} if m.get("announced") else {}), **{k: v for k, v in held.items() if v is not None}}


_CARD_TYPES = {"records", "result", "next", "score_change", "choose", "progress", "approvals", "idea_inputs", "viability", "launch_fit", "risk",
               "scenario", "preview", "segments", "findings", "steps", "options", "research_again", "pending", "check_card", "check_result", "rechecking", "download", "readiness_tasks"}


def _card_kept(x: dict) -> dict:
    """A card as it is saved. Most are drawn again from the live records; a scenario keeps its own figures (they were worked
    out then), a preview keeps which draft it was, to open again (the owner's QA, 27 Oct: "the chat is lost after a reload")."""
    out = {k: x[k] for k in ("type", "case_id", "before", "after", "price", "reuse", "score", "options", "topics", "fixed") if x.get(k) is not None}
    short = lambda v, n=200: str(v or "")[:n]      # noqa: E731
    if x.get("type") == "download":
        out.update({k: short(x.get(k), 200) for k in ("file_id", "name", "format", "business_id")})
    if x.get("type") == "readiness_tasks":
        out.update({k: x[k] for k in ("score", "score_partial", "revision", "currency", "filling_included", "approval_token", "bulk_approved") if k in x})
        out.update({"title": short(x.get("title")), "topic": short(x.get("topic")),
                    "items": [{"title": short(item.get("title"), 300), "detail": short(item.get("detail"), 600), "section": short(item.get("section"), 80),
                               "code": short(item.get("code"), 40) if item.get("code") else None, "review": item.get("review") if item.get("review") in ("documents", "attestation", "forecast", "evidence") else None,
                               "has_values": bool(item.get("has_values")), **({"can_suggest":bool(item["can_suggest"])} if "can_suggest" in item else {}), **{k:short(item[k],700) for k in ("manual_reason","manual_action") if k in item}, **({"forecast_table":item["forecast_table"]} if isinstance(item.get("forecast_table"),dict) and _small(item["forecast_table"],20000) else {}), "values": [{"label": short(v.get("label"), 300), "value": short(v.get("value"), 12000), **({"path": short(v["path"], 120)} if "path" in v else {}), **{flag: bool(v[flag]) for flag in ("draft", "document", "evidence") if flag in v}} for v in item.get("values") or [] if isinstance(v, dict)]}
                              for item in x.get("items") or [] if isinstance(item, dict)],
                    "drafts": [{"label": short(d.get("label"), 300), "path": short(d.get("path"), 120), "value": short(d.get("value"), 12000), "source": short(d.get("source"), 300)}
                               for d in x.get("drafts") or [] if isinstance(d, dict)]})
    if x.get("type") == "readiness_tasks" and isinstance(x.get("pack"), dict):
        pack = x["pack"]
        out["pack"] = {key: pack[key] for key in ("title", "to", "status", "total", "prepared", "message", "documents", "missing") if key in pack}
    if x.get("type") == "progress":
        out["topic"] = short(x.get("topic"))
    if x.get("type") == "options":
        out.update({"title": short(x.get("title")), "case_title":short(x.get("case_title")), "message": short(x.get("message"), 600), "routes": x.get("routes") or []})
    if x.get("type") == "scenario":
        out.update({"title": short(x.get("title"), 120), "summary": short(x.get("summary"), 600), "months": x.get("months") if isinstance(x.get("months"), int) else None,
                    "worse": bool(x.get("worse")), "kind": short(x.get("kind"), 40),
                    "rows": [{k: short(r.get(k), 60) for k in ("label", "before", "after")} for r in x.get("rows") or [] if isinstance(r, dict)][:5]})
    if x.get("type") == "check_card" and _small(x.get("card"), 8000):
        out["card"] = x["card"]
    if x.get("type") == "check_result" and _small(x.get("result"), 8000):
        out["result"] = x["result"]
    if x.get("type") == "preview" and isinstance(x.get("item"), dict):
        out["item"] = {k: short(x["item"].get(k), 120) for k in ("title", "draft_id", "run_id", "approval_id", "to", "kind") if x["item"].get(k)}
    return out


async def _chats_of(user: dict, business_id: str) -> list[dict]:
    try:
        actor, _ = await get_orchestrator().actor_for(user["id"], business_id, user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    if not actor.can_view:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")
    data = await get_orchestrator().rt.business.load(business_id) or {}
    return list(((data.get("agent_chats") or {}).get(str(user["id"])) or []))


class ChatScenarioIn(BaseModel):
    kind: str = Field(pattern="^(order_reduction|payment_delay)$")


@router.get("/businesses/{business_id}/agent/chat/recovered-results")
async def recovered_chat_results(business_id:str,chat_id:str,user=Depends(get_current_user)):
    from app.modules.agent.reply_jobs import recovered_for_chat
    from app.core.supabase import read_cache
    with read_cache():
        return await recovered_for_chat(get_orchestrator(),user,business_id,chat_id)


@router.post("/businesses/{business_id}/agent/chat/scenario")
async def chat_scenario(business_id: str, body: ChatScenarioIn, user=Depends(get_current_user)):
    """A scenario run from the chat on the business's own figures, its result as a card (the owner, 27 Oct). Saves nothing."""
    from app.modules.agent import chat_actions, goal_router
    await goal_router._business_for(user, business_id)
    return await chat_actions.start_scenario(user, business_id, body.kind)


@router.get("/businesses/{business_id}/agent/chat/scenario/{job}")
async def chat_scenario_job(business_id: str, job: str, user=Depends(get_current_user)):
    """A scenario still running after the first wait: its card when done, or {"pending": true}."""
    from app.modules.agent import chat_actions, goal_router
    await goal_router._business_for(user, business_id)
    out = chat_actions.scenario_job(user, job)
    if out is None:
        raise HTTPException(status_code=404, detail="That scenario isn't running any more.")
    return out


class ChatPostponeIn(BaseModel):
    key: str = Field(min_length=1, max_length=120)
    when: str = Field(pattern="^(tomorrow|next_week|undo)$")      # undo: back in the list now (the toast's Undo)


@router.post("/businesses/{business_id}/agent/chat/postpone")
async def chat_postpone(business_id: str, body: ChatPostponeIn, user=Depends(get_current_user)):
    """An item waiting for approval, put away until tomorrow or next week: out of the list and its count until then."""
    from app.modules.agent import chat_actions, goal_router
    await goal_router._business_for(user, business_id)
    until = None if body.when == "undo" else chat_actions.until_of(body.when, get_orchestrator().rt.clock())

    def _put(d: dict) -> None:
        mine = d.setdefault("agent_postponed", {}).setdefault(str(user["id"]), {})
        if until is None:
            mine.pop(body.key, None)
        else:
            mine[body.key] = until.isoformat()
    await get_orchestrator().rt.business.mutate(business_id, _put)
    return {"key": body.key, "until": until.isoformat() if until else None}


@router.get("/businesses/{business_id}/agent/chat/preview")
async def chat_preview(business_id: str, run_id: str | None = Query(default=None), draft_id: str | None = Query(default=None), user=Depends(get_current_user)):
    """What a waiting item says, to read in the chat."""
    from app.modules.agent import chat_actions, goal_router
    await goal_router._business_for(user, business_id)
    return await chat_actions.preview(user, business_id, run_id=run_id, draft_id=draft_id)


class ChatReviseIn(BaseModel):
    instruction: str = Field(min_length=2, max_length=1000)
    run_id: str | None = Field(default=None, max_length=80)
    draft_id: str | None = Field(default=None, max_length=80)


@router.post("/businesses/{business_id}/agent/chat/revise")
async def chat_revise(business_id: str, body: ChatReviseIn, user=Depends(get_current_user)):
    """The owner's change, typed in the chat, made to a waiting draft; it waits for approval again."""
    from app.modules.agent import chat_actions, goal_router
    await goal_router._business_for(user, business_id)
    try:
        return await chat_actions.revise(user, business_id, body.instruction, run_id=body.run_id, draft_id=body.draft_id)
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)


@router.post("/businesses/{business_id}/agent/chat/attach")
async def chat_attach(business_id: str, file: UploadFile = File(...), user=Depends(get_current_user)):
    """A document attached in the chat: kept with the business's evidence, and what it seems to be."""
    from app.modules.agent import chat_actions, goal_router
    from app.modules.readiness import service as readiness_service
    await goal_router._business_for(user, business_id)
    content = await file.read(readiness_service.MAX_FILE_BYTES + 1)
    if len(content) > readiness_service.MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="That file is too large to attach here.")
    try:
        return await chat_actions.attach(user, business_id, file.filename or "document", file.content_type or "application/octet-stream", content)
    except Exception as e:      # noqa: BLE001 - said plainly
        message = getattr(e, "message", None) or str(e) or "That file couldn't be saved."
        raise HTTPException(status_code=400, detail=message) from e


@router.get("/businesses/{business_id}/agent/files")
async def list_chat_files(business_id: str, user=Depends(get_current_user)):
    from app.modules.agent.chat_files import list_documents
    return await list_documents(get_orchestrator(), user, business_id)


@router.get("/businesses/{business_id}/agent/files/{file_id}")
async def download_chat_file(business_id: str, file_id: str, user=Depends(get_current_user)):
    from fastapi.responses import Response
    from urllib.parse import quote
    from app.modules.agent.chat_files import file_record
    _known_id(file_id)
    file = await file_record(get_orchestrator(), user, business_id, file_id)
    return Response(file["content"], media_type=file["content_type"], headers={
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(file["name"], safe=""),
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/businesses/{business_id}/agent/replies/{job_id}")
async def agent_reply_status(business_id: str, job_id: str, user=Depends(get_current_user)):
    from app.modules.agent import reply_jobs
    return await reply_jobs.status(get_orchestrator(), user, business_id, job_id)


@router.get("/businesses/{business_id}/agent/replies/by-request/{request_id}")
async def agent_reply_by_request(business_id: str, request_id: str, user=Depends(get_current_user)):
    from app.modules.agent import reply_jobs
    return await reply_jobs.status_for_request(get_orchestrator(), user, business_id, request_id)


@router.post("/businesses/{business_id}/agent/replies/by-request/{request_id}/stop")
async def stop_agent_reply(business_id: str, request_id: str, user=Depends(get_current_user)):
    from app.modules.agent import reply_jobs
    return await reply_jobs.stop(get_orchestrator(), user, business_id, request_id)


@router.get("/businesses/{business_id}/agent/survival")
async def survival_check(business_id: str, user=Depends(get_current_user)):
    """The survival risk early warning (survival.py), worked out now, with the alerts raised in the background when it got worse."""
    orch = get_orchestrator()
    try:
        await orch.actor_for(user["id"], business_id, user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    from app.modules.agent import survival
    data = await orch.rt.business.load(business_id) or {}
    got = survival.assess(data, orch.rt.clock().date(), await orch.rt.store.get_policy(business_id) or {})
    return {**got, "alerts": list(reversed(data.get("agent_alerts") or []))[:20]}


@router.get("/businesses/{business_id}/agent/readiness-items/{topic}/{case_id}")
async def readiness_items(business_id: str, topic: str, case_id: str, user=Depends(get_current_user)):
    if topic not in {"funding", "launch"}:
        raise HTTPException(404, "Check not found.")
    from app.modules.agent.readiness_chat import remaining_card
    from app.core.supabase import read_cache
    # get_subject applies the workspace, record and feature access checks.
    with read_cache():
        return await remaining_card(get_orchestrator(), user, business_id, topic, [], [{"case_id": case_id}])


class ReadinessDraftIn(BaseModel):
    revision: int = Field(ge=1)
    code: str | None = Field(default=None, max_length=40)
    path: str | None = Field(default=None, max_length=200)
    title: str = Field(default="", max_length=700)


@router.post("/businesses/{business_id}/agent/readiness-items/{topic}/{case_id}/draft-item")
async def draft_readiness_item(business_id: str, topic: str, case_id: str, body: ReadinessDraftIn, request: Request, user=Depends(get_current_user)):
    if topic not in {"funding", "launch"}:
        raise HTTPException(404, "Check not found.")
    from app.modules.agent.readiness_chat import work_on_item
    from app.modules.readiness.router import _run
    from app.core.supabase import read_cache
    async def draft():
        with read_cache():
            return await _run(work_on_item(get_orchestrator(), user, business_id, "Prepare a proposal for the selected item for my review.",
                {**body.model_dump(), "topic": topic, "case_id": case_id}, in_place=True))
    task = asyncio.create_task(draft())
    try:
        while not task.done():
            done, _ = await asyncio.wait({task}, timeout=0.5)
            if not done and await request.is_disconnected():
                task.cancel()
                raise HTTPException(499, "Drafting stopped.")
        return await task
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)



@router.post("/businesses/{business_id}/agent/readiness-items/{topic}/{case_id}/prepare-pack")
async def prepare_readiness_pack(business_id: str, topic: str, case_id: str, user=Depends(get_current_user)):
    if topic not in {"funding", "launch"}:
        raise HTTPException(404,"Check not found.")
    from app.modules.agent.readiness_packs import start
    from app.modules.readiness.router import _run
    from app.core.supabase import read_cache
    with read_cache():
        return {"card": await _run(start(get_orchestrator(),user,business_id,topic,case_id))}


class ReadinessDecisionIn(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    revision: int = Field(ge=1)
    approve: bool


@router.post("/businesses/{business_id}/agent/readiness-items/{topic}/{case_id}/decision")
async def decide_readiness_item(business_id: str, topic: str, case_id: str, body: ReadinessDecisionIn, user=Depends(get_current_user)):
    if topic not in {"funding", "launch"}:
        raise HTTPException(404, "Check not found.")
    from app.modules.agent.readiness_chat import decide_item
    from app.modules.readiness.router import _run
    from app.core.supabase import read_cache
    with read_cache():
        return await _run(decide_item(get_orchestrator(), user, business_id, topic, case_id, body.code, body.revision, body.approve))


class ReadinessApproveAllIn(BaseModel):
    revision: int = Field(ge=1)
    paths: list[str] = Field(default_factory=list, max_length=128)
    codes: list[str] = Field(default_factory=list, max_length=128)


@router.post("/businesses/{business_id}/agent/readiness-items/{topic}/{case_id}/approve-all")
async def approve_all_readiness_items(business_id: str, topic: str, case_id: str, body: ReadinessApproveAllIn, user=Depends(get_current_user)):
    if topic not in {"funding", "launch"}:
        raise HTTPException(404, "Check not found.")
    from app.modules.agent.readiness_chat import adopt_and_approve_all
    from app.modules.readiness.router import _run
    from app.core.supabase import read_cache
    with read_cache():
        return await _run(adopt_and_approve_all(get_orchestrator(), user, business_id, topic, case_id, body.revision, body.paths, body.codes))


@router.get("/businesses/{business_id}/agent/readiness-work/{topic}/{case_id}")
async def readiness_work_status(business_id: str, topic: str, case_id: str, options: bool = False, user=Depends(get_current_user)):
    from datetime import datetime, timezone
    if topic not in {"funding", "launch"}:
        raise HTTPException(404, "Check not found.")
    orch = get_orchestrator()
    try:
        actor, _ = await orch.actor_for(user["id"], business_id, user.get("email"))
    except AccessDenied as exc:
        raise _denied(exc)
    if not actor.can_view:
        raise HTTPException(403, "You do not have access to this check.")
    data = await orch.rt.business.load(business_id) or {}
    from app.modules.agent import research, assistant_context as ctx
    active = (data.get("agent_working") or {}).get(case_id)
    now = datetime.now(timezone.utc)
    state = research.research_state(data, "need_funding" if topic == "funding" else topic, case_id=case_id)
    if active and not active.get("failed") and ctx.working(data, case_id, now):
        return {"working": True}
    # A restart or an expired marker must never leave the conversation polling forever.
    # Finished work takes priority over a stale marker: return it without another paid run.
    if state.get("run_id"):
        from app.modules.agent.readiness_chat import remaining_card, funding_options_card
        card = (await funding_options_card(orch, user, business_id, case_id) if options and topic == "funding"
                else await remaining_card(orch, user, business_id, topic, [], [{"case_id": case_id}]))
        if card:
            return {"working": False, "card": card}
        return {"working": False, "problem": "The research ended without a result to show. Your saved work is still available for review."}
    problem = ctx.failed(data, case_id) if active else None
    return {"working": False, "problem": problem or "This task is no longer running. Your saved work is still available; review it before retrying."}



class SignOffIn(BaseModel):
    kind: str = Field(pattern="^(funding|launch)$")


@router.post("/businesses/{business_id}/cases/{case_id}/sign-off")
async def sign_off_case(business_id: str, case_id: str, body: SignOffIn, user=Depends(get_current_user)):
    """The Agent's drafts approved: what they need in order to count, then the check once. The case as it is now."""
    from app.modules.agent import sign_off
    _known_id(case_id)
    orch = get_orchestrator()
    try:
        await orch.actor_for(user["id"], business_id, user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    return await sign_off.sign_off(orch, user, business_id, body.kind, case_id)


@router.get("/businesses/{business_id}/agent/assistant-context")
async def assistant_context(business_id: str, kind: str = Query(default="funding", pattern="^(funding|launch|idea)$"), case_id: str | None = Query(default=None),
                            user=Depends(get_current_user)):
    """What the Assistant tab shows beside the conversation (the owner's mockups, 27 Oct): the business, its revenue, what the
    Agent knows from its records, recent activity, approvals waiting and whether "Do all for me" is still working. Read only."""
    from app.core.supabase import read_cache
    from app.modules.agent import assistant_context as ctx_mod, goal_router
    with read_cache():      # the access check and the context read the same row: read once (the owner's QA, 27 Oct: the idea page took 25s)
        await goal_router._business_for(user, business_id)
        return await ctx_mod.context(get_orchestrator(), user, business_id, kind, case_id)


@router.get("/businesses/{business_id}/business-plans")
async def business_plans(business_id: str, user=Depends(get_current_user)):
    """The business's plans, one list for Blueprints, the Agent and its counts: versions folded, "needs review" one way."""
    from app.core.supabase import read_cache
    from app.modules.agent import goal_router, plans as plans_mod
    with read_cache():
        data = await goal_router._business_for(user, business_id)
        return await plans_mod.for_business(get_orchestrator(), user, business_id, data)


@router.get("/businesses/{business_id}/agent/activity")
async def agent_activity(business_id: str, user=Depends(get_current_user)):
    """The business's full recent history, newest first, for the sheet beside the chat ("View all" on Recent activity). Read only."""
    from app.modules.agent import assistant_context as ctx_mod, goal_router
    from app.core.supabase import read_cache
    with read_cache():
        data = await goal_router._business_for(user, business_id)      # read once: the access check already loads it
    return {"items": ctx_mod.activity(data or {}, get_orchestrator().rt.clock(), limit=60)}


@router.get("/businesses/{business_id}/agent/chats")
async def list_chats(business_id: str, user=Depends(get_current_user)):
    """The person's own conversations with the Agent in this business, newest first: never anyone else's."""
    chats = list(reversed(sorted(await _chats_of(user, business_id), key=lambda c: str(c.get("at") or ""))))      # the latest saved first on a tie
    return {"items": [{"id": c["id"], "title": c.get("title") or "Conversation", "at": c.get("at"), "count": len(c.get("messages") or [])} for c in chats]}


@router.get("/businesses/{business_id}/agent/chats/{chat_id}")
async def get_chat(business_id: str, chat_id: str, user=Depends(get_current_user)):
    from app.core.supabase import read_cache
    with read_cache():
        chats = await _chats_of(user, business_id)
    chat = next((c for c in chats if c.get("id") == chat_id), None)
    if not chat:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")
    return chat


@router.put("/businesses/{business_id}/agent/chats/{chat_id}")
async def save_chat(business_id: str, chat_id: str, body: ChatIn, user=Depends(get_current_user)):
    await _chats_of(user, business_id)      # access first
    if not re.fullmatch(r"[A-Za-z0-9_-]{6,64}", chat_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="That conversation can't be saved.")
    messages = [x for x in (_chat_message(m) for m in body.messages if isinstance(m, dict)) if x][-MESSAGES_KEPT:]
    now = get_orchestrator().rt.clock().isoformat()
    first = next((m["content"] for m in messages if m["role"] == "user"), "")
    title = (body.title or first or "Conversation").strip()[:80]

    def _apply(d: dict) -> None:
        held = next((c for c in (d.setdefault("agent_chats", {}).get(str(user["id"])) or []) if c.get("id") == chat_id), None)
        if held and body.client_at is not None and float(held.get("client_at") or 0) > body.client_at:
            return      # a newer save is already kept (an older one arrived late, after a retry): never written over it
        mine = [c for c in (d.setdefault("agent_chats", {}).get(str(user["id"])) or []) if c.get("id") != chat_id]
        mine.append({"id": chat_id, "title": title, "at": now, "messages": messages, **({"client_at": body.client_at} if body.client_at is not None else {})})
        d["agent_chats"][str(user["id"])] = sorted(mine, key=lambda c: str(c.get("at") or ""))[-CHATS_KEPT:]
    await get_orchestrator().rt.business.mutate(business_id, _apply)
    return {"id": chat_id, "title": title, "at": now, "count": len(messages)}


_PAGE_NAME = {"funding": "your funding case", "launch": "Launch Readiness", "idea": "Idea Validation"}


async def _elsewhere(user: dict, business_id: str, kind: str) -> dict:
    """A message for another module's own conversation: where it goes on (the page sends it there), nothing answered here."""
    to = "/check/idea?tab=assistant" if kind == "idea" else None
    if not to:
        try:
            case_id = await asyncio.wait_for(_case_to_open(user, business_id, kind), 4.0)
        except Exception:      # noqa: BLE001
            case_id = None
        to = f"/{kind}/{case_id}?tab=assistant" if case_id else ("/launch?tab=assistant" if kind == "launch" else "/agent")
    return {"kind": "answer", "message": f"That's for {_PAGE_NAME[kind]}. I'll carry on there.", "actions": [{"label": f"Open {_PAGE_NAME[kind]}", "to": to}],
            "conversational": True, "elsewhere": to}


async def _case_to_open(user: dict, business_id: str, kind: str) -> str | None:
    from app.modules.agent import goal_router
    from app.modules.readiness import rules as _rr
    from app.modules.readiness.service import service_for
    await goal_router._business_for(user, business_id)      # someone who can see this business, else nothing
    rows = [r for r in await service_for(get_orchestrator()).store.list("subjects", business_id, kind=_rr.FUNDING if kind == "funding" else _rr.LAUNCH, limit=50)
            if r.get("status") not in ("archived", "cancelled")]
    if kind == "launch":
        return str(rows[0]["id"]) if len(rows) == 1 else None
    rows.sort(key=lambda r: (bool((r.get("data") or {}).get("pinned")), str(r.get("created_at") or "")), reverse=True)
    return str(rows[0]["id"]) if rows else None


@router.post("/agent/readiness-question")
async def readiness_question(body: ReadinessAskIn, user=Depends(get_current_user)):
    """Read only: whether a message asks where an existing funding or launch case stands (the owner, 26 Oct: the landing page
    started the questions again instead of answering "How ready am I for funding?"). Nothing is started or charged."""
    from app.modules.agent import converse, converse_idea, converse_launch, readiness_answer
    if not converse.wants_funding(body.text) and converse_idea.wants_idea(body.text):
        return {"kind": "idea", "converse": True, "case_id": "idea", "to": "/check/idea?tab=assistant"}      # its own Assistant tab
    kind = "funding" if converse.wants_funding(body.text) else "launch" if converse_launch.wants_launch(body.text) else None
    if kind:
        # A conversation now (the owner, 27 Oct): on the case's own Assistant tab when there is one case to open (the funding
        # case the dashboard shows, or the only launch plan), else in the chat panel
        out = {"kind": kind, "converse": True}
        try:
            # The case rows alone, never their scores (the owner, 27 Oct: the landing page waited on them, gave up and started
            # the questionnaire): the pinned funding case, else the newest; the only launch plan. A few seconds at most.
            case_id = await asyncio.wait_for(_case_to_open(user, body.business_id, kind), 4.0)
            if case_id:
                out.update({"case_id": case_id, "to": f"/{kind}/{case_id}?tab=assistant"})
        except Exception:      # noqa: BLE001 - slow, no access or no module: the chat panel
            pass
        if kind == "launch" and not out.get("to"):
            # No launch plan yet, or several: Launch Readiness's own conversation, which asks which service (the owner, 27 Oct)
            out["to"] = "/launch?tab=assistant"
        return out
    kind = readiness_answer.asked_about(body.text)
    if not kind:
        return {"kind": None}
    try:
        subjects = await _subjects_with_summary(user, body.business_id, kind)
    except Exception:      # noqa: BLE001 - no access or no module: not a readiness answer
        return {"kind": None}
    return {"kind": kind if subjects else None}


# "Fill the form", "enrich the validation", "populate it", "run the validation": the Idea Validation module itself
_START_VALIDATION = re.compile(r"^\s*(?:(?:yes|okay|ok)[, ]+)?(?:start|go ahead)(?:\s+the idea validation)?\b", re.I)
_START_REPLY = re.compile(r"^\s*(?:yes[, ]+)?(?:start|go ahead)\s*[.!]?\s*$", re.I)
_NOT_NOW = re.compile(r"^\s*not now(?:, no validation)?\b", re.I)
_FILL_FORM = re.compile(r"^\s*(?:start the idea validation|not now, no validation)\b|\b(?:fill|enrich|populate|complete|update)\b.{0,30}\b(?:form|validation|module)\b|\b(?:run|do|start|get|give)\b.{0,15}\bvalidation\b|\bvalidate (?:it|this|my idea)\b|\bthe (?:idea )?validation\b", re.I)
_IDEA_VALIDATION_TASKS: set[asyncio.Task] = set()


def _idea_validation_done(task: asyncio.Task) -> None:
    _IDEA_VALIDATION_TASKS.discard(task)
    if not task.cancelled():
        task.exception()      # a timed-out request still runs; consume a later error instead of logging it as unhandled


def _validation_id(idea: str) -> str:
    """This idea's validation draft, named the same way the validation names it."""
    import hashlib
    return f"agent-{hashlib.sha1(idea.strip().lower().encode()).hexdigest()[:12]}"


def _validation_results(idea: str) -> str:
    """This idea's validation results: never Agent tasks (QA, 30 Oct)."""
    return f"/validation?history_id={_validation_id(idea)}&history_type=v4_validation&view=results"


@router.get("/businesses/{business_id}/agent/idea-validation/{history_id}")
async def idea_validation_status(business_id: str, history_id: str, since: str = Query(default=""), user=Depends(get_current_user)):
    """Whether the idea validation the chat started is done, for the chat to say its result there (the owner, 30 Oct): its
    draft in Validation history, newer than when it started; else its task failed; else still running."""
    from app.modules.agent import goal_router
    data = await goal_router._business_for(user, business_id)
    # "latest": the newest validation since then, when the chat lost which one it started (the reply never arrived, 31 Oct)
    entry = next((e for e in data.get("validation_history") or [] if isinstance(e, dict) and (e.get("id") == history_id or history_id == "latest")
                  and str(e.get("created_at") or "") >= since), None)
    if entry:
        history_id = str(entry.get("id"))
    to = f"/validation?history_id={history_id}&history_type=v4_validation"
    if entry:
        score = entry.get("score")
        said = (f"Your idea validation is done: {round(score)}/100" + (f", {entry['verdict']}." if entry.get("verdict") else ".")) if isinstance(score, (int, float))             else "Your idea validation is done."
        # its estimates on the idea too, once (31 Oct: the Assessment updates after the run)
        filled = None
        try:
            runs = await get_orchestrator().rt.store.list_runs(business_id, limit=30)
            done = next((r for r in runs if r.get("workflow_key") == "idea_validation" and ((r.get("outcome") or {}).get("estimates") or (r.get("outcome") or {}).get("figures"))), None)
            est = {k: v for k, v in ((done or {}).get("outcome") or {}).get("estimates", {}).items() if v is not None}
            used = {k: v for k, v in ((done or {}).get("outcome") or {}).get("figures", {}).items() if v is not None}
            filled = await _apply_estimates(business_id, {**used, **est}, estimated=set(est)) if (est or used) else None
        except Exception:      # noqa: BLE001
            logger.info("estimates not read for %s", business_id, exc_info=True)
        if isinstance(filled, (int, float)):
            said += f" I've added its estimates to your idea, marked as estimates, so your assessment is now {round(filled)}/100."
        return {"state": "done", "message": said + " Its draft is waiting for you to accept, modify or reject.",
                "links": [{"label": "See your validation results", "to": f"{to}&view=results"}, {"label": "Open the Idea Validation form", "to": to}]}
    runs = await get_orchestrator().rt.store.list_runs(business_id, limit=30)
    last = next((r for r in runs if r.get("workflow_key") == "idea_validation" and str(r.get("created_at") or "") >= since[:19]), None)
    if last and last.get("status") in ("failed", "cancelled"):
        return {"state": "failed", "message": "The idea validation didn't finish this time, so nothing was charged. Try again in a moment."}
    return {"state": "running"}


async def _validate_idea(user: dict, body, known: dict) -> dict | None:
    """The Idea Validation for the idea being talked about (the owner, 29 Oct: "use your data, run the validation, populate the
    idea validation form... a CTA on the chat to see the result on the module, to accept, modify or reject"): its form filled
    from the idea's answers and the records, its draft waiting in Validation history. None when there is no idea to validate
    yet (the conversation asks for it)."""
    answers = dict(((known.get("quick_check_answers") or {}).get("test_idea") or {}).get("answers") or {})
    if answers.get("where") and not answers.get("location"):
        answers["location"] = answers["where"]
    idea = str(answers.get("description") or "").strip()
    from app.modules.agent.orchestrator import _generic_ask
    if not idea or _generic_ask(idea):      # "want to validate an idea" is the request, never the idea
        return None
    if _NOT_NOW.match(str(body.text or "")):
        return {"kind": "answer", "message": "No problem, nothing was started or charged.", "actions": [], "conversational": True}
    go = bool(_START_VALIDATION.match(str(body.text or "")))      # Start, pressed after its price was said
    if not go:
        # Its price said at once, read from the price list here, never behind the whole task's start (the owner, 30 Oct:
        # "it didn't tell me about the 25 credits": the start took longer than the chat waits, on a slow database)
        from app.modules.agent import config as agent_config
        orch = get_orchestrator()
        try:
            price = int(await orch.rt.meter.cost(agent_config.feature_of("idea_validation")) or 0)
            balance = await orch.rt.meter.balance(user["id"])
        except Exception:      # noqa: BLE001 - asked by the task itself instead
            price, balance = None, None
        if price:
            text = " ".join(idea.split())
            about = f"“{text[:60].rstrip()}{'…' if len(text) > 60 else ''}”"
            return {"kind": "answer", "conversational": True,
                    "message": agent_config.price_sentence(agent_config.ACTION_NAME["idea_validation"], price, balance, about=about)
                    + " You're charged only when it finishes; if it fails, nothing is taken.",
                    "actions": [{"label": "Start", "kind": "explain", "prompt": "Start the idea validation"},
                                {"label": "Not now", "kind": "explain", "prompt": "Not now, no validation"}]}
    since = get_orchestrator().rt.clock().isoformat()      # the same clock its task and its draft are dated by
    waiting = {"message": "Your idea validation has started. It takes 2 to 5 minutes; I'll put its result here as soon as it's ready, "
                          "so you can keep using the page. You're charged only when it finishes.",
               "wait": {"kind": "idea_validation", "history_id": _validation_id(idea), "since": since}}
    try:
        task = asyncio.create_task(get_orchestrator().submit(AgentRequest(
            requesting_actor_id=user["id"], business_id=body.business_id, source_channel="ui_action", raw_input=f"Validate my idea: {idea}"[:500],
            requested_capability="idea_validation", params={"idea_for": "new", "idea": idea, "answers": {k: v for k, v in answers.items() if v not in (None, "")}},
            locale=body.locale, confirmed=go, background=True), email=user.get("email")))
        _IDEA_VALIDATION_TASKS.add(task)
        task.add_done_callback(_idea_validation_done)
        out = await asyncio.wait_for(asyncio.shield(task), timeout=45)
    except asyncio.TimeoutError:
        # Still running: no link to a result that isn't there yet (the owner, 30 Oct: the results button opened an empty form)
        return {"kind": "answer", "conversational": True, "actions": [], **waiting}
    except Exception:      # noqa: BLE001 - said plainly
        logger.warning("idea validation from the chat did not run for %s", body.business_id, exc_info=True)
        return {"kind": "answer", "message": "I couldn't run the Idea Validation just now. Nothing was changed; please try again.", "actions": [], "conversational": True}
    if (out or {}).get("kind") == "needs_confirmation":
        # Its price first, then Start or Not now here in the chat (the owner, 29 Oct: "how is this the appropriate next step")
        return {"kind": "answer", "conversational": True, "message": str(out.get("message") or "This validation has a price. Shall I start?"),
                "actions": [{"label": "Start", "kind": "explain", "prompt": "Start the idea validation"},
                            {"label": "Not now", "kind": "explain", "prompt": "Not now, no validation"}]}
    run = (out or {}).get("run") or {}
    if run.get("id") and run.get("status") not in ("succeeded","failed","cancelled"):
        return {"kind":"workflow","capability":"idea_validation","run":_public_run(run)}
    # The validation finishes behind the reply: waited for (half a minute at most) so the button opens its results, never the
    # empty form (the owner, 29 Oct: "how's this the result?")
    for _ in range(30):
        if run.get("status") in ("succeeded", "failed", "cancelled", "waiting_approval") or (run.get("outcome") or {}).get("links") or not run.get("id"):
            break
        await asyncio.sleep(1)
        run = await get_orchestrator().rt.store.get_run(run["id"]) or run
    links = [x for x in ((run.get("outcome") or {}).get("links") or []) if isinstance(x, dict) and x.get("to")]
    results = next((x["to"] for x in links if "view=results" in str(x["to"])), None)
    if not results:
        # Its draft is named for the idea the same way the validation names it: the results are there as soon as it is done
        results = _validation_results(idea)
    form = next((x["to"] for x in links if str(x["to"]).startswith("/validation") and "view=results" not in str(x["to"])), "/validation")
    if form == "/validation":
        form = results.replace("&view=results", "")      # this idea's own filled form, never an empty start
    if run.get("status") in ("failed", "cancelled"):
        return {"kind": "answer", "conversational": True, "actions": [{"label": "Try again", "kind": "explain", "prompt": "Run the idea validation"}],
                "message": "The idea validation didn't finish this time, so nothing was charged. Try again in a moment."}
    if run.get("status") not in ("succeeded", "waiting_approval") and not (run.get("outcome") or {}).get("links"):
        return {"kind": "answer", "conversational": True, "actions": [], **waiting}
    said = str(run.get("summary") or "Your idea is validated.").strip()
    est = {k: v for k, v in ((run.get("outcome") or {}).get("estimates") or {}).items() if v is not None}
    used = {k: v for k, v in ((run.get("outcome") or {}).get("figures") or {}).items() if v is not None}
    filled = await _apply_estimates(body.business_id, {**used, **est}, estimated=set(est)) if (est or used) else None
    from app.modules.agent import business as _bz
    from app.modules.agent.research import money as _m
    cur = _bz.currency_of(known)
    words = {"price": lambda v: f"price {_m(float(v), cur)}", "cost": lambda v: f"cost {_m(float(v), cur)} a sale", "monthly_sales": lambda v: f"{int(float(v))} sales a month"}
    offer = ", ".join(words[k](v) for k, v in est.items() if k in words)
    review = _public_run(run).get("review") if run.get("id") else None
    return {"kind": "answer", "conversational": True,
            **({"cards":[{"type":"preview","item":review}]} if review else {}),
            "message": f"{said} I filled in the Idea Validation form from your idea and records; its draft is waiting in Validation history for you to accept, modify or reject.",
            "actions": [{"label": "See your validation results", "to": results}, {"label": "Open the Idea Validation form", "to": form}],
            **({"message": f"{said} I filled in the Idea Validation form from your idea and records; its draft is waiting in Validation history for you to accept, "
                           f"modify or reject. I've added its estimates to your idea ({offer}), marked as estimates"
                           + (f", so your assessment is now {round(filled)}/100" if isinstance(filled, (int, float)) else "")
                           + "; change any of them on the Assessment tab."} if est else {})}


async def _apply_estimates(business_id: str, figures: dict, estimated: set | None = None) -> float | None:
    """The validation's estimates on the idea itself once it has run (the owner, 31 Oct: "it should update this after the run
    idea validation"): only where the idea has no figure of its own, marked as estimates, and its check worked out again.
    Returns the new score."""
    from app.modules.agent import answer_memory, business as _bz, first_value
    out: dict = {}

    def _keep(d: dict) -> None:
        answers = dict(((d.get("quick_check_answers") or {}).get("test_idea") or {}).get("answers") or {})
        added = {k: v for k, v in figures.items() if answers.get(k) in (None, "")}
        if not added:
            return
        guessed = set(added) if estimated is None else set(added) & set(estimated)
        merged = {**answers, **added, "_estimated": ",".join(sorted({*str(answers.get("_estimated") or "").split(","), *guessed} - {""}))}
        result = first_value.assess("test_idea", merged, d) or {}
        answer_memory.remember(d, "test_idea", merged, result=result, currency=_bz.currency_of(d))
        d.pop("idea_estimates", None)
        out["score"] = result.get("score")
    try:
        await get_orchestrator().rt.business.mutate(business_id, _keep)
    except Exception:      # noqa: BLE001 - the validation's own result still stands
        logger.warning("idea estimates not applied for %s", business_id, exc_info=True)
    return out.get("score")


async def _use_estimates(user: dict, body, known: dict) -> dict | None:
    """"Use these figures": the validation's estimates saved as the idea's answers, marked as estimates, and its check worked
    out again, so the Viability Snapshot fills (the owner, 29 Oct)."""
    held = known.get("idea_estimates") or {}
    figures = held.get("figures") or {}
    if not figures:
        return {"kind": "answer", "message": "There are no estimated figures waiting just now. Run the idea validation first.", "actions": [], "conversational": True}
    from app.modules.agent import answer_memory, business as _bz, first_value
    goal = "test_idea"
    answers = dict(((known.get("quick_check_answers") or {}).get(goal) or {}).get("answers") or {})
    merged = {**answers, **{k: v for k, v in figures.items() if answers.get(k) in (None, "")}, "_estimated": ",".join(sorted(figures))}
    result = first_value.assess(goal, merged, known)

    def _keep(d: dict) -> None:
        answer_memory.remember(d, goal, merged, result=result, currency=_bz.currency_of(d))
        d.pop("idea_estimates", None)
    await get_orchestrator().rt.business.mutate(body.business_id, _keep)
    score = result.get("score")
    return {"kind": "answer", "conversational": True, "changed": ["updated"],
            "message": "Done. Your idea now uses the estimated figures, marked as estimates; change any of them with Add idea details."
                       + (f" Your idea is at {round(score)}/100." if isinstance(score, (int, float)) else ""),
            "actions": [{"label": "Add idea details", "kind": "explain", "prompt": "Add idea details"}]}


def _reads_once(fn):
    """The workspace record read once for the whole request, not at every step (the owner, 28 Oct: "That's taking longer
    than expected" in the Agent Centre; the record is read several times a message). Any save forgets what was read, and
    nothing is kept past a few seconds, so work that carries on afterwards still sees what others changed."""
    import functools
    from app.core.supabase import read_cache

    @functools.wraps(fn)
    async def inner(*args, **kwargs):
        with read_cache():
            return await fn(*args, **kwargs)
    return inner


async def _topic_for_this_chat(user: dict, body, known: dict) -> dict:
    """The owner's open topic (funding, launch, idea, a check) as this conversation sees it. It is kept with the chat it was
    opened in: a message from another chat, or the first message of a new one, finds none, and the stored one is cleared."""
    uid = str(user["id"])
    mine = ((known or {}).get("agent_conversations") or {}).get(uid)
    if not mine:
        return known
    said_before = any(getattr(t, "role", "") == "user" for t in (body.history or []))
    other_chat = bool(body.chat_id and mine.get("chat_id") and mine.get("chat_id") != body.chat_id)
    if not other_chat and (said_before or not body.chat_id):
        if body.chat_id and not mine.get("chat_id"):
            try:      # opened before chats were tracked: it is this chat's from now on
                def _stamp(d: dict) -> None:
                    row = (d.get("agent_conversations") or {}).get(uid)
                    if isinstance(row, dict):
                        row["chat_id"] = body.chat_id
                await get_orchestrator().rt.business.mutate(body.business_id, _stamp)
            except Exception:      # noqa: BLE001
                logger.info("conversation topic not stamped for %s", body.business_id, exc_info=True)
        return known

    def _clear(d: dict) -> None:
        convo = d.get("agent_conversations") or {}
        convo.pop(uid, None)
    try:
        await get_orchestrator().rt.business.mutate(body.business_id, _clear)
    except Exception:      # noqa: BLE001 - routing still ignores it below
        logger.info("conversation topic not cleared for %s", body.business_id, exc_info=True)
    fresh = dict(known)
    fresh["agent_conversations"] = {k: v for k, v in (known.get("agent_conversations") or {}).items() if k != uid}
    return fresh


async def _stamp_topic_chat(user: dict, body) -> None:
    """The topic a reply just opened or carried on is this chat's."""
    if not body.chat_id or not body.business_id:
        return
    uid = str(user["id"])

    def _apply(d: dict) -> None:
        row = (d.get("agent_conversations") or {}).get(uid)
        if isinstance(row, dict) and row.get("chat_id") != body.chat_id:
            row["chat_id"] = body.chat_id
    try:
        await get_orchestrator().rt.business.mutate(body.business_id, _apply)
    except Exception:      # noqa: BLE001
        logger.info("conversation topic not stamped for %s", body.business_id, exc_info=True)


@router.post("/agent/requests")
@shared_reply
async def submit_request(body: AgentRequestIn, user=Depends(get_current_user)):
    """One entry point for the Assistant, dashboard actions, events and future voice (s4, s8)."""
    out = await _submit_request(body, user)
    if body.text and not body.defer_reply:
        await _stamp_topic_chat(user, body)      # the topic this reply is on belongs to this chat (QA 18 Dec, defect 4)
    return out


async def _submit_request(body: AgentRequestIn, user: dict):
    if body.source_channel not in USER_CHANNELS:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={
            "code": "channel_not_allowed",
            "message": "That request channel is reserved for system integrations.",
        })
    if body.defer_reply and body.text and not body.capability:
        from app.modules.agent import reply_jobs
        return await reply_jobs.start(get_orchestrator(), user, body, submit_request)
    # Procurement UI actions use the same specialist and workspace checks as chat.
    if body.page == "procurement" and body.business_id and not body.capability:
        from app.modules.agent import procurement
        from app.modules.proposals import sourcing
        owned = await sourcing._owned_workspace(user["id"], body.business_id)
        return _result(await procurement.run(get_orchestrator(), user, body, owned.get("data") or {}))
    from app.shared import people
    called = people.call_me(body.text) if body.text and not body.capability else None
    if called:
        from app.core.supabase import sb_update
        try:
            await sb_update("users", filters=[("id", "eq", user["id"])], payload={"name": called["full_name"]})
            try:
                await sb_update("users", filters=[("id", "eq", user["id"])], payload={"first_name": called["first_name"]})
            except Exception:      # noqa: BLE001 - before migration 040: the name itself is saved
                pass
        except Exception:      # noqa: BLE001
            return _result({"kind": "answer", "message": "I couldn't save that just now. Please try again in a moment."})
        return _result({"kind": "answer", "message": f"Got it, I'll call you {called['first_name']}.", "first_name": called["first_name"], "full_name": called["full_name"]})
    if (body.text or "").strip() and not body.capability and body.business_id and body.source_channel in ("text", "voice"):
        # Funding as a conversation (the owner, 27 Oct: "just by typing... not these static deterministic chats"): the model
        # reads the message with the case and does it; without a model, or when it can't, the scripted chat below answers
        from app.modules.agent import converse, goals as _goals_for_routing
        try:
            known = await get_orchestrator().rt.business.load(body.business_id) or {}
        except Exception:      # noqa: BLE001
            known = {}
        from app.modules.agent import converse_idea, converse_launch
        # The one Agent conversation (the owner, 31 Oct), behind its switch: the Agent Centre and the dashboard's chat. It answers,
        # or assigns the work to a module; a module that keeps its own flow (funding, launch, documents) carries on below.
        from app.modules.agent import conductor
        # QA 18 Dec (defect 4): the topic a conversation was on belongs to that conversation. A new conversation (another chat
        # id, or nothing said in it yet) starts with no topic: a funding step earlier never claims the next chat's messages.
        known = await _topic_for_this_chat(user, body, known)
        # QA 18 Dec (defects 1, 2, 5, 6, 9, 10): what the message plainly is, decided first and answered from the records
        if body.page != "procurement":
            from app.modules.agent import front_door
            try:
                door = await front_door.handle(get_orchestrator(), user, body, known)
            except AccessDenied as e:
                raise _denied(e)
            except Conflict as e:
                raise _conflict(e)
            if door is not None:
                return _result(door)
        # The coordinating agent (agent audit step 2): a message with several tasks is planned, assigned to the specialists
        # and run in order with one combined reply; tasks only it handles (health check, hiring, record gaps...) too.
        # One ordinary task carries on to the specialist routes below.
        if body.page != "procurement" and not isinstance((body.params or {}).get("readiness_item"), dict):
            from app.modules.agent import coordinator
            coordinated = await coordinator.maybe_handle(get_orchestrator(), user, body, known)
            if coordinated is not None:
                # Written up in the Agent's own voice when an AI provider is set up; the figures are checked in code (voice.py)
                from app.modules.agent import voice
                return _result(await voice.polish(get_orchestrator(), user, body.business_id, coordinated, body.text))
        from app.modules.agent import procurement
        if procurement.should_route(body, conductor._thread(known, user["id"])):
            return _result(await procurement.run(get_orchestrator(), user, body, known))
        # Resolve a pending plan question before goal routing: "investors" is an audience answer here,
        # not a fresh request to open Funding Readiness.
        purpose = await _pending_business_plan_purpose(body, user)
        if purpose:
            try:
                plan_reply = await get_orchestrator().submit(AgentRequest(
                    requesting_actor_id=user["id"], business_id=body.business_id, source_channel=body.source_channel,
                    raw_input=body.text, requested_capability="business_plan_draft", params={"purpose": purpose},
                    locale=body.locale, history=[{"role": t.role, "content": t.content} for t in (body.history or [])[-12:]],
                ), email=user.get("email"))
            except AccessDenied as e:
                raise _denied(e)
            except Conflict as e:
                raise _conflict(e)
            return _result(plan_reply)
        # Read saved plans and replies to the plans list before routing into an
        # open funding conversation or treating a document noun as a creation request.
        plan_reply = await _plans_turn(user, body)
        if plan_reply is not None:
            return _result(plan_reply)
        # A plain-language business-plan request has a concrete workflow. Letting the free-form
        # conductor decide first meant "business plan for investors" could be mistaken for Funding
        # Readiness just because it mentions investors. The deterministic plan route below owns it.
        resolved_goal = _goals_for_routing.resolve(text=body.text) or {}
        resolved = resolved_goal.get("goal_key")
        direct_plan_task = resolved == "create_business_plan" and (resolved_goal.get("provenance") or {}).get("rule") == "task_rule:business_plan_draft"
        if not body.page and conductor.enabled(known) and not direct_plan_task:
            try:
                led = await conductor.turn(get_orchestrator(), user, body, known)
            except converse.OutOfCredits as e:
                return {"kind": "blocked", "reason_codes": ["credits_exhausted"], "upgrade": True, "message": agent_config.short_of(e.needed, e.have),
                        "actions": [{"label": "Top up", "to": "/pricing"}]}
            if led and led != conductor.PASS:
                return _result(led)
        # A follow-up stays in it unless it is plainly another task ("create an invoice for Mark" goes to its own flow)
        from app.modules.agent import converse_check
        check_topics = {goal: name for name, goal in converse_check.GOALS.items()}
        other = resolved not in (None, "need_funding", "launch", "test_idea") and resolved != converse_check.GOALS.get(body.page or "")
        if not other and not body.page and not converse.wants_funding(body.text):
            # QA 18 Dec (defect 4): plainly another specialist's work ("Add a customer called X", "record an expense") is never
            # taken by an open funding or launch conversation
            from app.modules.agent import coordinator as _coord, planner as _planner
            try:
                _p = _planner.plan(body.text, get_orchestrator().rt.clock().date(), known)
                other = any(t.source == "rules" and t.specialist not in _coord.CONVERSATION_SPECIALISTS for t in _p.tasks)
            except Exception:      # noqa: BLE001 - routing as before
                logger.info("planner read failed for %s", body.business_id, exc_info=True)
        # A receipt, an invoice, a quotation or another document is its own task, never the open funding or launch chat's (the
        # owner, 29 Oct: "receipt" became "I'll attach it to your pot selling launch plan")
        from app.modules.agent.intent import _GOAL_RULES as _task_rules
        _TASKS = {"receipt_send", "new_invoice", "enquiry_to_quote", "quote_to_cash", "payment_followup", "new_contract", "new_proposal", "new_purchase_order", "business_plan_draft"}
        from app.modules.agent.intent import asks_to_look as _status_q
        # QA 19 Dec: "where's the invoice I asked for" is asked about, never started again
        matched_task = not _status_q(body.text) and any(cap in _TASKS and rx.search(body.text) for cap, rx in _task_rules)
        semantic_task = None
        if body.page and not direct_plan_task and not matched_task:
            # A module Assistant must understand an answer in context too. For example, the owner may
            # have asked for an investor plan, then answered a follow-up with "it's for investors".
            # Classify the recent exchange, not just the last sentence or a fixed phrase list.
            try:
                recent = (body.history or [])[-8:]
                exchange = "\n".join(
                    f"{getattr(turn, 'role', '')}: {getattr(turn, 'content', '')}"
                    for turn in recent
                )
                classifier = get_orchestrator().rt.classifier
                candidates = [cap for cap in _TASKS if cap in WORKFLOWS]
                if classifier.available and candidates:
                    semantic_task = await asyncio.wait_for(
                        classifier.choose(
                            task=(
                                f"The user is on the {body.page} readiness page. Read the recent conversation and latest "
                                "message. Decide whether they are asking for a different supported business task, including "
                                "when their latest message answers a question about an earlier request. Interpret meaning, "
                                "not exact words. Choose a task only when the conversation clearly asks to do it; otherwise "
                                "choose continue_current_page."
                            ),
                            text=f"Recent conversation:\n{exchange}\nLatest message:\n{body.text}",
                            options=[*candidates, "continue_current_page"], user_id=user["id"],
                        ),
                        timeout=6.0,
                    )
            except Exception:      # noqa: BLE001 - semantic routing is an enhancement; the page flow remains available
                logger.info("semantic page routing unavailable", exc_info=True)
        semantic_plan_task = semantic_task == "business_plan_draft"
        matched_task = matched_task or semantic_task in _TASKS
        if direct_plan_task or semantic_plan_task or (matched_task and not converse.wants_funding(body.text)):
            other = True
            if body.page:
                # Keep cross-task work in this same conversation. Redirecting to /agent created a
                # fresh thread and discarded the question the user was answering.
                task_capability = ("business_plan_draft" if direct_plan_task or semantic_plan_task else semantic_task)
                if task_capability not in _TASKS:
                    task_capability = next((cap for cap, rx in _task_rules if cap in _TASKS and rx.search(body.text)), None)
                if task_capability in WORKFLOWS:
                    try:
                        task_reply = await get_orchestrator().submit(AgentRequest(
                            requesting_actor_id=user["id"], business_id=body.business_id,
                            source_channel=body.source_channel, raw_input=body.text,
                            requested_capability=task_capability,
                            params={"existing_plan": "new"} if task_capability == "business_plan_draft" else {},
                            locale=body.locale,
                            history=[{"role": t.role, "content": t.content} for t in (body.history or [])[-12:]],
                        ), email=user.get("email"))
                    except AccessDenied as e:
                        raise _denied(e)
                    except Conflict as e:
                        raise _conflict(e)
                    return _result(task_reply)
        # An earlier conversation opened from History carries on as it was (the owner, 27 Oct: "can't continue previous convo")
        earlier = [{"role": t.role, "content": t.content} for t in (body.history or [])[-12:]]
        was = next((k for t in reversed(earlier) if t["role"] == "user"
                    for k in (("funding" if converse.wants_funding(t["content"]) else "idea" if converse_idea.wants_idea(t["content"])
                               else "launch" if converse_launch.wants_launch(t["content"]) else
                               check_topics.get((_goals_for_routing.resolve(text=t["content"]) or {}).get("goal_key"))),) if k), None)
        clock = get_orchestrator().rt.clock()
        # Launch as a conversation too (the owner, 27 Oct: "let's do other flows"); funding words first, as before
        # An idea too (the owner's mockups, 27 Oct): "is it worth launching?" is the idea's, and so is "am I ready to launch?"
        # asked about the idea being tested
        in_idea = converse.in_conversation(known, user["id"], clock, "idea")
        active_check = next((name for name in converse_check.GOALS
                             if converse.in_conversation(known, user["id"], clock, name)), None)
        from app.modules.agent import coordinator as _coordinator
        own_risk = None if body.page else _coordinator.topic_risk(body.text, known, user["id"], clock)
        topic = (own_risk if own_risk else "funding" if converse.wants_funding(body.text) else "idea" if converse_idea.wants_idea(body.text) else
                 "idea" if in_idea and converse_launch.wants_launch(body.text) and not re.search(r"\b(?:new|another|second)\b", body.text, re.I) else
                 "launch" if converse_launch.wants_launch(body.text) else
                 check_topics.get(resolved) if resolved in check_topics else
                 None if other else "funding" if converse.in_conversation(known, user["id"], clock) else
                 "launch" if converse.in_conversation(known, user["id"], clock, "launch") else "idea" if in_idea else active_check or was)
        if body.page and not other:
            # A module page's own thread (the owner, 27 Oct: a launch reply was saved in the idea's chat): its own topic, unless the
            # message plainly belongs to another module, which is taken there and never answered here
            elsewhere = ("funding" if body.page != "funding" and converse.wants_funding(body.text) else
                         "idea" if body.page == "funding" and converse_idea.wants_idea(body.text) else
                         "launch" if body.page == "funding" and converse_launch.wants_launch(body.text) else
                         "idea" if body.page == "launch" and converse_idea.wants_idea(body.text) else None)
            if elsewhere:
                topic = elsewhere
            else:
                topic = body.page
        # The answer to the business plans' "Open one, or create a new one?" is theirs, never a funding or launch chat's that was
        # open (the owner, 28 Oct: "new one...yam farming" became "a new funding case for yam farming")
        said_last = [t["content"] for t in reversed(earlier) if t["role"] == "assistant"][:3]
        plan_talk = (_goals_for_routing.resolve(text=body.text) or {}).get("goal_key") == "create_business_plan"
        if (plan_talk or any(_PLANS_ASKED in str(x) for x in said_last[:1])) and not converse.wants_funding(body.text):
            topic = None
        # "Validate my idea" is the Idea Validation itself, as before (the owner, 28 Oct: "why is the validation not here? that
        # was how it was working"): its fields filled, its results to accept, modify or reject, and its approval waiting. The
        # idea page's own Assistant stays the quick conversation about the idea.
        from app.modules.agent.intent import _GOAL_RULES as _intent_rules
        validating = next((rx for cap, rx in _intent_rules if cap == "idea_validation"), None)
        if topic == "idea" and body.page != "idea" and validating is not None and validating.search(body.text):
            topic = None
        # Only for the idea being talked about ("validate my idea", "run the validation", "fill the form"); "validate an idea"
        # asks which first (the owner, 29 Oct)
        if topic == "idea":
            # "Test my idea: …" names the idea: that one is checked and validated, never the earlier one (the owner, 30 Oct)
            try:
                if await converse_idea.keep_named_idea(get_orchestrator(), body.business_id, body.text):
                    known = await get_orchestrator().rt.business.load(body.business_id) or {}
            except Exception:      # noqa: BLE001 - the conversation reads the idea as it is
                logger.info("named idea not kept for %s", body.business_id, exc_info=True)
        if topic == "idea" and re.search(r"\buse the estimated figures\b", body.text, re.I):
            return _result(await _use_estimates(user, body, known))
        offered_validation = any(t.role == "assistant" and re.search(r"\bvalidation\b", t.content, re.I)
                                 and re.search(r"\b(?:credits?|start|go ahead)\b", t.content, re.I)
                                 for t in (body.history or [])[-4:])
        confirm_validation = offered_validation and (_START_REPLY.match(body.text) or _NOT_NOW.match(body.text))
        if topic == "idea" and (_FILL_FORM.search(body.text) or confirm_validation):
            validated = await _validate_idea(user, body, known)
            if validated:
                return _result(validated)
        if topic:
            # The free checks talk on their own pages too (the owner, 30 Oct: "they should be in a chat")
            talk = {"funding": converse.turn, "launch": converse_launch.turn, "idea": converse_idea.turn,
                    **{k: converse_check.turn for k in converse_check.GOALS}}[topic]
            try:
                talked = await talk(orch=get_orchestrator(), user=user, business_id=body.business_id, text=body.text.strip(), history=earlier if "history" in body.model_fields_set else None,
                                    **({"plan_id": body.case_id} if topic == "launch" and body.page == "launch" and body.case_id else {}),
                                    **({"on_page": True} if topic == "launch" and body.page == "launch" else {}),
                                    **({"topic": topic} if topic in converse_check.GOALS else {}))
            except converse.OutOfCredits as e:
                # A written reply is 2 credits (the owner, 31 Oct): too few, said with Top up; nothing written, nothing charged
                return {"kind": "blocked", "reason_codes": ["credits_exhausted"], "upgrade": True, "message": agent_config.short_of(e.needed, e.have),
                        "actions": [{"label": "Top up", "to": "/pricing"}]}
            if talked and not body.page and topic in ("funding", "launch") and not talked.get("case_id"):
                # Nothing changed on it: still its conversation, on its own page (the owner, 3 Nov: "why didn't it switch to funding")
                try:
                    opened = await asyncio.wait_for(_case_to_open(user, body.business_id, topic), 4.0)
                    if opened:
                        talked = {**talked, "case_id": str(opened)}
                except Exception:      # noqa: BLE001 - slow or several plans: answered here
                    logger.info("no case to hand over to for %s", body.business_id, exc_info=True)
            if talked and not body.page and topic in ("funding", "launch") and talked.get("case_id"):
                # Workspaces remain available on request; the specialist's answer stays in this conversation.
                target = f"/{topic}/{talked['case_id']}"
                actions = list(talked.get("actions") or [])
                if not actions:
                    actions.append({"label": "View funding case" if topic == "funding" else "View launch plan", "to": target})
                talked = {**talked, "actions": actions}
            if talked:
                return _result(talked)
            if topic == "risks":
                # No model reply: Agent 7 answers from the records (agent audit 04), the same check's page one click away.
                # Rules only, never a second composer.
                try:
                    from app.modules.agent import analysis
                    orch_now = get_orchestrator()
                    data_now = await orch_now.visible_data(body.business_id)
                    today_now = orch_now.rt.clock().date()
                    register = analysis.risk_register(data_now, {}, today_now)
                    return _result({"kind": "answer", "conversational": True, "message": register["message"],
                                    "risks": register["data"], "specialist": {"agent": 7, "name": "Business Intelligence & Simulation"},
                                    "actions": [{"label": "View saved check", "to": converse_check.PAGE[topic]}]})
                except Exception:      # noqa: BLE001 - the plain message below still answers
                    logger.warning("risk register unavailable for %s", body.business_id, exc_info=True)
            if topic in converse_check.GOALS:
                # A specialist outage must not spawn a second composer in the main conversation.
                return _result({"kind": "answer", "conversational": True,
                                "message": "I couldn’t complete that check just now. Please try again; your conversation is still here.",
                                "actions": [{"label": "View saved check", "to": converse_check.PAGE[topic]}]})
    if body.text and not body.capability and body.business_id:
        # "Change the amount in my funding readiness to £60,000": a change to the one funding case, confirmed first, never a
        # new intake (the owner's QA, 15 Oct).
        from app.modules.agent import case_edit
        change = case_edit.read(body.text)
        if change:
            from app.modules.readiness import rules as _rr
            from app.modules.readiness.service import service_for
            try:
                await get_orchestrator().actor_for(user["id"], body.business_id, user.get("email"))
                cases = [r for r in await service_for(get_orchestrator()).store.list("subjects", body.business_id, kind=_rr.FUNDING, limit=20)
                         if r.get("status") not in ("archived", "cancelled")]
            except Exception:      # noqa: BLE001 - no access or no module: read as an ordinary message
                cases = []
            if cases:
                return _result(case_edit.proposal(sorted(cases, key=lambda r: str(r.get("created_at") or ""), reverse=True)[0], change))
    # Business risks: the one risk check everywhere (the owner, 24 Oct: "applying the fixing via all the agent"): the
    # dashboard Agent, Agent Centre and the Risk tile open the same chat as the landing page, read from the records and
    # asking only what they don't show. A business event (a concentration alert) still runs its own background check.
    from app.modules.agent import goals as _goals
    risky = body.capability == "risk_concentration" and body.source_channel in ("ui_action", "text", "voice") and not (body.params or {})
    if (body.text or "").strip() and not body.capability and body.source_channel in ("text", "voice"):
        risky = risky or ((_goals.resolve(text=body.text) or {}).get("goal_key") == "business_risks")
    if risky:
        return _result({"kind": "check", "capability": "risk_concentration", "goal_key": "business_risks",
                        "said": ((body.text or "").strip() or "Help me understand my business risks")[:500],
                        "message": "Business risks: I'll read what I can from your records and ask only what they don't show."})
    # Winning more customers: the same chat everywhere (the owner, 25 Oct: "the landing, dashboard and agent centre agents"),
    # read from the records and asking only what they don't show
    if (body.text or "").strip() and not body.capability and body.source_channel in ("text", "voice") \
            and (_goals.resolve(text=body.text) or {}).get("goal_key") == "more_customers":
        return _result({"kind": "check", "goal_key": "more_customers", "said": body.text.strip()[:500],
                        "message": "More customers: I'll read what I can from your records and ask only what they don't show."})
    if (body.text or "").strip() and not body.capability and body.source_channel in ("text", "voice") and body.business_id:
        # Business plans, one list everywhere (the owner, 27 Oct: "3 business plans" counted only the drafts; Blueprints had 10)
        planned = await _plans_turn(user, body)
        if planned is not None:
            return _result(planned)
    if (body.text or "").strip() and not body.capability and body.source_channel in ("text", "voice"):
        # A readiness question, or a funding need stated: answered from the case summary by rules, with buttons (G6)
        from app.modules.agent import readiness_answer
        kind = readiness_answer.asked_about(body.text)
        if kind:
            try:
                subjects = await _subjects_with_summary(user, body.business_id, kind)
            except Exception:      # noqa: BLE001 - no access or no module: an ordinary message
                subjects = None
            if subjects is not None:
                said = readiness_answer.answer(body.text, kind, subjects)
                if body.page and said.get("case_id"):
                    # Already on its page, with no model to answer (the owner, 2 Nov: "your next steps are on its page", nothing to press):
                    # the result and what's left, here in the chat
                    said = {**said, "message": str(said.get("message") or "").replace(" Your next steps are on its page.", " Next step: start with what's left below."),
                            "cards": [{"type": "result", "case_id": said["case_id"]}, {"type": "steps", "case_id": said["case_id"]}]}
                return _result(said)
    try:
        res = await get_orchestrator().submit(AgentRequest(
            requesting_actor_id=user["id"], business_id=body.business_id, source_channel=body.source_channel,
            source_reference=body.source_reference, raw_input=body.text, requested_capability=body.capability,
            params=body.params, transcript_confidence=body.transcript_confidence, confirmed=body.confirmed,
            locale=body.locale, recommendation_id=body.recommendation_id, background=body.background,
            history=[{"role": t.role, "content": t.content} for t in (body.history or [])[-6:]],
        ), email=user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)
    if res.get("kind") == "assistant" and (body.text or "").strip():
        idea = idea_mentioned(body.text)
        # §4 (R4): an idea mentioned in passing is never researched by itself, nor answered at a price: the paid work is
        # offered as buttons, and nothing is charged until the owner presses one.
        res = _idea_offer(idea) if idea else await _converse(user, body)
    return _result(res)


_MENTION = re.compile(r"\b(?:i(?:'m| am) (?:thinking|wondering) (?:about|of) (?:starting |opening |launching |running )?|i (?:have|had|got) (?:an |a new )?idea (?:for |about |of )?"
                      r"|my (?:new |other |next )?idea is |how about (?:starting |opening )?|what about (?:starting |opening )?)(?P<idea>an? [^.?!]{6,160})", re.I)


def idea_mentioned(text: str | None) -> str:
    """ "I'm thinking about starting a dog grooming van in Leeds" gives "a dog grooming van in Leeds"; "" otherwise."""
    m = _MENTION.search(str(text or ""))
    return m.group("idea").strip(" ,;:") if m else ""


def _idea_offer(idea: str) -> dict:
    params = {"answers": {"description": idea[:1].upper() + idea[1:]}}
    return {"kind": "answer", "conversational": False,
            "message": f"That sounds like a new idea: {idea}. I can score it, size its market or draft a plan for it whenever you like. Nothing has been started.",
            "offers": [{"label": "Score this idea", "capability": "idea_validation", "params": params},
                       {"label": "Size its market", "capability": "market_size", "params": params},
                       {"label": "Draft a business plan", "capability": "business_plan_draft", "params": params}]}


def _offer_tasks(text: str) -> list[tuple[str, str]]:
    """Up to three tasks that come close to what was asked, offered as buttons (never as something the chat did)."""

    words = set(re.findall(r"[a-z]+", (text or "").lower()))
    scored = sorted(((len(words & set(re.findall(r"[a-z]+", wf.title.lower()))), cap, wf.title) for cap, wf in WORKFLOWS.items()), reverse=True)
    return [(cap, title) for n, cap, title in scored[:3] if n]


def _no_answer(exc: Exception | None = None) -> dict:
    """No reply could be written. Never charged (the team's retest, 21 Dec: "Nothing was charged" while 2 credits went: the
    reply's held chat credit was kept because this read as an answer), and honest about why when the AI service is down."""
    from app.modules.agent.chat_agent import _provider_unavailable
    message = (_provider_unavailable(exc) if exc is not None else None) or \
        "I couldn't write an answer just now. Nothing was charged; please ask again."
    return {"kind": "answer", "credit_free": True, "message": message}


async def _converse(user: dict, body: AgentRequestIn) -> dict:
    """No task fits and the records don't answer it directly: the Agent answers in writing, from
    this business's labelled, plan-masked records and the conversation so far. This is the one
    place a model writes the reply, and the one place a chat answer is charged."""
    # The same low-risk social boundary works with the conductor enabled or disabled. A greeting
    # is conversation, not a business-data question and never an answer to a pending task field.
    from app.modules.agent.chat_agent import social_reply
    history = [{"role": getattr(t, "role", None) or (t.get("role") if isinstance(t, dict) else ""),
                "content": getattr(t, "content", None) or (t.get("content") if isinstance(t, dict) else "")}
               for t in (body.history or [])[-18:]]
    found = None
    if body.business_id:
        try:      # what needs the owner, so a greeting leads with it (attention.py)
            from app.modules.agent import attention
            found = await attention.for_owner(get_orchestrator(), user, body.business_id)
        except Exception:      # noqa: BLE001 - a plain greeting then
            found = None
    social = social_reply(body.text, history, found)
    if social:
        return {"kind": "answer", "message": social, "actions": [], "conversational": True}
    from app.modules.business_assistant.schemas import BusinessAssistantChatRequest
    from app.modules.business_assistant.service import chat_about_business
    turns = [{"role": t.role, "content": t.content} for t in body.history[-18:]] + [{"role": "user", "content": body.text.strip()}]
    try:
        out = await chat_about_business(user_id=user["id"], payload=BusinessAssistantChatRequest(messages=turns, workspace_id=body.business_id))
    except HTTPException as e:
        detail = e.detail if isinstance(e.detail, dict) else {}
        why = detail.get("error")
        if e.status_code == 402:
            if why == "INSUFFICIENT_CREDITS":
                return {"kind": "blocked", "reason_codes": ["credits_exhausted"], "upgrade": True,
                        "message": agent_config.short_of(detail.get("required", 2), detail.get("available", 0))}
            return {"kind": "blocked", "reason_codes": ["pricing_unavailable"], "upgrade": False,
                    "message": "Written answers aren't available right now because their price isn't set up. Nothing was charged; please tell support."}
        if e.status_code in (403, 404):
            raise
        return _no_answer(e)
    except Exception as exc:      # noqa: BLE001 - the model or its provider failed: the held credits were released
        logger.warning("agent written answer failed", exc_info=True)
        return _no_answer(exc)
    action = getattr(out, "action", None)
    if action:
        # E2: asked for something done: the task that does it runs, at its own price; the chat said nothing and cost nothing.
        if action in WORKFLOWS:
            return await get_orchestrator().submit(AgentRequest(
                requesting_actor_id=user["id"], business_id=body.business_id, source_channel="text", raw_input=body.text,
                requested_capability=action, background=body.background,
                history=[{"role": t.role, "content": t.content} for t in (body.history or [])[-6:]]), email=user.get("email"))
        return {"kind": "answer", "message": "That's something I can't do as a task yet. Nothing was changed.",
                "offers": [{"label": label, "capability": cap} for cap, label in _offer_tasks(body.text)]}
    # What the answer cost is never said with it: the sidebar balance and the Credits page show it (F3: every charge is
    # listed there, a written answer as much as a task, so the page is the record).
    used = int(getattr(out, "credits_used", 0) or 0)
    if used:
        await _note_answer_charge(body.business_id, body.text, used)
    reply = {"kind": "answer", "message": out.answer, "conversational": True}
    try:      # the next step, proposed with its buttons when the answer found a gap (the owner's QA, 15 Oct)
        data = await get_orchestrator().rt.business.load(body.business_id) or {}
        nxt = next_step(body.text, out.answer, data, body.business_id)
        if nxt:
            reply["message"] = (out.answer.rstrip() + " " + nxt["ask"]) if nxt["ask"].lower() not in out.answer.lower() else out.answer
            reply["offers"] = nxt["offers"]
    except Exception:      # noqa: BLE001 - the answer stands without a proposal
        logger.info("no next step for the answer", exc_info=True)
    return reply


_ABOUT_OFFERINGS = re.compile(r"\b(services?|products?|offerings?|catalogue|catalog|what (?:do|can) i (?:sell|offer))\b", re.I)


def catalogue_gaps(data: dict) -> list[str]:
    """What the business profile says it offers that is not in Catalogue > Products yet ("AI Automation Service")."""
    from app.modules.agent import answer_memory
    p = data.get("workspace_profile") or {}
    listed = {answer_memory.norm(x.get("name")) for x in (data.get("catalogue") or {}).get("products") or [] if isinstance(x, dict) and not x.get("archived")}
    named = [p.get("key_offering_focus")] + [(x.get("service_name") or x.get("name")) if isinstance(x, dict) else x for x in p.get("services") or []]
    out = []
    for name in named:
        name = " ".join(str(name or "").split())
        if len(name) >= 3 and answer_memory.norm(name) not in listed and name.lower() not in (o.lower() for o in out):
            out.append(name)
    return out[:2]


def next_step(asked: str, answer: str, data: dict, business_id: str) -> dict | None:
    """The one next step an answer leads to, as a question with its buttons. A question about what the business sells,
    with an offering on the profile that is not in the catalogue: add it, or create a new one."""
    if not (_ABOUT_OFFERINGS.search(asked or "") or re.search(r"\bcatalogue\b", answer or "", re.I)):
        return None
    gaps = catalogue_gaps(data)
    if not gaps:
        return None
    name = gaps[0]
    offers = [{"label": f"Add {name} to my catalogue", "post": {"url": f"/businesses/{business_id}/catalogue/from-check", "body": {"name": name}}},
              {"label": "Create a new service", "capability": "add_catalogue_item"}]
    if len(gaps) > 1:
        offers.insert(1, {"label": f"Add {gaps[1]} to my catalogue", "post": {"url": f"/businesses/{business_id}/catalogue/from-check", "body": {"name": gaps[1]}}})
    return {"ask": f"Do you want me to add {name} to your catalogue, or create a new service?", "offers": offers}


ANSWER_CHARGES_KEPT = 2000


async def _note_answer_charge(business_id: str, question: str, credits: int) -> None:
    """F3: a written answer's charge, with the question it answered, for the Credits page."""
    orch = get_orchestrator()
    entry = {"at": orch.rt.clock().isoformat(), "question": " ".join(str(question or "").split())[:60], "credits": int(credits)}

    def _apply(data: dict) -> None:
        kept = data.setdefault("agent_answer_charges", [])
        kept.append(entry)
        del kept[:-ANSWER_CHARGES_KEPT]
    try:
        await orch.rt.business.mutate(business_id, _apply)
    except Exception:      # noqa: BLE001 - the answer is never held up by its record
        logger.warning("answer charge not recorded for %s", business_id, exc_info=True)


class StartWorkflowIn(BaseModel):
    workflow_key: str
    params: dict[str, Any] = Field(default_factory=dict)
    source_channel: str = "ui_action"
    source_reference: str | None = None
    recommendation_id: str | None = None


@router.post("/businesses/{business_id}/workflows")
async def start_workflow(business_id: str, body: StartWorkflowIn, user=Depends(get_current_user)):
    if body.workflow_key not in WORKFLOWS:
        raise HTTPException(status_code=400, detail="Unknown workflow.")
    return await submit_request(AgentRequestIn(
        business_id=business_id, capability=body.workflow_key, params=body.params, source_channel=body.source_channel,
        source_reference=body.source_reference, recommendation_id=body.recommendation_id), user=user)


# ── Runs ─────────────────────────────────────────────────────────────────────

@router.get("/workflow-runs/{run_id}")
async def read_run(run_id: str, user=Depends(get_current_user)):
    _known_id(run_id)
    orch = get_orchestrator()
    # Everything the page shows, fetched together rather than one after another (nothing is
    # returned until the access check below has passed).
    first = await asyncio.gather(orch.rt.store.get_run(run_id), orch.rt.store.list_steps(run_id), orch.rt.store.list_approvals(run_id=run_id),
                                 orch.rt.store.list_audit(run_id), return_exceptions=True)
    if isinstance(first[0], dict) and first[0].get("business_id"):
        await asyncio.gather(orch.rt.store.get_policy(first[0]["business_id"]), orch.rt.business.record(first[0]["business_id"]), return_exceptions=True)
    try:
        run, actor = await orch._owned_run(run_id, user["id"], user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)
    # An open task reads as it should now: its question re-checked against the profile, and its
    # messages built from its records as they are, not from the sentence stored when it stopped.
    from app.modules.agent import current
    stored = run
    run = (await current.open_runs(orch, run["business_id"], [run], recheck=True))[0]
    now = orch.rt.clock()
    steps = current.refresh_steps(await orch.rt.store.list_steps(run_id), stored, run)
    approvals = await orch.rt.store.list_approvals(run_id=run_id)
    audit = await orch.rt.store.list_audit(run_id)
    attempts = [{k: s.get(k) for k in ("id", "seq", "step_key", "title", "state", "note", "error", "started_at", "finished_at")}
                | {"external": bool(s.get("external_ref"))} for s in sorted(steps, key=lambda s: s.get("seq") or 0)]
    latest: dict[str, dict] = {}
    for s in attempts:      # one entry per step: its latest state (full detail stays in the history)
        latest[s["step_key"]] = s
    order = list(dict.fromkeys(s["step_key"] for s in attempts))
    waiting_tool = next((a.get("tool_id") for a in approvals if a.get("status") == "pending"), None)
    can_edit = actor.can_prepare and run["status"] == "awaiting_approval" and waiting_tool in orch.EDITABLE_TOOLS
    await orch.pick_up(run)      # started in the background and left mid-step by a restart: carried on from here
    options = None
    if can_edit:
        # What the editor offers: the catalogue with its prices, and the customers on record.
        from app.modules.agent.tools import product_price
        record = await orch.rt.business.load(run["business_id"])
        cat = record.get("catalogue") or {}
        options = {
            "catalogue": [{"id": p.get("id"), "name": p.get("name"), "unit_price": product_price(p)} for p in cat.get("products") or [] if isinstance(p, dict) and p.get("name")],
            "customers": [{"id": c.get("id"), "name": c.get("name"), "email": c.get("email") or ""} for c in cat.get("customers") or [] if isinstance(c, dict) and c.get("id") and c.get("name")],
            "edited_by_you": ((run.get("state") or {}).get("last_edit") or {}).get("by") == user["id"],
            "document": {"send_quotation": "quotation", "send_invoice": "invoice", "send_contract": "contract",
                         "send_payment_reminder": "reminder", "send_receipt": "receipt", "send_proposal": "proposal",
                         "send_purchase_order": "purchase_order", "send_credit_note": "credit_note"}[waiting_tool],
            "wording": (run.get("state") or {}).get("document_edits") or {},
            "catalogue_offer": _catalogue_offer(run, next((a for a in approvals if a.get("status") == "pending"), None), record),
        }
    return {
        "run": _public_run(run),
        "draft_options": options,
        "steps": [latest[k] for k in order],
        "step_attempts": attempts,
        "messages_sent": sum(1 for s in attempts if s["external"]),
        "approvals": [{**{k: a.get(k) for k in ("id", "title", "tool_id", "payload", "payload_version", "status", "requester_id",
                                                "approver_id", "decided_at", "decided_note", "expires_at", "created_at")},
                       **summary_mod.approval_card(a, now)} for a in approvals],
        "history": [_public_audit(a) for a in audit if a["event_type"] != "guardrail_decision"],
        "can": {"approve": actor.can_send, "answer": actor.can_prepare, "retry": actor.can_prepare,
                "confirm_delivery": actor.can_send and run["status"] == "failed" and run.get("reason_code") == "delivery_unconfirmed",
                "fix_customer_email": actor.can_prepare and run["status"] == "failed" and run.get("reason_code") == "invalid_customer_destination",
                "cancel": actor.is_owner or (actor.can_prepare and run["requester_id"] == user["id"]),
                "edit_draft": can_edit},
    }


class ApprovalDecisionIn(BaseModel):
    note: str | None = Field(default=None, max_length=500)


@router.post("/workflow-runs/{run_id}/approvals/{approval_id}/approve")
async def approve_action(run_id: str, approval_id: str, body: ApprovalDecisionIn | None = None, user=Depends(get_current_user)):
    _known_id(run_id, approval_id)
    try:
        res = await get_orchestrator().decide_approval(run_id, approval_id, user["id"], True, (body.note if body else None), user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)
    return {"run": _public_run(res["run"]), "changed": res["changed"], "message": res.get("message")}


class ApproveWithEmailIn(BaseModel):
    email: str = Field(..., max_length=320)


@router.post("/workflow-runs/{run_id}/approvals/{approval_id}/approve-with-email")
async def approve_with_email(run_id: str, approval_id: str, body: ApproveWithEmailIn, user=Depends(get_current_user)):
    """[Approve and send] on a draft flagged "Email needed": the address saved on the customer, then approved and sent."""
    _known_id(run_id, approval_id)
    try:
        res = await get_orchestrator().approve_with_email(run_id, approval_id, user["id"], body.email, user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)
    return {"run": _public_run(res["run"]), "changed": res.get("changed"), "message": res.get("message")}


@router.post("/workflow-runs/{run_id}/approvals/{approval_id}/approve-without-sending")
async def approve_without_sending(run_id: str, approval_id: str, user=Depends(get_current_user)):
    """[Approve without sending]: approved and kept, nothing sent."""
    _known_id(run_id, approval_id)
    try:
        res = await get_orchestrator().approve_without_sending(run_id, approval_id, user["id"], user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)
    return {"run": _public_run(res["run"]), "changed": False, "message": res.get("message")}


class CatalogueOfferIn(BaseModel):
    add: bool = False


@router.post("/workflow-runs/{run_id}/catalogue-offer")
async def answer_catalogue_offer(run_id: str, body: CatalogueOfferIn, user=Depends(get_current_user)):
    """[Add] puts the draft's new items in Catalogue > Products at the draft's price (an item of the same name is never
    duplicated); [Not now] only closes the offer. Either way it is not offered again for this draft."""
    _known_id(run_id)
    orch = get_orchestrator()
    run = await orch.rt.store.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Not found.")
    try:
        actor, _policy = await orch.actor_for(user["id"], run["business_id"], user.get("email"))
    except Exception as e:      # noqa: BLE001 - no access reads as not found
        raise HTTPException(status_code=404, detail="Not found.") from e
    if not getattr(actor, "can_prepare", False):
        raise HTTPException(status_code=403, detail="You can't change this workspace's catalogue.")
    record = await orch.rt.business.load(run["business_id"])
    approvals = await orch.rt.store.list_approvals(run_id=run_id, status="pending")
    offer = _catalogue_offer(run, approvals[0] if approvals else None, record)
    added: list[str] = []
    if body.add and offer:
        from datetime import datetime, timezone
        from app.modules.agent import answer_memory
        now = datetime.now(timezone.utc)

        def _put(d: dict) -> None:
            products = d.setdefault("catalogue", {}).setdefault("products", [])
            for o in offer:
                if any(isinstance(p, dict) and not p.get("archived") and answer_memory.norm(p.get("name")) == answer_memory.norm(o["name"]) for p in products):
                    continue
                products.insert(0, {"id": str(uuid.uuid4()), "name": o["name"], "type": "product", "description": "", "base_price": o["unit_price"],
                                    "cost_of_sales": None, "discount": 0, "freight_cost": 0, "marketplace_listed": False, "archived": False,
                                    "created_by_agent": True, "agent_run_id": run_id, "created_at": now.isoformat(),
                                    "provenance": f"Added from your draft, {now.day} {now.strftime('%b')}"})
                added.append(o["name"])
        await orch.rt.business.mutate(run["business_id"], _put)
    await orch.rt.store.update_run(run_id, {"state": {**(run.get("state") or {}), "catalogue_offer_done": "added" if body.add else "not_now"}})
    return {"added": added, "message": (f"Added to your catalogue: {', '.join(added)}." if added else "Okay, not now.")}


@router.post("/workflow-runs/{run_id}/approvals/{approval_id}/reject")
async def reject_action(run_id: str, approval_id: str, body: ApprovalDecisionIn | None = None, user=Depends(get_current_user)):
    _known_id(run_id, approval_id)
    try:
        res = await get_orchestrator().decide_approval(run_id, approval_id, user["id"], False, (body.note if body else None), user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)
    return {"run": _public_run(res["run"]), "changed": res["changed"], "message": res.get("message")}


class DraftEditIn(BaseModel):
    items: list[dict[str, Any]] | None = None       # [{name, quantity, unit_price, product_id?}]
    vat_rate: float | None = None
    notes: str | None = Field(default=None, max_length=2000)
    customer_id: str | None = Field(default=None, max_length=80)
    customer_email: str | None = Field(default=None, max_length=254)
    valid_until: str | None = Field(default=None, max_length=10)       # YYYY-MM-DD
    payment_terms_days: int | None = None
    discount: dict[str, Any] | None = None           # {"type": "percent" | "amount", "value": n}; value 0 removes it
    due_date: str | None = Field(default=None, max_length=10)          # invoices
    description: str | None = Field(default=None, max_length=4000)     # contracts: what is agreed
    total: float | None = None                       # contracts: the value
    problem: str | None = Field(default=None, max_length=4000)         # proposals
    solution: str | None = Field(default=None, max_length=6000)
    timeline: str | None = Field(default=None, max_length=200)
    delivery_date: str | None = Field(default=None, max_length=10)     # purchase orders
    reason: str | None = Field(default=None, max_length=500)           # credit notes
    refund_amount: float | None = None
    message: str | None = Field(default=None, max_length=1500)         # reminders and receipts: the owner's own wording
    amount_requested: float | None = None            # reminders: the amount asked for now


@router.post("/workflow-runs/{run_id}/draft")
async def edit_draft(run_id: str, body: DraftEditIn, user=Depends(get_current_user)):
    """Edit draft while it waits for approval: creates a new payload version and invalidates
    the pending approval, which must then be approved again (AC-09)."""
    _known_id(run_id)
    try:
        run = await get_orchestrator().edit_draft(run_id, user["id"], body.model_dump(exclude_unset=True), user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)
    return {"run": _public_run(run)}


class RunInputIn(BaseModel):
    answers: dict[str, Any] = Field(default_factory=dict)
    background: bool = False


@router.post("/workflow-runs/{run_id}/input")
async def answer_run(run_id: str, body: RunInputIn, user=Depends(get_current_user)):
    _known_id(run_id)
    try:
        return {"run": _public_run(await get_orchestrator().provide_input(run_id, user["id"], body.answers, user.get("email"), background=body.background))}
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)


class ReadIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    answers: dict = Field(default_factory=dict)
    field: str | None = None


@router.post("/workflow-runs/{run_id}/read")
async def read_answer(run_id: str, body: ReadIn, user=Depends(get_current_user)):
    """Everything an answer says, read by the model for the task's other questions too (the owner, 31 Oct: "you're smart and
    can pick things you didn't even ask for… and don't ask them again"): {field: value} for the questions it answers."""
    _known_id(run_id)
    orch = get_orchestrator()
    try:
        run, _actor = await orch._owned_run(run_id, user["id"], user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    fields = ((run.get("pending_question") or {}).get("fields")) or []
    if not fields:
        return {"values": {}}
    from app.modules.agent import business as _bz, extraction
    from app.modules.agent.orchestrator import extraction_defaults
    try:
        data = await orch.rt.business.load(run["business_id"]) or {}
        today = _bz.local_now(data, orch.rt.clock()).date()
        allowed={f["key"] for f in fields}
        context={k:v for k,v in {**((run.get("state") or {}).get("answers") or {}),**body.answers}.items() if k in allowed}
        history=[{"role":"assistant","content":f"Current task: {run.get('title') or run.get('workflow_key')}. Asked field: {body.field if body.field in allowed else ''}. Only interpret the latest reply; keep already stated amounts unless explicitly corrected."}]
        history += [{"role":"user","content":f"Already supplied {k}: {json.dumps(v,ensure_ascii=False,default=str)}"} for k,v in context.items() if v not in (None,"",[])]
        read = await asyncio.wait_for(extraction.understand(orch.rt.classifier, run.get("workflow_key") or "", body.text, data, today, user["id"],history=history), timeout=20)
    except Exception:      # noqa: BLE001 - the answer still counts for the question asked
        return {"values": {},"by":"unavailable"}
    if read.get("by") != "model":
        return {"values": {},"by":"unavailable"}
    filled = extraction_defaults(fields, read.get("fields") or {}, {})
    values={f["key"]: f.get("suggested") if f.get("type")=="line_items" else f.get("default") for f in filled
            if f["key"] in (read.get("fields") or {})}
    return {"values":{k:v for k,v in values.items() if v not in (None,"",[])},"by":"model"}


class CustomerEmailIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)


@router.post("/workflow-runs/{run_id}/customer-email")
async def fix_customer_email(run_id: str, body: CustomerEmailIn, user=Depends(get_current_user)):
    """A task stopped for want of a usable customer email: save one and carry on."""
    _known_id(run_id)
    try:
        run = await get_orchestrator().fix_customer_email(run_id, user["id"], body.email, user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)
    return {"run": _public_run(run)}


class DeliveryDecisionIn(BaseModel):
    outcome: str      # delivered | resend


@router.post("/workflow-runs/{run_id}/delivery")
async def resolve_delivery(run_id: str, body: DeliveryDecisionIn, user=Depends(get_current_user)):
    """After an unconfirmed send that is too old to retry: was it delivered, or send it again?"""
    _known_id(run_id)
    try:
        run = await get_orchestrator().resolve_delivery(run_id, user["id"], body.outcome.strip().lower(), user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)
    return {"run": _public_run(run)}


class InvoiceStateIn(BaseModel):
    state: str                                              # disputed | voided | cancelled | credited | reopen
    reason: str | None = Field(default=None, max_length=500)
    date: str | None = None                                 # YYYY-MM-DD; today when omitted


@router.post("/businesses/{business_id}/invoices/{invoice_id}/state")
async def set_invoice_state(business_id: str, invoice_id: str, body: InvoiceStateIn, user=Depends(get_current_user)):
    """Mark an invoice disputed, voided, cancelled or credited, or reopen it."""
    try:
        invoice = await get_orchestrator().set_invoice_state(business_id, invoice_id, user["id"], body.state.strip().lower(),
                                                             body.reason, body.date, user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)
    return {"invoice": invoice}


class ManualReceiptIn(BaseModel):
    sent_to: list[str] = Field(min_length=1, max_length=20)
    message_id: str | None = Field(default=None, max_length=200)
    payment_ids: list[str] | None = Field(default=None, max_length=1000)


@router.post("/businesses/{business_id}/invoices/{invoice_id}/receipt-sent")
async def record_manual_receipt(business_id: str, invoice_id: str, body: ManualReceiptIn, user=Depends(get_current_user)):
    """A receipt the owner emailed themselves (Share Receipt): issued and marked sent, like one the Agent sends."""
    try:
        done = await get_orchestrator().record_manual_receipt(business_id, invoice_id, user["id"], body.sent_to, body.message_id, user.get("email"), payment_ids=body.payment_ids)
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)
    return {"receipts": done}


@router.post("/workflow-runs/{run_id}/cancel")
async def cancel_run(run_id: str, user=Depends(get_current_user)):
    _known_id(run_id)
    try:
        return {"run": _public_run(await get_orchestrator().cancel(run_id, user["id"], user.get("email")))}
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)


@router.post("/workflow-runs/{run_id}/retry")
async def retry_run(run_id: str, user=Depends(get_current_user)):
    _known_id(run_id)
    try:
        return {"run": _public_run(await get_orchestrator().retry(run_id, user["id"], user.get("email")))}
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)


# ── Business-scoped views ────────────────────────────────────────────────────

PAGE_SIZE = 10      # rows in a page of any list (tasks, documents); the pages on screen use the same number


def _page(limit: int | None, offset: int, page: int | None) -> tuple[int | None, int]:
    """?page=3 means the third page of PAGE_SIZE rows; an explicit limit/offset is taken as given."""
    if page is None:
        return limit, offset
    size = limit or PAGE_SIZE
    return size, (page - 1) * size


_DOCUMENT_KINDS = (
    # (kind, label, where it is kept, the task-state key that points at it)
    ("quotation", "Quotation", None, "quote_id"), ("invoice", "Invoice", "invoices", "invoice_id"), ("contract", "Contract", "contracts", "contract_id"),
    ("proposal", "Proposal", "proposals", "document_id"), ("purchase_order", "Purchase order", "purchase_orders", "document_id"),
    ("credit_note", "Credit note", "credit_notes", "document_id"),
)
_DOCUMENT_STATUS = {"draft": "Draft", "sent": "Sent", "viewed": "Viewed", "accepted": "Accepted", "won": "Accepted", "declined": "Declined", "lost": "Declined",
                    "paid": "Paid", "pending": "Sent, awaiting signature", "signed": "Signed", "credited": "Credited", "void": "Voided", "voided": "Voided",
                    "cancelled": "Cancelled", "canceled": "Cancelled", "disputed": "Disputed", "expired": "Expired", "overdue": "Overdue", "partial": "Part paid"}
# The same stored word means different things on different documents: a contract that is "pending"
# is out for signature, an invoice that is "pending" is waiting to be paid.
_STATUS_BY_KIND = {
    "invoice": {"pending": "Awaiting payment", "unpaid": "Awaiting payment", "partially_paid": "Part paid", "signed": "Sent"},
    "quotation": {"pending": "Sent, awaiting reply", "signed": "Accepted"},
    "proposal": {"pending": "Sent, awaiting reply", "signed": "Accepted"},
    "purchase_order": {"pending": "Sent to supplier", "sent": "Sent to supplier", "signed": "Confirmed"},
    "credit_note": {"pending": "Issued", "sent": "Sent"},
}


def _document_reference(kind: str, rec: dict, data: dict) -> str:
    """The number the document is known by everywhere else: never a bare record id."""
    if kind == "invoice":
        from app.modules.agent import current
        number = current.document_number(rec, data, {"invoice_id": rec.get("id")})
        if number:
            return number
    stored = str(rec.get("reference") or rec.get("quotation_id") or rec.get("invoice_number") or "").strip()
    if stored:
        return stored
    # No number was ever given: named as Business Operations names it.
    prefix = {"quotation": "QUO", "invoice": "INV", "contract": "CON", "proposal": "PRO", "purchase_order": "PO", "credit_note": "CN"}[kind]
    return f"{prefix}-{str(rec['id'])[:8].upper()}"


@router.get("/businesses/{business_id}/agent/documents")
@_reads_once
async def list_documents(
    business_id: str,
    only: str | None = Query(default=None, alias="kind"),       # quotation | invoice | contract | proposal | purchase_order | credit_note | receipt
    search: str | None = Query(default=None, alias="q", max_length=120),      # words to find in the number, party, status or amount
    order: str = Query(default="newest"),                       # newest | oldest (by the document's date)
    limit: int | None = Query(default=None, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    page: int | None = Query(default=None, ge=1),               # or a page number: PAGE_SIZE rows each
    user=Depends(get_current_user),
):
    """Every quotation, invoice, contract, proposal, purchase order, credit note and receipt on
    record, newest first, with its status, the task that is handling it and whether its draft
    can be edited now."""
    limit, offset = _page(limit, offset, page)
    orch = get_orchestrator()
    try:
        actor, _policy = await orch.actor_for(user["id"], business_id, user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)
    from app.modules.agent import business as bz
    from app.modules.agent.tools import _currency
    data, runs, (pending, _awaiting) = await asyncio.gather(
        orch.visible_data(business_id), orch.rt.store.list_runs(business_id, limit=500),
        summary_mod.waiting_for_approval(orch.rt.store, business_id, orch.rt.clock()))
    fin = data.get("financials") or {}
    waiting = {a["run_id"]: a for a in pending}
    items: list[dict] = []
    source_errors = []

    def task_for(key: str, record: dict) -> dict | None:
        """The task handling this document: one waiting for approval first, else the newest."""
        mine = [r for r in runs if str((r.get("state") or {}).get(key) or "") == str(record.get("id")) or (record.get("agent_run_id") and r["id"] == record.get("agent_run_id"))]
        mine.sort(key=lambda r: (r["id"] in waiting, r.get("created_at") or ""), reverse=True)
        return mine[0] if mine else None

    for kind, label, collection, key in _DOCUMENT_KINDS:
        records = bz.quotes_of(data) if kind == "quotation" else [r for r in fin.get(collection) or [] if isinstance(r, dict)]
        for rec in records:
            if rec.get("archived") or not rec.get("id"):
                continue
            run = task_for(key, rec)
            approval = waiting.get(run["id"]) if run else None
            # Only the approval for this very document counts (a quote-to-invoice task has several documents over its life).
            if approval and str((approval.get("payload") or {}).get({"quotation": "quote_id", "invoice": "invoice_id", "contract": "contract_id", "proposal": "proposal_id",
                                                                    "purchase_order": "purchase_order_id", "credit_note": "credit_note_id"}[kind]) or "") != str(rec["id"]):
                approval = None
            hold = bz.invoice_hold(rec) if kind == "invoice" else None
            status = (hold or {}).get("state") or bz.status_of(rec) or "draft"
            if kind == "invoice" and status == "sent" and bz.invoice_outstanding(rec) > 0 and (bz.parse_day(rec.get("due_date")) or orch.rt.clock().date()) < orch.rt.clock().date():
                status = "overdue"
            items.append({
                "kind": kind, "kind_label": label, "id": rec["id"], "reference": _document_reference(kind, rec, data),
                "party": rec.get("customer_name") or rec.get("party_name") or rec.get("recipient") or "", "total": bz.invoice_total(rec), "currency": _currency(rec, data),
                "status": "awaiting_approval" if approval else status,
                "status_label": "Waiting for your approval" if approval else (_STATUS_BY_KIND.get(kind, {}).get(status)
                                                                                  or _DOCUMENT_STATUS.get(status, status.replace("_", " ").capitalize())),
                "date": str(rec.get("issued_at") or rec.get("created_at") or "")[:10], "updated_at": rec.get("updated_at") or rec.get("created_at"),
                "run_id": run["id"] if run else None, "approval_id": approval["id"] if approval else None,
                "can_edit": bool(approval and actor.can_prepare and approval.get("tool_id") in orch.EDITABLE_TOOLS),
                "from_agent": bool(rec.get("agent_run_id") or run),
            })
    # Receipts are issued against payments on invoices.
    for inv in fin.get("invoices") or []:
        for p in (inv.get("payments") or []) if isinstance(inv, dict) and not inv.get("archived") else []:
            receipt = (p or {}).get("receipt") or {}
            if not receipt.get("number"):
                continue
            run = next((r for r in sorted(runs, key=lambda r: (r["id"] in waiting, r.get("created_at") or ""), reverse=True)
                        if str((r.get("state") or {}).get("invoice_id") or "") == str(inv.get("id")) and r.get("workflow_key") in ("receipt_send", "quote_to_cash", "new_invoice")), None)
            approval = waiting.get(run["id"]) if run else None
            if approval and (approval.get("payload") or {}).get("receipt_number") != receipt["number"]:
                approval = None
            sent = bool(receipt.get("sent_at"))
            items.append({
                "kind": "receipt", "kind_label": "Receipt", "id": f"{inv.get('id')}:{p.get('id')}", "reference": receipt["number"], "party": inv.get("customer_name") or "",
                "total": bz.money(p.get("amount")), "currency": _currency(inv, data), "status": "awaiting_approval" if approval else ("sent" if sent else "draft"),
                "status_label": "Waiting for your approval" if approval else ("Sent" if sent else "Issued, not sent"),
                "date": str(receipt.get("issued_at") or receipt.get("created_at") or p.get("paid_at") or "")[:10],
                "updated_at": receipt.get("sent_at") or receipt.get("issued_at") or receipt.get("created_at") or p.get("paid_at"),
                "run_id": run["id"] if run else None, "approval_id": approval["id"] if approval else None,
                "can_edit": bool(approval and actor.can_prepare), "from_agent": bool(run),
            })
    # B9: what the Agent prepared for review (a funding pack, a business plan, a sales letter) is a document too: listed
    # here, with the way to open it, from the task that made it.
    for r in runs:
        kind = _PREPARED_KINDS.get(r.get("workflow_key") or "")
        out = (r.get("state") or {}).get("outcome") or {}
        if not kind or r.get("status") != "succeeded" or out.get("reused") or not out.get("links") or (r.get("state") or {}).get("refunded"):
            continue      # refunded: it never reached the owner (F1), so it is not one of their documents
        if r.get("workflow_key") == "business_plan_draft":
            continue      # business plans: from the one list of plans, below (the owner, 27 Oct: 10 here, 8 in Blueprints)
        label, part = kind
        made = out.get(part) if isinstance(out.get(part), dict) else {}
        named = ", ".join(out.get("documents") or []) if part == "documents" else (made.get("title") or label)
        items.append({
            "kind": r["workflow_key"], "kind_label": label, "id": f"run:{r['id']}", "reference": named or label, "party": "", "total": None,
            "currency": None, "status": "prepared", "status_label": "Ready for your review", "date": str(r.get("completed_at") or r.get("updated_at") or "")[:10],
            "updated_at": r.get("completed_at") or r.get("updated_at"), "run_id": r["id"], "approval_id": None, "can_edit": False, "from_agent": True,
            "to": out["links"][0].get("to"),
        })
    try:
        from app.modules.agent.readiness_packs import document_rows
        readiness = await document_rows(orch,user,business_id)
        pack_subjects = {row["subject_id"] for row in readiness}
        items = [item for item in items if not (item.get("kind") == "funding_pack_draft" and str(item.get("id") or "").startswith("run:") and any(f"/funding/{cid}?" in str(item.get("to") or "") for cid in pack_subjects))]
        items.extend(readiness)
    except Exception:
        source_errors.append("readiness_documents")
        logger.warning("Readiness documents could not be included in the document list",exc_info=True)
    # Business plans as Blueprints lists them: one row a plan (its older copies are versions), named for its business
    from app.modules.agent import plans as plans_mod
    for p in (await plans_mod.for_business(orch, user, business_id, data))["items"]:
        items.append({
            "kind": "business_plan_draft", "kind_label": "Business plan", "id": f"plan:{p['id']}", "reference": p["title"], "party": "", "total": None, "currency": None,
            "status": "prepared" if p["needs_review"] else "saved", "status_label": "Ready for your review" if p["needs_review"] else "Saved in Blueprints",
            "date": str(p.get("updated_at") or "")[:10], "updated_at": p.get("updated_at"), "run_id": None, "approval_id": None, "draft_id": p.get("draft_id"),
            "versions": len(p.get("versions") or []), "can_edit": False, "from_agent": True, "to": p.get("to"),
        })
    # Waiting for approval first; then newest first by the document's own date (its last change breaks a tie).
    items.sort(key=lambda d: (d["status"] == "awaiting_approval", str(d.get("date") or ""), str(d.get("updated_at") or "")), reverse=True)
    # A number held by two documents of a kind is said, so it can be put right (it should never happen for new ones).
    held: dict[tuple[str, str], int] = {}
    for d in items:
        held[(d["kind"], d["reference"].upper())] = held.get((d["kind"], d["reference"].upper()), 0) + 1
    for d in items:
        d["duplicate_number"] = held[(d["kind"], d["reference"].upper())] > 1 and d["kind"] not in _PREPARED_KINDS
    counts: dict[str, int] = {}
    for d in items:
        counts[d["kind"]] = counts.get(d["kind"], 0) + 1
    everything = len(items)
    if only:
        items = [d for d in items if d["kind"] == only]
    words = [w for w in str(search or "").lower().split() if w]
    if words:
        items = [d for d in items if all(w in f"{d['kind_label']} {d['reference']} {d['party']} {d['status_label']} {d['total']}".lower() for w in words)]
    if order == "oldest":      # what waits for approval still leads; the rest oldest first
        items.sort(key=lambda d: (d["status"] != "awaiting_approval", str(d.get("date") or ""), str(d.get("updated_at") or "")))
    if limit is not None:
        # `total` is what matches the filter and search; `all_total` and `counts` are every document, for the tab and the type list.
        return {"items": items[offset:offset + limit], "counts": counts, "total": len(items), "all_total": everything, "limit": limit, "offset": offset,
                "source_errors": source_errors, "kinds": _document_kinds()}
    return {"items": items[:300], "counts": counts, "total": len(items), "all_total": everything, "source_errors": source_errors, "kinds": _document_kinds()}


# B9: documents the Agent prepares for review, by the task that makes them: (label, where the outcome keeps it).
_PLANS_ASKED = "Open one, or create a new one?"
_MAKE_NEW = re.compile(r"\b(?:create|start|write|draft|make)\b.{0,20}\b(?:new|another)\b|\bnew (?:business )?plan\b|\b(?:a )?new one\b", re.I)
_NEW_PLAN = re.compile(r"\b(?:new|another|create|start|write|draft|make)\b", re.I)
_DOUBT = re.compile(r"\b(?:but you said|you said|i thought|only (?:have|had)|that'?s (?:not right|wrong)|isn'?t right|why (?:only|did you say)|how come)\b", re.I)
_FILLER = re.compile(r"\b(?:please|can you|could you|i want|i'd like|let'?s|(?:create|start|write|draft|make)(?: me)?(?: a| an)?(?: new| another)?(?: one)?|a new one|new one|another one|"
                     r"business plan|plan|for|called|named|about|it'?s|it is)\b", re.I)


def _named_in(text: str) -> str:
    """What a new plan is for, as said with the ask ("create a new one, Drone cleaning" is "Drone cleaning")."""
    left = " ".join(_FILLER.sub(" ", str(text or "")).replace(",", " ").split()).strip(" .!?:")
    return left[:80] if len(left) >= 3 else ""


async def _plans_turn(user: dict, body) -> dict | None:
    """A business plan asked for, a new one asked for after the list, or the list questioned: answered from the one list of
    plans (agent/plans.py). None when the message is about something else."""
    from app.modules.agent import goals as _goals, plans as plans_mod
    text = str(body.text or "").strip()
    said = [t.content or "" for t in reversed(body.history or []) if t.role == "assistant"][:3]
    after_list = any(_PLANS_ASKED in x for x in said)
    resolution = _goals.resolve(text=text) or {}
    goal = resolution.get("goal_key")
    if goal not in (None, "create_business_plan"):
        return None      # about something else ("Validate a new idea"): never an answer to the plans' question (the owner, 29 Oct)
    asked = goal == "create_business_plan"
    direct_plan_task = asked and bool(re.search(r"\b(?:create|draft|write|prepare|generate|make)\b.*\bbusiness plans?\b", text, re.I))
    if asked and (_MAKE_NEW.search(text) or direct_plan_task):
        after_list = True      # "create a new business plan": a new one, whatever was said before (the owner, 28 Oct)
    if not asked and not after_list:
        return None
    try:
        await get_orchestrator().actor_for(user["id"], body.business_id, user.get("email"))
        listed = await plans_mod.for_business(get_orchestrator(), user, body.business_id)
    except Exception:      # noqa: BLE001 - no access: an ordinary message
        return None
    items, n, waiting = listed["items"], listed["total"], listed["needs_review"]
    if after_list and _DOUBT.search(text):
        # Questioned: what each number counts, said plainly (the owner, 27 Oct: "but you said I only have 3" got the same reply)
        names = ", ".join(f"“{i['subject']}”" for i in items[:8])
        return {"kind": "answer", "conversational": False, "message":
                f"Sorry, I wasn't clear. {waiting} of your plans {'is' if waiting == 1 else 'are'} waiting for your review; you have {n} business plan{'s' if n != 1 else ''} in all: {names}."
                + (f" And {n - 8} more." if n > 8 else "") + " Would you like to open one, or create a new one?",
                "offers": [{"label": f"Open “{i['subject'][:32]}”", "to": i["to"]} for i in items[:3]] + [{"label": "Create a new one", "capability": "business_plan_draft", "params": {"existing_plan": "new"}}]}
    if after_list and (_NEW_PLAN.search(text) or direct_plan_task or (not asked and _named_in(text))):
        # A new one, said: started, never asked again whether to open the old one (the owner, 27 Oct). Named with it, it is for that
        name = "" if direct_plan_task else _named_in(text)
        purpose = "investors" if direct_plan_task and re.search(r"\binvestors?\b", text, re.I) else None
        params = {"existing_plan": "new", **({"purpose": purpose} if purpose else {}), **({"plan_for": "new", "idea": name} if name else {})}
        return await get_orchestrator().submit(AgentRequest(
            requesting_actor_id=user["id"], business_id=body.business_id, source_channel="ui_action", raw_input=f"Business plan for {name}" if name else text,
            requested_capability="business_plan_draft", params=params, locale=body.locale,
            history=[{"role": t.role, "content": t.content} for t in (body.history or [])[-6:]]), email=user.get("email"))
    if asked and not n and re.match(r"^(?:do|does|have|has|how many|what|which|show|list)\b", text, re.I):
        return {"kind": "answer", "message": "You have no saved business plans yet.",
                "offers": [{"label": "Create a new one", "capability": "business_plan_draft", "params": {"existing_plan": "new"}}]}
    if not asked or not n:
        return None
    shown = items[:5]
    names = ", ".join(i["subject"] for i in shown)      # plain names, never quoted labels (the owner's rule)
    head = f"You have {n} business plan{'s' if n != 1 else ''}" + (f", {waiting} waiting for your review" if waiting else "") + f": {names}"
    return {"kind": "answer", "conversational": False, "message": head + (f", and {n - 5} more" if n > 5 else "") + f". {_PLANS_ASKED}",
            "offers": [{"label": f"Open {i['subject'][:32]}", "to": i["to"]} for i in shown[:3]]
                      + [{"label": "Create a new one", "capability": "business_plan_draft", "params": {"existing_plan": "new"}}]}


async def _plans_waiting(user: dict, business_id: str) -> list[dict]:
    """The business plans the Agent drafted that wait for the owner's review, newest first: {name, short, to}."""
    from app.modules.agent import drafts
    try:
        await get_orchestrator().actor_for(user["id"], business_id, user.get("email"))
        data = await get_orchestrator().rt.business.load(business_id) or {}
    except Exception:      # noqa: BLE001 - no access: an ordinary message
        return []
    out = []
    for d in sorted((x for x in drafts.pending(data) if x.get("kind") == "business_plan"), key=lambda x: str(x.get("updated_at") or ""), reverse=True):
        c = drafts.card(d)
        name = str(c["title"]).split(": ", 1)[-1] if ": " in str(c["title"]) else str(c["title"])
        if c.get("to"):
            out.append({"name": name, "short": name if len(name) <= 32 else name[:32].rsplit(" ", 1)[0] + "…", "to": c["to"]})
    return out


_PREPARED_KINDS = {"launch_pack_document":("Launch pack document","document"), "funding_pack_draft": ("Funding pack", "documents"), "business_plan_draft": ("Business plan", "plan"),
                   "sales_letter_draft": ("Sales letter", "sales_letter")}


def _document_kinds() -> list[dict]:
    return ([{"key": k, "label": l} for k, l, _c, _s in _DOCUMENT_KINDS] + [{"key": "receipt", "label": "Receipt"}]
            + [{"key": k, "label": l} for k, (l, _part) in _PREPARED_KINDS.items()])


async def _rates_refreshed(business_id: str) -> bool:
    """True when today's exchange rates were just stored (documents in other currencies than the workspace's): the totals
    are worked out again in them. At most once a day per workspace; never a reason for a page to fail."""
    try:
        from app.modules.agent import fx
        orch = get_orchestrator()
        data = await orch.rt.business.load(business_id) or {}
        before = (data.get("fx_rates") or {}).get("date")
        if not fx.currencies_used(data):
            return False
        after = await fx.ensure(orch, business_id, data)
        return bool(after and after.get("date") != before)
    except Exception:      # noqa: BLE001
        logger.info("rates not refreshed for %s", business_id, exc_info=True)
        return False


@router.get("/businesses/{business_id}/agent/summary")
@_reads_once
async def agent_summary(business_id: str, user=Depends(get_current_user)):
    try:
        s = await summary_mod.build_summary(get_orchestrator(), user["id"], business_id, user.get("email"), refresh_rates=True)
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)
    s["active_runs"] = [_public_run(r) for r in s["active_runs"]]
    # The free plan sees that there is an insight, not the insight (the dashboard does the same). If the plan can't be
    # read, the details stay hidden: never shown by mistake, and the summary still loads.
    from app.modules.agent.dashboard import vague_for_free
    try:
        free = s["entitlement"].get("plan") == "explorer"
    except Exception:      # noqa: BLE001
        logger.warning("plan not read for the summary of %s", business_id, exc_info=True)
        free = True
    if free:
        s["insights"] = vague_for_free(s.get("insights") or [])
    try:      # the greeting's figures: never a reason for the summary to fail
        s["briefing"] = await _briefing(user, business_id, s.get("needs_approval_count") or 0)
        s.update({k: s["briefing"][k] for k in ("done_since_last_visit", "needs_input_count")})
    except Exception:      # noqa: BLE001
        logger.warning("agent: the briefing could not be built for %s", business_id, exc_info=True)
    _look_for_work(business_id)
    return s


async def _person(user: dict) -> dict:
    """The signed-in person as stored now (the sign-in cache may be minutes old): their name and when they were last here."""
    from app.core.supabase import sb_select
    try:
        row = await sb_select("users", filters=[("id", "eq", user["id"])], single=True) or {}
    except Exception:      # noqa: BLE001
        row = {}
    name = (str(row.get("name") or user.get("name") or "").strip().split(" ") or [""])[0] or str(row.get("first_name") or "").strip()
    if "@" in name:
        name = str(row.get("first_name") or "").strip()
    return {"first_name": name or None, "last_seen_at": row.get("last_seen_at"), "timezone": row.get("timezone") or None}


async def _briefing(user: dict, business_id: str, needs_approval: int) -> dict:
    orch = get_orchestrator()
    who = await _person(user)
    runs = await orch.rt.store.list_runs(business_id, limit=200)
    out = summary_mod.briefing_of(runs, since=who["last_seen_at"], needs_approval=needs_approval, now=orch.rt.clock())
    return {**out, "first_name": who["first_name"], "timezone": who["timezone"]}


@router.get("/businesses/{business_id}/agent/briefing")
async def agent_briefing(business_id: str, user=Depends(get_current_user)):
    """What the Agent's card greets the owner with: their first name, what was done since they were last here, and what is waiting."""
    try:
        orch = get_orchestrator()
        actor, _ = await orch.actor_for(user["id"], business_id, user.get("email"))
        if not actor.can_view:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You don't have access to this business.")
        pending = await summary_mod.pending_approvals(orch.rt.store, business_id, orch.rt.clock())
        # The drafts waiting too, as the Needs Approval panel beside it counts them (the owner, 26 Oct: "2 approvals waiting"
        # on the card, 4 in the panel)
        from app.modules.agent import chat_actions as _chat, drafts as _drafts
        data = await orch.rt.business.load(business_id) or {}
        now = orch.rt.clock()
        # The very list Needs Approval shows, postponed ones left out as there (QA, 30 Oct: "4 waiting" on the card, 6 in the
        # panel, 5 in the Agent Centre)
        later = _chat.postponed(data, user["id"], now)
        cards = [summary_mod.approval_card(a, now) for a in pending] + [_drafts.card(d) for d in _drafts.pending(data)]
        shown = sum(1 for c in cards if _chat.card_key(c) not in later)
    except AccessDenied as e:
        raise _denied(e)
    return await _briefing(user, business_id, shown if (actor.can_send or actor.can_prepare) else 0)


@router.post("/agent/seen")
async def agent_seen(user=Depends(get_current_user)):
    """The owner has been on the dashboard a while, or is leaving it: from now, "while you were away" counts from here."""
    from datetime import datetime, timezone
    from app.core.supabase import sb_update
    now = datetime.now(timezone.utc).isoformat()
    try:
        await sb_update("users", filters=[("id", "eq", user["id"])], payload={"last_seen_at": now})
    except Exception:      # noqa: BLE001 - before migration 040 there is nowhere to keep it
        return {"saved": False}
    return {"saved": True, "last_seen_at": now}


def _look_for_work(business_id: str) -> None:
    """The owner has opened the app: have the Agent check, in the background, whether the records
    call for a task it hasn't started (an invoice that fell overdue overnight). Never slows the page."""
    try:
        from app.modules.agent import autostart
        autostart.later(business_id, visit=True)      # a visit: never an Idea Validation (QA U8)
    except Exception:      # noqa: BLE001
        pass


# ── Adaptive Dashboard (PRD-AD-001) ──────────────────────────────────────────

def _dashboard_on() -> bool:
    from app.core.config import get_settings
    return bool(get_settings().adaptive_dashboard_enabled)


@router.get("/businesses/{business_id}/dashboard")
async def adaptive_dashboard(business_id: str, preview_pathway: str | None = Query(default=None),
                             preview_stage: str | None = Query(default=None), user=Depends(get_current_user)):
    """One composed view: context, financial summary, adaptive insights, Agent summary,
    pending approvals, freshness and entitlement."""
    from app.modules.agent import dashboard as dash
    if not _dashboard_on():
        return {"enabled": False}
    try:
        # `preview_stage=idea|pre_launch|operating|growth` (or `preview_pathway=startup|small_business`)
        # lets QA see another stage's dashboard for this business. Ignored in production.
        from app.core.config import get_settings
        production = str(get_settings().environment or "").lower() in ("production", "prod")
        d = await dash.build_dashboard(get_orchestrator(), user["id"], business_id, user.get("email"),
                                       preview_pathway=None if production else preview_pathway,
                                       preview_stage=None if production else preview_stage)
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)
    d["agent"]["active_runs"] = [_public_run(r) for r in d["agent"]["active_runs"]]
    return d


class DashboardPreferenceIn(BaseModel):
    current_goal: str | None = None
    clear_goal: bool = False
    pinned_widget_ids: list[str] | None = Field(default=None, max_length=10)
    hidden_widget_ids: list[str] | None = Field(default=None, max_length=10)


@router.put("/businesses/{business_id}/dashboard/preferences")
async def save_dashboard_preferences(business_id: str, body: DashboardPreferenceIn, user=Depends(get_current_user)):
    """What this user wants to see first. Presentation only: no score or record changes."""
    from app.modules.agent import dashboard as dash
    orch = get_orchestrator()
    try:
        await orch.actor_for(user["id"], business_id, user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    patch: dict[str, Any] = {}
    if body.clear_goal:
        patch["current_goal"] = None
    elif "current_goal" in body.model_fields_set:      # sent as null or "" = no goal
        patch["current_goal"] = (body.current_goal or "").strip().lower() or None
    for key in ("pinned_widget_ids", "hidden_widget_ids"):
        if getattr(body, key) is not None:
            patch[key] = getattr(body, key)
    now = orch.rt.clock()
    saved: dict[str, Any] = {}

    def _apply(data: dict) -> None:
        if not isinstance(data.get("dashboard_preferences"), dict):
            data["dashboard_preferences"] = {}
        current = data["dashboard_preferences"].get(str(user["id"])) or {}
        data["dashboard_preferences"][str(user["id"])] = dash.clean_preferences(patch, current, now)
        saved.update(data["dashboard_preferences"][str(user["id"])])
    try:
        await orch.rt.business.mutate(business_id, _apply)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"preferences": saved}


class DashboardStageIn(BaseModel):
    stage: str | None = None      # idea | pre_launch | operating | growth; null or "auto" = read it from the records


@router.put("/businesses/{business_id}/dashboard/stage")
async def set_dashboard_stage(business_id: str, body: DashboardStageIn, user=Depends(get_current_user)):
    """"Not right? Change it": the stage the dashboard is composed for. It changes what the
    dashboard shows, not any business record, and every change is audited."""
    from app.modules.agent import dashboard as dash
    orch = get_orchestrator()
    try:
        actor, _policy = await orch.actor_for(user["id"], business_id, user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    if not actor.can_prepare:
        raise HTTPException(status_code=403, detail="Your role can't change the business stage.")
    try:
        stage = dash.clean_stage(body.stage)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    now = orch.rt.clock()
    change: dict[str, Any] = {}

    def _apply(data: dict) -> None:
        before = dash.stage_of(data, now)
        if stage is None:
            data.pop("dashboard_stage", None)
        else:
            data["dashboard_stage"] = {"stage": stage, "set_by": user["id"], "set_at": now.isoformat(), "v": dash.CHOICE_VERSION}
        after = dash.stage_of(data, now)
        change.update({"from": before["stage"], "from_source": before["source"], "to": after["stage"], "to_source": after["source"],
                       "detected": after["detected"]})
    await orch.rt.business.mutate(business_id, _apply)
    await orch.rt.store.audit({
        "id": new_id(), "business_id": business_id, "run_id": None, "actor_id": user["id"],
        "event_type": "dashboard_stage_changed", "detail": change, "created_at": now.isoformat(),
    })
    return {"stage": change["to"], "source": change["to_source"], "detected": change["detected"]}


_DASHBOARD_EVENTS = {"dashboard_viewed", "insight_opened", "insight_action", "insight_why_opened", "goal_changed",
                     "tool_opened", "report_opened", "upgrade_clicked", "stage_changed", "action_card_opened"}


class DashboardEventIn(BaseModel):
    type: str = Field(max_length=40)
    widget_id: str | None = Field(default=None, max_length=60)
    detail: dict[str, Any] | None = None


@router.post("/businesses/{business_id}/dashboard/events", status_code=202)
async def dashboard_event(business_id: str, body: DashboardEventIn, user=Depends(get_current_user)):
    """Usage signals for the dashboard's metrics (s15). Best-effort: never an error for the page."""
    orch = get_orchestrator()
    try:
        await orch.actor_for(user["id"], business_id, user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    if body.type not in _DASHBOARD_EVENTS:
        raise HTTPException(status_code=400, detail="Unknown dashboard event.")
    detail = {k: v for k, v in (body.detail or {}).items() if isinstance(v, (str, int, float, bool)) or v is None}
    try:
        await orch.rt.store.emit_event({
            "id": new_id(), "business_id": business_id, "type": "Dashboard." + body.type, "schema_version": 1,
            "run_id": None, "correlation_id": None, "causation_id": None,
            "payload": {"widget_id": body.widget_id, "actor_id": user["id"], **dict(list(detail.items())[:10])},
            "created_at": orch.rt.clock().isoformat(),
        })
    except Exception:      # noqa: BLE001
        pass
    return {"accepted": True}


@router.get("/businesses/{business_id}/agent/integrity")
async def agent_integrity(business_id: str, user=Depends(get_current_user)):
    """Receipts that were approved and sent but are missing from the books, and receipt
    numbers that reached more than one payment."""
    from app.modules.agent import integrity
    orch = get_orchestrator()
    try:
        actor = await orch.rt.business.actor(user["id"], business_id, await orch.rt.store.get_policy(business_id), user.get("email"))
    except Exception as e:      # noqa: BLE001 - unknown business or no access
        raise _denied(e)
    if not actor.can_send:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Your role can't view this check.")
    issues = await integrity.check_business(orch.rt, business_id)
    return {"ok": not issues, "issues": issues}


@router.get("/businesses/{business_id}/agent/metrics")
async def agent_metrics(business_id: str, user=Depends(get_current_user)):
    """Adoption, quality, reliability, speed, safety, economics and conversion (s23)."""
    try:
        return await summary_mod.build_metrics(get_orchestrator(), user["id"], business_id, user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)


@router.get("/businesses/{business_id}/approvals")
async def list_approvals(business_id: str, status_: str = Query(default="pending", alias="status"), user=Depends(get_current_user)):
    orch = get_orchestrator()
    try:
        actor, _ = await orch.actor_for(user["id"], business_id, user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)
    if not (actor.can_send or actor.can_prepare):
        return {"items": []}      # only people who can act on approvals see them (AC-29)
    now = orch.rt.clock()
    if status_ == "pending":
        rows = await summary_mod.pending_approvals(orch.rt.store, business_id, now)
    else:
        rows = await orch.rt.store.list_approvals(business_id=business_id, status=status_)
    items = sorted(({**summary_mod.approval_card(a, now), "status": a["status"], "full_title": a.get("title")} for a in rows),
                   key=lambda c: c.get("created_at") or "", reverse=True)
    return {"items": items, "count": len(items)}


@router.get("/businesses/{business_id}/agent/charges")
async def agent_charges(business_id: str, limit: int = Query(default=100, ge=1, le=500), user=Depends(get_current_user)):
    """Each charge the Agent made, for the Credits page: the task it was for, what it paid for, and a link to the task.
    The one place an Agent charge is listed; the Agent itself never says what anything cost."""
    orch = get_orchestrator()
    try:
        await orch.actor_for(user["id"], business_id, user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)
    rows = []
    for r in await orch.rt.store.list_runs(business_id, limit=500):
        task = r.get("title") or (WORKFLOWS[r["workflow_key"]].title if r.get("workflow_key") in WORKFLOWS else "Agent task")
        rows += [{"run_id": r["id"], "task": task, **c, "link": f"/agent/runs/{r['id']}"} for c in charges_of(r) if c["credits"] > 0]
        given = (r.get("state") or {}).get("refunded") or {}
        if given.get("given") and int(given.get("credits") or 0):      # F1: given back, shown against the charge
            rows.append({"run_id": r["id"], "task": task, "what": "Refunded: it didn't finish", "credits": -int(given["credits"]),
                         "at": given.get("at"), "link": f"/agent/runs/{r['id']}"})
    # F3: written answers are charged too, and are on the page like any task: the question, as asked.
    data = await orch.rt.business.load(business_id) or {}
    rows += [{"run_id": None, "task": "Written answer", "what": a.get("question") or "A question", "credits": int(a.get("credits") or 0),
              "at": a.get("at"), "link": None} for a in data.get("agent_answer_charges") or [] if int(a.get("credits") or 0) > 0]
    rows.sort(key=lambda x: x.get("at") or "", reverse=True)
    return {"charges": rows[:limit], "total": sum(x["credits"] for x in rows)}


@router.get("/businesses/{business_id}/workflow-runs")
@_reads_once
async def list_runs(
    business_id: str,
    bucket: str | None = Query(default=None),          # active | needs_approval | needs_attention | completed | history
    capability: str | None = Query(default=None),
    status_: str | None = Query(default=None, alias="status"),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    limit: int | None = Query(default=None, ge=1, le=200),      # a page: with it, only these rows are returned
    offset: int = Query(default=0, ge=0),
    page: int | None = Query(default=None, ge=1),               # or a page number: PAGE_SIZE rows each
    user=Depends(get_current_user),
):
    limit, offset = _page(limit, offset, page)
    orch = get_orchestrator()
    try:
        await orch.actor_for(user["id"], business_id, user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)
    from app.modules.agent import current
    # Needs Approval is the same query the dashboard uses. A task waiting for approval is always
    # listed, however many newer tasks there are, so the two can never show different numbers.
    listed, (pending, awaiting) = await asyncio.gather(orch.rt.store.list_runs(business_id, limit=500),
                                                       summary_mod.waiting_for_approval(orch.rt.store, business_id, orch.rt.clock()))
    have = {r["id"] for r in listed}
    raw_runs = await current.open_runs(orch, business_id, [r for r in awaiting if r["id"] not in have] + listed, recheck=True)
    waiting = {a["run_id"] for a in pending}
    from app.modules.agent.twins import stale_twins
    stale = {r["id"] for r in stale_twins(raw_runs)} if bucket != "history" else set()      # a task asked twice is listed once (QA U8)
    runs = []
    for r in raw_runs:
        if r["id"] in stale:
            continue
        pr = _public_run(r)
        # A run counts as needing approval only while it has a live pending approval (the
        # same definition the dashboard uses); one whose approval has lapsed needs attention.
        if pr["bucket"] == "needs_approval" and r["id"] not in waiting:
            pr["bucket"] = "needs_attention"
        if r.get("status") == "succeeded" and ((r.get("state") or {}).get("draft") or {}).get("status") == "pending":
            # A draft waiting for review counts with the approvals, as the dashboard's Needs Approval does (the owner, 26 Oct:
            # 4 there, 2 here)
            pr["bucket"] = "needs_approval"
        runs.append(pr)
    counts: dict[str, int] = {}
    for r in runs:
        counts[r["bucket"]] = counts.get(r["bucket"], 0) + 1
    # Every "Do all for me" run, from every flow, is in History too (the owner, 26 Oct), never in the other tabs
    try:
        from app.modules.agent import research as _research
        researched = _research.history_rows(await orch.rt.business.load(business_id) or {})
    except Exception:      # noqa: BLE001 - the tasks are listed whatever happens to these
        researched = []
    counts["history"] = len(runs) + len(researched)      # every task: what the History tab's number is, whatever page is showing
    # A plan named only "Business Plan Draft": named by its saved document, read once for all of them (the owner, 28 Oct)
    unnamed = {str(((r.get("outcome") or {}).get("plan") or {}).get("document_id")): r for r in runs
               if r.get("workflow_key") == "business_plan_draft" and r.get("label") == r.get("title") and ((r.get("outcome") or {}).get("plan") or {}).get("document_id")}
    if unnamed:
        try:
            from app.core.supabase import sb_select
            from app.modules.agent import plans as _plans
            for doc in await sb_select("blueprint_documents", filters=[("id", "in", list(unnamed))], columns="id,title,company_name") or []:
                subject = _plans.subject_of(doc.get("title")) or _plans.subject_of(doc.get("company_name"))
                if subject and str(doc["id"]) in unnamed:
                    unnamed[str(doc["id"])]["label"] = f"{unnamed[str(doc['id'])]['title']}: {subject}"
        except Exception:      # noqa: BLE001 - named as before
            pass
    # Two rows still saying the same: each says the day it was made, so none reads as another's twin
    from datetime import datetime
    same: dict[str, int] = {}
    for r in runs:
        same[str(r.get("label") or r.get("title"))] = same.get(str(r.get("label") or r.get("title")), 0) + 1
    for r in runs:
        name = str(r.get("label") or r.get("title"))
        if same.get(name, 0) > 1 and r.get("created_at"):
            try:
                d = datetime.fromisoformat(str(r["created_at"]).replace("Z", "+00:00"))
                r["label"] = f"{name}, {d.day} {d.strftime('%b')}"
            except ValueError:
                pass
    # Research still running is in Active too, with where it stands (the owner, 28 Oct: "Active shows 0 tasks, so nothing ran")
    running = [{**r, "bucket": "active", "status": "running", "display_status": "running", "id": f"{r['id']}:active"} for r in researched if r.get("research_state") == "Researching"]
    # Started from the chat and not on record as a run yet: in Active from the moment it starts (the owner, 28 Oct)
    try:
        from app.modules.agent import assistant_context as _ctx
        held = (await orch.rt.business.load(business_id) or {}).get("agent_working") or {}
        now_ = orch.rt.clock()
        for cid, w in held.items():
            if isinstance(w, dict) and not w.get("failed") and _ctx.working({"agent_working": held}, cid, now_) and not running:
                topic = str(w.get("topic") or "funding")
                case = topic in ("funding", "launch")
                name = ({"launch": "Do all for me: Launch readiness", "funding": "Do all for me: Funding readiness", "test_idea": "Market research for your idea",
                         "more_customers": "Customer segments research"}.get(topic) or f"Research: {topic.replace('_', ' ')}")
                running.append({"id": f"working:{cid}", "title": name, "label": name, "summary": "Researching",
                                "bucket": "active", "status": "running", "display_status": "running", "created_at": w.get("at"), "kind": "research",
                                "to": f"/{topic}/{cid}?tab=assistant" if case else None})
    except Exception:      # noqa: BLE001 - the list stands without it
        pass
    if running and bucket != "history":
        runs = running + runs
        counts["active"] = counts.get("active", 0) + len(running)
    # ... and in Recently Completed once it ends, the last fortnight's (the owner, 28 Oct)
    from datetime import timedelta
    since = (orch.rt.clock() - timedelta(days=14)).isoformat()
    ended = [{**r, "bucket": "completed", "id": f"{r['id']}:done"} for r in researched
             if str(r.get("workflow_key") or "").startswith("research_") and r.get("research_state") not in ("Researching", "Replaced by a newer run") and str(r.get("created_at") or "") >= since]
    if ended and bucket != "history":
        runs = runs + ended
        counts["completed"] = counts.get("completed", 0) + len(ended)
    if bucket == "history":
        runs = sorted(runs + researched, key=lambda r: str(r.get("created_at") or ""), reverse=True)
    if bucket and bucket != "history":
        runs = [r for r in runs if r["bucket"] == bucket]
    if capability:
        runs = [r for r in runs if r["capability"] == capability]
    if status_:
        runs = [r for r in runs if r["display_status"] == status_]      # "succeeded" is work done; "nothing_to_do" is its own
    if date_from:
        runs = [r for r in runs if (r["created_at"] or "") >= date_from]
    if date_to:
        runs = [r for r in runs if (r["created_at"] or "")[:10] <= date_to[:10]]
    if limit is not None:
        # One page of what was asked for. `total` is everything that matches; `counts` is every task by tab.
        return {"items": runs[offset:offset + limit], "counts": counts, "total": len(runs), "limit": limit, "offset": offset}
    # What needs the owner is never cut off by the page size.
    first = [r for r in runs if r["bucket"] in ("needs_approval", "needs_attention")]
    rest = [r for r in runs if r["bucket"] not in ("needs_approval", "needs_attention")]
    keep = {r["id"] for r in (first + rest)[:max(200, len(first))]}
    return {"items": [r for r in runs if r["id"] in keep], "counts": counts}


class EnquiryIn(BaseModel):
    body: str = Field(min_length=3, max_length=8000)
    sender_name: str | None = Field(default=None, max_length=160)
    sender_email: str | None = Field(default=None, max_length=200)
    subject: str | None = Field(default=None, max_length=200)
    source: str = Field(default="manual", max_length=32)


@router.post("/businesses/{business_id}/enquiries")
async def submit_enquiry(business_id: str, body: EnquiryIn, user=Depends(get_current_user)):
    """Hand the Agent a customer enquiry (pasted, or forwarded by an authorised integration)."""
    return await submit_request(AgentRequestIn(
        business_id=business_id, capability="enquiry_to_quote",
        source_channel="ui_action",      # user-authenticated; the original source is kept below
        params={"body": body.body, "sender_name": body.sender_name or "", "sender_email": body.sender_email or "",
                "subject": body.subject or "", "source": body.source}), user=user)


class BusinessEventIn(BaseModel):
    record_type: str            # invoice | quote | contract
    record_id: str


@router.post("/businesses/{business_id}/agent/events")
async def business_event(business_id: str, body: BusinessEventIn, user=Depends(get_current_user)):
    """A record changed (payment recorded, contract signed...): wake any workflow waiting on it."""
    orch = get_orchestrator()
    try:
        await orch.actor_for(user["id"], business_id, user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)
    return {"woken": await orch.notify(business_id, body.record_type, body.record_id)}


@router.post("/businesses/{business_id}/agent/wake")
async def wake_business(business_id: str, user=Depends(get_current_user)):
    """Called after business records are saved, so waiting workflows react at once
    (e.g. a recorded payment leads straight to the receipt)."""
    orch = get_orchestrator()
    try:
        await orch.actor_for(user["id"], business_id, user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)
    woken = await orch.wake(business_id)
    # The same change may call for a new task (a payment just recorded needs its receipt).
    from app.modules.agent import autostart
    started = await autostart.sweep(orch, business_id)
    return {"woken": woken, "started": len(started)}


class FactIn(BaseModel):
    text: str = Field(min_length=3, max_length=300)


def _memory_error(e) -> HTTPException:
    return HTTPException(status_code=403 if e.code == "owner_only" else 400, detail={"code": e.code, "message": e.message})


@router.get("/businesses/{business_id}/agent/memory")
async def read_memory(business_id: str, user=Depends(get_current_user)):
    """The facts the owner has asked the assistant to remember about this business."""
    from app.modules.agent import memory
    orch = get_orchestrator()
    try:
        actor, _ = await orch.actor_for(user["id"], business_id, user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    return {"facts": memory.facts(await orch.rt.business.load(business_id)), "can_edit": actor.is_owner, "limit": memory.MAX_FACTS}


@router.post("/businesses/{business_id}/agent/memory")
async def save_fact(business_id: str, body: FactIn, user=Depends(get_current_user)):
    from app.modules.agent import memory
    try:
        return {"fact": await memory.add(get_orchestrator(), business_id, user["id"], body.text, user.get("email"))}
    except AccessDenied as e:
        raise _denied(e)
    except memory.MemoryError as e:
        raise _memory_error(e)


@router.delete("/businesses/{business_id}/agent/memory/{fact_id}")
async def forget_fact(business_id: str, fact_id: str, user=Depends(get_current_user)):
    from app.modules.agent import memory
    try:
        return {"removed": await memory.remove(get_orchestrator(), business_id, user["id"], fact_id, user.get("email"))}
    except AccessDenied as e:
        raise _denied(e)
    except memory.MemoryError as e:
        raise _memory_error(e)


class PolicyIn(BaseModel):
    contract_route: str | None = None
    default_vat_rate: float | None = None
    clear_vat_rate: bool = False
    quote_validity_days: int | None = Field(default=None, ge=1, le=365)
    default_payment_terms_days: int | None = Field(default=None, ge=0, le=365)
    member_can_approve: bool | None = None
    reminders_auto_send: bool | None = None
    rfq_auto_start: bool | None = None      # draft a reply to each marketplace request as it arrives
    automation_items: dict[str, bool] | None = None      # one switch per automatic item (see autostart.ITEMS)
    automation_credit_cap: int | None = Field(default=None, ge=0, le=100000)      # most credits a month on work the Agent starts itself
    auto_start: bool | None = None          # start the follow-on task when records change (invoice, receipt, reminder)
    reminder_cadence_days: list[int] | None = None
    max_reminders: int | None = Field(default=None, ge=0, le=6)
    concentration_alert_pct: float | None = Field(default=None, ge=5, le=100)
    timezone: str | None = Field(default=None, max_length=64)      # IANA name, e.g. Europe/London
    timezone_source: str | None = Field(default=None, max_length=16)      # "owner" (chosen in settings) or "browser" (set for them)


@router.get("/businesses/{business_id}/agent/policy")
async def read_policy(business_id: str, user=Depends(get_current_user)):
    orch = get_orchestrator()
    try:
        actor, policy = await orch.actor_for(user["id"], business_id, user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)
    ent = await orch.entitlement(business_id)
    profile = (await orch.rt.business.load(business_id)).get("workspace_profile") or {}
    from app.modules.agent import autostart, config
    from app.modules.agent import business as bz
    return {"policy": policy, "can_edit": actor.can_manage_policy, "auto_reminders_available": ent["max_autonomy"] == "A4",
            "timezone": profile.get("timezone") or bz.zone_of_country(profile.get("country")) or None,      # C5: the country's when none is set
            "timezone_set": bool(profile.get("timezone")),
            "plan": ent["plan"], "events": autostart.events(policy, ent),
            "automatic_budget": autostart.budget(policy, await orch.rt.store.list_runs(business_id, limit=500), orch.rt.clock()),
            # Everything the Agent can do: the plan it needs, what it costs, and whether it can start by itself.
            "capabilities": [{"capability": c, "title": WORKFLOWS[c].title, "family": WORKFLOWS[c].family,
                              "minimum_plan": config.CAPABILITY_MIN_PLAN.get(c, "starter_insight"),
                              "minimum_plan_label": config.PLAN_LABEL[config.CAPABILITY_MIN_PLAN.get(c, "starter_insight")],
                              "available": config.plan_allows(ent["plan"], c), "credits": config.cost_of(c),
                              "needs_approval": WORKFLOWS[c].autonomy == "A3",
                              "automatic": [{"key": e["key"], "label": e.get("event"), "on": bool(e.get("on"))}
                                            for e in autostart.events(policy, ent) if e.get("capability") == c and e.get("key")]}
                             for c in WORKFLOWS]}


@router.put("/businesses/{business_id}/agent/policy")
async def update_policy(business_id: str, body: PolicyIn, user=Depends(get_current_user)):
    orch = get_orchestrator()
    try:
        actor, policy = await orch.actor_for(user["id"], business_id, user.get("email"))
    except AccessDenied as e:
        raise _denied(e)
    except Conflict as e:
        raise _conflict(e)
    if not actor.can_manage_policy:      # only the owner changes Agent permissions/policies (s24)
        raise HTTPException(status_code=403, detail="Only the workspace owner can change Agent settings.")
    patch: dict[str, Any] = {}
    if body.contract_route is not None:
        if body.contract_route not in ("ask", "direct_invoice", "contract_first"):
            raise HTTPException(status_code=400, detail="Invalid contract route.")
        patch["contract_route"] = body.contract_route
    if body.clear_vat_rate:
        patch["default_vat_rate"] = None
    elif body.default_vat_rate is not None:
        if not 0 <= body.default_vat_rate <= 100:
            raise HTTPException(status_code=400, detail="VAT rate must be between 0 and 100.")
        patch["default_vat_rate"] = body.default_vat_rate
    for k in ("quote_validity_days", "default_payment_terms_days", "member_can_approve"):
        if getattr(body, k) is not None:
            patch[k] = getattr(body, k)
    reminders: dict[str, Any] = {}
    if body.reminders_auto_send is not None:
        if body.reminders_auto_send and (await orch.entitlement(business_id))["max_autonomy"] != "A4":
            raise HTTPException(status_code=403, detail="Automatic reminders are available on the Decision Engine plan.")
        reminders["auto_send"] = body.reminders_auto_send
    if body.reminder_cadence_days is not None:
        cadence = sorted({int(d) for d in body.reminder_cadence_days if 0 < int(d) <= 180})[:6]
        if not cadence:
            raise HTTPException(status_code=400, detail="Add at least one reminder day.")
        reminders["cadence_days_overdue"] = cadence
    if body.max_reminders is not None:
        reminders["max_reminders"] = body.max_reminders
    if reminders:
        patch["reminders"] = reminders
    if body.rfq_auto_start is not None:
        patch["marketplace_rfq"] = {"auto_start": body.rfq_auto_start}
    if body.auto_start is not None:
        patch["automation"] = {"auto_start": body.auto_start}
    if body.automation_credit_cap is not None:
        patch["automation"] = {**patch.get("automation", {}), "monthly_credit_cap": body.automation_credit_cap}
    if body.automation_items is not None:
        from app.modules.agent import autostart
        unknown = [k for k in body.automation_items if k not in autostart.ITEMS]
        if unknown:
            raise HTTPException(status_code=400, detail=f"Unknown automatic item: {unknown[0]}.")
        items = {**((policy.get("automation") or {}).get("items") or {}), **{k: bool(v) for k, v in body.automation_items.items() if k != "rfq_arrives"}}
        patch["automation"] = {**patch.get("automation", {}), "items": items}
        if "rfq_arrives" in body.automation_items:      # this one has its own, older setting
            patch["marketplace_rfq"] = {"auto_start": bool(body.automation_items["rfq_arrives"])}
    if body.concentration_alert_pct is not None:
        patch["risk"] = {"concentration_alert_pct": body.concentration_alert_pct}
    if body.timezone is not None:
        # The business's time zone is part of its profile (not the Agent policy): it decides
        # what "today" is for the dates and numbers of documents the Agent creates.
        from app.modules.agent import business as bz
        zone = body.timezone.strip()
        if not bz.valid_timezone(zone):
            raise HTTPException(status_code=400, detail="That time zone isn't recognised. Use a name like Europe/London.")

        def _set_zone(data: dict) -> None:
            data.setdefault("workspace_profile", {})
            if not isinstance(data["workspace_profile"], dict):
                data["workspace_profile"] = {}
            if source == "browser" and data["workspace_profile"].get("timezone_source") == "owner":
                return      # the owner's own choice is never replaced by a browser's guess
            data["workspace_profile"]["timezone"] = zone
            data["workspace_profile"]["timezone_source"] = source      # C5: who set it, so a later fix can tell
        source = body.timezone_source if body.timezone_source in ("owner", "browser") else "owner"
        await orch.rt.business.mutate(business_id, _set_zone)
        await orch.rt.store.audit({"id": new_id(), "business_id": business_id, "run_id": None, "actor_id": user["id"], "event_type": "timezone_changed",
                                   "detail": {"timezone": zone, "source": source}, "created_at": orch.rt.clock().isoformat()})
        if not patch:      # nothing about the policy itself changed: its version stays as it is
            return {"policy": policy, "timezone": zone}
    updated = await orch.rt.store.set_policy(business_id, patch, user["id"])
    await orch.rt.store.audit({
        "id": new_id(), "business_id": business_id, "run_id": None, "actor_id": user["id"],
        "event_type": "policy_changed", "detail": {"changed": sorted(patch), "version": updated["version"]},
        "created_at": orch.rt.clock().isoformat(),
    })
    return {"policy": updated}


@router.get("/businesses/{business_id}/agent/price/{capability}")
async def task_price(business_id: str, capability: str, user=Depends(get_current_user)):
    """PRD 15, SIF-17: what a task costs, from the price list, shown before it starts ("Write a business plan · 40 credits").
    A free task is 0. Nothing is held or charged by asking."""
    if capability not in WORKFLOWS:
        raise HTTPException(status_code=404, detail="Not found.")
    orch = get_orchestrator()
    try:
        await orch.actor_for(user["id"], business_id, user.get("email"))
    except Exception as e:      # noqa: BLE001 - no access reads as not found
        raise HTTPException(status_code=404, detail="Not found.") from e
    feature = agent_config.feature_of(capability)
    credits = int(await orch.rt.meter.cost(feature)) if feature else 0
    balance = await orch.rt.meter.balance(user["id"])
    return {"capability": capability, "title": WORKFLOWS[capability].title, "credits": credits, "balance": balance}


@router.get("/agent/capabilities")
async def capabilities(user=Depends(get_current_user)):
    """The Agent inventory: one Agent, specialist capabilities behind it (s5)."""
    return {
        "capabilities": [{**c, "available": c["capability"] in WORKFLOWS} for c in INVENTORY],
        "workflows": [{"workflow_key": w.workflow_key, "version": w.version, "title": w.title, "family": w.family,
                       "autonomy": w.autonomy, "tools": list(w.tools), "steps": [s.title for s in w.steps]} for w in WORKFLOWS.values()],
        "tools": describe_tools(),
    }


# ── Scheduler ────────────────────────────────────────────────────────────────

_scheduler_task: asyncio.Task | None = None


async def _scheduler_loop(interval_s: int) -> None:
    """Wakes workflows whose wait has elapsed. State is durable in the database, so a
    restart loses nothing: the next tick simply picks up whatever is due (s7.2, s21)."""
    passes = 0
    wait = interval_s
    while True:
        try:
            await asyncio.sleep(wait)
            woken = await get_orchestrator().tick()
            wait = interval_s
            if woken:
                logger.info("agent scheduler woke %s workflow(s)", woken)
            passes += 1
            if passes % 12 == 0:      # about hourly: an invoice becomes overdue without any record changing
                from app.modules.agent import autostart
                await autostart.sweep_all(get_orchestrator())
            if passes % 288 == 1:      # soon after start, then about daily: every workspace's survival check, because payday
                # getting closer is a risk no record change reveals (survival.watch_all; a workspace checked today is skipped)
                from app.modules.agent import survival
                checked = await survival.watch_all(get_orchestrator())
                if checked:
                    logger.info("daily survival pass checked %s workspace(s)", checked)
        except asyncio.CancelledError:
            raise
        except Exception as e:      # noqa: BLE001 - never let the loop die
            wait = min(wait * 2, 1800)      # a struggling database isn't asked again as often, up to every half hour
            logger.warning("agent scheduler tick failed, next in %ss: %s", wait, e)


def start_scheduler(interval_s: int = 300) -> None:
    global _scheduler_task
    if _scheduler_task is None or _scheduler_task.done():
        _scheduler_task = asyncio.get_event_loop().create_task(_scheduler_loop(interval_s))


def stop_scheduler() -> None:
    global _scheduler_task
    if _scheduler_task and not _scheduler_task.done():
        _scheduler_task.cancel()
    _scheduler_task = None
