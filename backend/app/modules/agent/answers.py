"""Answers to questions about the business, from authoritative records (s4, s5.1).

A question such as "What is my biggest risk?" doesn't start a workflow: nothing is
prepared or sent. It is answered here, deterministically, from the same figures
the dashboard shows (recorded invoices, expenses and the business's risk policy),
with the evidence behind the answer. Questions on other topics return None and
are answered conversationally by the Business Assistant.
"""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from app.modules.agent import business as bz
from app.modules.agent.documents import fmt_money

_TOPICS: list[tuple[str, re.Pattern]] = [
    ("risk", re.compile(r"\b(risk\w*|fragil\w*|concentrat\w*|depend\w*|vulnerab\w*|threat\w*|worr\w*|danger\w*|exposure|exposed)\b", re.I)),
    ("receivables", re.compile(r"\b(overdue|owe[sd]?|owing|outstanding|receivabl\w*|unpaid|late pay\w*|debtors?)\b", re.I)),
    ("cash", re.compile(r"\b(cash|runway|burn rate|bank balance|money left|afford)\b", re.I)),
    ("revenue", re.compile(r"\b(revenue|sales|income|turnover|(top|biggest|best|largest|main) (customer|client)s?)\b", re.I)),
]
SOURCE_NOTE = "Based on the invoices and expenses recorded in this workspace."


# Requests for a quotation that buyers sent to this business through the Marketplace.
_REQUESTS = re.compile(r"\b(rfqs?|requests? for (a |an )?quot\w*|quot\w* requests?|marketplace requests?|inbound requests?|buyer requests?)\b", re.I)


def _requests_answer(data: dict) -> dict:
    """Who asked this business for a quotation, from the requests on record and nothing else.
    `data` is already masked for the plan: a locked request gives its existence, never its details."""
    from app.modules.agent import memory
    r = memory.inbound_requests(data)
    source = "Based on the requests for a quotation received through the Marketplace."
    if not r["count"]:
        return {"topic": "requests", "message": "No request for a quotation has come in through the Marketplace yet. Listing an offering there is what brings them in.",
                "evidence": [], "actions": [{"label": "Open the Marketplace", "to": "/marketplace"}], "source": source}
    n, waiting = r["count"], r["waiting_for_a_reply"]
    count = f"You have {n} request{'s' if n != 1 else ''} for a quotation from the Marketplace, {waiting} waiting for a reply."
    if r["locked"]:
        return {"topic": "requests", "source": source,
                "message": count + " Who sent them and what they asked for are locked on your plan. Upgrade to view and reply to them.",
                "evidence": [{"label": "Latest received", "value": r["received"][0] or "date not recorded"}],
                "actions": [{"label": "See plans", "to": "/pricing"}]}
    latest = r["requests"][0]
    who = latest["from"] or "a buyer whose name wasn't given"
    asked = ", ".join(latest["asked_for"]) or "nothing listed"
    return {"topic": "requests", "source": source,
            "message": f"Your latest request for a quotation came from {who}" + (f" ({latest['email']})" if latest["email"] else "")
                       + (f" on {latest['received']}" if latest["received"] else "") + f", asking for {asked}. It is {latest['status']}. " + count,
            "evidence": [{"label": q["from"] or "Buyer", "value": f"{', '.join(q['asked_for']) or 'nothing listed'} · {q['status']}"} for q in r["requests"][:5]],
            "actions": [{"label": "Open requests", "to": "/operations?tab=Sales"}]}


# "How many invoices do I have?", "list my quotes", "what customers have I got": a question about the records, answered from
# them, never a new invoice started (the owner, 1 Nov: "it can't answer simple questions")
# Only asking how many or which there are: "what if I lose my biggest client" and "which customers owe me" are other questions
_ASKS = re.compile(r"^\s*(?:how many\b|list\b|count\b|show(?: me)?\b|(?:what|which)\b.*\b(?:do|have)\s+i\b|do i have\b|have i (?:got|sent|made|raised)\b)", re.I)
_DOING = re.compile(r"\b(?:create|make|draft|raise|write|prepare|generate|send|new)\b(?! (?:have|did))", re.I)
_KINDS = [("invoices", re.compile(r"\binvoices?\b", re.I)), ("quotes", re.compile(r"\bquot(?:e|es|ation|ations)\b", re.I)),
          ("customers", re.compile(r"\b(?:customers?|clients?)\b", re.I))]


