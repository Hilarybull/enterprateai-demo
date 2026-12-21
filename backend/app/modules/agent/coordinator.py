"""The coordinating agent's executor (agent audit step 2, PRD "Coordinating Agent").

It takes a plan from planner.py, gives each task to the specialist that owns it (specialists.py), runs tasks in dependency
order (independent tasks at the same time), passes what one task produced to the tasks that need it (the customer added by
Business Operations is the customer of the proposal and the quotation), checks each result, and writes ONE reply that says
plainly what was done, what is waiting for the owner, what is not done and why.

Rules it keeps (PRD):
- Nothing is sent, published or committed here: drafts stop at "waiting for your approval", paid work at its price.
- A task is "done" only when its result is verified on record; an attempt is never reported as completed.
- Only essential gaps are asked, with the details the owner already gave filled in.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import date, datetime, timezone
from types import SimpleNamespace
from typing import Any

from app.modules.agent import insights, planner, specialists
from app.modules.agent.planner import DOCUMENTS, Plan, Task

logger = logging.getLogger(__name__)

# What the owner sees for each status
DONE, ANSWERED, WAITING_APPROVAL, NEEDS_INPUT, NEEDS_CONFIRMATION = "done", "answered", "waiting_approval", "needs_input", "needs_confirmation"
BLOCKED, NOT_DONE, FAILED, NOT_STARTED, IN_PROGRESS = "blocked", "not_done", "failed", "not_started", "in_progress"
FINISHED_OK = {DONE, ANSWERED, WAITING_APPROVAL}
LABEL = {DONE: "Done", ANSWERED: "Answered", WAITING_APPROVAL: "Waiting for your approval", NEEDS_INPUT: "Needs your answer",
         NEEDS_CONFIRMATION: "Needs your go-ahead", BLOCKED: "Not available", NOT_DONE: "Not done", FAILED: "Failed",
         NOT_STARTED: "Not started", IN_PROGRESS: "In progress"}
# Dependencies a later task can go ahead without (it uses whatever was found); every other dependency must finish first
SOFT = {"enquiry_lookup", "idea_assessment", "funding_readiness"}
PLANS_KEPT = 5
_CONTINUE = re.compile(r"^\s*(?:continue|carry on|resume|go on|keep going|finish (?:it|them|the rest)|do the rest)\b", re.I)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _today(orch) -> date:
    try:
        return orch.rt.clock().date()
    except Exception:      # noqa: BLE001
        return date.today()


def _title(t: Task) -> str:
    text = t.text.strip().rstrip(".")
    return text[:1].upper() + text[1:120]


# ── Answers a specialist starts with ──────────────────────────────────────────────────────────────────────────────────

def _customer(data: dict, name: str | None, email: str | None = None) -> dict:
    if not name:
        return {}
    want = " ".join(name.lower().split())
    found = next((c for c in (data.get("catalogue") or {}).get("customers") or [] if " ".join(str(c.get("name") or "").lower().split()) == want), None)
    if found:
        return {"customer_id": found["id"], "customer_name": found.get("name") or name, **({"customer_email": found["email"]} if found.get("email") else {})}
    out: dict[str, Any] = {"customer_id": "new", "customer_name": name}
    if email:
        out["customer_email"] = email
    else:
        out["email_later"] = True
    return out


def _workflow_answers(t: Task, data: dict, shared: dict) -> dict:
    a = dict(t.answers)
    cap = t.capability
    if cap in DOCUMENTS:
        name = a.get("customer_name") or shared.get("customer_name")
        out = _customer(data, name, shared.get("customer_email"))
        scope = str(a.get("scope") or shared.get("scope") or "").strip()
        amount = a.get("amount") or shared.get("amount")
        item = scope[:1].upper() + scope[1:] if scope else None
        if cap == "new_proposal":
            if shared.get("problem"):
                out["problem"] = shared["problem"]
            if scope:
                out["solution"] = f"{item}, as discussed"
            if amount:
                out["total"] = amount
        else:
            if amount:
                out["items"] = [{"name": item or "Services", "quantity": 1, "unit_price": float(amount)}]
            if a.get("due_date") and cap == "new_invoice":
                out["due_date"] = a["due_date"]
        return out
    return {k: v for k, v in a.items() if k not in ("scope", "budget", "where", "role")}


# ── Running one task ──────────────────────────────────────────────────────────────────────────────────────────────────

def _classify(out: dict | None) -> tuple[str, str, dict | None]:
    """(status, message, run) from what the task engine returned."""
    out = out or {}
    kind = out.get("kind")
    run = out.get("run") if isinstance(out.get("run"), dict) else None
    if run:
        st, sub = run.get("status"), run.get("substatus")
        outcome = (run.get("state") or {}).get("outcome") or run.get("outcome") or {}
        summary = str(run.get("summary") or run.get("outcome_summary") or out.get("message") or "")
        if st == "succeeded":
            return (NOT_DONE if outcome.get("skipped") else DONE), summary, run
        if st == "awaiting_approval":
            return WAITING_APPROVAL, "Drafted for your review. Nothing has been sent.", run
        if st == "running" and sub == "waiting_for_information":
            pq = run.get("pending_question") or {}
            return NEEDS_INPUT, str(pq.get("question") or "I need a few details."), run
        if st in ("failed", "cancelled"):
            return FAILED, summary or "It didn't go through.", run
        return IN_PROGRESS, summary or "Started; I'll keep going in the background.", run
    if kind == "needs_confirmation":
        return NEEDS_CONFIRMATION, str(out.get("message") or "This has a price. Shall I start?"), None
    if kind == "needs_input":
        return NEEDS_INPUT, str(out.get("message") or "I need a few details."), None
    if kind == "blocked":
        return BLOCKED, str(out.get("message") or "This isn't available on your plan."), None
    if kind in ("answer", "check"):
        return (NEEDS_INPUT if kind == "check" else ANSWERED), str(out.get("message") or ""), None
    return FAILED, str(out.get("message") or out.get("detail") or "It couldn't be started."), None


def _verified(t: Task, data: dict, run: dict | None) -> bool:
    """A record task is done only if its record is there now (PRD: never 'Completed' because something was attempted)."""
    cap, a = t.capability, t.answers
    cat = data.get("catalogue") or {}
    same = lambda x, y: " ".join(str(x or "").lower().split()) == " ".join(str(y or "").lower().split())  # noqa: E731
    if cap == "add_customer":
        return any(same(c.get("name"), a.get("customer_name")) for c in cat.get("customers") or []) if a.get("customer_name") else True
    if cap == "add_catalogue_item":
        return any(same(p.get("name"), a.get("name")) for p in cat.get("products") or []) if a.get("name") else True
    if cap == "record_expense" and run:
        return any(e.get("agent_run_id") == run.get("id") for e in (data.get("financials") or {}).get("expenses") or [])
    return True


async def _submit(orch, user: dict, business_id: str, t: Task, answers: dict, confirmed: bool) -> dict:
    from app.modules.agent.models import AgentRequest
    cap = planner._owned(t.capability)
    out = await orch.submit(AgentRequest(requesting_actor_id=user["id"], business_id=business_id, source_channel="text", raw_input=t.text[:500],
                                         requested_capability=cap, params={"answers": answers} if answers else {}, confirmed=confirmed,
                                         part_of_message=True, background=False), email=user.get("email"))
    run = (out or {}).get("run")
    for _ in range(3):      # the task's questions that the owner's own words already answer, never asked again
        if not isinstance(run, dict) or not run.get("pending_question"):
            break
        fields = run["pending_question"].get("fields") or []
        given = {f["key"]: answers[f["key"]] for f in fields if f.get("key") in answers}
        if not given:
            break
        before = run.get("current_step"), run.get("pending_question", {}).get("question")
        run = await orch.provide_input(run["id"], user["id"], answers, user.get("email"))
        if (run.get("current_step"), (run.get("pending_question") or {}).get("question")) == before:
            break
        out = {**(out or {}), "run": run}
    return out or {}


async def _run_task(orch, user: dict, business_id: str, t: Task, plan: Plan, shared: dict, *, confirmed: bool = False) -> None:
    owner = specialists.check(t.specialist, planner._owned(t.capability))      # tool limits: only the owning specialist runs it
    t.specialist = owner.key
    data = await orch.rt.business.load(business_id) or {}
    today = _today(orch)
    try:
        if insights.is_insight(t.capability):
            got = await insights.run(t.capability, orch, business_id, data, {**shared, **t.answers}, today, text=t.text)
            if got is None:
                t.status, t.message = NOT_DONE, "Your launch plan has its own readiness answer: ask me how ready your launch plan is."
                return
            t.status, t.message = got["status"], got["message"]
            t.result = {k: got[k] for k in ("data", "fields", "actions") if got.get(k)}
            if t.status == NEEDS_INPUT and got.get("fields"):
                t.message += "\n\n" + "\n".join(f"- {f['label']}" for f in got["fields"]) + "\n\nReply with them in your own words, for example “sales £8,000 a month, costs £6,500, cash £12,000”."
            shared.update({k: v for k, v in (got.get("shared") or {}).items() if v})
            return
        if t.capability in ("funding_readiness", "funding_readiness_raise"):
            t.status, t.message = NEEDS_INPUT, ("I've opened your funding readiness check"
                                                + (f" for raising {_fmt(data, t.answers['amount'])}" if t.answers.get("amount") else "")
                                                + ": it reads your records and asks only what they don't show.")
            t.result = {"actions": [{"label": "Open the funding readiness check", "kind": "explain", "prompt": "Check my funding readiness"}]}
            return
        if t.capability == "records_question":
            from app.modules.agent.models import AgentRequest
            asked = re.sub(r"^\s*(?:and\s+|also\s+|then\s+)*(?:please\s+)?(?:tell me|show me|let me know|find out)\s+", "", t.text).strip()
            asked = re.sub(r"\b(?:i|we) have\s*$", "do I have", asked) if re.match(r"how many\b", asked, re.I) else asked
            out = await orch.submit(AgentRequest(requesting_actor_id=user["id"], business_id=business_id, source_channel="text",
                                                 raw_input=(asked[:1].upper() + asked[1:])[:500], part_of_message=True, background=False),
                                    email=user.get("email"))
            t.status, t.message, _run = _classify(out)
            if t.status == FAILED and str((out or {}).get("message") or "").strip():
                t.status, t.message = ANSWERED, str(out["message"])
            return
        if t.capability == "procurement":
            from app.modules.agent import procurement
            body = SimpleNamespace(text=t.text, business_id=business_id, page=None, capability=None, params={}, source_reference=None, history=[], case_id=None)
            got = await procurement.run(orch, user, body, data)
            t.status, t.message = ANSWERED, str((got or {}).get("message") or "")
            return
        answers = _workflow_answers(t, data, shared)
        out = await _submit(orch, user, business_id, t, answers, confirmed)
        status, message, run = _classify(out)
        if run:
            t.run_id = run.get("id")
        if status == DONE:
            fresh = await orch.rt.business.load(business_id) or {}
            if not _verified(t, fresh, run):
                status, message = FAILED, "It reported success but I can't find the saved record, so I'm not counting it as done."
        t.status, t.message = status, message
        if status == NEEDS_INPUT and run:
            fields = (run.get("pending_question") or {}).get("fields") or []
            t.result = {"fields": [{k: f.get(k) for k in ("key", "label", "type", "required")} for f in fields]}
            # Only the essential gaps: what is required and still empty after the owner's own details were filled in
            empty = [str(f.get("label") or f.get("key")) for f in fields if f.get("default") in (None, "", [], {}) and f.get("key") not in answers
                     and not f.get("show_if") and (f.get("required") or "email" in str(f.get("key")))]
            if empty:
                t.message = "I've filled in what you told me. I still need: " + ", ".join(e[:1].lower() + e[1:] for e in empty) + "."
        if status in (DONE, WAITING_APPROVAL) and t.capability == "add_customer":
            shared.setdefault("customer_name", t.answers.get("customer_name"))
    except PermissionError as e:
        t.status, t.message = BLOCKED, str(e)
    except Exception as e:      # noqa: BLE001 - one task failing never hides the others' results
        logger.warning("coordinated task %s (%s) failed", t.id, t.capability, exc_info=True)
        denied = type(e).__name__ in ("AccessDenied", "HTTPException")
        t.status = BLOCKED if denied else FAILED
        t.message = str(getattr(e, "message", "") or getattr(e, "detail", "") or "") if denied else "Something went wrong on my side. Nothing was sent or charged."


def _fmt(data: dict, amount: Any) -> str:
    from app.modules.agent import business as bz
    from app.modules.agent.documents import fmt_money
    return fmt_money(amount, bz.currency_of(data))


async def _progress(orch, business_id: str, plan: Plan) -> None:
    """Progress shown while the plan runs: kept on the reply being prepared (reply_jobs), which the page polls. Only when this
    turn has a reply job; never a reason for a task to fail."""
    from app.modules.agent import reply_jobs
    job_id = reply_jobs.current_job(business_id)
    if not job_id:
        return
    tasks = [{"title": _title(t)[:80], "agent": getattr(specialists.owner_of(planner._owned(t.capability)), "number", None),
              "status": t.status if t.status not in ("planned",) else "not_started"} for t in plan.tasks]
    done = sum(1 for t in plan.tasks if t.status not in ("planned", NOT_STARTED, IN_PROGRESS))
    state = {"done": done, "total": len(plan.tasks), "tasks": tasks}

    def _apply(d: dict) -> None:
        job = (d.get("agent_reply_jobs") or {}).get(job_id)
        if job and job.get("state") == "pending":
            job["progress"] = state
    try:
        await orch.rt.business.mutate(business_id, _apply)
    except Exception:      # noqa: BLE001
        logger.info("progress not kept for %s", business_id, exc_info=True)


async def execute(orch, user: dict, business_id: str, plan: Plan, *, confirm_ids: set[str] | None = None) -> Plan:
    """Run the plan: dependency layers in order, the tasks of a layer at the same time."""
    shared = dict(plan.shared)
    by_id = {t.id: t for t in plan.tasks}
    pending = [t for t in plan.tasks if t.status in ("planned", NOT_STARTED, NEEDS_CONFIRMATION) or (confirm_ids and t.id in confirm_ids)]
    for _ in range(len(plan.tasks) + 1):
        ready, waiting = [], []
        for t in pending:
            deps = [by_id[d] for d in t.depends_on if d in by_id]
            if any(d.status in ("planned", NOT_STARTED) and d in pending for d in deps):
                waiting.append(t)
                continue
            blocking = [d for d in deps if d.capability not in SOFT and d.status not in FINISHED_OK]
            if blocking:
                t.status = NOT_STARTED
                t.message = f"Waiting for “{_title(blocking[0])}” to finish first."
                continue
            ready.append(t)
        if not ready:
            break
        if len(plan.tasks) > 1:
            await _progress(orch, business_id, plan)
        await asyncio.gather(*(_run_task(orch, user, business_id, t, plan, shared, confirmed=bool(confirm_ids and t.id in confirm_ids)) for t in ready))
        pending = waiting
    plan.shared = shared
    return plan


# ── The reply ─────────────────────────────────────────────────────────────────────────────────────────────────────────

async def _review_cards(orch, user: dict, business_id: str, run_ids: set[str]) -> list[dict]:
    if not run_ids:
        return []
    try:
        from app.modules.agent.chat_agent import _pending_items
        items = await _pending_items(orch, user, business_id)
    except Exception:      # noqa: BLE001 - the reply still says what is waiting
        return []
    return [{"type": "preview", "item": {**i, "open": True}} for i in items if i.get("run_id") in run_ids][:6]


# The order a reply reports in: what is finished first, then what the owner must do, then what is held up
_GROUPS = ((DONE, "Done"), (ANSWERED, "Answered"), (WAITING_APPROVAL, "Waiting for your approval"),
           (NEEDS_INPUT, "Needs your answer"), (NEEDS_CONFIRMATION, "Needs your go-ahead"), (IN_PROGRESS, "In progress"),
           (NOT_STARTED, "Not started yet"), (BLOCKED, "Not available on your plan"), (NOT_DONE, "Not done"), (FAILED, "Didn't go through"))


def _sentence(text: str) -> str:
    text = " ".join(str(text or "").split())
    return text if not text or text[-1] in ".?!:" else text + "."


def reply_text(plan: Plan) -> str:
    """Several pieces of work reported as an assistant would: a one-line summary, then each piece under its outcome, with who
    handled it and what happened, then the one thing to do next."""
    n = len(plan.tasks)
    done = sum(1 for t in plan.tasks if t.status in (DONE, ANSWERED))
    yours = [t for t in plan.tasks if t.status in (WAITING_APPROVAL, NEEDS_INPUT, NEEDS_CONFIRMATION)]
    is_are = "is" if done == 1 else "are"
    head = ("All done." if done == n else
            f"{done} of the {n} {is_are} done, and {len(yours)} need{'s' if len(yours) == 1 else ''} you." if done and yours else
            f"{done} of the {n} {is_are} done." if done else
            f"Here's where the {n} stand: each one needs you before it can finish." if yours and len(yours) == n else
            f"Here's where the {n} stand.")
    sections = []
    long = [t for t in plan.tasks if "\n" in str(t.message or "").strip() or len(str(t.message or "")) > 260]
    for status, title in _GROUPS:
        group = [t for t in plan.tasks if t.status == status]
        if not group:
            continue
        lines = []
        for t in group:
            who = specialists.label(planner._owned(t.capability)).replace("Agent ", "").split(", ", 1)[-1]
            asked = f", asked for by {specialists.BY_KEY[t.requested_by].name}" if t.requested_by in specialists.BY_KEY else ""
            detail = "see below." if t in long else _sentence(t.message)
            if status == WAITING_APPROVAL:
                detail = detail.replace(" Nothing has been sent.", "")      # said once, below
            lines.append(f"- **{_title(t)}** ({who}{asked}){': ' + detail if detail else ''}")
        sections.append(f"**{title}**\n" + "\n".join(lines))
    notes = []
    if any(t.status == WAITING_APPROVAL for t in plan.tasks):
        notes.append("Nothing has been sent. " + ("As you asked, the drafts are below for you to review first."
                                                  if plan.review_before_send else "The drafts are below for your review."))
    if any(t.status in (NOT_STARTED, NEEDS_CONFIRMATION) for t in plan.tasks):
        notes.append("Once you've answered what's needed, say **continue** and I'll carry on with the rest.")
    elif any(t.status == NEEDS_INPUT for t in plan.tasks):
        notes.append("Reply with what's needed and I'll finish it.")
    # A long answer (an assessment, a comparison) keeps its own layout, under its own heading
    details = [f"### {HEADINGS.get(t.capability) or _title(t)}\n\n{str(t.message).strip()}" for t in long]
    if len(long) == n:      # every part is a full answer: straight to them, no summary list of "see below"
        answered = all(t.status in (DONE, ANSWERED) for t in plan.tasks)
        lead = f"Here are all {_count_word(n)} answers." if answered else head
        return lead + "\n\n" + "\n\n".join(details) + ("\n\n" + " ".join(notes) if notes else "")
    return head + "\n\n" + "\n\n".join(sections + details) + ("\n\n" + " ".join(notes) if notes else "")


# Headings for answers shown in full (never the owner's own words turned into a title)
HEADINGS = {"health_check": "Business health check", "record_gaps": "Records with missing details", "service_answer": "What you offer",
            "risk_check": "Your biggest risks", "survival_risk": "Cash for salaries and bills", "funding_readiness": "Funding readiness",
            "funding_readiness_raise": "Funding readiness", "funding_need": "How much funding you need", "hire_comparison": "The cost of hiring",
            "price_change": "What a price change does", "cash_vs_sales": "Why cash is falling", "client_loss": "Losing your biggest customer",
            "expansion_check": "Can you afford to expand?", "proposal_comparison": "Vendor proposals compared", "rfq_opportunities": "Quote requests to answer",
            "launch_checklist": "Launch checklist", "enquiry_lookup": "The enquiry", "idea_assessment": "Your idea", "records_question": "From your records"}


def _count_word(n: int) -> str:
    return {2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight"}.get(n, str(n))


async def reply(orch, user: dict, business_id: str, plan: Plan) -> dict:
    single = len(plan.tasks) == 1
    t0 = plan.tasks[0] if plan.tasks else None
    message = t0.message if single and t0 else reply_text(plan)
    actions: list[dict] = []
    for t in plan.tasks:
        actions.extend(t.result.get("actions") or [])
        if t.status == NEEDS_INPUT and t.run_id:
            actions.append({"label": f"Answer: {_title(t)[:40]}", "to": f"/agent/runs/{t.run_id}"})
        if t.status == NEEDS_CONFIRMATION:
            actions.append({"label": "Yes, go ahead", "kind": "explain", "prompt": "Yes, go ahead"})
    cards = await _review_cards(orch, user, business_id, {t.run_id for t in plan.tasks if t.status == WAITING_APPROVAL and t.run_id})
    out: dict[str, Any] = {"kind": "answer", "conversational": True, "credit_free": True, "coordinated": True, "message": message,
                           "actions": actions[:6], "plan": {"review_before_send": plan.review_before_send,
                                                            "tasks": [{"id": t.id, "title": _title(t), "capability": t.capability,
                                                                       "specialist": t.specialist, "agent": getattr(specialists.owner_of(planner._owned(t.capability)), "number", None),
                                                                       "status": t.status, "message": t.message, "depends_on": t.depends_on,
                                                                       "requested_by": t.requested_by, "run_id": t.run_id,
                                                                       **({"fields": t.result["fields"]} if t.result.get("fields") else {}),
                                                                       **({"data": t.result["data"]} if t.result.get("data") else {})}
                                                                      for t in plan.tasks]}}
    if cards:
        out["cards"] = cards
    if single and t0 and t0.result.get("fields") and t0.status == NEEDS_INPUT and not t0.run_id:
        out["questions"] = t0.result["fields"]
    return out


async def _remember(orch, user: dict, business_id: str, plan: Plan, message: str) -> None:
    from app.modules.agent import conductor
    saved = {"at": _now().isoformat(), "text": plan.text[:1000], "reply": message[:4000], "review_before_send": plan.review_before_send,
             "shared": plan.shared, "tasks": [t.as_dict() for t in plan.tasks]}

    def _apply(d: dict) -> None:
        mine = d.setdefault("agent_plans", {}).setdefault(str(user["id"]), [])
        mine.append(saved)
        del mine[:-PLANS_KEPT]
        turns = list(((d.get("agent_thread") or {}).get(str(user["id"])) or {}).get("turns") or [])
        turns += [{"role": "owner", "text": plan.text[:600]}, {"role": "agent", "text": message[:600]}]
        d.setdefault("agent_thread", {})[str(user["id"])] = {"at": _now().isoformat(), "turns": turns[-conductor.THREAD_TURNS:]}
    try:
        await orch.rt.business.mutate(business_id, _apply)
    except Exception:      # noqa: BLE001 - the reply still goes out
        logger.info("coordinated plan not kept for %s", business_id, exc_info=True)


async def run_plan(orch, user: dict, business_id: str, plan: Plan) -> dict:
    for t in plan.tasks[MAX_TASKS:]:
        t.status, t.message = NOT_DONE, f"Not started: one message runs at most {MAX_TASKS} tasks. Ask me again for this one."
    await execute(orch, user, business_id, plan)
    out = await reply(orch, user, business_id, plan)
    await _remember(orch, user, business_id, plan, out["message"])
    return out


async def run_requests(orch, user: dict, business_id: str, requests: list[dict]) -> dict:
    """The chat coordinator's own task list (coordinate_tasks tool): planned, run and reported like a typed request."""
    data = await orch.rt.business.load(business_id) or {}
    plan = planner.plan_from_requests(requests, _today(orch), data)
    if not plan.tasks:
        return {"kind": "answer", "conversational": True, "credit_free": True, "message": "I couldn't match those requests to any specialist's work.", "actions": []}
    return await run_plan(orch, user, business_id, plan)


