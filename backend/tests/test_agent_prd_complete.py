"""Agent audit 04 (docs/agent-audit/04-complete.md): every PRD request answered, the "still open" items closed, and the Agent
working beyond the PRD's examples. In memory, no AI model unless a test gives one. Figures are worked out by hand in the
comments; the trading business is backend/tests/agent_trading_seed.py.
"""
import asyncio
from datetime import date

import pytest

from agent_trading_seed import seed
from app.modules.agent import analysis, coordinator, planner, survival
from test_agent import OWNER, Env, run
from test_goal_onboarding import world  # noqa: F401  (the fixture)

TODAY = date(2026, 10, 1)


def post(client, text, **extra):
    r = client.post("/agent/requests", json={"business_id": "A", "source_channel": "text", "text": text, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def task(out, capability=None):
    tasks = out["plan"]["tasks"]
    return next(t for t in tasks if capability in (None, t["capability"]))


# ── Probe 3: does our cash position support expansion ─────────────────────────────────────────────────────────────────

def test_expansion_is_answered_from_the_records_with_salaries_in_the_costs():
    env = Env()
    d = seed(env)
    got = analysis.expansion_check(d, {}, TODAY)
    # cash 17,400; costs 1,866.67 a month (rent 4,500 + software 600 + loan 500 over 3 months) + salaries 5,743.80 = 7,610.47
    assert got["status"] == "answered" and got["data"]["cash"] == 17400.0 and got["data"]["monthly_out"] == 7610.47
    assert got["data"]["reserve"] == 22831.41 and got["data"]["verdict"] == "no" and got["data"]["headroom"] == 0.0
    assert "would take years" in got["message"]       # 56.20 a month added: never "in 384 months"


def test_expansion_says_yes_and_how_much_when_the_cash_allows_it():
    env = Env()
    d = seed(env)
    got = analysis.expansion_check(d, {"cash": 80000, "amount": 20000}, TODAY)
    # reserve 22,831.41; the 13-week low point with 80,000 is well above it, so 20,000 fits
    assert got["data"]["verdict"] == "yes" and got["data"]["headroom"] > 20000 and "fits within" in got["message"]


def test_expansion_asks_only_what_is_missing_then_remembers_what_the_owner_typed(world):
    env, _s, client, who = world
    who["user"] = OWNER
    out = post(client, "Assess whether our current cash position supports expansion")
    t = task(out)
    assert (t["agent"], t["capability"], t["status"]) == (7, "expansion_check", "needs_input")
    out = post(client, "cash £30,000, costs £4,000 a month, sales £6,000 a month")
    t = task(out)
    assert t["status"] == "answered" and t["data"]["verdict"] == "yes" and t["data"]["reserve"] == 12000.0
    kept = env.businesses["A"]["data"]["shared_answers"]
    assert kept["cash_in_bank"]["value"] == 30000.0 and kept["fixed_costs"]["value"] == 4000.0      # never asked again
    out = post(client, "Help me work out how much funding we need.")
    assert task(out)["status"] == "answered"                                                        # uses the figures it was told


# ── Probe 21: losing the biggest customer ─────────────────────────────────────────────────────────────────────────────

def test_losing_the_biggest_customer_uses_the_same_figures_as_the_health_check():
    env = Env()
    d = seed(env)
    got = analysis.client_loss(d, {}, TODAY)
    data = got["data"]
    # received in the last 92 days 23,000 over 3 months = 7,666.67; BrightTech paid 18,000 of 23,000 = 78.3%
    assert data["customer"] == "BrightTech Ltd" and data["share_pct"] == 78.3 and data["lost_monthly"] == 6003.0
    assert data["monthly_result_after"] < 0 and "Collect the £6,000.00 they owe now" in got["message"]
    assert got["level"] in ("high", "critical")


def test_losing_a_named_customer_and_asking_when_there_are_no_sales_yet():
    env = Env()
    d = env.businesses["A"]["data"]
    got = analysis.client_loss(d, {}, TODAY)
    assert got["status"] == "needs_input" and [f["key"] for f in got["fields"]][:2] == ["customer_sales", "monthly_sales"]
    got = analysis.client_loss(d, {"customer_sales": 3000, "monthly_sales": 8000, "monthly_costs": 6500, "cash": 12000}, TODAY)
    # the catalogue's 80% gross margin (Strategy Workshop: 1,500 price, 300 cost): before 8,000 x 0.8 - 6,500 = -100;
    # after (8,000 - 3,000) x 0.8 - 6,500 = -2,500 a month, so 12,000 lasts 4.8 months
    assert got["data"]["share_pct"] == 37.5 and got["data"]["monthly_result_before"] == -100.0
    assert got["data"]["monthly_result_after"] == -2500.0 and got["data"]["runway_months"] == 4.8
    assert planner.plan("What if BrightTech Ltd stops buying?", TODAY).tasks[0].answers == {"customer_name": "BrightTech Ltd"}


# ── Probe 23: biggest risks, with no AI model ─────────────────────────────────────────────────────────────────────────

def test_the_risk_question_is_answered_from_the_records_without_a_model(world):
    env, _s, client, who = world
    who["user"] = OWNER
    seed(env)
    out = post(client, "Where are our biggest business risks?")
    assert out["kind"] == "answer" and out["actions"] == [{"label": "View saved check", "to": "/check/risks"}]      # the team's pinned button
    titles = [r["title"] for r in out["risks"]["risks"]]
    # 17,400 cash against 7,610.47 a month of costs with salaries: 2.3 months
    assert titles[:2] == ["Relying on one customer", "Late payments"] and "Little cash in reserve" in titles
    assert "couldn" not in out["message"]


# ── Probe 9: a single typed invoice is filled in from the owner's words ───────────────────────────────────────────────

def test_a_typed_invoice_never_asks_again_for_what_the_owner_said(world):
    env, _s, client, who = world
    who["user"] = OWNER
    seed(env)
    out = post(client, "Create an invoice for Greenfield Cleaning for £1,500 for website development, payable within 14 days.")
    asked = [f["key"] for f in out["run"]["pending_question"]["fields"]]
    assert asked == ["unit_cost_0", "vendor_0"]       # only the team's cost-of-sales rule; customer, line, amount, due date are filled
    assert out["specialist"]["agent"] == 3
    r = run(env.orch.provide_input(out["run"]["id"], OWNER, {"unit_cost_0": 0}))
    assert r["status"] == "awaiting_approval"
    inv = env.fin["invoices"][-1]
    assert (inv["customer_name"], inv["total_amount"] / (1 + 0.2), inv["due_date"][:10]) == ("Greenfield Cleaning", 1500.0, "2026-10-15")
    assert not env.comms.sent


# ── Probes 14 and 15: Agent 5 from the records ────────────────────────────────────────────────────────────────────────

def test_vendor_proposals_are_compared_and_the_best_three_shortlisted(world):
    env, _s, client, who = world
    who["user"] = OWNER
    seed(env)
    out = post(client, "Compare the vendor proposals submitted against our website development RFP and recommend the best three.")
    t = task(out)
    assert (t["agent"], t["capability"], t["status"]) == (5, "proposal_comparison", "answered")
    # PixelWorks and CodeNest answer all three requirements (100%), WebCraft misses hosting (weights 2+1 of 4 = 75%),
    # QuickSites misses the mandatory mobile requirement and is left out
    assert t["data"]["shortlist"] == ["PixelWorks", "CodeNest", "WebCraft"]
    assert "Left out: QuickSites" in t["message"] and "Nothing has been sent or awarded" in t["message"]


def test_rfqs_we_can_respond_to_this_week(world):
    env, _s, client, who = world
    who["user"] = OWNER
    seed(env)
    out = post(client, "Find RFQs we can respond to this week.")
    t = task(out)
    assert (t["agent"], t["capability"], t["status"]) == (5, "rfq_opportunities", "answered")
    assert "Harbour Hotels" in t["message"] and "Lagos Logistics" not in t["message"]      # needed 20 Nov: not this week
    assert t["data"]["rfqs"] == 1


def test_rfqs_stay_locked_on_a_plan_without_them(world):
    env, _s, client, who = world
    who["user"] = OWNER
    seed(env)
    env.meter.plans[OWNER] = "explorer"
    t = task(post(client, "Find RFQs we can respond to this week."))
    assert "Harbour Hotels" not in t["message"] and "hidden on your plan" in t["message"]


# ── Probe 16: Agent 6 assesses, with use of funds and an investor summary ─────────────────────────────────────────────

def test_funding_readiness_is_assessed_from_the_records(world):
    env, _s, client, who = world
    who["user"] = OWNER
    seed(env)
    out = post(client, "I want to raise £100,000 to expand my business. Assess our readiness and help prepare the investor materials.")
    t = task(out, "funding_readiness")
    assert t["agent"] == 6 and t["status"] == "answered" and isinstance(t["data"]["score"], int)
    assert "Use of funds" in t["message"] and "Investor summary from your records" in t["message"]


# ── Probe 2: one document by its number ───────────────────────────────────────────────────────────────────────────────

def test_show_invoice_by_number_or_say_it_is_not_there(world):
    env, _s, client, who = world
    who["user"] = OWNER
    seed(env)
    assert post(client, "Show invoice 105")["message"].startswith("I can't find invoice 105 in your records. You have 6 invoices")
    got = post(client, "Show invoice INV-5")["message"]
    assert got.startswith("**INV-5** for BrightTech Ltd: £6,000.00") and "£6,000.00 still to pay" in got


# ── R1: one coordinator behind every page assistant ───────────────────────────────────────────────────────────────────

def test_a_page_assistant_hands_other_specialists_work_to_them(world):
    env, _s, client, who = world
    who["user"] = OWNER
    seed(env)
    out = post(client, "Can we make payroll this month?", page="funding")
    assert out.get("coordinated") and task(out)["agent"] == 7          # asked on the funding page, answered by Agent 7
    out = post(client, "Give me a business health check.", page="idea")
    assert task(out)["capability"] == "health_check"
    assert coordinator.PAGE_OWNER["funding"] == "funding"               # the funding page's own topic stays with Agent 6's page


# ── Survival: loans, VAT and tax in the 13 weeks; alerts emailed; a daily pass over every workspace ───────────────────

def test_loans_vat_and_tax_are_in_the_13_week_view():
    env = Env()
    d = seed(env)
    d["workspace_profile"].update(vat_number="GB123", tax_payment_amount=4000, tax_payment_date="2026-12-01", payroll_day=25)
    d["financials"]["invoices"].append({"id": "iv", "reference": "INV-9", "customer_name": "Northwind Foods", "subtotal_amount": 10000, "vat_amount": 2000,
                                        "total_amount": 12000, "status": "paid", "issued_at": "2026-08-10", "due_date": "2026-09-09", "paid_at": "2026-09-09"})
    d["financials"]["expenses"].append({"id": "xv", "vendor_name": "Kit Ltd", "amount": 1000, "vat_amount": 200, "status": "paid", "date": "2026-09-05"})
    outs = survival.money_out(d, TODAY, date(2026, 12, 31))
    kinds = {(o["kind"], o["date"].isoformat(), o["amount"]) for o in outs if o["kind"] in ("loan", "vat", "tax")}
    # loan: 500 recorded on 15 Sep, so 15 Oct, 15 Nov, 15 Dec; VAT for Jul-Sep: 2,000 - 200 = 1,800, due 7 Nov (one month and
    # seven days after 30 Sep); the tax bill on the profile
    assert kinds == {("loan", "2026-10-15", 500.0), ("loan", "2026-11-15", 500.0), ("loan", "2026-12-15", 500.0),
                     ("vat", "2026-11-07", 1800.0), ("tax", "2026-12-01", 4000.0)}
    assert [o["date"].isoformat() for o in outs if o["kind"] == "salaries"] == ["2026-10-25", "2026-11-25", "2026-12-25"]      # payday 25th
    # running costs: rent 4,500 + software 600 + Kit 1,000 over three months; the loan repayment isn't counted twice
    assert {o["amount"] for o in outs if o["kind"] == "running"} == {2033.33}


def test_a_new_survival_risk_is_emailed_once_and_the_daily_pass_checks_every_workspace():
    from test_agent_survival import _seed
    env = Env()
    _seed(env)
    assert run(survival.watch_all(env.orch)) == 2                     # both workspaces checked
    assert run(survival.watch_all(env.orch)) == 0                     # the same day: not again
    mails = [m for m in env.comms.sent if "Survival risk" in m["subject"]]
    assert len(mails) == 1 and mails[0]["to"] == "hello@apex.test" and "critical" in mails[0]["subject"]
    env2 = Env()
    _seed(env2)
    env2.businesses["A"]["data"]["workspace_profile"]["survival_alert_emails"] = False
    run(survival.watch(env2.orch, "A"))
    assert not env2.comms.sent and env2.businesses["A"]["data"]["agent_alerts"]       # still in the bell, not emailed


def test_the_profile_keeps_the_cash_commitments():
    from app.modules.workspace_profile.schemas import WorkspaceProfile
    base = {"company_name": "Apex", "business_type": "limited_company", "primary_industry": "consulting", "about_company": "We help small firms grow.",
            "services": [], "country": "United Kingdom", "city": "London", "email": "hello@apex.test", "operating_stage": "growing", "delivery_model": "hybrid"}
    p = WorkspaceProfile.model_validate({**base, "payroll_day": 25, "loan_monthly_repayment": 500, "vat_quarter_end_month": 1,
                                         "tax_payment_amount": 4000, "tax_payment_date": "2026-12-01", "survival_alert_emails": False})
    assert (p.payroll_day, p.loan_monthly_repayment, p.vat_quarter_end_month, p.survival_alert_emails) == (25, 500, 1, False)
    with pytest.raises(Exception):
        WorkspaceProfile.model_validate({**base, "payroll_day": 32})


# ── Beyond the PRD's examples ─────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, expected", [
    ("Send the receipt for INV-3 and then chase INV-7", ["receipt_send", "payment_followup"]),
    ("Add Kit Ltd as a supplier and draft a purchase order for 20 chairs from them", ["add_vendor", "new_purchase_order"]),
    ("Write a sales letter for our cleaning service and check our capacity for next month", ["sales_letter_draft", "capacity_check"]),
    ("Record a £60 expense for printer ink from Ryman, then give me a business health check", ["record_expense", "health_check"]),
    ("Issue a credit note for INV-12 and tell me which customers owe us money", ["credit_note", "records_question"]),
])
def test_any_business_request_is_planned_not_only_the_prd_examples(text, expected):
    p = planner.plan(text, TODAY)
    assert [t.capability for t in p.tasks] == expected
    assert all(t.specialist for t in p.tasks)                       # every task has its specialist