_NAMED = re.compile(r"^\s*(?:do (?:you|i|we) have|have (?:you|i|we) got|is there|are there|can you find|find|look up|search(?: for)?)\b.*?\b(?:records?|mention|anything)\s+(?:of|on|about|for|called|named)\s+(.{2,200}?)\s*[?.!]*$", re.I)
_MY_OWN = re.compile(r"^(?:my|our|the|all|any|your)\b|\b(?:customers?|clients?|invoices?|quot(?:e|es|ation|ations)|business|records?)\s*$", re.I)


def names_asked(text: str) -> list[str]:
    """The named things in "do you have any record of ORCHID-7731 or Mrs Tate?"; none for "any record of my customers"."""
    m = _NAMED.search(str(text or ""))
    if not m or _MY_OWN.search(m.group(1).strip()):
        return []
    return [p.strip(" \"'") for p in re.split(r",|\band\b|\bor\b", m.group(1)) if p.strip(" \"'")][:6]


def named_records_answer(names: list[str], data: dict) -> dict:
    """Each name looked for in the workspace's own customers, products, suppliers, invoices and quotations, and said as found or not."""
    fin, cat = data.get("financials") or {}, data.get("catalogue") or {}
    where = {"customers": cat.get("customers"), "products": cat.get("products"), "suppliers": cat.get("vendors"), "invoices": fin.get("invoices"), "quotations": bz.quotes_of(data)}
    found, missing = [], []
    for name in names:
        hit = next((k for k, rows in where.items() if name.lower() in json.dumps(rows or [], default=str, ensure_ascii=False).lower()), None)
        (found.append(f"{name} (in your {hit})") if hit else missing.append(name))
    said = [f"I found {', '.join(found)}." if found else "", f"I can't find {', '.join(missing)} in your customers, products, suppliers, invoices or quotations." if missing else ""]
    return {"topic": "records", "message": " ".join(x for x in said if x) + " Next step: tell me what you'd like to do with it, or add it to your records.", "evidence": [],
            "actions": [{"label": "Open your catalogue", "to": "/catalogue"}], "source": "Based on your records."}


def records_kind(text: str) -> str | None:
    """The records a question is about, when it asks about them rather than for something new."""
    t = str(text or "")
    if topic_of(t) or not _ASKS.search(t) or _DOING.search(re.sub(r"^\s*(?:have i|what have i)\s+(?:sent|made|raised)\b", "", t, flags=re.I)):
        return None
    return next((k for k, rx in _KINDS if rx.search(t)), None)


_ONE_DOC = re.compile(r"\b(invoice|quotation|quote)\s*(?:#|no\.?|number)?\s*([A-Z]{0,5}-?\d{1,8})\b", re.I)


def document_asked(text: str) -> tuple[str, str] | None:
    """("invoices" | "quotations", number) for "show invoice 105" / "open quote Q-12"; None otherwise."""
    t = str(text or "")
    m = _ONE_DOC.search(t)
    if not m or not (_ASKS.search(t) or re.match(r"^\s*(?:show|open|find|view|get|pull up|look up)\b", t, re.I)):
        return None
    return ("invoices" if m.group(1).lower() == "invoice" else "quotations"), m.group(2)