async def run_text(orch, user: dict, business_id: str, text: str) -> dict | None:
    """One part of a message, handed over by the chat coordinator alongside other work: planned and run here."""
    data = await orch.rt.business.load(business_id) or {}
    plan = planner.plan(text, _today(orch), data)
    if not plan.tasks:
        return None
    await execute(orch, user, business_id, plan)
    return await reply(orch, user, business_id, plan)


async def combine(orch, user: dict, business_id: str, parts: list[tuple[str, dict]]) -> dict:
    """Several results from one chat turn (each a reply the owner must see) as ONE reply that lists every one honestly."""
    tasks, cards, actions = [], [], []
    for i, (title, out) in enumerate(parts, 1):
        if out.get("coordinated") and out.get("plan"):
            for pt in out["plan"]["tasks"]:
                tasks.append(Task(id=f"t{len(tasks) + 1}", capability=pt["capability"], text=pt["title"], specialist=pt["specialist"],
                                  status=pt["status"], message=pt["message"], run_id=pt.get("run_id"), requested_by=pt.get("requested_by")))
        else:
            status, message, run = _classify(out)
            cap = (run or {}).get("workflow_key") or out.get("capability") or "answer"
            tasks.append(Task(id=f"t{len(tasks) + 1}", capability=cap if specialists.owner_of(planner._owned(cap)) else "service_answer",
                              text=title, status=status, message=message or str(out.get("message") or ""), run_id=(run or {}).get("id")))
        cards.extend(out.get("cards") or [])
        actions.extend(out.get("actions") or [])
    plan = Plan(text=" / ".join(p[0] for p in parts), tasks=tasks)
    out = await reply(orch, user, business_id, plan)
    seen = {json_key(c) for c in out.get("cards") or []}
    out["cards"] = (out.get("cards") or []) + [c for c in cards if json_key(c) not in seen]
    out["actions"] = (out.get("actions") or []) + actions[: max(0, 6 - len(out.get("actions") or []))]
    if not out["cards"]:
        out.pop("cards")
    return out


