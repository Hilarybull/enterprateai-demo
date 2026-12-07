"""Survival risk early warning (Agent 7, Business Intelligence & Simulation).

Question it answers, before it happens: "Will the money we are owed arrive in time to pay what we must pay?"

Over the next 13 weeks, from the business's own records:
  money in   unpaid invoices, each expected on its due date plus how late that customer usually pays (their paid history)
  money out  salaries on payday (active employees, with employer costs from the simulation's own country rules),
             unpaid supplier bills on their due dates, loan repayments, VAT payments (worked out from the VAT on the invoices
             and expenses of each quarter), a tax bill set on the profile, and the usual running costs (average of the last
             three months)

Three cases are run day by day from today's cash:
  expected       invoices arrive when this customer usually pays
  paid late      every unpaid invoice arrives 30 days later than that
  largest unpaid the single largest unpaid invoice doesn't arrive in the 13 weeks

A survival risk is an obligation (salaries, a bill) falling due when cash can't cover it. The result says which obligation,
on which date, how much short, in which case; how severe it is; and what to do, each step sized against the shortfall.
Nothing is sent or changed: it reads records and reports. The dashboard shows it as the top risk card, and the Agent
answers it in chat ("Can we make payroll?"). It is re-checked whenever records change (autostart.later -> _sweep).
"""
from __future__ import annotations

import calendar
import html
import re
from datetime import date, timedelta
from typing import Any

from app.modules.agent import business as bz
from app.modules.agent.documents import fmt_money

HORIZON_WEEKS = 13
LATE_DAYS = 30
EARLY_DISCOUNT_PCT = 2.0
LEVELS = ("low", "medium", "high", "critical")
COMMITTED = ("salaries", "bill", "loan", "vat", "tax")      # what must be paid on its date; running costs can be paused
_LOAN = r"\b(?:loan|mortgage|finance (?:repayment|agreement)|hire purchase|repayment)\b"
_CLOSED = {"paid", "void", "voided", "cancelled", "canceled", "draft", "credited", "written_off"}


def _money(data: dict):
    cur = bz.currency_of(data)
    return lambda v: fmt_money(v, cur)


def _amount(data: dict, doc: dict, value: float) -> float:
    try:
        v = bz.in_base(data, doc, value)
    except Exception:      # noqa: BLE001
        v = None
    return float(v if v is not None else value)


def _due(inv: dict, data: dict, policy: dict) -> date | None:
    due = bz.parse_day(inv.get("due_date"))
    if due:
        return due
    issued = bz.parse_day(inv.get("issued_at") or inv.get("issue_date") or inv.get("date") or inv.get("created_at"))
    if not issued:
        return None
    name = str(inv.get("customer_name") or "").strip().lower()
    customer = next((c for c in (data.get("catalogue") or {}).get("customers") or [] if str(c.get("name") or "").strip().lower() == name), {})
    return issued + timedelta(days=bz.payment_terms_days(customer, policy))


def lateness(data: dict, policy: dict | None = None) -> dict[str, float]:
    """Average days late by customer, from invoices already paid (paid date against due date). '*' is the business's average."""
    policy = policy or {}
    by: dict[str, list[int]] = {}
    for inv in (data.get("financials") or {}).get("invoices") or []:
        if not isinstance(inv, dict) or inv.get("archived") or bz.status_of(inv) != "paid":
            continue
        paid, due = bz.parse_day(inv.get("paid_at")), _due(inv, data, policy)
        if paid and due:
            by.setdefault(str(inv.get("customer_name") or "").strip().lower(), []).append((paid - due).days)
    out = {k: max(0.0, sum(v) / len(v)) for k, v in by.items() if v}
    every = [d for v in by.values() for d in v]
    out["*"] = max(0.0, sum(every) / len(every)) if every else 0.0
    return out


def money_in(data: dict, today: date, policy: dict | None = None) -> list[dict]:
    policy = policy or {}
    late = lateness(data, policy)
    out = []
    for inv in (data.get("financials") or {}).get("invoices") or []:
        if not isinstance(inv, dict) or inv.get("archived") or bz.status_of(inv) in _CLOSED:
            continue
        owed = bz.invoice_outstanding(inv)
        if owed <= 0:
            continue
        due = _due(inv, data, policy) or today
        who = str(inv.get("customer_name") or "Unknown")
        usual = late.get(who.strip().lower(), late["*"])
        expected = max(due + timedelta(days=round(usual)), today + timedelta(days=7) if due < today else today)
        out.append({"date": expected, "amount": round(_amount(data, inv, owed), 2), "customer": who, "due": due,
                    "reference": inv.get("reference") or inv.get("invoice_number") or inv.get("id"), "overdue_days": max(0, (today - due).days),
                    "usual_days_late": round(usual)})
    return sorted(out, key=lambda x: x["date"])