def test_a_purchase_order_waits_for_the_supplier_it_names():
    p = planner.plan("Add Kit Ltd as a supplier and draft a purchase order for 20 chairs from them", TODAY)
    vendor, po = p.tasks
    assert po.depends_on == [vendor.id] and po.answers["vendor_name"] == "Kit Ltd"


def test_a_question_inside_a_request_is_answered_not_dropped(world):
    env, _s, client, who = world
    who["user"] = OWNER
    seed(env)
    out = post(client, "I paid Ryman £60 for printer ink. Record the expense and tell me how many invoices I have")
    t = task(out, "records_question")
    assert t["status"] == "answered" and "6 invoices" in t["message"]
    assert task(out, "record_expense")["status"] == "done"


def test_the_model_places_what_no_rule_can(world):
    env, _s, client, who = world
    who["user"] = OWNER

    class Model:
        available = True
        asked = []

        async def choose(self, *, task, text, options, user_id):
            self.asked.append((text, len(options)))
            return "sales_letter_draft" if "persuasive" in text else "none"
    env.orch.rt.classifier = Model()
    out = post(client, "Add Kit Ltd as a supplier and write something persuasive about our cleaning service for new clients")
    caps = [t["capability"] for t in out["plan"]["tasks"]]
    assert caps == ["add_vendor", "sales_letter_draft"] and task(out, "sales_letter_draft")["agent"] == 2
    assert Model.asked[0][1] > 30                                     # it chose from every capability, not a PRD list


