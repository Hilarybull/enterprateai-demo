"""What needs the owner's attention, from the business's own records, most urgent first (agent audit 05: a proactive Agent).

The Agent reads this every turn (it is in the model's context) and leads with it when the conversation opens: a greeting gets
"two things need you today", not "what would you like to work on?". Each item says what it is, why it matters, and the one
action the Agent can take for it, in the owner's own words, so it becomes a button.

Nothing here changes a record or sends anything; it only reads. Cheap enough to run on every turn.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from app.modules.agent import business as bz
from app.modules.agent.documents import fmt_money

URGENT, SOON, USEFUL = 1, 2, 3


def _money(data: dict):
    cur = bz.currency_of(data)
    return lambda v: fmt_money(v, cur)


def _day(iso: Any) -> str:
    """"31 Oct", never "2026-10-31"."""
    d = bz.parse_day(iso)
    return f"{d.day} {d.strftime('%b')}" if d else ""


def items(data: dict | None, today: date, *, waiting_approval: int = 0, needs_answer: int = 0) -> list[dict]:
    """[{key, priority, title, detail, action}] ranked: what can hurt the business soonest first."""
    data = data or {}
    money = _money(data)
    out: list[dict] = []

    # 1. Cash to pay salaries and bills (the survival check, as last kept, or worked out now)
    watch = data.get("survival_watch") or {}
    level, first = watch.get("level"), watch.get("first_risk") or {}
    if not level:
        try:
            from app.modules.agent import survival
            got = survival.assess(data, today)
            level, first = got.get("level"), ((got.get("data") or {}).get("first_risk") or {})
        except Exception:      # noqa: BLE001 - the rest still stands
            level = None
    if level in ("critical", "high") and first:
        out.append({"key": "survival", "priority": URGENT if level == "critical" else SOON,
                    "title": f"{first.get('label') or 'A payment'} on {_day(first.get('date'))} may be {money(first.get('short_by') or 0)} short",
                    "detail": "money you are owed is expected to arrive after it falls due",
                    "action": "What should I do about the cash shortfall?"})

    # 2. Money owed that is overdue
    try:
        overdue = bz.overdue_invoices(data, today)
    except Exception:      # noqa: BLE001
        overdue = []
    if overdue:
        owed = sum(bz.invoice_outstanding(i) for i in overdue)
        oldest = min((bz.parse_day(i.get("due_date")) for i in overdue if bz.parse_day(i.get("due_date"))), default=None)
        days = (today - oldest).days if oldest else 0
        who = sorted({str(i.get("customer_name") or "a customer") for i in overdue})
        out.append({"key": "overdue", "priority": URGENT if days >= 30 or owed >= 5000 else SOON,
                    "title": f"{money(owed)} overdue from {', '.join(who[:2])}{' and others' if len(who) > 2 else ''}",
                    "detail": f"{len(overdue)} invoice{'s' if len(overdue) != 1 else ''}, the oldest {days} day{'s' if days != 1 else ''} late",
                    "action": "Remind customers whose invoices are overdue"})

    # 3. Work waiting for the owner
    if waiting_approval:
        out.append({"key": "approvals", "priority": SOON, "title": f"{waiting_approval} draft{'s' if waiting_approval != 1 else ''} waiting for your approval",
                    "detail": "nothing goes out until you approve it", "action": "Show me what's waiting for my approval"})
    if needs_answer:
        out.append({"key": "answers", "priority": SOON, "title": f"{needs_answer} task{'s' if needs_answer != 1 else ''} waiting for an answer from you",
                    "detail": "each one is paused until you reply", "action": "What do you need from me?"})

    # 4. Requests for a quotation due soon
    try:
        from app.modules.agent import rfq as rfqs
        soon = [r for r in (data.get("financials") or {}).get("rfq_requests") or [] if isinstance(r, dict) and rfqs.status_of(r) == "pending"
                and bz.parse_day(r.get("needed_by")) and today <= bz.parse_day(r.get("needed_by")) <= today + timedelta(days=7)]
    except Exception:      # noqa: BLE001
        soon = []
    if soon:
        first_rfq = min(soon, key=lambda r: bz.parse_day(r.get("needed_by")))
        out.append({"key": "rfqs", "priority": SOON, "title": f"{len(soon)} request{'s' if len(soon) != 1 else ''} for a quotation due this week",
                    "detail": f"the first from {first_rfq.get('customer_company') or first_rfq.get('customer_name') or 'a buyer'}, needed by {_day(first_rfq.get('needed_by'))}",
                    "action": "Find RFQs we can respond to this week"})

    # 5. Relying on one customer (a slower risk, worth one mention)
    try:
        from app.modules.agent import figures
        f = figures.of(data, today)
        if f.get("top_share") and f["top_share"] >= 50 and (f.get("clients") or 0) >= 1:
            out.append({"key": "concentration", "priority": USEFUL, "title": f"{f.get('top_customer')} is {f['top_share']:g}% of your sales",
                        "detail": "losing them would hit cash hard", "action": "What happens if we lose our biggest customer?"})
    except Exception:      # noqa: BLE001
        pass
    out.sort(key=lambda x: x["priority"])
    return out


async def for_owner(orch, user: dict, business_id: str, data: dict | None = None) -> list[dict]:
    """The same, with what is waiting in the task list counted (approvals, answers). Never raises."""
    try:
        data = data if data is not None else await orch.rt.business.load(business_id) or {}
        today = orch.rt.clock().date()
        approvals = needs = 0
        try:
            from app.modules.agent.models import RUN_AWAITING_APPROVAL, RUN_RUNNING, SUB_WAITING_INFO
            runs = await orch.rt.store.list_runs(business_id, statuses=[RUN_AWAITING_APPROVAL, RUN_RUNNING], limit=100)
            approvals = sum(1 for r in runs if r.get("status") == RUN_AWAITING_APPROVAL)
            needs = sum(1 for r in runs if r.get("status") == RUN_RUNNING and r.get("substatus") == SUB_WAITING_INFO)
        except Exception:      # noqa: BLE001
            pass
        return items(data, today, waiting_approval=approvals, needs_answer=needs)
    except Exception:      # noqa: BLE001
        return []


def briefing(found: list[dict], *, greeting: str = "Hi", name: str | None = None, limit: int = 3) -> str:
    """A short opening that leads with what matters: used for a greeting when no AI model is available."""
    hello = f"{greeting}{', ' + name if name else ''}."
    if not found:
        return f"{hello} Nothing urgent needs your attention right now. What would you like to work on?"
    top = found[:limit]
    head = "One thing needs your attention:" if len(top) == 1 else f"{'Two' if len(top) == 2 else 'Three'} things need your attention:"
    lines = [f"{i}. **{x['title']}**: {x['detail']}." for i, x in enumerate(top, 1)]
    return f"{hello} {head}\n\n" + "\n".join(lines) + f"\n\nShall I start with the first? I can {_offer(top[0])}."


def _offer(item: dict) -> str:
    return {"survival": "show you the steps to close the gap", "overdue": "draft the payment reminders for your approval",
            "approvals": "show you the drafts now", "answers": "go through what I need from you", "rfqs": "list them and prepare quotations",
            "concentration": "show what losing them would mean"}.get(item["key"], "take care of it")


def for_model(found: list[dict]) -> list[dict]:
    """The compact form the model sees each turn."""
    return [{"priority": {URGENT: "urgent", SOON: "soon", USEFUL: "worth raising"}[x["priority"]], "what": x["title"], "why": x["detail"],
             "offer": x["action"]} for x in found[:5]]