def _paydays(today: date, end: date, day: int | None) -> list[date]:
    out, y, m = [], today.year, today.month
    while True:
        last = calendar.monthrange(y, m)[1]
        d = date(y, m, min(day, last) if day else last)
        if d > end:
            return out
        if d > today:
            out.append(d)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def money_out(data: dict, today: date, end: date, policy: dict | None = None) -> list[dict]:
    from app.modules.scenario_intelligence import factors
    policy = policy or {}
    profile = data.get("workspace_profile") or {}
    country = profile.get("country") or (data.get("settings") or {}).get("country") or "GB"
    out: list[dict] = []
    # Salaries, on payday, with employer costs
    staff = [e for e in (data.get("catalogue") or {}).get("employees") or [] if isinstance(e, dict) and not e.get("archived")
             and e.get("salary_amount") not in (None, "") and (not bz.parse_day(e.get("start_date")) or bz.parse_day(e.get("start_date")) <= end)
             and (not bz.parse_day(e.get("end_date")) or bz.parse_day(e.get("end_date")) > today)]
    monthly_people, weekly_people = [], []
    for e in staff:
        amt = max(0.0, float(e.get("salary_amount") or 0))
        freq = e.get("salary_frequency") or "monthly"
        gross_month = amt * 52 / 12 if freq == "weekly" else amt / 12 if freq == "annual" else amt
        cost = gross_month + factors.employer_cost_per_person(country, gross_month)["total"] + max(0.0, float(e.get("benefits_monthly") or 0))
        (weekly_people if freq == "weekly" else monthly_people).append((e, round(cost, 2)))
    try:
        day = int(profile.get("payroll_day") or (data.get("settings") or {}).get("payroll_day") or 0) or None
    except (TypeError, ValueError):
        day = None
    if monthly_people:
        for d in _paydays(today, end, day):
            out.append({"date": d, "amount": round(sum(c for _e, c in monthly_people), 2), "kind": "salaries", "people": len(monthly_people),
                        "label": f"Salaries for {len(monthly_people)} {'person' if len(monthly_people) == 1 else 'people'}"})
    if weekly_people:
        d = today + timedelta(days=(4 - today.weekday()) % 7 or 7)      # Fridays
        while d <= end:
            out.append({"date": d, "amount": round(sum(c for _e, c in weekly_people) * 12 / 52, 2), "kind": "salaries", "people": len(weekly_people),
                        "label": f"Weekly wages for {len(weekly_people)}"})
            d += timedelta(days=7)
    # Unpaid supplier bills, on their due dates
    vendors = {str(v.get("name") or "").strip().lower(): v for v in (data.get("catalogue") or {}).get("vendors") or [] if isinstance(v, dict)}
    expenses = [e for e in (data.get("financials") or {}).get("expenses") or [] if isinstance(e, dict) and not e.get("archived")]
    for e in expenses:
        if bz.status_of(e) in ("paid", "void", "voided", "cancelled", "canceled", "draft"):
            continue
        gross = bz.money(e.get("price") or e.get("total_amount") or e.get("amount"))
        paid = sum(bz.money(p.get("amount")) for p in e.get("payments") or [] if isinstance(p, dict)) or bz.money(e.get("paid_amount"))
        owed = max(0.0, gross - paid)
        if owed <= 0:
            continue
        due = bz.parse_day(e.get("due_date"))
        if not due:
            when = bz.parse_day(e.get("date") or e.get("expense_date") or e.get("created_at")) or today
            terms = (vendors.get(str(e.get("vendor_name") or "").strip().lower()) or {}).get("payment_terms_days")
            due = when + timedelta(days=int(terms) if str(terms or "").isdigit() else 30)
        out.append({"date": max(due, today + timedelta(days=1)), "amount": round(_amount(data, e, owed), 2), "kind": "bill",
                    "label": f"Bill from {e.get('vendor_name') or 'a supplier'}" + (f" ({e.get('reference')})" if e.get("reference") else ""),
                    "overdue_days": max(0, (today - due).days), "reference": e.get("reference") or e.get("id")})
    since = today - timedelta(days=92)
    out += _loans(data, profile, expenses, today, end, since)
    out += _vat(data, profile, expenses, today, end)
    out += _tax(profile, today, end)
    # Usual running costs: paid costs of the last three months, a month at a time (salaries and loan repayments counted above)
    recent = [e for e in expenses if bz.status_of(e) == "paid" and (bz.parse_day(e.get("date") or e.get("expense_date") or e.get("created_at")) or date.min) >= since
              and factors.expense_kind(e) != "direct" and not (staff and factors.expense_kind(e) == "payroll") and not e.get("source_invoice_id")
              and not _is_loan(e)]
    if recent:
        first = min(bz.parse_day(e.get("date") or e.get("expense_date") or e.get("created_at")) or today for e in recent)
        months = max(1, min(3, (today.year - first.year) * 12 + today.month - first.month + 1))
        monthly = sum(_amount(data, e, bz.money(e.get("price") or e.get("total_amount") or e.get("amount"))) for e in recent) / months
        y, m = today.year, today.month
        while True:
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
            d = date(y, m, 1)
            if d > end:
                break
            out.append({"date": d, "amount": round(monthly, 2), "kind": "running", "label": "Usual running costs"})
    return sorted(out, key=lambda x: (x["date"], x["kind"] != "salaries"))