def json_key(card: dict) -> str:
    import json
    return json.dumps(card, sort_keys=True, default=str)


# ── Carrying on with an unfinished plan ───────────────────────────────────────────────────────────────────────────────

_FIELD_WORDS = {"customer_sales": r"(?:biggest|top|largest|main) (?:customer|client)(?:'s)?(?: (?:sales|buys|spends|is|brings in))?",
                "extra_monthly_costs": r"(?:extra|new|more) (?:monthly )?costs?",
                "monthly_sales": r"sales|revenue|turnover|income|takings", "monthly_costs": r"costs?|expenses|spend(?:ing)?|outgoings|overheads",
                "cash": r"cash|bank|in hand|balance", "salary": r"salary|pay|wage", "margin_pct": r"margin",
                "one_off_costs": r"one[- ]off|equipment|set ?up|fit[- ]out|start[- ]?up", "uplift_monthly": r"extra|more sales|uplift|bring in|increase"}
_NUM = r"(?:£|\$|€|₦)?\s?(\d[\d,]*(?:\.\d+)?)\s*(k|%)?"


_NO_SUPPLIER = re.compile(r"\b(?:no (?:supplier|vendor|direct cost|cost)s?|own (?:work|time|costs?|staff)|my(?:self| own)|in[- ]house|nothing|none)\b", re.I)
_ZERO_COST = re.compile(r"\b(?:no (?:direct )?costs?|nothing|zero|free to (?:us|me)|own (?:work|time)|my(?:self| own time))\b", re.I)