def document_answer(kind: str, number: str, data: dict) -> dict:
    """One invoice or quotation by its number, from the records (an authorised retrieval: nothing is changed); said plainly
    when there is no such document."""
    cur = bz.currency_of(data)
    docs = [d for d in ((data.get("financials") or {}).get("invoices") if kind == "invoices" else bz.quotes_of(data)) or [] if isinstance(d, dict) and not d.get("archived")]
    word = "invoice" if kind == "invoices" else "quotation"
    digits = re.sub(r"\D", "", number).lstrip("0")

    def ref_of(d):
        return str(d.get("reference") or d.get("number") or d.get("invoice_number") or "")
    hit = next((d for d in docs if ref_of(d).lower() == number.lower()), None) \
        or next((d for d in docs if digits and re.sub(r"\D", "", ref_of(d)).lstrip("0") == digits), None)
    page = "/operations?tab=Sales&sub=Invoices" if kind == "invoices" else "/operations?tab=Sales&sub=Quotations"
    if not hit:
        refs = ", ".join(ref_of(d) for d in docs[:6] if ref_of(d))
        return {"topic": "records", "message": f"I can't find {word} {number} in your records."
                + (f" You have {len(docs)} {word}{'s' if len(docs) != 1 else ''}" + (f": {refs}." if refs else ".") if docs else f" You have no {word}s yet."),
                "evidence": [], "actions": [{"label": f"Open your {word}s", "to": page}], "source": "Based on your records."}
    ref = ref_of(hit) or number
    owed = bz.invoice_outstanding(hit) if kind == "invoices" else None
    parts = [f"**{ref}** for {hit.get('customer_name') or 'a customer'}: {fmt_money(bz.invoice_total(hit), bz.doc_currency(hit, cur))}",
             f"status {bz.status_of(hit) or 'draft'}"]
    if hit.get("issued_at") or hit.get("issue_date"):
        parts.append(f"issued {str(hit.get('issued_at') or hit.get('issue_date'))[:10]}")
    if hit.get("due_date"):
        parts.append(f"due {str(hit['due_date'])[:10]}")
    if owed:
        parts.append(f"{fmt_money(owed, bz.doc_currency(hit, cur))} still to pay")
    return {"topic": "records", "message": ", ".join(parts) + ".", "evidence": [], "record": {"kind": word, "id": hit.get("id"), "reference": ref},
            "actions": [{"label": f"Open {ref}", "to": page}], "source": "Based on your records."}


def records_answer(kind: str, data: dict) -> dict:
    cur = bz.currency_of(data)
    fin = data.get("financials") or {}
    if kind == "customers":
        names = [c.get("name") for c in ((data.get("catalogue") or {}).get("customers") or []) if isinstance(c, dict) and c.get("name")]
        if not names:
            return {"topic": "records", "message": "You have no customers on record yet. Add one in your Catalogue, or start a quotation and I'll add the customer for you.",
                    "evidence": [], "actions": [{"label": "Open your customers", "to": "/catalogue?tab=customers"}], "source": "Based on your Catalogue."}
        shown = ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")
        return {"topic": "records", "message": f"You have {len(names)} customer{'s' if len(names) != 1 else ''} on record: {shown}.",
                "evidence": [], "actions": [{"label": "Open your customers", "to": "/catalogue?tab=customers"}], "source": "Based on your Catalogue."}
    docs = [d for d in (fin.get("invoices") if kind == "invoices" else bz.quotes_of(data)) or [] if isinstance(d, dict) and not d.get("archived")]
    word, page = ("invoice", "/operations?tab=Sales&sub=Invoices") if kind == "invoices" else ("quotation", "/operations?tab=Sales&sub=Quotations")
    if not docs:
        return {"topic": "records", "message": f"You have no {word}s yet. Ask me to draft one whenever you're ready.", "evidence": [],
                "actions": [{"label": f"Draft a {word}", "kind": "explain", "prompt": f"Create a {word}"}], "source": "Based on your records."}
    total = sum(bz.invoice_total(d) for d in docs if bz.doc_currency(d, cur) == cur)
    message = f"You have {len(docs)} {word}{'s' if len(docs) != 1 else ''}, {fmt_money(total, cur)} in all."
    if kind == "invoices":
        unpaid = [d for d in docs if bz.invoice_outstanding(d) > 0 and bz.doc_currency(d, cur) == cur]
        if unpaid:
            message += f" {len(unpaid)} {'is' if len(unpaid) == 1 else 'are'} unpaid, {fmt_money(sum(bz.invoice_outstanding(d) for d in unpaid), cur)} still to come in."
        else:
            message += " All of them are paid."
    latest = sorted(docs, key=lambda d: str(d.get("created_at") or d.get("issue_date") or d.get("date") or ""), reverse=True)[:3]
    lines = [f"{d.get('reference') or d.get('number') or word.capitalize()} for {d.get('customer_name') or 'a customer'}, "
             f"{fmt_money(bz.invoice_total(d), bz.doc_currency(d, cur))}" for d in latest]
    if lines:
        message += " The latest: " + "; ".join(lines) + "."
    return {"topic": "records", "message": message, "evidence": [], "actions": [{"label": f"Open your {word}s", "to": page}], "source": "Based on your records."}