def _num(v: Any) -> float | None:
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def payroll_monthly(data: dict, today: date) -> dict:
    """What the active staff cost a month, with employer costs (the same rules as payday above): {amount, people}. Zero when
    salaries are already recorded as expenses in the last three months (then they are in the recorded costs)."""
    from app.modules.scenario_intelligence import factors
    profile = data.get("workspace_profile") or {}
    country = profile.get("country") or (data.get("settings") or {}).get("country") or "GB"
    since = today - timedelta(days=92)
    expenses = [e for e in (data.get("financials") or {}).get("expenses") or [] if isinstance(e, dict) and not e.get("archived")]
    if any(bz.status_of(e) == "paid" and factors.expense_kind(e) == "payroll"
           and (bz.parse_day(e.get("date") or e.get("expense_date") or e.get("created_at")) or date.min) >= since for e in expenses):
        return {"amount": 0.0, "people": 0, "in_expenses": True}
    total, people = 0.0, 0
    for e in (data.get("catalogue") or {}).get("employees") or []:
        if not isinstance(e, dict) or e.get("archived") or e.get("salary_amount") in (None, ""):
            continue
        if (bz.parse_day(e.get("end_date")) or date.max) <= today or (bz.parse_day(e.get("start_date")) or date.min) > today:
            continue
        amt = max(0.0, float(e.get("salary_amount") or 0))
        freq = e.get("salary_frequency") or "monthly"
        gross = amt * 52 / 12 if freq == "weekly" else amt / 12 if freq == "annual" else amt
        total += gross + factors.employer_cost_per_person(country, gross)["total"] + max(0.0, float(e.get("benefits_monthly") or 0))
        people += 1
    return {"amount": round(total, 2), "people": people, "in_expenses": False}


def _is_loan(e: dict) -> bool:
    import re
    return bool(re.search(_LOAN, f"{e.get('category') or ''} {e.get('description') or ''}", re.I))


def _monthly_on(day: int, today: date, end: date) -> list[date]:
    return [d for d in _paydays(today, end, max(1, min(31, day)))]


def _loans(data: dict, profile: dict, expenses: list[dict], today: date, end: date, since: date) -> list[dict]:
    """Loan repayments: the amount on the profile (loan_monthly_repayment, on loan_payment_day), or the repayments recorded
    in the last three months, repeated on the same day each month."""
    amount, day, basis = _num(profile.get("loan_monthly_repayment")), None, "your profile"
    try:
        day = int(profile.get("loan_payment_day") or 0) or None
    except (TypeError, ValueError):
        day = None
    if not amount:
        paid = [e for e in expenses if bz.status_of(e) == "paid" and _is_loan(e)
                and (bz.parse_day(e.get("date") or e.get("expense_date") or e.get("created_at")) or date.min) >= since]
        if not paid:
            return []
        months = {(d.year, d.month) for e in paid if (d := bz.parse_day(e.get("date") or e.get("expense_date") or e.get("created_at")))}
        amount = sum(bz.money(e.get("price") or e.get("total_amount") or e.get("amount")) for e in paid) / max(1, len(months))
        last = max(bz.parse_day(e.get("date") or e.get("expense_date") or e.get("created_at")) or today for e in paid)
        day, basis = day or last.day, "your recorded repayments"
    return [{"date": d, "amount": round(amount, 2), "kind": "loan", "label": "Loan repayment", "basis": basis}
            for d in _monthly_on(day or 1, today, end)]


