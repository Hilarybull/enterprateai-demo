"""Survival risk early warning (survival.py, docs/agent-audit/03-survival-risk.md): money owed arriving after salaries and bills
fall due is found in advance, sized, explained and answered with concrete steps. Figures are calculated by hand below.

The business on 1 Oct 2026 (the test clock):
  two staff on £2,500 a month each, UK: employer NI 15% x (2,500 - 416.67) = 312.50, pension 3% x (2,500 - 520) = 59.40,
      so 2,871.90 each, 5,743.80 per payday (31 Oct, 30 Nov, 31 Dec)
  BrightTech paid its July invoice 20 days late (due 31 Jul, paid 20 Aug): its usual lateness, and the business average
  Greenfield owes 9,000 due 20 Oct: no history, so the business average applies, expected 9 Nov (after the October payday)
  BrightTech owes 6,000 due 1 Dec: expected 21 Dec
"""
from datetime import date

from app.modules.agent import planner, survival
from test_agent import OWNER, run
from test_goal_onboarding import world  # noqa: F401  (the fixture)

TODAY = date(2026, 10, 1)
STAFF = [{"id": "e1", "name": "Ann", "salary_amount": 2500, "salary_frequency": "monthly"},
         {"id": "e2", "name": "Bo", "salary_amount": 2500, "salary_frequency": "monthly"}]


def business(greenfield_history_days=None):
    invoices = [
        {"id": "i1", "reference": "INV-1", "customer_name": "BrightTech Ltd", "total_amount": 12000, "status": "paid",
         "issued_at": "2026-07-01", "due_date": "2026-07-31", "paid_at": "2026-08-20"},
        {"id": "i2", "reference": "INV-2", "customer_name": "Greenfield Cleaning", "total_amount": 9000, "status": "sent",
         "issued_at": "2026-09-20", "due_date": "2026-10-20"},
        {"id": "i4", "reference": "INV-4", "customer_name": "BrightTech Ltd", "total_amount": 6000, "status": "sent",
         "issued_at": "2026-11-01", "due_date": "2026-12-01"},
    ]
    if greenfield_history_days is not None:      # Greenfield has paid before, this many days after its due date
        invoices.append({"id": "i0", "reference": "INV-0", "customer_name": "Greenfield Cleaning", "total_amount": 1000, "status": "paid",
                         "issued_at": "2026-06-01", "due_date": "2026-07-01", "paid_at": f"2026-07-{1 + greenfield_history_days:02d}"})
    return {"settings": {"currency": "GBP"}, "workspace_profile": {"company_name": "Apex"},
            "catalogue": {"customers": [{"id": "c1", "name": "BrightTech Ltd"}, {"id": "c2", "name": "Greenfield Cleaning"}], "employees": STAFF},
            "financials": {"invoices": invoices, "expenses": []}}


def test_a_late_payment_that_lands_after_payday_is_flagged_critical_a_month_ahead():
    got = survival.assess(business(), TODAY, cash=4000)
    d = got["data"]
    assert got["level"] == "critical" and d["case"] == "if payments arrive when they usually do"
    first = d["first_risk"]
    assert (first["kind"], first["date"], first["amount"], first["short_by"]) == ("salaries", "2026-10-31", 5743.8, 1743.8)
    assert d["gap"] == 1743.8
    expected_in = {x["customer"]: x["date"] for x in d["money_in"]}
    assert expected_in == {"Greenfield Cleaning": "2026-11-09", "BrightTech Ltd": "2026-12-21"}
    assert d["cases"]["expected"]["closing_cash"] == 1768.6        # 4,000 + 9,000 + 6,000 - 3 x 5,743.80
    assert "Salaries for 2 people of £5,743.80 due on 31 Oct 2026" in got["message"] and "expected on 09 Nov, after it" in got["message"]


def test_the_steps_are_concrete_and_sized_against_the_gap():
    recs = {r["kind"]: r for r in survival.assess(business(), TODAY, cash=4000)["data"]["recommendations"]}
    assert recs["chase"]["covers"] == 9000.0 and "Greenfield Cleaning £9,000.00 (due 20 Oct)" in recs["chase"]["text"]
    assert recs["early_payment"]["covers"] == 5880.0 and "£120.00" in recs["early_payment"]["text"]     # 2% of BrightTech's 6,000
    assert recs["bridge"]["covers"] == 1743.8
    assert "late wages can breach employment contracts" in recs["payroll"]["text"]


def test_survival_alert_email_uses_readable_plain_text_and_html_lists():
    text = "Survival risk: **Critical**. **Salaries** are £1,000 short.\n\nWhat to do, in order:\n1. **Chase invoices** now.\n2. Ask suppliers to wait."
    plain, rendered = survival._survival_email_bodies(text)
    assert "**" not in plain and "\n\n1. Chase" in plain and "\n\n2. Ask" in plain
    assert "<ol>" in rendered and "<li><strong>Chase invoices</strong> now.</li>" in rendered and "<li>Ask suppliers to wait.</li>" in rendered
    safe_html = survival._survival_email_html("<script>")
    assert "&lt;script&gt;" in safe_html and "<script>" not in safe_html