def fill_fields(text: str, fields: list[dict]) -> dict:
    """Values for the asked fields from a typed reply: each number next to its own words, or a lone number for a lone field;
    "no direct cost, it's my own time" answers a line's cost (0) and its supplier (none)."""
    got: dict[str, Any] = {}
    for f in fields:
        key = str(f.get("key") or "")
        if key.startswith("unit_cost_"):
            m = re.search(rf"\bcosts?\b[^\d£$€₦]{{0,25}}{_NUM}", text, re.I) or (re.fullmatch(rf"\s*{_NUM}\s*", text) and re.search(_NUM, text))
            if m:
                got[key] = float(m.group(1).replace(",", "")) * (1000 if (m.group(2) or "").lower() == "k" else 1)
            elif _ZERO_COST.search(text):
                got[key] = 0.0
        elif key.startswith("vendor_") and _NO_SUPPLIER.search(text):
            got[key] = "none"
        elif key.startswith("vendor_") and re.search(r"\blater\b", text, re.I):
            got[key] = "later"
    keys = [f.get("key") for f in fields if f.get("type") == "number" and not str(f.get("key") or "").startswith("unit_cost_")]
    rest = text
    for key in sorted(keys, key=lambda k: list(_FIELD_WORDS).index(k) if k in _FIELD_WORDS else 99):
        words = _FIELD_WORDS.get(key)
        if not words:
            continue
        m = re.search(rf"\b(?:{words})\b[^\d£$€₦]{{0,25}}{_NUM}", rest, re.I) or re.search(rf"{_NUM}\s*(?:a month\s*)?(?:in|of|for)?\s*(?:{words})\b", rest, re.I)
        if m:
            value = float(m.group(1).replace(",", "")) * (1000 if (m.group(2) or "").lower() == "k" else 1)
            got[key] = value
            rest = rest[:m.start()] + " " * (m.end() - m.start()) + rest[m.end():]      # each figure answers one question
    if not any(k in got for k in keys) and len(keys) == 1 and len(text.split()) <= 4 and not any(str(f.get("key") or "").startswith("unit_cost_") for f in fields):
        m = re.search(_NUM, text)
        if m:
            got[keys[0]] = float(m.group(1).replace(",", "")) * (1000 if (m.group(2) or "").lower() == "k" else 1)
    return got