def _vat(data: dict, profile: dict, expenses: list[dict], today: date, end: date) -> list[dict]:
    """VAT payments due in the window, for VAT-registered businesses: each quarter's VAT on invoices less VAT on expenses,
    paid one month and seven days after the quarter ends (UK rules). Quarters end in vat_quarter_end_month (1, 2 or 3) and
    every third month after; March, June, September and December unless set."""
    settings = data.get("settings") or {}
    if not (profile.get("vat_number") or profile.get("vat_registered") or settings.get("vat_registered")):
        return []
    from app.modules.scenario_intelligence.records import expense_net, invoice_net
    try:
        first = int(profile.get("vat_quarter_end_month") or 3)
    except (TypeError, ValueError):
        first = 3
    ends = sorted({(first - 1 + 3 * k) % 12 + 1 for k in range(4)})
    out = []
    for year in (today.year - 1, today.year, today.year + 1):
        for m in ends:
            q_end = date(year, m, calendar.monthrange(year, m)[1])
            pm, py = (m + 1, year) if m < 12 else (1, year + 1)
            pay = date(py, pm, calendar.monthrange(py, pm)[1]) + timedelta(days=7)
            if not (today < pay <= end):
                continue
            sm, sy = (m - 2, year) if m > 2 else (m + 10, year - 1)      # the quarter's first month
            q_start = date(sy, sm, 1)

            def within(d):
                return d and q_start <= d <= q_end

            def vat_of(doc, net):      # the VAT recorded on the document, or its net value at its VAT rate
                recorded = _num(doc.get("vat_amount"))
                return recorded if recorded is not None else net * (_num(doc.get("vat_rate")) or 0) / 100
            output = sum(vat_of(i, invoice_net(i)) for i in (data.get("financials") or {}).get("invoices") or []
                         if isinstance(i, dict) and not i.get("archived") and bz.status_of(i) not in ("draft", "void", "voided", "cancelled", "canceled")
                         and within(bz.parse_day(i.get("issued_at") or i.get("issue_date") or i.get("date") or i.get("created_at"))))
            inputs = sum(vat_of(e, expense_net(e)) for e in expenses
                         if within(bz.parse_day(e.get("date") or e.get("expense_date") or e.get("created_at"))))
            due = round(output - inputs, 2)
            if due > 0:
                out.append({"date": pay, "amount": due, "kind": "vat", "label": f"VAT for the quarter to {q_end.strftime('%d %b %Y')}",
                            "basis": "the VAT on your invoices less the VAT on your expenses" + (" so far" if q_end >= today else "")})
    return out


def _tax(profile: dict, today: date, end: date) -> list[dict]:
    """A tax bill the owner has put on the profile (tax_payment_amount due on tax_payment_date)."""
    amount, when = _num(profile.get("tax_payment_amount")), bz.parse_day(profile.get("tax_payment_date"))
    if amount and when and today < when <= end:
        return [{"date": when, "amount": round(amount, 2), "kind": "tax", "label": "Tax payment", "basis": "your profile"}]
    return []