def test_a_customer_who_pays_on_time_is_safe_until_payment_slips():
    got = survival.assess(business(greenfield_history_days=0), TODAY, cash=4000)
    d = got["data"]
    assert d["money_in"][0]["date"] == "2026-10-20"                 # Greenfield's own record: on time
    assert d["cases"]["expected"]["shortfalls"] == 0
    assert got["level"] == "high" and d["case"] == "if invoices are paid 30 days late" and d["first_risk"]["date"] == "2026-10-31"


def test_no_risk_when_cash_covers_everything_and_a_thin_cushion_is_watch():
    assert survival.assess(business(greenfield_history_days=0), TODAY, cash=40000)["level"] == "low"
    thin = survival.assess(business(greenfield_history_days=0), TODAY, cash=12000)
    assert thin["level"] == "medium"


def test_unknown_cash_is_asked_and_nothing_committed_is_low():
    b = business()
    b["financials"]["invoices"] = [i for i in b["financials"]["invoices"] if i["status"] != "paid"]
    assert survival.assess(b, TODAY)["status"] == "needs_input"
    empty = {"settings": {"currency": "GBP"}, "catalogue": {}, "financials": {"invoices": [], "expenses": []}}
    assert survival.assess(empty, TODAY, cash=500)["level"] == "low"


def test_a_supplier_bill_due_before_the_money_arrives_is_counted_and_movable():
    b = business()
    b["financials"]["expenses"].append({"id": "x9", "reference": "BILL-9", "vendor_name": "Print Co", "amount": 2000, "total_amount": 2000,
                                        "status": "pending", "date": "2026-09-25", "due_date": "2026-10-25"})
    got = survival.assess(b, TODAY, cash=4000)
    recs = {r["kind"]: r for r in got["data"]["recommendations"]}
    assert got["data"]["first_risk"]["short_by"] == 3743.8         # the bill on 25 Oct leaves 2,000 before payday
    assert recs["defer_bills"]["covers"] == 2000.0 and "Print Co" in recs["defer_bills"]["text"]


def test_the_question_reaches_agent_7_in_any_wording():
    for text in ("Can we make payroll this month?", "If Greenfield's invoice is paid late, can we still pay salaries?",
                 "Are we going to run out of cash?", "Is there a cash flow risk coming?"):
        p = planner.plan(text, TODAY)
        assert [t.capability for t in p.tasks] == ["survival_risk"] and p.tasks[0].specialist == "intelligence", text


def _seed(env, cash_equipment=8000):
    d = env.businesses["A"]["data"]
    b = business()
    d["catalogue"]["employees"] = STAFF
    d["catalogue"]["customers"].append({"id": "c2", "name": "Greenfield Cleaning"})
    d["financials"]["invoices"] = b["financials"]["invoices"]
    # an old equipment purchase: 12,000 received - 8,000 paid out = 4,000 cash today, and no usual running cost
    d["financials"]["expenses"] = [{"id": "x1", "vendor_name": "Kit Ltd", "description": "Equipment", "amount": cash_equipment,
                                    "total_amount": cash_equipment, "status": "paid", "date": "2026-05-01"}]


def test_the_owner_asks_in_chat_and_gets_the_warning(world):
    env, _s, client, who = world
    who["user"] = OWNER
    _seed(env)
    out = client.post("/agent/requests", json={"business_id": "A", "source_channel": "text", "text": "Can we make payroll this month?"}).json()
    t = out["plan"]["tasks"][0]
    assert t["agent"] == 7 and t["capability"] == "survival_risk" and t["data"]["level"] == "critical"
    assert "Critical" in out["message"] and "Chase what you're owed now" in out["message"]


def test_it_is_flagged_without_asking_when_records_change_and_shown_on_request(world):
    env, _s, client, who = world
    who["user"] = OWNER
    _seed(env)
    run(survival.watch(env.orch, "A"))
    run(survival.watch(env.orch, "A"))                              # the same risk again: one alert, not two
    d = env.businesses["A"]["data"]
    assert d["survival_watch"]["level"] == "critical" and [a["level"] for a in d["agent_alerts"]] == ["critical"]
    got = client.get("/businesses/A/agent/survival").json()
    assert got["level"] == "critical" and got["alerts"][0]["kind"] == "survival_risk"
    who["user"] = "owner@b.test"
    assert client.get("/businesses/A/agent/survival").status_code in (403, 404)


def test_the_dashboard_puts_the_survival_risk_in_its_risk_slot(world):
    from datetime import datetime, timezone
    from app.modules.agent import dashboard
    env, _s, _client, _who = world
    _seed(env)
    cards = dashboard.compose_insights(env.businesses["A"]["data"], {}, datetime(2026, 10, 1, 9, tzinfo=timezone.utc), stage="operating",
                                       prefs={}, approvals=[], can_send=True)
    risk = next(c for c in cards if c["key"] == "risk")
    assert risk["title"] == "Survival risk" and risk["severity"] == "critical" and risk["priority_class"] == 1
    assert "£1,743.80 short" in risk["text"] and risk["why"]["evidence"][0]["value"].startswith("Chase what you're owed now")


def test_the_health_check_includes_survival(world):
    env, _s, client, who = world
    who["user"] = OWNER
    _seed(env)
    out = client.post("/agent/requests", json={"business_id": "A", "source_channel": "text", "text": "Give me a business health check."}).json()
    areas = {a["area"]: a for a in out["plan"]["tasks"][0]["data"]["areas"]}
    assert areas["Survival (next 13 weeks)"]["rating"] == "weak"
