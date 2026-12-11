"""The specialists' remaining PRD work, answered from the business's own records (agent audit 04).

Agent 7, Business Intelligence & Simulation:
    risk_register     "Where are our biggest business risks?"         every risk the records show, most serious first, each
                                                                       with its impact and what to do; what can't be judged is said
    client_loss       "What happens if we lose our biggest customer?" the sales, profit, cash and survival effect, and the
                                                                       steps that replace it
    expansion_check   "Does our cash position support expansion?"     how much can be spent on growth while every salary and
                                                                       bill in the next 13 weeks is still covered with a reserve
Agent 5, Sales, Procurement & Marketplace:
    proposal_comparison  "Compare the vendor proposals for our RFP and recommend the best three"
    rfq_opportunities    "Find RFQs we can respond to this week"

Same rules as insights.py: no model, so the answer is the same with or without an AI provider; nothing is sent, awarded or
changed; when the records can't support an answer it says what is missing and asks only for that ("needs_input").
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from app.modules.agent import business as bz
from app.modules.agent.documents import fmt_money

LIVE = ("draft", "void", "voided", "cancelled", "canceled")


def _money(data: dict):
    cur = bz.currency_of(data)
    return lambda v: fmt_money(v, cur)


def _field(key: str, label: str, hint: str = "") -> dict:
    return {"key": key, "label": label, "type": "number", "required": True, **({"hint": hint} if hint else {})}


def _figures(data: dict, today: date) -> dict:
    from app.modules.agent.insights import _figures as shared      # the shared figures, salaries included in the costs
    return shared(data, today)


def _day_words(iso: str) -> str:
    d = bz.parse_day(iso)
    return d.strftime("%d %b %Y") if d else str(iso)


def _num(v: Any) -> float | None:
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def _invoices(data: dict) -> list[dict]:
    return [i for i in (data.get("financials") or {}).get("invoices") or [] if isinstance(i, dict) and not i.get("archived")
            and bz.status_of(i) not in LIVE]


def _day(i: dict) -> date | None:
    return bz.parse_day(i.get("issued_at") or i.get("issue_date") or i.get("date") or i.get("created_at") or i.get("paid_at"))


def sales_by_customer(data: dict, today: date) -> tuple[dict[str, float], int]:
    """Invoiced sales per customer over the last 12 months (issued, not drafts), and the months they cover (1 to 12)."""
    since = today - timedelta(days=365)
    out: dict[str, float] = {}
    first: date | None = None
    for i in _invoices(data):
        d = _day(i)
        if d and (d < since or d > today):
            continue
        name = str(i.get("customer_name") or i.get("recipient") or "").strip()
        if not name:
            continue
        out[name] = round(out.get(name, 0.0) + bz.invoice_total(i), 2)
        if d and (first is None or d < first):
            first = d
    months = 12 if first is None else max(1, min(12, round((today - first).days / 30.4) or 1))
    return out, months


def _survival(data: dict, today: date, cash: float | None) -> dict | None:
    try:
        from app.modules.agent import survival
        got = survival.assess(data, today, cash=cash)
        return got if got.get("level") else None
    except Exception:      # noqa: BLE001 - every other part of the answer still stands
        return None


# ── Agent 7: what happens if we lose our biggest customer ─────────────────────────────────────────────────────────────

def client_loss(data: dict, answers: dict, today: date, **_) -> dict:
    money = _money(data)
    f = _figures(data, today)
    by, months = sales_by_customer(data, today)
    named = str(answers.get("customer_name") or "").strip()
    shares = {c["name"]: c["share"] for c in f.get("customers") or [] if c.get("name")}
    if f.get("revenue_monthly") and shares and (not named or named.lower() in {n.lower() for n in shares}):
        # The shared figures every specialist uses: money received a month, and each customer's share of what was paid in
        # the last 12 months (the health check and the dashboard say the same)
        who = next((n for n in shares if named and n.lower() == named.lower()), f.get("top_customer") or max(shares, key=shares.get))
        sales = round(float(f["revenue_monthly"]), 2)
        lost = round(sales * shares[who] / 100, 2)
        basis = "money received on your invoices, and each customer's share of it over the last 12 months"
    elif by:
        ranked = sorted(by.items(), key=lambda kv: kv[1], reverse=True)
        pick = next(((n, v) for n, v in ranked if named and n.lower() == named.lower()), ranked[0])
        who, total12 = pick
        lost = round(total12 / months, 2)
        sales = round(sum(by.values()) / months, 2)
        basis = f"your invoices over the last {months} month{'s' if months != 1 else ''}"
    else:
        lost, sales = _num(answers.get("customer_sales")), _num(answers.get("monthly_sales"))
        who = named or "your biggest customer"
        if lost is None or sales is None:
            names = [c.get("name") for c in (data.get("catalogue") or {}).get("customers") or [] if c.get("name")][:3]
            return {"status": "needs_input",
                    "message": "There are no invoices on record yet, so I can't see how much each customer buys"
                               + (f" ({', '.join(names)} {'is' if len(names) == 1 else 'are'} on record, with no sales)" if names else "")
                               + ". Tell me these and I'll show what losing your biggest customer would do to sales, profit and cash:",
                    "fields": [_field("customer_sales", "Your biggest customer's sales a month"), _field("monthly_sales", "All your sales a month"),
                               _field("monthly_costs", "Your monthly running costs"), _field("cash", "Cash in the bank now")]}
        basis = "the figures you gave me"
    costs = _num(answers.get("monthly_costs"))
    costs = costs if costs is not None else f.get("costs_monthly")
    cash = _num(answers.get("cash"))
    cash = cash if cash is not None else f.get("cash")
    from app.modules.agent.insights import gross_margin
    gm = gross_margin(data)
    m = gm["pct"] / 100 if gm else 1.0
    share = round(lost / sales * 100, 1) if sales else 100.0
    gp_lost = round(lost * m, 2)
    lines = [f"**{who}** brings in about **{money(lost)} a month**, {share:g}% of your sales ({basis})."]
    lines.append(f"Losing them cuts sales from {money(sales)} to **{money(sales - lost)} a month**"
                 + (f" and gross profit by about {money(gp_lost)} a month at your {gm['pct']:g}% margin" if gm else
                    ", and with no delivery costs on record all of it comes off your profit") + ".")
    data_out: dict[str, Any] = {"customer": who, "lost_monthly": lost, "share_pct": share, "sales_after": round(sales - lost, 2), "gross_profit_lost": gp_lost}
    level = "high" if share >= 40 else "medium" if share >= 20 else "low"
    if costs:
        before, after = sales * m - costs if gm else sales - costs, (sales - lost) * m - costs if gm else sales - lost - costs
        lines.append(f"After your running costs of {money(costs)} a month, you'd go from {money(before)} to **{money(after)} a month**.")
        data_out.update(monthly_result_before=round(before, 2), monthly_result_after=round(after, 2))
        if after < 0:
            level = "high"
            if cash is not None and cash > 0:
                runway = round(cash / -after, 1)
                lines.append(f"That's a loss, so your {money(cash)} of cash would last about **{runway:g} months** unless the sales are replaced.")
                data_out["runway_months"] = runway
                if runway < 6:
                    level = "critical" if runway < 3 else "high"
    else:
        lines.append("Your running costs aren't on record, so I can't say yet whether you'd still cover them; tell me your monthly costs and I'll add it.")
    owed = [i for i in _invoices(data) if str(i.get("customer_name") or "").strip().lower() == who.lower() and bz.invoice_outstanding(i) > 0]
    owed_amt = round(sum(bz.invoice_outstanding(i) for i in owed), 2)
    if owed and cash is not None:
        without = {**data, "financials": {**(data.get("financials") or {}),
                                          "invoices": [i for i in (data.get("financials") or {}).get("invoices") or [] if i not in owed]}}
        sv = _survival(without, today, cash)
        first = ((sv or {}).get("data") or {}).get("first_risk")
        if first:
            lines.append(f"They also owe you {money(owed_amt)}. If that isn't paid, {first['label'].lower()} on {_day_words(first['date'])} would be "
                         f"{money(first['short_by'])} short.")
            level = "critical" if level != "critical" and first["date"] <= (today + timedelta(days=30)).isoformat() else level
        else:
            lines.append(f"They also owe you {money(owed_amt)}; even if that isn't paid, salaries and bills in the next 13 weeks are still covered.")
    if shares and who in shares:
        rest = [s for n, s in shares.items() if n != who]
        avg = round(sales * (sum(rest) / len(rest)) / 100, 2) if rest else None
    else:
        others = [v for n, v in by.items() if n != who]
        avg = round(sum(others) / len(others) / months, 2) if others else None
    steps = []
    if owed:
        steps.append(f"Collect the {money(owed_amt)} they owe now, while the relationship is good.")
    if avg:
        need = max(1, -(-lost // avg)) if avg else None
        steps.append(f"Replace {money(lost)} a month: about {int(need)} new customer{'s' if need != 1 else ''} the size of your average other customer ({money(avg)} a month).")
    else:
        steps.append(f"Replace {money(lost)} a month of sales with new customers before relying on it.")
    if costs and data_out.get("monthly_result_after", 0) < 0:
        steps.append(f"Know which costs you'd cut first: {money(-data_out['monthly_result_after'])} a month keeps you level.")
    steps.append(f"Agree a longer contract or notice period with {who} so a loss can't happen overnight.")
    data_out["level"] = level
    return {"status": "answered", "message": "\n\n".join(lines) + "\n\nWhat to do:\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1)),
            "data": data_out, "level": level,
            "actions": [{"label": "Find new customers", "kind": "explain", "prompt": "Help me find more customers"}]}


# ── Agent 7: does our cash position support expansion ─────────────────────────────────────────────────────────────────

def expansion_check(data: dict, answers: dict, today: date, **_) -> dict:
    money = _money(data)
    f = _figures(data, today)
    cash = _num(answers.get("cash"))
    cash = cash if cash is not None else f.get("cash")
    costs = _num(answers.get("monthly_costs"))
    costs = costs if costs is not None else f.get("costs_monthly")
    sales = _num(answers.get("monthly_sales"))
    sales = sales if sales is not None else f.get("revenue_monthly")
    sv = _survival(data, today, cash) if cash is not None else None
    payroll = float(f.get("payroll_monthly") or 0.0) if answers.get("monthly_costs") is None else 0.0
    monthly_out = costs or 0.0      # the shared figure already includes salaries
    missing = []
    if cash is None:
        missing.append(_field("cash", "Cash in the bank now"))
    if not monthly_out:
        missing.append(_field("monthly_costs", "Your monthly running costs (including salaries)"))
    if sales is None and not missing:
        sales = 0.0
    if missing:
        return {"status": "needs_input",
                "message": "To judge whether your cash supports expansion I need to know what you hold and what you must keep paying. "
                           "These aren't on record yet:", "fields": missing + ([_field("monthly_sales", "Your monthly sales now")] if sales is None else [])}
    cash = float(cash)
    reserve = round(3 * monthly_out, 2)
    low = cash
    covered = True
    if sv and sv.get("data"):
        cases = (sv["data"].get("cases") or {})
        lows = [c.get("lowest_cash") for c in cases.values() if isinstance(c, dict) and c.get("lowest_cash") is not None]
        low = min(lows) if lows else cash
        covered = sv.get("level") in ("low", "medium")
    net = (sales or 0) - monthly_out
    headroom = round(max(0.0, min(cash, low) - reserve), 2)
    spend = _num(answers.get("amount")) or _num(answers.get("one_off_costs"))
    extra = _num(answers.get("extra_monthly_costs")) or 0.0
    lines = [f"**Cash now:** {money(cash)} ({f['sources'].get('cash', 'what you told me')})." if f.get("sources", {}).get("cash") or answers.get("cash") is None
             else f"**Cash now:** {money(cash)} (what you told me).",
             f"**Going out each month:** {money(monthly_out)}" + (f", including salaries of {money(payroll)}" if payroll else "")
             + (f"; sales bring in {money(sales)}, so you're {'adding' if net >= 0 else 'using'} {money(abs(net))} a month." if sales is not None else "."),
             f"**Reserve to keep:** three months of outgoings, {money(reserve)}."]
    if sv and sv.get("data"):
        lines.append(f"**Next 13 weeks:** at the lowest point, if customers pay late or the largest invoice slips, cash falls to {money(low)}.")
    if not covered:
        verdict = ("**No, not yet.** Your cash doesn't cover what's already committed in the next 13 weeks, so any expansion spending now "
                   "would deepen a shortfall. Fix that first (ask me “can we make payroll?” for the steps).")
        level = "no"
    elif headroom <= 0:
        months_to = (reserve - min(cash, low)) / net if net > 0 else None
        verdict = (f"**Not yet.** After keeping a {money(reserve)} reserve there's no spare cash for expansion. "
                   + (f"You're adding {money(net)} a month, so at this rate you'd have the reserve in about {max(1, round(months_to))} month(s)."
                      if months_to is not None and months_to <= 24 else
                      f"You're only adding {money(net)} a month, so building the reserve from profit would take years: expansion would need "
                      "higher profit first, or outside funding (Agent 6 can work out how much)." if net > 0 else
                      "You're using cash each month, so expansion would need outside funding (Agent 6 can work out how much)."))
        level = "no"
    else:
        verdict = f"**Yes, up to about {money(headroom)}.** That can go on expansion while every salary and bill is covered and the reserve stays in place."
        level = "yes"
        if spend:
            if spend + extra * 3 <= headroom:
                verdict = (f"**Yes.** {money(spend)}" + (f" plus {money(extra)} a month in new costs" if extra else "")
                           + f" fits within the {money(headroom)} you can spare, keeping the reserve.")
            else:
                verdict = (f"**Not all of it.** {money(spend)}" + (f" plus {money(extra)} a month" if extra else "")
                           + f" is more than the {money(headroom)} you can spare; the rest would need funding or a smaller first step.")
                level = "partly"
    tail = ("" if spend else "\n\nTell me what the expansion would cost (one-off and per month) and what extra sales you expect, and I'll model it "
                             "month by month.")
    return {"status": "answered", "message": "\n".join(f"- {x}" for x in lines) + f"\n\n{verdict}" + tail,
            "data": {"verdict": level, "headroom": headroom, "reserve": reserve, "cash": cash, "monthly_out": round(monthly_out, 2),
                     "lowest_13_weeks": round(low, 2)},
            "actions": [{"label": "Model the expansion", "kind": "explain", "prompt": "Model an expansion scenario"}]}


# ── Agent 7: where are our biggest risks ──────────────────────────────────────────────────────────────────────────────

_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def risk_register(data: dict, answers: dict | None = None, today: date | None = None, **_) -> dict:
    """Every business risk the records show, most serious first: what it is, its impact, what to do."""
    from app.modules.agent.insights import gross_margin
    answers = answers or {}
    today = today or date.today()
    money = _money(data)
    f = _figures(data, today)
    risks: list[dict] = []
    unknown: list[str] = []

    def add(level, title, impact, action, key):
        risks.append({"key": key, "level": level, "title": title, "impact": impact, "action": action})
    cash = f.get("cash")
    sv = _survival(data, today, cash) if cash is not None else None
    if sv and sv["level"] in ("critical", "high", "medium") and (sv.get("data") or {}).get("money_out"):
        first = sv["data"].get("first_risk")
        recs = sv["data"].get("recommendations") or []
        add(sv["level"], "Cash to pay salaries and bills",
            (f"{first['label']} on {first['date']} could be {money(first['short_by'])} short ({sv['data'].get('case')})" if first
             else "your cushion is less than one payroll if a payment slips"),
            (recs[0]["text"] if recs else "Chase invoices as they fall due and hold back new commitments."), "survival")
    elif cash is None:
        unknown.append("cash in the bank (record payments in and out, or tell me your balance)")
    by, months = sales_by_customer(data, today)
    total = sum(by.values())
    if by and total:
        who, v = max(by.items(), key=lambda kv: kv[1])
        share, monthly = round(v / total * 100, 1), v / months
        if f.get("top_share") is not None and f.get("top_customer"):      # the shared figure: share of money received
            who, share = f["top_customer"], float(f["top_share"])
            monthly = (f.get("revenue_monthly") or 0) * share / 100 or monthly
        if len(by) == 1 or share >= 40:
            add("high", "Relying on one customer", f"{who} is {share:g}% of your sales ({money(monthly)} a month); losing them takes that with them",
                "Win new customers and agree a notice period with them (ask me “what if we lose our biggest customer?”).", "concentration")
        elif share >= 25:
            add("medium", "A large customer", f"{who} is {share:g}% of your sales", "Grow other customers so no one is over a quarter of sales.", "concentration")
    else:
        unknown.append("sales by customer (no invoices issued in the last 12 months)")
    overdue = bz.overdue_invoices(data, today) if _invoices(data) else []
    if overdue:
        owed = round(sum(bz.invoice_outstanding(i) for i in overdue), 2)
        rev = f.get("revenue_monthly") or 0
        add("high" if rev and owed > rev * 0.5 else "medium", "Late payments", f"{len(overdue)} overdue invoice{'s' if len(overdue) != 1 else ''} worth {money(owed)}",
            "Send reminders now (I can draft them for your approval).", "late_payment")
    rev, costs, runway = f.get("revenue_monthly"), f.get("costs_monthly"), f.get("runway_months")
    if rev is not None and costs:
        if rev < costs:
            add("high", "Losing money each month", f"costs of {money(costs)} against sales of {money(rev)}: {money(costs - rev)} a month",
                "Find the costs to cut or the price and volume to fix it (ask me “can we reduce prices?” or for a health check).", "loss")
    elif not costs:
        unknown.append("running costs (no expenses recorded in the last three months)")
    if cash is not None and cash < 0:
        add("high", "Cash overdrawn", f"your records show {money(-cash)} more paid out than received",
            "Record any money received that's missing, or arrange funds now; if the records are right, the account is overdrawn.", "runway")
    elif cash is not None and costs and runway is not None and runway < 6:
        add("high" if runway < 3 else "medium", "Little cash in reserve", f"{money(cash)} covers about {runway:g} months of costs",
            "Build a reserve of three to six months, or line up an overdraft before you need it.", "runway")
    gm = gross_margin(data)
    if gm and gm["pct"] < 25:
        add("medium", "Thin margins", f"{gm['pct']:g}% average gross margin ({gm['basis']})", "Review prices and delivery costs of your main items.", "margin")
    if by and len(by) < 3:
        add("medium", "Few customers", f"only {len(by)} customer{'s' if len(by) != 1 else ''} bought in the last 12 months", "Build a steady flow of new enquiries.", "few_customers")
    size = str((data.get("workspace_profile") or {}).get("company_size") or "").lower()
    if size in ("solo", "1", "just me"):
        add("medium", "The business depends on you", "if you can't work, nothing gets delivered or invoiced",
            "Write down how the main work is done and line up cover.", "key_person")
    # What the owner said in the free risk check fills what the records can't show (never overriding the records)
    said = (((data.get("quick_check_answers") or {}).get("business_risks") or {}).get("answers")) or {}
    keys = {r["key"] for r in risks}
    if "concentration" not in keys and said.get("top_share") == "over_50":
        add("high", "Relying on one customer", "you told me over half your income comes from one customer", "Win new customers and agree a notice period.", "concentration")
    if "runway" not in keys and said.get("runway") == "under_3":
        add("high", "Little cash in reserve", "you told me your cash lasts under three months", "Build a reserve or line up an overdraft before you need it.", "runway")
    if "late_payment" not in keys and said.get("paid_on_time") in ("often_late", "sometimes_late"):
        add("medium", "Late payments", "you told me customers often pay late", "Agree shorter terms and chase from day one.", "late_payment")
    if "key_person" not in keys and said.get("key_person") == "stops":
        add("medium", "The business depends on you", "you told me the business stops without you", "Write down how the main work is done and line up cover.", "key_person")
    risks.sort(key=lambda r: _RANK[r["level"]])
    word = {"critical": "Critical", "high": "High", "medium": "Medium", "low": "Low"}
    if not risks:
        head = "From your records I can't see a significant risk right now."
    else:
        head = (f"Your records show **{len(risks)} risk{'s' if len(risks) != 1 else ''}** to the business"
                + (", most serious first:" if len(risks) > 1 else ":"))
    lines = [f"{i}. **{r['title']}** ({word[r['level']].lower()} risk): {r['impact'][:1].upper() + r['impact'][1:]}.\n   *What to do:* {r['action']}"
             for i, r in enumerate(risks, 1)]
    tail = ("\n\nNot assessed, because it isn't on record: " + "; ".join(unknown) + ".") if unknown else ""
    offer = {"concentration": "show you what losing that customer would mean and how to replace them",
             "late_payment": "draft the payment reminders for your approval", "survival": "show you the steps to cover what's due",
             "loss": "find the costs to cut and the price that fixes it", "runway": "work out how much reserve you need and how to build it",
             "margin": "review your prices and delivery costs", "few_customers": "help you find more customers",
             "key_person": "help you write down how the main work is done"}
    if risks and risks[0]["key"] in offer:
        tail += f"\n\nShall I start with the first? I can {offer[risks[0]['key']]}."
    status = "answered" if risks or not unknown else "needs_input"
    message = head + ("\n\n" + "\n".join(lines) if lines else "") + tail
    if status == "needs_input":
        message = ("I can't judge your risks yet: " + "; ".join(unknown) + " aren't on record, and I won't guess. Record your invoices and expenses, "
                   "or answer the four questions in the free risk check, and I'll rank them.")
    return {"status": status, "message": message, "data": {"risks": risks, "not_assessed": unknown},
            "level": risks[0]["level"] if risks else "low"}


# ── Agent 5: compare vendor proposals against an RFP ──────────────────────────────────────────────────────────────────

_WORDS = re.compile(r"[a-z0-9]+")
_STOP = {"the", "a", "an", "and", "of", "for", "to", "our", "we", "rfp", "rfq", "request", "proposal", "proposals", "vendor", "vendors", "supplier",
         "suppliers", "against", "submitted", "compare", "recommend", "best", "three", "top", "with", "in", "on", "by", "is", "be", "must", "will"}


def _words(text: str) -> set[str]:
    return {w for w in _WORDS.findall(str(text or "").lower()) if w not in _STOP and len(w) > 2}


def _proposal_text(p: dict) -> str:
    parts = [p.get("title"), p.get("summary")]
    for s in p.get("sections") or []:
        if isinstance(s, dict):
            parts += [s.get(k) for k in ("title", "heading", "content", "text", "body")]
    for r in p.get("requirement_responses") or []:
        if isinstance(r, dict):
            parts += [r.get("response"), r.get("answer")]
    return " ".join(str(x) for x in parts if x)


_PRICE = re.compile(r"(£|\$|€|₦|GBP\s?|USD\s?|EUR\s?|NGN\s?)\s?(\d[\d,]*(?:\.\d{1,2})?)\s*(k)?\b", re.I)
_WEEKS = re.compile(r"\b(\d{1,3})\s*(weeks?|days?|months?)\b", re.I)


def _price_of(p: dict) -> tuple[float, str] | None:
    for key in ("amount", "price", "total", "total_amount", "quoted_price"):
        v = _num(p.get(key))
        if v:
            return v, str(p.get("currency") or "").upper()
    m = _PRICE.search(_proposal_text(p))
    if not m:
        return None
    value = float(m.group(2).replace(",", "")) * (1000 if m.group(3) else 1)
    return value, {"£": "GBP", "$": "USD", "€": "EUR", "₦": "NGN"}.get(m.group(1).strip(), m.group(1).strip().upper())


def _timeline_days(p: dict) -> int | None:
    m = _WEEKS.search(_proposal_text(p))
    if not m:
        return None
    n, unit = int(m.group(1)), m.group(2).lower()
    return n * (7 if unit.startswith("week") else 30 if unit.startswith("month") else 1)


def _covers(requirement: str, p: dict) -> bool:
    """A requirement is covered when the proposal answers it: a non-empty response tied to it, or its key words in the proposal."""
    want = _words(requirement)
    for r in p.get("requirement_responses") or []:
        if not isinstance(r, dict) or not str(r.get("response") or r.get("answer") or "").strip():
            continue
        asked = _words(str(r.get("requirement") or r.get("text") or ""))
        if asked and want and len(asked & want) >= min(2, len(want)):
            return not re.fullmatch(r"\s*(?:no|n/?a|none|not (?:included|offered|available))\.?\s*", str(r.get("response") or r.get("answer")), re.I)
    have = _words(_proposal_text(p))
    return bool(want) and len(want & have) >= max(1, round(len(want) * 0.6))


def proposal_comparison(data: dict, answers: dict, today: date, text: str = "", **_) -> dict:
    from app.modules.proposals.evaluation import INACTIVE, weighted_score
    money = _money(data)
    requests = [r for r in data.get("proposal_requests") or [] if isinstance(r, dict) and r.get("sourcing_kind") != "RFQ"]
    if not requests:
        return {"status": "not_done", "message": "There's no request for proposals (RFP) on record yet, so there are no vendor proposals to compare. "
                                                 "I can draft one for you to publish.",
                "actions": [{"label": "Draft an RFP", "kind": "explain", "prompt": "Draft an RFP"}]}
    want = _words(text)
    scored = sorted(requests, key=lambda r: (len(want & _words(f"{r.get('title')} {r.get('description')}")), str(r.get("created_at") or "")), reverse=True)
    req = scored[0]
    if want and not (want & _words(f"{req.get('title')} {req.get('description')}")) and len(requests) > 1:
        return {"status": "needs_input", "message": "Which request are the proposals for? On record: " + "; ".join(str(r.get("title")) for r in requests[:6]) + "."}
    props = [p for p in data.get("proposal_inbox") or [] if isinstance(p, dict) and p.get("request_id") == req.get("id") and p.get("status") not in INACTIVE]
    title = str(req.get("title") or "your request")
    if not props:
        return {"status": "not_done", "message": f"No proposals have been submitted against **{title}** yet, so there's nothing to compare.",
                "data": {"request_id": req.get("id"), "proposals": 0}}
    criteria = [{"text": str(x.get("text") or ""), "weight": int(x.get("weight") or 1), "mandatory": bool(x.get("mandatory"))}
                for x in req.get("requirements") or [] if isinstance(x, dict) and str(x.get("text") or "").strip()]
    confirmed = ((data.get("proposal_evaluations") or {}).get(req.get("id")) or {}).get("confirmed") or {}
    rows = []
    for p in props:
        hits = [(c, _covers(c["text"], p)) for c in criteria]
        weight = sum(c["weight"] for c in criteria) or 1
        coverage = round(sum(c["weight"] for c, ok in hits if ok) / weight * 100) if criteria else None
        missing_mandatory = [c["text"] for c, ok in hits if c["mandatory"] and not ok]
        your_score = weighted_score(criteria, confirmed.get(p["id"], {})) if confirmed.get(p.get("id")) else None
        price = _price_of(p)
        rows.append({"id": p.get("id"), "supplier": p.get("proposer_name") or p.get("title") or "Supplier", "coverage": coverage,
                     "missing_mandatory": missing_mandatory, "price": price[0] if price else None, "currency": price[1] if price else "",
                     "timeline_days": _timeline_days(p), "your_score": your_score})
    currencies = {r["currency"] for r in rows if r["price"] is not None}
    comparable = len(currencies) <= 1
    lowest = min((r["price"] for r in rows if r["price"] is not None), default=None)

    def rank(r):
        return (bool(r["missing_mandatory"]), -(r["your_score"] if r["your_score"] is not None else -1), -(r["coverage"] or 0),
                r["price"] if (r["price"] is not None and comparable) else float("inf"), r["timeline_days"] or 9999)
    rows.sort(key=rank)
    top = [r for r in rows if not r["missing_mandatory"]][:3]

    def cell_price(r):
        return "not stated" if r["price"] is None else (money(r["price"]) if r["currency"] in ("", bz.currency_of(data)) else f"{r['currency']} {r['price']:,.2f}")
    table = ["| Supplier | Requirements covered | Mandatory gaps | Price | Timeline |", "|---|---|---|---|---|"]
    for r in rows:
        table.append(f"| {r['supplier']} | {('%d%%' % r['coverage']) if r['coverage'] is not None else 'no criteria set'}"
                     + (f" (your score {r['your_score']:g})" if r["your_score"] is not None else "")
                     + f" | {', '.join(r['missing_mandatory']) if r['missing_mandatory'] else 'none'} | {cell_price(r)} | "
                     + (f"{r['timeline_days']} days" if r["timeline_days"] else "not stated") + " |")
    why = []
    for i, r in enumerate(top, 1):
        reasons = []
        if r["coverage"] is not None:
            reasons.append(f"covers {r['coverage']}% of your requirements")
        if r["price"] is not None and comparable and lowest is not None:
            reasons.append("the lowest price" if r["price"] == lowest else f"{cell_price(r)}, {money(r['price'] - lowest)} above the lowest")
        if r["timeline_days"]:
            reasons.append(f"delivery in {r['timeline_days']} days")
        why.append(f"{i}. **{r['supplier']}**: " + ", ".join(reasons) + ".")
    out_of = [r for r in rows if r["missing_mandatory"]]
    msg = (f"I compared the {len(rows)} proposal{'s' if len(rows) != 1 else ''} submitted against **{title}** on your "
           f"{len(criteria)} requirement{'s' if len(criteria) != 1 else ''}, price and timeline.\n\n" + "\n".join(table)
           + ("\n\n**Recommended shortlist:**\n" + "\n".join(why) if top else "\n\nNone of them meets every mandatory requirement, so I can't recommend one yet.")
           + (f"\n\nLeft out: {', '.join(r['supplier'] for r in out_of)}, for missing a mandatory requirement." if out_of and top else "")
           + ("" if comparable else "\n\nThe prices are in different currencies, so I haven't ranked on price.")
           + "\n\nRequirements are checked against what each proposal says, not scored for quality: confirm your scores in Procurement "
             "Evaluations before deciding. Nothing has been sent or awarded.")
    return {"status": "answered", "message": msg,
            "data": {"request_id": req.get("id"), "compared": len(rows), "shortlist": [r["supplier"] for r in top], "rows": rows},
            "actions": [{"label": "Open Evaluations", "to": "/operations?tab=Procurement&sub=Evaluations"}]}


# ── Agent 5: RFQs we can respond to ───────────────────────────────────────────────────────────────────────────────────

async def rfq_opportunities(orch, business_id: str, data: dict, answers: dict, today: date, text: str = "", **_) -> dict:
    from app.modules.agent import rfq as rfqs
    visible = await orch.visible_data(business_id)
    week = bool(re.search(r"\bthis week\b|\b(?:next )?7 days\b|\bby (?:friday|the weekend)\b", text or "", re.I))
    end = today + timedelta(days=7)
    rows = [r for r in (visible.get("financials") or {}).get("rfq_requests") or [] if isinstance(r, dict) and rfqs.status_of(r) == "pending"]

    def due(r):
        return bz.parse_day(r.get("needed_by"))
    fits = [r for r in rows if not week or due(r) is None or today <= due(r) <= end]
    fits.sort(key=lambda r: (due(r) or date.max))
    lines = []
    for r in fits[:8]:
        items = ", ".join(f"{i['quantity']} x {i['name']}" for i in rfqs.items_of(r)) or "details in the request"
        who = r.get("customer_company") or r.get("customer_name") or "A buyer"
        lines.append(f"- **{who}**: {items}" + (f", needed by {due(r).strftime('%d %b')}" if due(r) else "") + (f" (from your listing {r['listing']})" if r.get("listing") else ""))
    tenders: list[dict] = []
    tender_note = ""
    try:
        from app.modules.tenders import service as tender_service
        profile = visible.get("workspace_profile") or {}
        query = " ".join(str(profile.get(k) or "") for k in ("industry", "services") if profile.get(k))[:120]
        got = await tender_service.search(query, "open", limit=5, deadline_from=today.isoformat() if week else None,
                                          deadline_to=end.isoformat() if week else None)
        tenders = got.get("items") or []
    except Exception:      # noqa: BLE001 - the tender index is a separate service; the RFQs above stand on their own
        tender_note = "\n\nPublic tenders couldn't be searched just now, so only the requests sent to you are listed."
    for t in tenders[:5]:
        lines.append(f"- Public tender: **{t.get('title')}**" + (f" ({t.get('buyer')})" if t.get("buyer") else ""))
    span = "due this week (or with no deadline)" if week else "open"
    if not lines:
        return {"status": "answered", "message": f"There are no requests for a quotation {span} waiting for you right now."
                + tender_note + " Keep your Marketplace listing up to date so buyers can send you requests.",
                "data": {"rfqs": 0, "tenders": 0}, "actions": [{"label": "Open the Marketplace", "to": "/marketplace"}]}
    locked = any(str(r.get("customer_name") or "").startswith("Locked") or r.get("locked") for r in fits)
    msg = (f"{len(fits)} request{'s' if len(fits) != 1 else ''} for a quotation {span}" + (f" and {len(tenders)} public tender{'s' if len(tenders) != 1 else ''}" if tenders else "")
           + ":\n\n" + "\n".join(lines) + tender_note
           + ("\n\nSome buyer details are hidden on your plan; unlock RFQs to reply." if locked else "")
           + ("\n\nI can prepare a quotation for any of these from your catalogue; it waits for your approval before anything is sent." if fits else ""))
    actions = [{"label": f"Quote for {(r.get('customer_company') or r.get('customer_name') or 'this buyer')[:28]}", "kind": "explain",
                "prompt": f"Prepare a quotation for the request from {r.get('customer_company') or r.get('customer_name')}"} for r in fits[:2]]
    return {"status": "answered", "message": msg, "data": {"rfqs": len(fits), "tenders": len(tenders)},
            "actions": actions + [{"label": "Open RFQs", "to": "/marketplace?tab=rfqs"}]}


# ── Agent 6: funding readiness, with use of funds and an investor summary from the records ────────────────────────────

def funding_readiness(data: dict, answers: dict, today: date, **_) -> dict:
    """The free funding readiness check (first_value, the same one the Funding page runs), with what the records add: how
    much the business itself needs (Agent 7's figures) against the amount asked for, and the key figures an investor asks."""
    from app.modules.agent import first_value, goals
    from app.modules.agent.insights import funding_need, gross_margin
    money = _money(data)
    amount = _num(answers.get("amount"))
    saved = (((data.get("quick_check_answers") or {}).get("need_funding") or {}).get("answers")) or {}
    given = {**first_value.known_answers("need_funding", data), **saved, **({"amount": amount} if amount else {})}
    result = first_value.assess("need_funding", given, data) or {}
    score = result.get("score")
    head = (f"Funding readiness for raising {money(amount)}" if amount else "Funding readiness") + \
        (f": **{score}/100**." if isinstance(score, (int, float)) else ".")
    strengths = [s for s in result.get("strengths") or [] if s][:4]
    gaps = [b.get("label") for b in result.get("blockers") or [] if b.get("label")][:6]
    lines = [head]
    if strengths:
        lines.append("In place: " + "; ".join(strengths) + ".")
    if gaps:
        lines.append("What a funder will ask about that isn't ready yet:\n" + "\n".join(f"- {g}" for g in gaps))
    need = funding_need(data, {}, today)
    f = _figures(data, today)
    if need.get("status") == "answered" and amount:
        n = need["data"]["need"]
        lines.append(f"**Use of funds:** on your records the business needs about {money(n)} to run the next 12 months safely, so "
                     + (f"{money(amount - n)} of the {money(amount)} would be for growth. Break that into amounts (people, equipment, "
                        "marketing) and when each is spent." if amount > n else f"{money(amount)} wouldn't cover it; raise at least {money(n)}."))
    summary = []
    if f.get("revenue_monthly"):
        summary.append(f"sales received {money(f['revenue_monthly'])} a month")
    gm = gross_margin(data)
    if gm:
        summary.append(f"gross margin {gm['pct']:g}%")
    if f.get("revenue_monthly") is not None and f.get("costs_monthly"):
        net = f["revenue_monthly"] - f["costs_monthly"]
        summary.append(f"{'profit' if net >= 0 else 'loss'} of {money(abs(net))} a month after costs (salaries included)")
    if f.get("cash") is not None:
        summary.append(f"cash {money(f['cash'])}")
    by, _months = sales_by_customer(data, today)
    if by:
        top, v = max(by.items(), key=lambda kv: kv[1])
        summary.append(f"{len(by)} customers in 12 months, the largest ({top}) {round(v / sum(by.values()) * 100):g}% of sales")
    if summary:
        lines.append("**Investor summary from your records:** " + "; ".join(summary) + ".")
    asks = [q for q in (goals._BY_KEY.get("need_funding") or {}).get("questions") or [] if isinstance(q, dict) and q.get("key") in ("use", "timing", "route")
            and not given.get(q["key"])]
    if asks:
        lines.append("To finish the check, tell me: " + "; ".join(str(q.get("label") or q["key"]).rstrip("?").lower() for q in asks) + ".")
    return {"status": "answered", "message": "\n\n".join(lines),
            "data": {"score": score, "gaps": gaps, "amount": amount, "business_needs": (need.get("data") or {}).get("need")},
            "shared": {"funding_amount": amount},
            "actions": [{"label": "Open my funding case", "to": "/funding"}]}
