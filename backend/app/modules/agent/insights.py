"""Capabilities the PRD asks of the specialists that had no implementation (agent audit G13, step 4).

Every answer is worked out from the business's own records, with no model, so it is the same with or without an AI provider.
When the records can't support an answer, it says what is missing and asks for it ("needs_input"), never guesses and never
reports the work as done.

Result shape (read by coordinator.py):
    {"status": "answered" | "needs_input" | "not_done", "message": str, "fields": [...questions...], "data": {...},
     "actions": [...], "shared": {...details later tasks can use...}}
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from app.modules.agent import business as bz
from app.modules.agent.documents import fmt_money


def _money(data: dict):
    cur = bz.currency_of(data)
    return lambda v: fmt_money(v, cur)


def _figures(data: dict, today: date) -> dict:
    """The shared figures (figures.py), with salaries in the monthly costs: the staff on record are paid every month even when
    their pay isn't recorded as an expense, so every specialist's answer counts them the same way (survival.payroll_monthly)."""
    from app.modules.agent import figures, survival
    f = dict(figures.of(data, today))
    try:
        pay = survival.payroll_monthly(data, today)
    except Exception:      # noqa: BLE001 - the recorded costs still stand
        pay = {"amount": 0.0}
    if pay.get("amount"):
        money = _money(data)
        f["payroll_monthly"] = pay["amount"]
        f["costs_monthly"] = round((f.get("costs_monthly") or 0.0) + pay["amount"], 2)
        sources = dict(f.get("sources") or {})
        sources["costs_monthly"] = ((sources.get("costs_monthly") + ", plus ") if sources.get("costs_monthly") else "") \
            + f"salaries of {money(pay['amount'])} a month for {pay['people']} staff, with employer costs"
        f["sources"] = sources
        if f.get("cash") is not None and f["costs_monthly"]:
            f["runway_months"] = round(max(0.0, f["cash"]) / f["costs_monthly"], 1)
    return f


def _products(data: dict) -> list[dict]:
    return [p for p in (data.get("catalogue") or {}).get("products") or [] if isinstance(p, dict) and not p.get("archived")]


def _price(p: dict) -> float | None:
    for key in ("unit_price", "base_price", "price"):
        if p.get(key) not in (None, ""):
            try:
                return float(p[key])
            except (TypeError, ValueError):
                return None
    return None


def _cost(p: dict) -> float | None:
    for key in ("cost_of_sales", "unit_cost", "cost"):
        if p.get(key) not in (None, ""):
            try:
                return float(p[key])
            except (TypeError, ValueError):
                return None
    return None


def gross_margin(data: dict) -> dict | None:
    """Average gross margin of the catalogue items whose price and cost are both known: {pct, items, basis}."""
    rows = [(p, _price(p), _cost(p)) for p in _products(data)]
    known = [(p, pr, c) for p, pr, c in rows if pr and pr > 0 and c is not None]
    if not known:
        return None
    margins = [(pr - c) / pr for _p, pr, c in known]
    return {"pct": round(sum(margins) / len(margins) * 100, 1), "items": len(known),
            "basis": f"the price and delivery cost of {len(known)} catalogue item{'s' if len(known) != 1 else ''}"}


def _and(words: list[str], joiner: str = "and") -> str:
    """"a", "a and b", "a, b and c" (or "or", after "no")."""
    words = [w for w in words if w]
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + f" {joiner} " + words[-1] if words else ""


def _day(iso) -> str:
    d = bz.parse_day(iso)
    return f"{d.day} {d.strftime('%b')}" if d else str(iso)


def _number_field(key: str, label: str, hint: str = "") -> dict:
    return {"key": key, "label": label, "type": "number", "required": True, **({"hint": hint} if hint else {})}


# ── Agent 2: approved service information ─────────────────────────────────────────────────────────────────────────────

def service_answer(data: dict, **_) -> dict:
    money = _money(data)
    items = _products(data)
    if not items:
        return {"status": "not_done", "message": "There are no services or products in your catalogue yet, so I can't answer this from approved "
                                                 "information, and I won't make one up. Add what you offer to the catalogue and I'll use it.",
                "actions": [{"label": "Open the catalogue", "to": "/catalogue"}]}
    lines = []
    for p in items[:15]:
        price = _price(p)
        desc = str(p.get("description") or "").strip()
        lines.append(f"- **{p.get('name')}**, " + (money(price) if price else "no price set yet") + (f": {desc[:140].rstrip('.')}." if desc else ""))
    more = f"\n\nThere are {len(items) - 15} more in your catalogue." if len(items) > 15 else ""
    unpriced = sum(1 for p in items if not _price(p))
    tail = (f"\n\n{unpriced} item{'s have' if unpriced != 1 else ' has'} no price yet; add one so I can quote it." if unpriced else "")
    return {"status": "answered", "message": f"Here's what you offer, from your catalogue:\n\n" + "\n".join(lines) + more + tail,
            "data": {"items": len(items)}}


# ── Agent 2: find an enquiry ──────────────────────────────────────────────────────────────────────────────────────────

async def enquiry_lookup(orch, business_id: str, answers: dict, **_) -> dict:
    name = str(answers.get("customer_name") or "").strip()
    try:
        enquiries = await orch.rt.store.list_enquiries(business_id, limit=50)
    except Exception:      # noqa: BLE001 - the store may not hold enquiries
        enquiries = []
    want = name.lower()

    def matches(e: dict) -> bool:
        who = " ".join(str(e.get(k) or "") for k in ("sender_name", "customer_name", "sender_email", "subject", "body")).lower()
        return bool(want) and want in who
    found = [e for e in enquiries if matches(e)] if want else enquiries[:1]
    if not found:
        return {"status": "not_done",
                "message": (f"I couldn't find an enquiry from {name} on record" if name else "I couldn't find an enquiry on record")
                           + ". I'll work from what you've told me instead, and ask only what I still need.",
                "shared": {"customer_name": name} if name else {}}
    e = sorted(found, key=lambda x: str(x.get("created_at") or ""), reverse=True)[0]
    body = " ".join(str(e.get("body") or "").split())
    sender = str(e.get("sender_name") or name or "the customer")
    return {"status": "answered",
            "message": f"Found the enquiry from {sender}" + (f" ({str(e.get('created_at'))[:10]})" if e.get("created_at") else "")
                       + (f": “{body[:220]}{'…' if len(body) > 220 else ''}”" if body else "."),
            "data": {"enquiry_id": e.get("id")},
            "shared": {"customer_name": sender, "customer_email": e.get("sender_email") or "", "problem": body[:1000], "enquiry_id": e.get("id")}}


# ── Agent 4: record quality ───────────────────────────────────────────────────────────────────────────────────────────

def record_gaps(data: dict, **_) -> dict:
    cat = data.get("catalogue") or {}
    customers = [c for c in cat.get("customers") or [] if isinstance(c, dict) and not c.get("archived")]
    vendors = [v for v in cat.get("vendors") or [] if isinstance(v, dict) and not v.get("archived")]
    products = _products(data)
    if not (customers or vendors or products):
        return {"status": "answered", "message": "There are no customers, suppliers or catalogue items on record yet, so there's nothing to check.",
                "actions": [{"label": "Add a customer", "kind": "explain", "prompt": "Add a new customer"}]}
    gaps: list[str] = []
    count = 0
    for c in customers:
        missing = [label for key, label in (("email", "email address"), ("phone_number", "phone number"), ("address", "postal address")) if not str(c.get(key) or "").strip()]
        if missing:
            count += 1
            if len(gaps) < 12:
                gaps.append(f"- **{c.get('name')}** (customer): no {_and(missing, 'or')}")
    for v in vendors:
        if not str(v.get("email") or "").strip():
            count += 1
            if len(gaps) < 12:
                gaps.append(f"- **{v.get('name')}** (supplier): no email address")
    for p in products:
        missing = [w for w, ok in (("price", _price(p)), ("delivery cost", _cost(p) is not None)) if not ok]
        if missing:
            count += 1
            if len(gaps) < 12:
                gaps.append(f"- **{p.get('name')}** (catalogue item): no {_and(missing, 'or')}")
    kinds = [x for x in (f"{len(customers)} customer{'s' if len(customers) != 1 else ''}" if customers else "",
                          f"{len(vendors)} supplier{'s' if len(vendors) != 1 else ''}" if vendors else "",
                          f"{len(products)} catalogue item{'s' if len(products) != 1 else ''}" if products else "") if x]
    total = len(customers) + len(vendors) + len(products)
    if not count:
        return {"status": "answered", "message": f"All {total} of your records ({_and(kinds)}) have their main details filled in."}
    return {"status": "answered", "message": f"**{count} of your {total} records** are missing details ({_and(kinds)} checked):\n\n" + "\n".join(gaps)
            + ("\n\nThere are more; open your records to see them all." if count > len(gaps) else "")
            + "\n\nComplete details mean invoices and reminders reach the right person first time.",
            "data": {"records_with_gaps": count}, "actions": [{"label": "Open customers", "to": "/catalogue?tab=customers"}]}


# ── Agent 1: launch checklist when there is no launch plan ────────────────────────────────────────────────────────────

async def launch_checklist(orch, business_id: str, data: dict, **_) -> dict | None:
    """None when a launch plan exists: its own readiness answer is the right one."""
    try:
        from app.modules.readiness import rules as rr
        from app.modules.readiness.service import service_for
        plans = [r for r in await service_for(orch).store.list("subjects", business_id, kind=rr.LAUNCH, limit=5) if r.get("status") not in ("archived", "cancelled")]
        if plans:
            return None
    except Exception:      # noqa: BLE001 - no readiness module: the checklist below still applies
        pass
    p = data.get("workspace_profile") or {}
    cat = data.get("catalogue") or {}
    priced = [x for x in _products(data) if _price(x)]
    costs_known = bool((data.get("financials") or {}).get("expenses")) or bool(p.get("monthly_costs"))
    checks = [
        ("What you sell and its price", bool(priced), f"{len(priced)} priced item{'s' if len(priced) != 1 else ''} in your catalogue" if priced else "no priced items yet"),
        ("Who your customers are", bool(cat.get("customers")), (f"{len(cat.get('customers') or [])} customer{'s' if len(cat.get('customers') or []) != 1 else ''} on record")
         if cat.get("customers") else "no customers on record yet"),
        ("Your running costs", costs_known, "costs recorded" if costs_known else "no costs recorded or planned"),
        ("Business registration", bool(p.get("company_number") or p.get("registration_number") or p.get("legal_structure")),
         "registration details on your profile" if (p.get("company_number") or p.get("registration_number") or p.get("legal_structure")) else "not on your profile"),
        ("Business bank account", bool(p.get("bank_account") or (data.get("integrations") or {}).get("bank")), "not confirmed" if not (p.get("bank_account") or (data.get("integrations") or {}).get("bank")) else "connected"),
    ]
    done = sum(1 for _n, ok, _d in checks if ok)
    lines = [f"- {'✓' if ok else '✗'} **{name}**: {detail}" for name, ok, detail in checks]
    return {"status": "answered",
            "message": f"Based on your records, **{done} of the {len(checks)} launch essentials** are in place. You don't have a launch plan yet, "
                       "so this is a first checklist.\n\n"
                       + "\n".join(lines) + "\n\nInsurance, licences and permits for your sector aren't on record, so I haven't judged them. "
                       "I can set up a full launch plan and check it for free.",
            "data": {"in_place": done, "checked": len(checks)},
            "actions": [{"label": "Set up my launch plan", "kind": "explain", "prompt": "Set up my launch plan"}]}


# ── Agent 6: how much funding ─────────────────────────────────────────────────────────────────────────────────────────

def funding_need(data: dict, answers: dict, today: date, **_) -> dict:
    money = _money(data)
    f = _figures(data, today)
    revenue = answers.get("monthly_sales", f.get("revenue_monthly"))
    costs = answers.get("monthly_costs", f.get("costs_monthly"))
    cash = answers.get("cash", f.get("cash"))
    one_off = float(answers.get("one_off_costs") or 0)
    if not costs:
        return {"status": "needs_input", "message": "To work out how much funding you need I need your monthly running costs, which aren't on record yet. "
                                                    "Tell me these and I'll calculate it (Agent 7 runs the numbers):",
                "fields": [_number_field("monthly_costs", "Monthly running costs"), _number_field("monthly_sales", "Monthly sales now (0 if none yet)"),
                           _number_field("cash", "Cash in the bank now"), _number_field("one_off_costs", "One-off costs you plan (equipment, fit-out…)")]}
    revenue, cash = float(revenue or 0), float(cash or 0)
    net = revenue - float(costs)
    shortfall_12 = max(0.0, -net) * 12
    buffer = float(costs) * 3
    need = max(0.0, shortfall_12 + buffer + one_off - max(0.0, cash))
    parts = [f"monthly sales of {money(revenue)} against costs of {money(costs)}: " + (f"a monthly loss of {money(-net)}, so 12 months cost {money(shortfall_12)}" if net < 0 else f"a monthly surplus of {money(net)}"),
             f"a safety buffer of three months' costs ({money(buffer)})"]
    if one_off:
        parts.append(f"one-off costs of {money(one_off)}")
    parts.append(f"less the {money(max(0.0, cash))} you already hold")
    return {"status": "answered",
            "message": f"On your current figures you'd need about **{money(need)}** to cover the next 12 months safely. It's made of " + "; ".join(parts) + ". "
                       "This assumes sales and costs stay level; growth plans or hiring would change it, and I can model those as scenarios.",
            "data": {"need": round(need, 2), "monthly_net": round(net, 2)}, "shared": {"funding_need": round(need, 2)}}


# ── Agent 7: business health check ────────────────────────────────────────────────────────────────────────────────────

def health_check(data: dict, today: date, **_) -> dict:
    money = _money(data)
    f = _figures(data, today)
    rev, costs, cash, runway = f.get("revenue_monthly"), f.get("costs_monthly"), f.get("cash"), f.get("runway_months")
    invs = [i for i in (data.get("financials") or {}).get("invoices") or [] if isinstance(i, dict) and not i.get("archived")]
    overdue = bz.overdue_invoices(data, today) if invs else []
    owed = sum(bz.invoice_outstanding(i) for i in overdue)
    margin = gross_margin(data)
    areas: list[tuple[str, str, str]] = []      # (area, rating, detail): strong / fair / weak / not assessed

    def add(area, rating, detail):
        areas.append((area, rating, detail))
    if rev:
        months = f.get("revenue_months") or 3
        add("Sales", "fair", f"{money(rev)} a month received, averaged over the last {months} month{'s' if months != 1 else ''}")
    else:
        add("Sales", "not assessed", "no money received on invoices in the last three months")
    if rev and costs:
        net = rev - costs
        add("Profit", "strong" if net > 0.15 * rev else "fair" if net >= 0 else "weak", f"{money(net)} a month after costs of {money(costs)}")
    else:
        add("Profit", "not assessed", "needs both sales and costs on record")
    if cash is not None and cash < 0:
        add("Cash", "weak", f"overdrawn by {money(-cash)} on your records")
    elif cash is not None and costs:
        add("Cash", "strong" if (runway or 0) >= 6 else "fair" if (runway or 0) >= 3 else "weak", f"{money(cash)}, enough for about {runway:g} months of costs")
    elif cash is not None:
        add("Cash", "not assessed", f"{money(cash)} on record but no costs to compare it with")
    else:
        add("Cash", "not assessed", "no payments in or out on record")
    if invs:
        add("Getting paid", "strong" if not overdue else "weak" if owed > (rev or 0) * 0.5 else "fair",
            f"{len(overdue)} overdue invoice{'s' if len(overdue) != 1 else ''} worth {money(owed)}" if overdue else "no overdue invoices")
    else:
        add("Getting paid", "not assessed", "no invoices on record")
    if f.get("top_share") is not None:
        share = f["top_share"]
        add("Customer spread", "strong" if share < 25 else "fair" if share < 40 else "weak", f"{f.get('top_customer')}, your biggest customer, is {share:g}% of revenue")
    else:
        add("Customer spread", "not assessed", "no paid revenue by customer on record")
    if margin:
        add("Margins", "strong" if margin["pct"] >= 50 else "fair" if margin["pct"] >= 25 else "weak", f"{margin['pct']:g}% average gross margin, from {margin['basis']}")
    else:
        add("Margins", "not assessed", "no catalogue item has both a price and a delivery cost")
    try:      # survival risk over the next 13 weeks (survival.py), when there is something committed to pay
        from app.modules.agent import survival
        sv = survival.assess(data, today)
        if sv.get("level") and (sv.get("data") or {}).get("money_out"):
            first = (sv.get("data") or {}).get("first_risk")
            add("Survival (next 13 weeks)", {"low": "strong", "medium": "fair", "high": "weak", "critical": "weak"}[sv["level"]],
                f"{first['label']} on {_day(first['date'])} could be {money(first['short_by'])} short" if first
                else "salaries and bills are covered, even if customers pay late")
    except Exception:      # noqa: BLE001 - the rest of the health check still stands
        pass
    assessed = [a for a in areas if a[1] != "not assessed"]
    order = {"strong": 0, "fair": 1, "weak": 2}
    table = ["| Area | Rating | What your records show |", "|---|---|---|"] + [f"| {a} | {r.capitalize()} | {d[:1].upper() + d[1:]} |" for a, r, d in areas]
    lines = table
    if not assessed:
        return {"status": "needs_input", "message": "I can't give a health check yet: there are no sales, costs or payments on record to assess, and "
                                                    "I won't score what isn't there.\n\n" + "\n".join(lines)
                + "\n\nRecord your invoices and expenses (or tell me your usual monthly sales and costs) and I'll run it.",
                "fields": [_number_field("monthly_sales", "Usual monthly sales"), _number_field("monthly_costs", "Usual monthly costs"), _number_field("cash", "Cash in the bank")],
                "data": {"assessed": 0}}
    best = sorted(assessed, key=lambda a: order[a[1]])[0]
    worst = sorted(assessed, key=lambda a: -order[a[1]])[0]
    head = "Here's your business health check, from your records."
    summary = (f" Your strongest area is **{best[0]}** and the one to work on first is **{worst[0]}**." if best != worst else "")
    if len(assessed) < len(areas):
        summary += f" I could assess {len(assessed)} of the {len(areas)} areas; the rest need more records."
    return {"status": "answered", "message": head + summary + "\n\n" + "\n".join(lines),
            "data": {"assessed": len(assessed), "areas": [{"area": a, "rating": r, "detail": d} for a, r, d in areas]}}


# ── Agent 7: hiring, three scenarios ──────────────────────────────────────────────────────────────────────────────────

def hire_comparison(data: dict, answers: dict, today: date, **_) -> dict:
    from app.modules.scenario_intelligence import factors
    money = _money(data)
    f = _figures(data, today)
    salary = answers.get("salary")
    revenue = answers.get("monthly_sales", f.get("revenue_monthly"))
    costs = answers.get("monthly_costs", f.get("costs_monthly"))
    cash = answers.get("cash", f.get("cash"))
    missing = []
    if not salary:
        missing.append(_number_field("salary", "Salary a year"))
    if not costs:
        missing.append(_number_field("monthly_costs", "Your monthly running costs now"))
    if revenue is None:
        missing.append(_number_field("monthly_sales", "Your monthly sales now"))
    if cash is None:
        missing.append(_number_field("cash", "Cash in the bank now"))
    if missing:
        return {"status": "needs_input", "message": "To compare hiring with not hiring I need a few figures that aren't on record yet:", "fields": missing}
    country = (data.get("workspace_profile") or {}).get("country") or "GB"
    gross = float(salary) / 12
    on = factors.employer_cost_per_person(country, gross)
    hire_cost = round(gross + on["total"], 2)
    margin = gross_margin(data)
    m = (margin["pct"] / 100) if margin else 1.0
    breakeven_sales = round(hire_cost / m, 2) if m > 0 else None
    uplift = answers.get("uplift_monthly")
    delay = int(answers.get("delay_months") or 0)
    base_net = float(revenue) - float(costs)
    months = 12

    def path(extra_sales: float, starts: int, hired: bool) -> dict:
        bal, low, total = float(cash), float(cash), 0.0
        for mth in range(1, months + 1):
            net = base_net - (hire_cost if hired else 0) + (extra_sales * m if hired and mth > starts else 0)
            bal += net
            total += net
            low = min(low, bal)
        return {"cash_after_12": round(bal, 2), "lowest_cash": round(low, 2), "net_12": round(total, 2)}
    assumed = uplift is None
    extra = float(uplift) if uplift is not None else float(breakeven_sales or 0)
    a = path(0, 0, False)
    b = path(extra, 0, True)
    c = path(extra, delay or 6, True)
    say_extra = money(extra) + (" (just enough to cover the cost)" if assumed else "")
    rows = [("No hire", a), (f"Hire, sales up {say_extra} a month from the start", b),
            (f"Hire, the same rise only after {delay or 6} months", c)]
    lines = [f"- **{name}**: cash after 12 months {money(r['cash_after_12'])}, lowest point {money(r['lowest_cash'])}" for name, r in rows]
    verdict = ("You can't afford the delay: cash goes below zero before the extra sales arrive." if c["lowest_cash"] < 0
               else "You can afford it even if sales take that long to improve, but it uses " + money(a["cash_after_12"] - c["cash_after_12"]) + " of cash compared with not hiring.")
    msg = (f"Hiring at {money(salary)} a year costs about **{money(hire_cost)} a month** with employer costs ({on['basis']}). "
           + (f"At your {margin['pct']:g}% gross margin, " if margin else "Assuming no extra delivery costs on new sales, ")
           + (f"the hire pays for itself once it adds **{money(breakeven_sales)} a month** in sales." if breakeven_sales else "")
           + "\n\n" + "\n".join(lines) + f"\n\n{verdict}"
           + ("\n\nYou didn't say how much extra sales you expect, so the hire scenarios use the break-even rise. Tell me your estimate and I'll rerun them." if assumed else ""))
    return {"status": "answered", "message": msg,
            "data": {"hire_cost_monthly": hire_cost, "breakeven_sales_monthly": breakeven_sales, "scenarios": {"no_hire": a, "hire": b, "hire_delayed": c},
                     "uplift_assumed": assumed, "employer_cost_basis": on["basis"]}}


# ── Agent 7: price change ─────────────────────────────────────────────────────────────────────────────────────────────

def price_change(data: dict, answers: dict, today: date, **_) -> dict:
    money = _money(data)
    pct = float(answers.get("pct") or 10)
    down = answers.get("direction", "down") == "down"
    margin = gross_margin(data)
    m = answers.get("margin_pct", margin["pct"] if margin else None)
    if m is None:
        return {"status": "needs_input", "message": f"To tell you what a {pct:g}% price {'cut' if down else 'rise'} does, I need your gross margin: what "
                                                    "you keep from each sale after the cost of delivering it. No catalogue item has a delivery cost yet.",
                "fields": [_number_field("margin_pct", "Gross margin %", "For example 40 if a £100 sale costs £60 to deliver")]}
    m = float(m)
    f = _figures(data, today)
    rev = f.get("revenue_monthly")
    if down:
        if m <= pct:
            msg = (f"No: at a {m:g}% gross margin, a {pct:g}% price cut means you lose money on every sale, however many more you make.")
            need = None
        else:
            need = round(pct / (m - pct) * 100, 1)
            msg = (f"A {pct:g}% price cut needs **{need:g}% more sales** just to keep the same gross profit (your gross margin is {m:g}%"
                   + (f", from {margin['basis']}" if margin and "margin_pct" not in answers else "") + ").")
    else:
        need = round(-pct / (m + pct) * 100, 1)
        msg = f"A {pct:g}% price rise keeps the same gross profit even if sales fall by up to **{abs(need):g}%** (gross margin {m:g}%)."
    if rev and need is not None:
        gp = rev * m / 100
        msg += f" On your current {money(rev)} a month, that keeps gross profit at about {money(gp)} a month."
    return {"status": "answered", "message": msg, "data": {"pct": pct, "margin_pct": m, "volume_change_needed_pct": need}}


# ── Agent 7: why cash falls while sales rise ──────────────────────────────────────────────────────────────────────────

def cash_vs_sales(data: dict, today: date, **_) -> dict:
    money = _money(data)
    invs = [i for i in (data.get("financials") or {}).get("invoices") or [] if isinstance(i, dict) and not i.get("archived")
            and bz.status_of(i) not in ("draft", "void", "voided", "cancelled")]
    if not invs:
        return {"status": "needs_input", "message": "There are no invoices on record, so I can't see sales or when they were paid. Record your invoices "
                                                    "(and expenses) and I'll show where the cash is going."}
    since = today - timedelta(days=92)

    def day(i):
        return bz.parse_day(i.get("issued_at") or i.get("issue_date") or i.get("date") or i.get("created_at"))
    recent = [i for i in invs if (day(i) or today) >= since]
    invoiced = sum(bz.invoice_total(i) for i in recent)
    collected = sum(bz.invoice_received(i) for i in recent)
    outstanding = sum(bz.invoice_outstanding(i) for i in invs)
    overdue = bz.overdue_invoices(data, today)
    overdue_amt = sum(bz.invoice_outstanding(i) for i in overdue)
    f = _figures(data, today)
    reasons = []
    if invoiced and collected < invoiced:
        reasons.append(f"you invoiced {money(invoiced)} in the last three months but collected only {money(collected)} of it")
    if overdue:
        reasons.append(f"{len(overdue)} invoice{'s are' if len(overdue) != 1 else ' is'} overdue, worth {money(overdue_amt)}")
    if outstanding:
        reasons.append(f"customers owe you {money(outstanding)} in total")
    if f.get("costs_monthly"):
        reasons.append(f"costs are running at {money(f['costs_monthly'])} a month")
    if not reasons:
        return {"status": "answered", "message": "From your records, invoices are being paid and nothing is outstanding, so the gap isn't in collections. "
                                                 "Check for costs not yet recorded."}
    msg = "Sales are counted when you invoice, cash only when you're paid. From your records: " + "; ".join(reasons) + "."
    if overdue:
        msg += " Chasing the overdue invoices is the quickest way to close the gap."
    return {"status": "answered", "message": msg,
            "data": {"invoiced_3m": round(invoiced, 2), "collected_3m": round(collected, 2), "outstanding": round(outstanding, 2), "overdue": len(overdue)},
            "actions": [{"label": "Chase overdue invoices", "kind": "explain", "prompt": "Remind customers whose invoices are overdue"}] if overdue else []}


# ── Agent 1: free idea assessment (the viability check), used before a business plan ─────────────────────────────────

async def idea_assessment(orch, business_id: str, answers: dict, **_) -> dict:
    from app.modules.agent import conductor
    args = {k: answers[k] for k in ("description", "where", "customer", "price", "cost", "monthly_sales") if answers.get(k) not in (None, "")}
    if not args.get("description"):
        return {"status": "needs_input", "message": "What's the business idea? A sentence or two is enough.",
                "fields": [{"key": "description", "label": "The idea", "type": "textarea", "required": True}]}
    got = await conductor._save_idea(orch, business_id, args)
    if not got.get("saved"):
        return {"status": "not_done", "message": "I couldn't save the idea to assess it."}
    score = got.get("score")
    need = got.get("still_needed") or []
    msg = f"Free idea check for {got.get('idea')}: " + (f"**{round(score)}/100** so far" if isinstance(score, (int, float)) else "no score yet")
    if got.get("viability"):
        msg += f" ({str(got['viability']).replace('_', ' ')})"
    msg += "." + (f" To make it reliable I still need {', '.join(need)}." if need else "")
    asks = {"who it's for": ("customer", "Who it's for", "text"), "the price": ("price", "Price", "number"),
            "the cost per sale": ("cost", "Cost per sale", "number"), "expected sales a month": ("monthly_sales", "Expected sales a month", "number")}
    fields = [{"key": asks[w][0], "label": asks[w][1], "type": asks[w][2]} for w in need if w in asks]
    # The free check is done either way; what's missing makes it more reliable, and the plan asks its own questions.
    return {"status": "answered", "message": msg, "data": {"score": score, "still_needed": need},
            "shared": {"description": got.get("idea")}, "fields": fields}


def survival_risk(data: dict, answers: dict, today: date, **_) -> dict:
    from app.modules.agent import survival
    return survival.assess(data, today, cash=answers.get("cash"))


from app.modules.agent import analysis  # noqa: E402  (it reads gross_margin above)

HANDLERS = {"survival_risk": survival_risk, "service_answer": service_answer, "record_gaps": record_gaps, "funding_need": funding_need, "health_check": health_check,
            "hire_comparison": hire_comparison, "price_change": price_change, "cash_vs_sales": cash_vs_sales,
            "client_loss": analysis.client_loss, "expansion_check": analysis.expansion_check, "risk_check": analysis.risk_register,
            "proposal_comparison": analysis.proposal_comparison, "funding_readiness": analysis.funding_readiness,
            "funding_readiness_raise": analysis.funding_readiness}
ASYNC_HANDLERS = {"enquiry_lookup": enquiry_lookup, "launch_checklist": launch_checklist, "idea_assessment": idea_assessment,
                  "rfq_opportunities": analysis.rfq_opportunities}


def is_insight(capability: str) -> bool:
    return capability in HANDLERS or capability in ASYNC_HANDLERS


async def run(capability: str, orch, business_id: str, data: dict, answers: dict, today: date, text: str = "") -> dict | None:
    if capability in HANDLERS:
        return HANDLERS[capability](data=data, answers=answers, today=today, text=text)
    return await ASYNC_HANDLERS[capability](orch=orch, business_id=business_id, data=data, answers=answers, today=today, text=text)