def _restore(saved: dict) -> Plan:
    tasks = [Task(**{k: v for k, v in t.items() if k in Task.__dataclass_fields__}) for t in saved.get("tasks") or []]
    return Plan(text=saved.get("text") or "", tasks=tasks, review_before_send=bool(saved.get("review_before_send")), shared=dict(saved.get("shared") or {}))


async def resume(orch, user: dict, body, known: dict) -> dict | None:
    """'continue' (or a yes to the plan's price question) carries on with the latest unfinished plan."""
    from app.modules.agent import conductor, consent
    mine = (known.get("agent_plans") or {}).get(str(user["id"])) or []
    if not mine:
        return None
    saved = mine[-1]
    open_tasks = [t for t in saved.get("tasks") or [] if t.get("status") in (NEEDS_INPUT, NOT_STARTED, NEEDS_CONFIRMATION, IN_PROGRESS)]
    if not open_tasks:
        return None
    text = str(body.text or "")
    before = consent.previous_reply(conductor._thread(known, user["id"]), getattr(body, "history", None))
    answering_plan = before.strip()[:200] == str(saved.get("reply") or "").strip()[:200]
    # The figures an analysis asked for, typed as the reply ("sales are £8,000 a month, costs £6,500, cash £12,000")
    asking = [t for t in open_tasks if t.get("status") == NEEDS_INPUT and (t.get("result") or {}).get("fields")]
    # A new request is never read as an answer ("Show invoice 105" is not 105 of anything)
    new_request = bool(planner.plan(text, _today(orch), known).tasks) or (len(text.split()) > 4 and not re.search(r"\d|\b(?:no|none|nothing|own|myself|later)\b", text, re.I))
    if answering_plan and asking and not new_request:
        given = fill_fields(text, asking[0]["result"]["fields"])
        if given:
            plan = _restore(saved)
            t = next(x for x in plan.tasks if x.id == asking[0]["id"])
            if t.run_id:
                # The task's own question, answered in the chat: the answers go into that task, which carries on
                run = await orch.provide_input(t.run_id, user["id"], given, user.get("email"))
                t.status, t.message, _ = _classify({"kind": "workflow", "run": run})
                if t.status == NEEDS_INPUT:
                    t.result = {"fields": [{k: f.get(k) for k in ("key", "label", "type", "required")} for f in (run.get("pending_question") or {}).get("fields") or []]}
                for later in plan.tasks:
                    if later.status == NOT_STARTED and t.id in later.depends_on and t.status in FINISHED_OK:
                        later.status = "planned"
            else:
                t.answers = {**t.answers, **given}
                t.status = "planned"
                await remember_figures(orch, body.business_id, given, _today(orch))
            await execute(orch, user, body.business_id, plan)
            out = await reply(orch, user, body.business_id, plan)
            await _remember(orch, user, body.business_id, plan, out["message"])
            return out
    if new_request and not _CONTINUE.match(text):
        return None      # a new request starts its own plan; the unfinished one is kept for "continue"
    yes, _why = consent.paid_start(text, before)
    if not (_CONTINUE.match(text) or (answering_plan and yes)):
        return None
    plan = _restore(saved)
    confirm: set[str] = set()
    for t in plan.tasks:
        if t.run_id and t.status in (NEEDS_INPUT, IN_PROGRESS, WAITING_APPROVAL):
            run = await orch.rt.store.get_run(t.run_id)
            if run:
                t.status, t.message, _ = _classify({"kind": "workflow", "run": run})
                added = ((run.get("state") or {}).get("outcome") or {}).get("customer")
                if t.capability == "add_customer" and t.status == DONE and added:
                    t.answers["customer_name"] = added
                    plan.shared["customer_name"] = added
                    for later in plan.tasks:
                        if t.id in later.depends_on and later.capability in DOCUMENTS:
                            later.answers["customer_name"] = added
        if t.status == NEEDS_CONFIRMATION and answering_plan and yes:
            confirm.add(t.id)       # the owner said yes to the price this plan stated (checked in code, not by a model)
    await execute(orch, user, body.business_id, plan, confirm_ids=confirm)
    out = await reply(orch, user, body.business_id, plan)

    def _apply(d: dict) -> None:
        plans = (d.get("agent_plans") or {}).get(str(user["id"])) or []
        if plans:
            plans[-1] = {**plans[-1], "tasks": [t.as_dict() for t in plan.tasks], "shared": plan.shared, "reply": out["message"][:4000]}
    await orch.rt.business.mutate(body.business_id, _apply)
    return out