def topic_of(text: str) -> str | None:
    return next((key for key, pattern in _TOPICS if pattern.search(text or "")), None)


def _facts(data: dict, policy: dict, today: date) -> dict[str, Any]:
    alert_pct = float((policy.get("risk") or {}).get("concentration_alert_pct") or 40)
    overdue = bz.overdue_invoices(data, today)
    oldest = None
    for inv in overdue:
        due = bz.parse_day(inv.get("due_date"))
        if due:
            days = (today - due).days
            oldest = days if oldest is None else max(oldest, days)
    return {
        "cur": bz.currency_of(data),
        "alert_pct": alert_pct,
        "conc": bz.concentration(data, alert_pct),
        "overdue": overdue,
        "overdue_total": bz.total_of(data, overdue, lambda i: bz.invoice_outstanding(i)),      # in the workspace currency, converted where needed
        "oldest_days": oldest,
        "cash": bz.cash_position(data, today),
    }


def _evidence(f: dict) -> list[dict]:
    cur, conc, cash = f["cur"], f["conc"], f["cash"]
    ev: list[dict] = []
    if conc["customer_count"]:
        top = conc["top_customers"][0]
        ev.append({"label": "Largest customer", "value": f"{top['customer']}: {top['share_pct']:g}% of revenue "
                                                          f"({fmt_money(top['revenue'], cur)} of {fmt_money(conc['total_revenue'], cur)})"})
        if conc["customer_count"] >= 2:
            ev.append({"label": "Top two customers", "value": f"{conc['top2_share_pct']:g}% of revenue"})
        ev.append({"label": "Concentration alert level", "value": f"{f['alert_pct']:g}% of revenue"})
    else:
        ev.append({"label": "Revenue recorded", "value": "None yet"})
    if f["overdue"]:
        oldest = f" (oldest {f['oldest_days']} days)" if f["oldest_days"] is not None else ""
        ev.append({"label": "Overdue invoices", "value": f"{len(f['overdue'])} · {bz.fmt_total(f['overdue_total'], cur)}{oldest}"})
    else:
        ev.append({"label": "Overdue invoices", "value": "None"})
    runway = f" · {cash['runway_months']:g} months of runway" if cash["runway_months"] is not None else ""
    # Never a made-up figure: with no money in or out on record there is no cash position to state (QA P2-5).
    ev.append({"label": "Cash position", "value": f"{fmt_money(cash['cash'], cur)}{runway}" if cash.get("recorded", True) else "Not recorded yet"})
    return ev