def _run(opening: float, ins: list[dict], outs: list[dict], today: date, end: date) -> dict:
    """Day by day: what is short, when, and which obligation it hits."""
    cash, low, low_day = opening, opening, today
    short: list[dict] = []
    by_in: dict[date, float] = {}
    for x in ins:
        if x["date"] <= end:
            by_in[x["date"]] = by_in.get(x["date"], 0.0) + x["amount"]
    by_out: dict[date, list[dict]] = {}
    for x in outs:
        by_out.setdefault(x["date"], []).append(x)
    weeks, week_in, week_out, week_start = [], 0.0, 0.0, today + timedelta(days=1)
    d = today
    while d < end:
        d += timedelta(days=1)
        cash += by_in.get(d, 0.0)
        week_in += by_in.get(d, 0.0)
        for o in by_out.get(d, []):
            before = cash
            cash -= o["amount"]
            week_out += o["amount"]
            if cash < 0 and o["kind"] in COMMITTED:
                short.append({**o, "cash_before": round(before, 2), "short_by": round(min(o["amount"], -cash), 2)})
        if cash < low:
            low, low_day = cash, d
        if (d - today).days % 7 == 0:
            weeks.append({"week": len(weeks) + 1, "start": week_start.isoformat(), "end": d.isoformat(), "cash_in": round(week_in, 2),
                          "cash_out": round(week_out, 2), "closing_cash": round(cash, 2)})
            week_in = week_out = 0.0
            week_start = d + timedelta(days=1)
    first_negative = next((w for w in weeks if w["closing_cash"] < 0), None)
    return {"lowest_cash": round(low, 2), "lowest_on": low_day.isoformat(), "closing_cash": round(cash, 2), "at_risk": short, "weeks": weeks,
            "first_negative_week": first_negative["week"] if first_negative else None}


