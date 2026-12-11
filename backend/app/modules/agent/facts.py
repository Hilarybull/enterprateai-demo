"""The business's own figures, worked out in code from everything in the workspace (agent audit 05: accuracy first).

The Agent is given this every turn as the authoritative account of the business: how many customers, items and invoices
there are, what has been invoiced and received, what is still owed and overdue (by customer), cash on record, monthly sales
and costs, and who the biggest customers are. It quotes these figures exactly and reads the records for anything else; it
never estimates, recalls a figure from earlier in the conversation, or adds up a partial list.

Every amount is per currency when the documents use more than one: amounts in different currencies are never added.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.modules.agent import business as bz

_DEAD = ("draft", "void", "voided", "cancelled", "canceled")


def _live(rows: Any) -> list[dict]:
    return [r for r in rows or [] if isinstance(r, dict) and not r.get("archived")]


def snapshot(data: dict | None, today: date) -> dict:
    data = data or {}
    base = bz.currency_of(data)
    cat, fin = data.get("catalogue") or {}, data.get("financials") or {}
    invoices = _live(fin.get("invoices"))
    quotes = _live(bz.quotes_of(data))
    expenses = _live(fin.get("expenses"))
    out: dict[str, Any] = {
        "as_of": today.isoformat(), "currency": base,
        "business": (data.get("workspace_profile") or {}).get("company_name") or data.get("name"),
        "counts": {"customers": len(_live(cat.get("customers"))), "catalogue_items": len(_live(cat.get("products"))),
                   "suppliers": len(_live(cat.get("vendors"))), "employees": len(_live(cat.get("employees"))),
                   "invoices": len(invoices), "quotations": len(quotes), "expenses": len(expenses)},
    }
    # Invoices: invoiced, received, still owed, overdue; per currency, and who owes what
    money: dict[str, dict] = {}
    owing: dict[tuple[str, str], dict] = {}
    for inv in invoices:
        if bz.status_of(inv) in _DEAD:
            continue
        cur = bz.doc_currency(inv, base)
        m = money.setdefault(cur, {"invoiced": 0.0, "received": 0.0, "outstanding": 0.0, "overdue": 0.0, "overdue_invoices": 0, "unpaid_invoices": 0})
        total, got, owed = bz.invoice_total(inv), bz.invoice_received(inv), bz.invoice_outstanding(inv)
        m["invoiced"] += total
        m["received"] += got
        if owed > 0:
            m["outstanding"] += owed
            m["unpaid_invoices"] += 1
            who = str(inv.get("customer_name") or "Unknown customer")
            o = owing.setdefault((who, cur), {"customer": who, "currency": cur, "owes": 0.0, "overdue": 0.0, "invoices": []})
            o["owes"] += owed
            ref = inv.get("reference") or inv.get("invoice_number") or inv.get("number") or inv.get("id")
            due = bz.parse_day(inv.get("due_date"))
            o["invoices"].append({"invoice": ref, "amount_due": round(owed, 2), "due": due.isoformat() if due else None,
                                  "overdue_days": (today - due).days if due and due < today else 0})
            if due and due < today:
                m["overdue"] += owed
                m["overdue_invoices"] += 1
                o["overdue"] += owed
    for m in money.values():
        for k in ("invoiced", "received", "outstanding", "overdue"):
            m[k] = round(m[k], 2)
    out["invoices_by_currency"] = money
    out["owed_by_customer"] = sorted(({**o, "owes": round(o["owes"], 2), "overdue": round(o["overdue"], 2)} for o in owing.values()),
                                     key=lambda o: -o["owes"])[:15]
    # Quotations waiting for an answer
    open_quotes = [q for q in quotes if bz.status_of(q) in ("sent", "draft", "pending", "awaiting_approval", "issued")]
    out["open_quotations"] = len(open_quotes)
    # Cash, sales and costs as the system works them out (the same figures every specialist uses)
    try:
        from app.modules.agent.insights import _figures
        f = _figures(data, today)
        out["monthly"] = {"sales_received": f.get("revenue_monthly"), "costs_including_salaries": f.get("costs_monthly"),
                          "salaries_with_employer_costs": f.get("payroll_monthly"), "how_worked_out": f.get("sources") or {}}
        out["cash_on_record"] = f.get("cash")
        out["runway_months"] = f.get("runway_months")
        out["revenue_all_time"] = f.get("revenue_all_time")
        out["biggest_customers_by_money_received"] = f.get("customers") or []
    except Exception:      # noqa: BLE001 - the counts and invoice figures still stand
        pass
    return out


import re as _re

_FIGURE = _re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")


def figures_in(text: str) -> set[float]:
    out = set()
    for raw in _FIGURE.findall(str(text or "")):
        try:
            out.add(round(float(raw.replace(",", "")), 2))
        except ValueError:
            continue
    return out


def unverified(reply: str, evidence: str) -> list[str]:
    """Figures in a reply that appear nowhere in what the model was given (small counts like "3 invoices" excepted)."""
    known = figures_in(evidence)
    out = []
    for raw in _FIGURE.findall(str(reply or "")):
        try:
            n = round(float(raw.replace(",", "")), 2)
        except ValueError:
            continue
        if n not in known and not (n == int(n) and 0 <= n <= 12):
            out.append(raw)
    return list(dict.fromkeys(out))


def without(reply: str, bad: list[str]) -> str:
    """The reply with the sentences holding an unconfirmed figure left out, and the owner told so."""
    if not bad:
        return reply
    kept = []
    for para in _re.split(r"(\n\s*\n)", reply):
        sentences = _re.split(r"(?<=[.!?])\s+", para)
        kept.append(" ".join(s for s in sentences if not any(_re.search(rf"(?<![\w.]){_re.escape(b)}(?![\d])", s) for b in bad)))
    body = _re.sub(r"\n{3,}", "\n\n", "".join(kept)).strip()
    return (body + "\n\n" if body else "") + "I've left out a figure I couldn't confirm against your records. Ask me and I'll look it up directly."


RULE = ("CONTEXT.facts is the system's own account of this business, worked out from every record in the workspace just now. "
        "Quote its figures exactly as given. For anything it doesn't cover, read the records with read_business_records (use "
        "its totals; never add up a page yourself). Never estimate a business figure, reuse one from earlier in the "
        "conversation, or do your own arithmetic on records. If the records don't show something, say so plainly.")