def _risks(f: dict) -> list[dict]:
    """Risks present now, most serious first."""
    cur, conc, cash = f["cur"], f["conc"], f["cash"]
    out: list[dict] = []
    if cash["cash"] < 0:
        out.append({"key": "cash_negative", "text": f"your recorded cash position is negative at {fmt_money(cash['cash'], cur)}",
                    "action": {"label": "Model a fix in Simulation", "to": "/simulation"}})
    elif cash["runway_months"] is not None and cash["runway_months"] < 3:
        out.append({"key": "runway", "text": f"you have only {cash['runway_months']:g} months of runway at your current spending",
                    "action": {"label": "Model a fix in Simulation", "to": "/simulation"}})
    if conc["alert"]:
        top = conc["top_customers"][0]
        if top["share_pct"] >= f["alert_pct"]:
            text = f"customer concentration: {top['customer']} accounts for {top['share_pct']:g}% of your revenue"
        else:
            text = f"customer concentration: your top two customers account for {conc['top2_share_pct']:g}% of your revenue"
        out.append({"key": "concentration", "text": f"{text}, above your {f['alert_pct']:g}% alert level",
                    "action": {"label": "Review concentration risk", "capability": "risk_concentration"}})
    if f["overdue"]:
        n = len(f["overdue"])
        oldest = f", the oldest by {f['oldest_days']} days" if f["oldest_days"] else ""
        out.append({"key": "overdue", "text": f"late payment: {n} invoice{'s are' if n != 1 else ' is'} overdue "
                                              f"({bz.fmt_total(f['overdue_total'], cur)}){oldest}",
                    "action": {"label": "Prepare payment follow-ups", "capability": "payment_followup"}})
    return out


def answer_question(text: str, data: dict, policy: dict, today: date) -> dict | None:
    """{"message", "evidence", "actions", "topic", "source"} for a question about the
    business's risks, receivables, cash or revenue; None for anything else."""
    if _REQUESTS.search(text or ""):
        return _requests_answer(data)
    topic = topic_of(text)
    if not topic:
        return None
    f = _facts(data, policy, today)
    cur, conc, cash = f["cur"], f["conc"], f["cash"]
    risks = _risks(f)
    actions: list[dict] = []

    if topic == "risk":
        if risks:
            message = f"Your biggest risk right now is {risks[0]['text']}."
            if len(risks) > 1:
                message += " Also worth watching: " + "; ".join(r["text"] for r in risks[1:]) + "."
            actions = [r["action"] for r in risks[:2]]
        elif not conc["customer_count"]:
            message = ("No significant risk shows yet, though with no revenue recorded there is little to measure. "
                       "Ask me for an invoice or to record an expense and I'll keep watch for concentration, late payment and cash risks.")
            actions = [{"label": "Open Essentials", "to": "/operations"}]
        else:
            top = conc["top_customers"][0]
            message = (f"No major risk stands out. Your largest customer is {top['share_pct']:g}% of revenue, "
                       f"within your {f['alert_pct']:g}% alert level, and nothing is overdue.")
            actions = [{"label": "Test a scenario", "to": "/simulation"}]
    elif topic == "receivables":
        if f["overdue"]:
            names = ", ".join(sorted({str(i.get("customer_name") or "a customer") for i in f["overdue"]})[:3])
            message = (f"{len(f['overdue'])} invoice{'s are' if len(f['overdue']) != 1 else ' is'} overdue, "
                       f"{bz.fmt_total(f['overdue_total'], cur)} in total, from {names}.")
            actions = [{"label": "Prepare payment follow-ups", "capability": "payment_followup"}]
        else:
            message = "Nothing is overdue. Every issued invoice is either paid or still within its payment terms."
    elif topic == "cash":
        if cash["cash"] < 0:
            message = f"Your recorded cash position is negative at {fmt_money(cash['cash'], cur)}."
        elif cash["runway_months"] is not None:
            message = (f"Your cash position is {fmt_money(cash['cash'], cur)}, about {cash['runway_months']:g} months of runway "
                       f"at your recent spending of {fmt_money(cash['monthly_burn'], cur)} a month.")
        else:
            message = f"Your cash position is {fmt_money(cash['cash'], cur)}. Record your expenses to see how long it will last."
        actions = [{"label": "Model a scenario", "to": "/simulation"}]
    else:  # revenue
        if conc["customer_count"]:
            top = conc["top_customers"][0]
            message = (f"You've recorded {fmt_money(conc['total_revenue'], cur)} of revenue from {conc['customer_count']} "
                       f"customer{'s' if conc['customer_count'] != 1 else ''}. Your largest is {top['customer']} "
                       f"at {top['share_pct']:g}%.")
        else:
            message = "No revenue is recorded yet. Paid and issued invoices will show up here."
            actions = [{"label": "Open Essentials", "to": "/operations"}]

    return {"topic": topic, "message": message, "evidence": _evidence(f), "actions": actions, "source": SOURCE_NOTE}