def assess(data: dict, today: date, policy: dict | None = None, cash: float | None = None) -> dict:
    """The survival check. Shape as insights.py: {status, message, data, fields, actions}, plus level for the dashboard."""
    from app.modules.agent import figures
    policy = policy or {}
    money = _money(data)
    end = today + timedelta(weeks=HORIZON_WEEKS)
    f = figures.of(data, today)
    opening = cash if cash is not None else f.get("cash")
    ins = money_in(data, today, policy)
    outs = money_out(data, today, end, policy)
    if opening is None:
        return {"status": "needs_input", "level": None,
                "message": "To see whether you can cover salaries and bills over the next 13 weeks, I need your cash in the bank today. "
                           "No payments in or out are on record yet.",
                "fields": [{"key": "cash", "label": "Cash in the bank today", "type": "number", "required": True}]}
    committed = [o for o in outs if o["kind"] in COMMITTED]
    if not committed and not outs:
        return {"status": "answered", "level": "low", "message": "There are no salaries, unpaid bills or regular costs on record for the next 13 weeks, "
                                                                 "so there's no survival risk to flag from your records. Add your employees and bills so I can watch them.",
                "data": {"level": "low", "opening_cash": opening}}
    expected = _run(opening, ins, outs, today, end)
    late = _run(opening, [{**x, "date": x["date"] + timedelta(days=LATE_DAYS)} for x in ins], outs, today, end)
    biggest = max(ins, key=lambda x: x["amount"]) if ins else None
    without = _run(opening, [x for x in ins if x is not biggest], outs, today, end) if biggest else expected
    soon = today + timedelta(days=30)

    def first(case):
        return case["at_risk"][0] if case["at_risk"] else None
    e1, l1, w1 = first(expected), first(late), first(without)
    usual = "if payments arrive when they usually do"
    if e1 and e1["date"] <= soon:
        level, case, hit, name = "critical", expected, e1, usual
    elif e1:
        level, case, hit, name = "high", expected, e1, usual
    elif l1 and l1["date"] <= soon:
        level, case, hit, name = "high", late, l1, f"if invoices are paid {LATE_DAYS} days late"
    elif l1:
        level, case, hit, name = "medium", late, l1, f"if invoices are paid {LATE_DAYS} days late"
    elif w1:
        level, case, hit, name = "medium", without, w1, f"if {biggest['customer']}'s {money(biggest['amount'])} isn't paid"
    else:
        level, case, hit, name = "low", expected, None, ""
    next_pay = next((o for o in outs if o["kind"] == "salaries"), None)
    worst_low = min(expected["lowest_cash"], late["lowest_cash"], without["lowest_cash"])
    if level == "low" and next_pay and worst_low < next_pay["amount"]:
        level = "medium"      # never short, but if a payment slips the cushion is less than one payroll
    gap = round(sum(x["short_by"] for x in case["at_risk"]), 2) if hit else 0.0
    recs = recommendations(data, today, ins, outs, hit, gap, case, money) if hit else []
    if hit:
        cause = ""
        slipping = [x for x in ins if x["due"] <= hit["date"] < x["date"]]
        if name == usual and slipping:
            x = max(slipping, key=lambda i: i["amount"])
            cause = (f" {x['customer']}'s {money(x['amount'])} is due {x['due'].strftime('%d %b')}, but going by how late payments usually "
                     f"arrive ({x['usual_days_late']} days), it is expected on {x['date'].strftime('%d %b')}, after it.")
        elif name.startswith("if invoices"):
            due_before = [x for x in ins if x["date"] <= hit["date"]]
            if due_before:
                cause = f" The money you're expecting before then ({money(sum(x['amount'] for x in due_before))}, mostly from " \
                        f"{max(due_before, key=lambda x: x['amount'])['customer']}) would arrive after it."
        elif name.startswith("if ") and biggest:
            cause = f" That invoice (due {biggest['due'].strftime('%d %b')}) is what covers it."
        head = (f"**{hit['label']} of {money(hit['amount'])} due on {hit['date'].strftime('%d %b %Y')} can't be fully covered {name}**: "
                f"cash would be {money(hit['short_by'])} short.{cause}")
        more = [x for x in case["at_risk"][1:4]]
        if more:
            head += " Also at risk: " + "; ".join(f"{x['label']} on {x['date'].strftime('%d %b')} ({money(x['short_by'])} short)" for x in more) + "."
    else:
        head = (f"No survival risk found in the next 13 weeks: salaries and bills are covered even if invoices are paid {LATE_DAYS} days late"
                + (f" or {biggest['customer']}'s {money(biggest['amount'])} isn't paid" if biggest else "") + ".")
        if level == "medium" and next_pay:
            head = (f"Salaries and bills are covered, but if a payment slips your cash could fall to {money(worst_low)}, less than one payroll "
                    f"({money(next_pay['amount'])}). Keep a cushion: chase invoices as they fall due and avoid new commitments for now.")
    label = {"critical": "Critical", "high": "High", "medium": "Watch", "low": "Low"}[level]
    lines = [f"Survival risk: **{label}**. {head}"]
    if recs:
        lines.append("\nWhat to do, in order:\n" + "\n".join(f"{i}. {r['text']}" for i, r in enumerate(recs, 1)))
        covered = min(gap, sum(r.get("covers", 0) for r in recs if r.get("covers")))
        lines.append(f"\nTogether the first steps could close about {money(covered)} of the {money(gap)} gap." if covered < gap
                     else f"\nTogether these steps could close the {money(gap)} gap.")
    lines.append(f"\nBased on {money(opening)} cash today, {len(ins)} unpaid invoice{'s' if len(ins) != 1 else ''}, "
                 f"{sum(1 for o in outs if o['kind'] == 'salaries')} payroll date{'s' if sum(1 for o in outs if o['kind'] == 'salaries') != 1 else ''}, "
                 f"{sum(1 for o in outs if o['kind'] == 'bill')} unpaid bill{'s' if sum(1 for o in outs if o['kind'] == 'bill') != 1 else ''}, "
                 + "".join(f"{n} {w}{'s' if n != 1 else ''}, " for w, n in (("loan repayment", sum(1 for o in outs if o['kind'] == 'loan')),
                                                                        ("VAT payment", sum(1 for o in outs if o['kind'] == 'vat')),
                                                                        ("tax payment", sum(1 for o in outs if o['kind'] == 'tax'))) if n)
                 + "and your usual running costs. "
                 "Payday is the last day of the month unless set on your profile; employer costs use your country's rules.")
    actions = [{"label": "Chase overdue invoices", "kind": "explain", "prompt": "Remind customers whose invoices are overdue"}] \
        if any(x["overdue_days"] for x in ins) else []
    return {"status": "answered", "level": level, "message": "\n".join(lines), "actions": actions,
            "data": {"level": level, "gap": gap, "opening_cash": opening, "first_risk": _plain(hit) if hit else None, "case": name or None,
                     "at_risk": [_plain(x) for x in case["at_risk"]] if hit else [],
                     "recommendations": recs, "cases": {"expected": _brief(expected), "paid_late": _brief(late), "largest_unpaid": _brief(without)},
                     "weeks": expected["weeks"], "money_in": [_plain(x) for x in ins], "money_out": [_plain(x) for x in outs]}}


def _plain(x: dict) -> dict:
    return {k: (v.isoformat() if isinstance(v, date) else v) for k, v in x.items()}