async def place(orch, user: dict, plan: Plan, known: dict) -> None:
    """Requests in the message that no rule could place go to the model, which picks from every capability the specialists
    own (any business request, not only the PRD's examples). Only when the message already has other tasks, so a single
    request keeps its usual route (the chat conductor answers it with all its tools). Without a model nothing changes."""
    if not plan.unplaced or not plan.tasks:
        return
    classifier = getattr(orch.rt, "classifier", None)
    if not getattr(classifier, "available", False):
        return
    options = sorted({c for s in specialists.SPECIALISTS for c in s.capabilities if c in _WORKFLOW_KEYS() or insights.is_insight(c)})
    for fragment in plan.unplaced[:3]:      # a per-message budget: at most three model look-ups
        try:
            choice = await asyncio.wait_for(classifier.choose(task="Pick the business task this request is for, or 'none'.", text=fragment,
                                                             options=[*options, "none"], user_id=user["id"]), 8)
        except Exception:      # noqa: BLE001 - the rest of the plan still runs
            continue
        if choice in options and not any(t.capability == choice and t.text == fragment for t in plan.tasks):
            planner.add_task(plan, choice, fragment, _today(orch), known).source = "model"


def _WORKFLOW_KEYS() -> set[str]:
    from app.modules.agent.workflows import WORKFLOWS
    return set(WORKFLOWS)