def test_one_message_runs_a_bounded_number_of_tasks(world, monkeypatch):
    env, _s, client, who = world
    who["user"] = OWNER
    seed(env)
    monkeypatch.setattr(coordinator, "MAX_TASKS", 2)
    out = post(client, "Give me a business health check, tell me which customer records have missing details and what services do you offer")
    assert [t["capability"] for t in out["plan"]["tasks"]] == ["health_check", "record_gaps", "service_answer"]
    statuses = [t["status"] for t in out["plan"]["tasks"]]
    assert statuses[:2] == ["answered", "answered"] and statuses[2] == "not_done" and "at most 2 tasks" in out["plan"]["tasks"][2]["message"]


def test_a_new_request_never_answers_the_previous_plans_question(world):
    env, _s, client, who = world
    who["user"] = OWNER
    post(client, "Assess whether our current cash position supports expansion")      # asks for cash and costs
    out = post(client, "Show invoice 105")
    assert "invoice 105" in out["message"] and "plan" not in out


def test_when_the_ai_service_fails_the_rules_still_answer_without_a_second_model_call(monkeypatch):
    """The team's rule stays (one reply, no second model loop, nothing charged); a request the coordinator can place without a
    model is answered from the records instead of "didn't respond"."""
    from types import SimpleNamespace
    from app.core.config import get_settings
    from app.modules.agent import chat_agent, conductor
    monkeypatch.setattr(get_settings(), "claude_api_key", "test-key", raising=False)
    calls = []

    async def broken(items, user_id=None):
        calls.append(1)
        raise RuntimeError("model unavailable")
    monkeypatch.setattr(chat_agent, "_ask", broken)
    monkeypatch.setattr("app.modules.agent.research._default_llm", lambda _uid: None)
    env = Env()
    seed(env)
    user = {"id": OWNER, "email": OWNER}
    out = run(conductor.turn(env.orch, user, SimpleNamespace(business_id="A", text="Raise a purchase order to Kit Ltd for 10 chairs", locale=None),
                             env.businesses["A"]["data"]))
    assert out["fallback"] == "no_model" and out["message"].startswith("The AI service didn't respond, so I worked from your records")
    assert out["plan"]["tasks"][0]["capability"] == "new_purchase_order" and len(calls) == 1
    out = run(conductor.turn(env.orch, user, SimpleNamespace(business_id="A", text="hello", locale=None), env.businesses["A"]["data"]))
    assert out["kind"] == "unavailable"                              # nothing to place: the team's reply