def _brief(case: dict) -> dict:
    return {"lowest_cash": case["lowest_cash"], "lowest_on": case["lowest_on"], "closing_cash": case["closing_cash"],
            "shortfalls": len(case["at_risk"]), "first_negative_week": case["first_negative_week"]}


def recommendations(data: dict, today: date, ins: list[dict], outs: list[dict], hit: dict, gap: float, case: dict, money) -> list[dict]:
    """Concrete steps, most direct first, each sized against the gap. Nothing here is done without the owner."""
    recs: list[dict] = []
    by = hit["date"]
    chase = sorted([x for x in ins if x["overdue_days"] > 0 or x["due"] <= by], key=lambda x: -x["amount"])[:3]
    if chase:
        total = sum(x["amount"] for x in chase)
        recs.append({"kind": "chase", "covers": round(total, 2),
                     "text": "**Chase what you're owed now**: " + "; ".join(
                         f"{x['customer']} {money(x['amount'])}" + (f" ({x['overdue_days']} days overdue)" if x["overdue_days"] else f" (due {x['due'].strftime('%d %b')})")
                         for x in chase) + f". Ask for payment before {by.strftime('%d %b')}."})
    later = sorted([x for x in ins if x["due"] > by], key=lambda x: -x["amount"])
    if later:
        x = later[0]
        cost = round(x["amount"] * EARLY_DISCOUNT_PCT / 100, 2)
        recs.append({"kind": "early_payment", "covers": round(x["amount"] - cost, 2),
                     "text": f"**Ask {x['customer']} to pay early**: their {money(x['amount'])} is due {x['due'].strftime('%d %b')}. "
                             f"A {EARLY_DISCOUNT_PCT:g}% discount for payment by {(by - timedelta(days=3)).strftime('%d %b')} would cost {money(cost)}."})
    bills = [o for o in outs if o["kind"] == "bill" and o["date"] <= by]
    if bills:
        total = sum(o["amount"] for o in bills)
        recs.append({"kind": "defer_bills", "covers": round(total, 2),
                     "text": f"**Ask suppliers to move bills due before {by.strftime('%d %b')}** ({money(total)}: "
                             + "; ".join(f"{o['label']} {money(o['amount'])}" for o in bills[:3]) + ") to after you're paid."})
    running = [o for o in outs if o["kind"] == "running" and o["date"] <= by]
    if running:
        recs.append({"kind": "pause_spend", "covers": round(sum(o["amount"] for o in running) * 0.2, 2),
                     "text": f"**Pause spending that can wait** until {by.strftime('%d %b')}: your usual running costs are {money(running[0]['amount'])} a month. "
                             "Holding back a fifth of it would help."})
    recs.append({"kind": "bridge", "covers": round(gap, 2),
                 "text": f"**Line up a bridge for {money(gap)} before {by.strftime('%d %b')}**: an overdraft or invoice finance (borrowing against your unpaid invoices). "
                         "Arrange it now; it takes time to approve."})
    if hit["kind"] == "salaries":
        recs.append({"kind": "payroll", "text": "Don't pay salaries late without agreement: late wages can breach employment contracts. "
                                                "If it's unavoidable, tell your team early and agree a date in writing."})
    return recs


async def watch(orch, business_id: str) -> dict | None:
    """Re-check after records change; keep the result, and raise an alert when the risk is new or has got worse."""
    try:
        data = await orch.rt.business.load(business_id) or {}
        policy = await orch.rt.store.get_policy(business_id) or {}
        today = orch.rt.clock().date()
        got = assess(data, today, policy)
    except Exception:      # noqa: BLE001 - never stops the save that triggered it
        return None
    level = got.get("level")
    now = orch.rt.clock().isoformat()
    if level is None:      # nothing to judge yet (no cash on record): noted as checked, so the daily pass doesn't repeat it today
        try:
            await orch.rt.business.mutate(business_id, lambda d: d.__setitem__("survival_watch", {**(d.get("survival_watch") or {}), "checked_at": now}))
        except Exception:      # noqa: BLE001
            pass
        return got
    first = (got.get("data") or {}).get("first_risk") or {}
    raised: list[dict] = []

    def _apply(d: dict) -> None:
        before = (d.get("survival_watch") or {}).get("level")
        d["survival_watch"] = {"checked_at": now, "level": level, "first_risk": first, "gap": (got.get("data") or {}).get("gap"),
                               "title": "Cash may not cover " + (first.get("label") or "what's due").lower() if first else None}
        worse = LEVELS.index(level) > LEVELS.index(before) if before in LEVELS else level in ("high", "critical")
        if level in ("high", "critical") and worse:
            alerts = d.setdefault("agent_alerts", [])
            alert = {"id": f"survival-{now}", "at": now, "kind": "survival_risk", "level": level, "read": False,
                     "title": "Cash may not cover " + (first.get("label") or "what's due").lower(),
                     "message": got["message"].split("\n")[0][:600]}
            alerts.append(alert)
            del alerts[:-20]
            raised.append(alert)
    await orch.rt.business.mutate(business_id, _apply)
    if raised:
        await _email_alert(orch, business_id, data, raised[0], got)
    return got