MAX_TASKS = 8      # a per-request budget: a message is split into at most this many tasks; the rest are listed, not run


async def remember_figures(orch, business_id: str, given: dict, today: date) -> None:
    """Figures the owner typed (cash in the bank, monthly costs) are kept as their own, so no other specialist asks again
    (planned.py reads them, with their source and date)."""
    keep = {k: v for k, v in (("cash_in_bank", given.get("cash")), ("fixed_costs", given.get("monthly_costs"))) if v is not None}
    if not keep:
        return

    def _apply(d: dict) -> None:
        shared = d.setdefault("shared_answers", {})
        for field, value in keep.items():
            shared[field] = {"value": float(value), "source": "What you told the Agent", "at": today.isoformat(), "state": "accepted", "basis": "actual"}
    try:
        await orch.rt.business.mutate(business_id, _apply)
    except Exception:      # noqa: BLE001 - the answer itself still uses them
        logger.info("typed figures not kept for %s", business_id, exc_info=True)


# Which specialist each page assistant is: a request on a page that belongs to another specialist is coordinated
CONVERSATION_SPECIALISTS = {"funding", "planning_launch"}      # the specialists whose own conversations (funding, launch, idea) take follow-ups

PAGE_OWNER = {"funding": "funding", "launch": "planning_launch", "idea": "planning_launch", "procurement": "procurement_marketplace",
              "risks": "intelligence", "pricing": "intelligence", "customers": "enquiry_proposal"}