# ── Capabilities that are planned but can't run yet (PRD s5 inventory) ──────────

UNAVAILABLE: dict[str, dict[str, Any]] = {
    "proposal": {"what": "Preparing proposals",
                 "explain": "How should I structure a strong business proposal for a client?",
                 "draft": {"label": "Start a proposal draft", "to": "/blueprint?tab=proposals"}},
    "marketplace_rfq": {"what": "Responding to marketplace requests for quotation",
                        "explain": "How should I respond to a request for quotation?",
                        "draft": {"label": "Open the Marketplace", "to": "/marketplace"}},
    "business_planning": {"what": "Writing business plans",
                          "explain": "What should a business plan include?",
                          "draft": {"label": "Start a business plan draft", "to": "/blueprint?tab=business-plans"}},
    "launch": {"what": "Launch tasks such as company registration",
               "explain": "What are the steps to register and launch my business?",
               "draft": {"label": "Open Business Registration", "to": "/registration"}},
    "funding_readiness": {"what": "Funding readiness",
                          "explain": "How do I prepare my business to raise funding?",
                          "draft": {"label": "Open Business Blueprints", "to": "/blueprint"}},
    "growth": {"what": "Growth planning",
               "explain": "What are practical ways to grow my business revenue?",
               "draft": {"label": "Test a growth scenario", "to": "/simulation"}},
    "business_health": {"what": "Full business health reviews",
                        "explain": "How healthy is my business, and what should I improve?",
                        "draft": {"label": "Open the Business Health Report", "to": "/dashboard"}},
    "operational": {"what": "Operational tasks",
                    "explain": "How can I run my day-to-day operations more efficiently?",
                    "draft": {"label": "Open Business Operations", "to": "/operations"}},
}


# What now has a free check of its own (and its premium step: research that closes the gaps). Asked for in the Agent
# box, it opens that check with the owner's own words, never "isn't available as an Agent action yet".
CHECKS = {"funding_readiness": ("need_funding", "Funding readiness"),
          "launch": ("launch", "Launch readiness"),
          "growth": ("more_customers", "Customer growth")}
# A task that needs records the workspace doesn't have yet (three months of revenue for a price test) hands over to
# the homepage's check for the same goal: worked out from the owner's answers, so it still gives a result.
CHECK_OF_GOAL = {"price_offer": "Pricing", "more_customers": "Customer growth", "need_funding": "Funding readiness", "launch": "Launch readiness"}


def check_instead(goal: str, said: str | None, why: str) -> dict:
    what = CHECK_OF_GOAL[goal]
    return {"kind": "check", "capability": goal, "goal_key": goal, "said": (said or "")[:500],
            "message": f"{why} So I'll work it out from what you tell me instead: {what.lower()} check below."}


def unavailable(capability: str, label: str | None = None, said: str | None = None) -> dict:
    if capability in CHECKS:
        # The Agent runs it, here: the check opens in the Agent card with the owner's own words and what the
        # workspace already knows; its result, then the research that closes the gaps, follow in place.
        goal, what = CHECKS[capability]
        return {"kind": "check", "capability": capability, "goal_key": goal, "said": (said or "")[:500],
                "message": f"{what}: I'll check where you stand now, from what you've told me and what's on record. "
                           "Answer anything I still need below, then I can research and close the gaps."}
    spec = UNAVAILABLE.get(capability) or {"what": label or "That task", "explain": None, "draft": None}
    offers = []
    if spec.get("explain"):
        offers.append({"label": "Explain how to do it", "kind": "explain", "prompt": spec["explain"]})
    if spec.get("draft"):
        offers.append({**spec["draft"], "kind": "draft"})
    return {
        "kind": "unavailable", "capability": capability,
        "message": f"{spec['what']} isn't available as an Agent action yet, so nothing has been started. "
                   "I can explain how to approach it, or you can prepare a draft yourself.",
        "offers": offers,
    }