async def _email_alert(orch, business_id: str, data: dict, alert: dict, got: dict) -> None:
    """A new or worse survival risk is emailed to the business email on the profile, once per risk (the provider de-duplicates
    on the key), unless the owner switched survival emails off (survival_alert_emails: false). Never stops the check."""
    profile = data.get("workspace_profile") or {}
    to = str(profile.get("email") or "").strip()
    if not to or profile.get("survival_alert_emails") is False:
        return
    first = (got.get("data") or {}).get("first_risk") or {}
    key = f"survival:{business_id}:{alert['level']}:{first.get('kind')}:{first.get('date')}"
    company = profile.get("company_name") or "your business"
    email_source = (f"{alert['title']}.\n\n{got.get('message') or ''}\n\nOpen EnterprateAI and ask the Agent \"Can we make payroll?\" for the steps. "
            "Nothing has been sent to anyone else or changed.\n\nYou get this email because survival alerts are on for "
            f"{company}. Switch them off on your business profile.")
    text, email_html = _survival_email_bodies(email_source)
    try:
        await orch.rt.comms.send(to_email=to, subject=f"Survival risk ({alert['level']}): {alert['title']}", text=text,
                                 html=email_html,
                                 sender_name="EnterprateAI", reply_to=None, idempotency_key=key)
    except Exception:      # noqa: BLE001 - the alert is still kept and shown in the bell and on the dashboard
        import logging
        logging.getLogger(__name__).warning("survival alert email not sent for %s", business_id, exc_info=True)


def _survival_email_bodies(source: str) -> tuple[str, str]:
    """Render readable plain-text and HTML versions of the survival notice."""
    plain = str(source or "").replace("**", "")
    plain = re.sub(r"\n(?=\d+\.\s)", "\n\n", plain)
    return plain, _survival_email_html(source)


def _survival_email_html(text: str) -> str:
    """Render readable, escaped HTML for the survival notice without leaking Markdown syntax."""
    def inline(value: str) -> str:
        return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", html.escape(value))

    blocks = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = block.splitlines()
        if lines and lines[0].strip().lower() == "what to do, in order:":
            actions = [re.match(r"\s*\d+\.\s+(.*)", line) for line in lines[1:]]
            items = [m.group(1) for m in actions if m]
            if items:
                blocks.append(f"<p>{inline(lines[0])}</p><ol>" + "".join(f"<li>{inline(item)}</li>" for item in items) + "</ol>")
                continue
        blocks.append("<p>" + "<br>".join(inline(line) for line in lines) + "</p>")
    return '<div style="font-family:Arial,sans-serif;line-height:1.55;color:#1f2937;max-width:680px">' + "".join(blocks) + "</div>"


async def watch_all(orch) -> int:
    """The daily pass over every workspace: a risk that appears only because time passes (payday getting closer) is found
    without anyone opening the dashboard. A workspace already checked today is skipped. Returns how many were checked."""
    checked = 0
    try:
        ids = await orch.rt.business.all_ids()
    except Exception:      # noqa: BLE001
        return 0
    today = orch.rt.clock().date().isoformat()
    for business_id in ids:
        try:
            data = await orch.rt.business.load(business_id) or {}
            if str((data.get("survival_watch") or {}).get("checked_at") or "")[:10] == today:
                continue
            await watch(orch, business_id)
            checked += 1
        except Exception:      # noqa: BLE001 - one workspace never stops the rest
            continue
    return checked