# ── Entry from the chat ───────────────────────────────────────────────────────────────────────────────────────────────

_BARE_RISK = re.compile(r"\W*(?:(?:so|and|but|ok(?:ay)?)\W+)?what(?:['’]?s| is| are)?\s+(?:(?:the|my|our|its)\s+)?(?:(?:biggest|main|key|top|greatest)\s+)?"
                        r"risks?(?:\s+(?:here|(?:with|of|for)\s+(?:it|this|that|(?:my|the|this) (?:idea|launch))))?\W*", re.I)


def topic_risk(text: str, known: dict, user_id: str, now) -> str | None:
    """The open idea or launch conversation a bare "what's my biggest risk?" is about (the retest, 21 Dec: asked about a meal
    delivery idea, answered with an existing customer's share of revenue). A risk named (customers, cash) is the records'."""
    if not _BARE_RISK.fullmatch(str(text or "")):
        return None
    from app.modules.agent import converse
    return next((t for t in ("idea", "launch") if converse.in_conversation(known, user_id, now, t)), None)


async def maybe_handle(orch, user: dict, body, known: dict) -> dict | None:
    """The coordinator's turn for a typed message: a reply when it coordinates (several tasks, or a task only it handles),
    None when the message is one ordinary task that the specialist routes below already handle."""
    text = str(body.text or "").strip()
    if not text or len(text) > 1500:
        return None
    try:      # the same access check every task makes: no access, nothing read here (the routes below refuse it properly)
        await orch.actor_for(user["id"], body.business_id, user.get("email"))
    except Exception:      # noqa: BLE001
        return None
    resumed = await resume(orch, user, body, known)
    if resumed:
        return resumed
    if topic_risk(text, known, user["id"], orch.rt.clock()):
        return None      # the idea's or the launch's own risk: its conversation answers
    plan = planner.plan(text, _today(orch), known)
    await place(orch, user, plan, known)
    if plan.multi and any(t.source == "rules" for t in plan.tasks):      # several tasks, at least one read for certain
        return await run_plan(orch, user, body.business_id, plan)
    if plan.multi:
        return None
    if not getattr(body, "page", None) and len(plan.tasks) == 1 and plan.tasks[0].capability in DOCUMENTS:
        t = plan.tasks[0]
        if t.answers.get("customer_name") and t.answers.get("amount"):
            # "Create an invoice for Greenfield Cleaning for £1,500 for website development, payable within 14 days": the
            # customer, the line, the amount and the due date are the owner's own words, so they are filled in, not asked again.
            # The task's usual reply comes back (its form shows only what is still missing).
            owner = specialists.check(t.specialist, t.capability)
            t.specialist = owner.key
            try:
                out = await _submit(orch, user, body.business_id, t, _workflow_answers(t, known, plan.shared), False)
            except Exception:      # noqa: BLE001 - the specialist routes below take it as before
                logger.info("single document not pre-filled for %s", body.business_id, exc_info=True)
                return None
            if out:
                return {**out, "specialist": {"agent": owner.number, "name": owner.name}}
            return None
    page = getattr(body, "page", None)
    if planner.direct_single(plan) and (not page or (PAGE_OWNER.get(page) != plan.tasks[0].specialist and plan.tasks[0].source == "rules")):
        # On a page, its own specialist answers its own topic; any other specialist's work asked there is handed to that
        # specialist here, in the same conversation (one coordinator behind every page)
        t = plan.tasks[0]
        from app.modules.agent import converse
        try:
            talking = any(converse.in_conversation(known, user["id"], orch.rt.clock(), topic) for topic in ("idea", "funding", "launch"))
        except Exception:      # noqa: BLE001
            talking = False
        # QA 18 Dec (defect 4): only a follow-up that could be the open conversation's own belongs to it. Work plainly for
        # another specialist ("add a customer", "what if sales drop 20%", "should I put prices up") is done, whatever was open.
        if talking and (t.source != "rules" or t.specialist in CONVERSATION_SPECIALISTS):
            return None      # a follow-up in an open idea, funding or launch conversation belongs to it
        if t.capability == "launch_checklist" and await insights.launch_checklist(orch, body.business_id, known) is None:
            return None      # a launch plan exists: its own readiness answer is the right one
        if t.capability == "funding_readiness_raise":
            from app.modules.agent import answers
            check = answers.unavailable("funding_readiness", said=text)
            amount = t.answers.get("amount")
            return {**check, "message": (f"Raising {_fmt(known, amount)} is a funding question, so Agent 6, Funding Readiness, takes it. " if amount else "")
                    + str(check.get("message") or "")}
        return await run_plan(orch, user, body.business_id, plan)
    return None