# ── Several servers: one advances a task at a time (migration 063) ────────────────────────────────────────────────────

def test_a_task_claimed_by_another_server_is_left_alone_until_its_claim_expires():
    from datetime import timedelta
    from app.modules.agent import orchestrator
    env = Env()
    r = env.submit(capability="new_invoice", channel="ui_action")["run"]
    other = "other-server:1:abc"
    assert run(env.store.claim_run(r["id"], other, env.now + timedelta(minutes=5), env.now))
    before = run(env.store.get_run(r["id"]))
    answered = run(env.orch.advance(r["id"]))
    assert answered["updated_at"] == before["updated_at"] and answered["status"] == before["status"]      # not touched
    assert not run(env.store.claim_run(r["id"], orchestrator.LEASE_OWNER, env.now + timedelta(minutes=5), env.now))
    later = env.now + timedelta(minutes=6)                            # the other server stopped: its claim runs out
    assert run(env.store.claim_run(r["id"], orchestrator.LEASE_OWNER, later + timedelta(minutes=5), later))
    run(env.store.release_run(r["id"], orchestrator.LEASE_OWNER))
    assert run(env.store.claim_run(r["id"], other, env.now + timedelta(minutes=5), env.now))     # released: free again


def test_this_server_releases_its_claim_after_advancing():
    from datetime import timedelta
    env = Env()
    r = env.submit(capability="new_invoice", channel="ui_action")["run"]
    run(env.orch.advance(r["id"]))
    assert r["id"] not in env.store.__dict__.get("leases", {})
    assert run(env.store.claim_run(r["id"], "another:2:def", env.now + timedelta(minutes=5), env.now))


def test_progress_through_the_tasks_is_kept_on_the_reply_being_prepared():
    from app.modules.agent import reply_jobs
    env = Env()
    seed(env)
    env.businesses["A"]["data"]["agent_reply_jobs"] = {"job1": {"user_id": OWNER, "state": "pending", "created_at": env.now.isoformat()}}
    token = reply_jobs._CURRENT_JOB.set({"id": "job1", "business_id": "A", "closed": False})
    try:
        p = planner.plan("Give me a business health check and tell me which customer records have missing details", TODAY,
                         env.businesses["A"]["data"])
        run(coordinator.execute(env.orch, {"id": OWNER, "email": OWNER}, "A", p))
    finally:
        reply_jobs._CURRENT_JOB.reset(token)
    progress = env.businesses["A"]["data"]["agent_reply_jobs"]["job1"]["progress"]
    assert progress["total"] == 2 and [t["agent"] for t in progress["tasks"]] == [7, 4]
