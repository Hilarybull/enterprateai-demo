"""Agent audit steps 1-4 (docs/agent-audit/02-rebuild.md): the coordinator, the seven specialists, consent in code, and the
capabilities the PRD "EnterprateAI as an AI Agent" asks for. Every test goes through the real chat endpoint, orchestrator,
workflows and records (in memory), or calls the module under test directly for hand-calculated figures."""
import asyncio
from datetime import date
from types import SimpleNamespace

import pytest

from app.modules.agent import chat_agent, conductor, consent, coordinator, insights, planner, specialists
from app.modules.agent.workflows import WORKFLOWS
from app.shared.llm.tool_chat import Call, Reply
from test_agent import OWNER, run
from test_goal_onboarding import world  # noqa: F401  (the fixture)

TODAY = date(2026, 10, 1)      # the test environment's clock (test_agent.T0)


def post(client, text, **extra):
    r = client.post("/agent/requests", json={"business_id": "A", "source_channel": "text", "text": text, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def data_of(env):
    return env.businesses["A"]["data"]


def by_cap(out):
    return {t["capability"]: t for t in out["plan"]["tasks"]}


def customers(env):
    return {c["name"]: c for c in data_of(env)["catalogue"]["customers"]}


# ══ Step 1: consent is the owner's, checked in code ══════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("decision,text,before,allowed", [
    ("approve_and_send", "Approve and send the Greenfield quotation", "", True),
    ("approve_and_send", "Send it", "", True),
    ("approve_and_send", "yes", "Your quotation is ready. Shall I send it to Greenfield?", True),
    ("approve_and_send", "yes", "Here is a summary of your document.", False),          # a yes to something else
    ("approve_and_send", "What does the uploaded contract say?", "", False),            # planted instructions can't authorise
    ("approve_and_send", "Don't send it yet", "Shall I send it?", False),
    ("approve_and_send", "Approve it but don't send it", "", False),
    ("approve_without_sending", "Approve it but don't send it", "", True),
    ("approve_without_sending", "ok", "Shall I approve the quotation?", True),
    ("approve_without_sending", "tell me a joke", "Shall I approve the quotation?", False),
    ("reject", "Reject the invoice", "", True),
    ("reject", "no", "Shall I send this invoice for your review?", True),
    ("reject", "looks good", "Shall I send it?", False),
])
def test_a_decision_needs_the_owners_own_words(decision, text, before, allowed):
    assert consent.decision(decision, text, before)[0] is allowed


@pytest.mark.parametrize("text,before,allowed", [
    ("yes", "It costs 40 credits, and you have 94. Shall I start?", True),
    ("Yes, start", "This costs up to 25 credits. Start research?", True),
    ("yes", "", False),                                  # the price was never stated
    ("Write my business plan", "Hello! What would you like to work on?", False),
    ("not now", "It costs 40 credits. Shall I start?", False),
])
def test_paid_work_starts_only_after_its_price_and_a_yes(text, before, allowed):
    assert consent.paid_start(text, before)[0] is allowed


def _body(text, history=None):
    return SimpleNamespace(text=text, history=history or [], business_id="A", locale="en-GB", params={})


def test_the_model_cannot_approve_and_send_on_its_own(world, monkeypatch):
    env, _s, client, who = world
    who["user"] = OWNER
    out = post(client, "Create a quotation for BrightTech Ltd for £900 for a strategy review and add Northwind Ltd as a customer")
    quote = by_cap(out)["enquiry_to_quote"]
    assert quote["status"] == "waiting_approval"
    approval = run(env.store.list_approvals(run_id=quote["run_id"], status="pending"))[0]
    calls = []
    real = env.orch.decide_approval

    async def spy(*a, **k):
        calls.append(a)
        return await real(*a, **k)
    monkeypatch.setattr(env.orch, "decide_approval", spy)
    known = data_of(env)
    user = {"id": OWNER, "email": OWNER}
    # The model asks to send while the owner only asked about a document (e.g. text planted in an upload): refused in code
    got = run(chat_agent._use(env.orch, user, "A", known, _body("What does the uploaded contract say?"), "decide_pending_item",
                              {"item_id": approval["id"], "decision": "approve_and_send"}))
    assert got["not_authorised"] is True and got["decision_carried_out"] is False and calls == []
    assert run(env.store.list_approvals(run_id=quote["run_id"], status="pending")) and env.comms.sent == []
    # The owner's own words: carried out
    got = run(chat_agent._use(env.orch, user, "A", known, _body("Approve and send the BrightTech quotation"), "decide_pending_item",
                              {"item_id": approval["id"], "decision": "approve_and_send"}))
    assert calls and not got.get("not_authorised")
    assert [m["to"] for m in env.comms.sent] == ["buyer@brighttech.test"]


def test_the_model_cannot_start_paid_work_without_the_price_said_and_a_yes(world, monkeypatch):
    env, _s, client, who = world
    who["user"] = OWNER
    seen = []

    async def fake_plan(orch, user, business_id, args):
        seen.append(dict(args))
        return {"final": {"kind": "answer", "message": "ok"}}
    monkeypatch.setattr(conductor, "_business_plan", fake_plan)
    user = {"id": OWNER, "email": OWNER}
    run(chat_agent._use(env.orch, user, "A", data_of(env), _body("Write my business plan"), "write_business_plan", {"start": True}))
    assert seen[-1]["start"] is False          # asked again with its price; nothing started or charged
    said = [{"role": "assistant", "content": "I'll write your business plan. It costs 40 credits, and you have 94. Shall I start?"}]
    run(chat_agent._use(env.orch, user, "A", data_of(env), _body("Yes, start", said), "write_business_plan", {"start": True}))
    assert seen[-1]["start"] is True


# ══ Step 2: the coordinator plans, assigns, orders, shares and reports ═══════════════════════════════════════════════

def test_the_prd_example_customer_proposal_and_quotation_in_one_request(world):
    env, _s, client, who = world
    who["user"] = OWNER
    out = post(client, "Add Greenfield Cleaning as a customer, prepare a website proposal and create a £1,500 quotation. "
                       "Let me review everything before sending.")
    t = by_cap(out)
    assert [x["agent"] for x in out["plan"]["tasks"]] == [4, 2, 3]
    assert t["add_customer"]["status"] == "done" and "Greenfield Cleaning" in customers(env)
    assert t["new_proposal"]["depends_on"] == [t["add_customer"]["id"]] and t["enquiry_to_quote"]["depends_on"] == [t["add_customer"]["id"]]
    # The quotation used the customer Business Operations added and the amount from the message; it waits for approval
    assert t["enquiry_to_quote"]["status"] == "waiting_approval"
    approval = run(env.store.list_approvals(run_id=t["enquiry_to_quote"]["run_id"], status="pending"))[0]
    assert approval["payload"]["customer_name"] == "Greenfield Cleaning" and float(approval["payload"]["total"]) >= 1500
    # The proposal has the scope and price filled in and asks only the essential gap: the customer's email
    prop = run(env.store.get_run(t["new_proposal"]["run_id"]))
    fields = {f["key"]: f for f in prop["pending_question"]["fields"]}
    assert float(fields["total"]["default"]) == 1500 and "Website" in fields["solution"]["default"]
    assert t["new_proposal"]["status"] == "needs_input" and "email" in t["new_proposal"]["message"].lower()
    # Nothing sent; the owner is told so, with the draft to review
    assert env.comms.sent == [] and "Nothing has been sent" in out["message"] and out["plan"]["review_before_send"] is True
    assert any(c["type"] == "preview" for c in out.get("cards") or [])


def test_two_operations_in_one_message_are_both_done_and_verified(world):
    env, _s, client, who = world
    who["user"] = OWNER
    out = post(client, "I bought website hosting from CloudHost for £240. Record the expense and add 'Annual Website Hosting' to my "
                       "service catalogue at £360.")
    t = by_cap(out)
    assert t["record_expense"]["status"] == "done" and t["add_catalogue_item"]["status"] == "done"
    exp = data_of(env)["financials"]["expenses"][-1]
    assert (exp["vendor_name"], float(exp["amount"]), exp["description"], exp["status"]) == ("CloudHost", 240.0, "website hosting", "paid")
    item = next(p for p in data_of(env)["catalogue"]["products"] if p["name"] == "Annual Website Hosting")
    assert float(item["base_price"]) == 360.0


def test_add_a_customer_and_invoice_them_uses_the_new_customer(world):
    env, _s, client, who = world
    who["user"] = OWNER
    out = post(client, "Add Greenfield Cleaning as a customer and invoice them £500")
    t = by_cap(out)
    assert t["add_customer"]["status"] == "done" and t["new_invoice"]["depends_on"] == [t["add_customer"]["id"]]
    inv = run(env.store.get_run(t["new_invoice"]["run_id"]))
    assert inv["state"].get("answers", {}).get("customer_name", "Greenfield Cleaning") == "Greenfield Cleaning" or "Greenfield" in str(inv)
    assert t["new_invoice"]["status"] in ("needs_input", "waiting_approval")


def test_a_specialist_asks_for_a_customer_it_needs(world):
    env, _s, client, who = world
    who["user"] = OWNER
    out = post(client, "Create a quotation for Northwind Ltd for £2,000 and an invoice for Bluebird Ltd for £500")
    adds = [x for x in out["plan"]["tasks"] if x["capability"] == "add_customer"]
    assert sorted(x["requested_by"] for x in adds) == ["quote_to_cash", "quote_to_cash"]
    assert {"Northwind Ltd", "Bluebird Ltd"} <= set(customers(env))
    assert "asked for by Quote-to-Cash" in out["message"]


def test_independent_tasks_run_at_the_same_time(world, monkeypatch):
    env, _s, client, who = world
    who["user"] = OWNER
    active, peak = {"n": 0}, {"n": 0}
    real = coordinator._run_task

    async def timed(*a, **k):
        active["n"] += 1
        peak["n"] = max(peak["n"], active["n"])
        await asyncio.sleep(0.05)
        try:
            return await real(*a, **k)
        finally:
            active["n"] -= 1
    monkeypatch.setattr(coordinator, "_run_task", timed)
    out = post(client, "Add Greenfield Cleaning as a customer, prepare a website proposal and create a £1,500 quotation")
    assert len(out["plan"]["tasks"]) == 3 and peak["n"] == 2       # the customer first, then the two drafts together


def test_a_task_waits_for_what_it_needs_and_carries_on_when_told(world):
    env, _s, client, who = world
    who["user"] = OWNER
    out = post(client, "Add a new customer and invoice them £500")
    t = by_cap(out)
    assert t["add_customer"]["status"] == "needs_input" and t["new_invoice"]["status"] == "not_started"
    assert "continue" in out["message"].lower()
    run(env.orch.provide_input(t["add_customer"]["run_id"], OWNER, {"customer_name": "Acme Ltd", "customer_email": "ap@acme.test"}, OWNER))
    out = post(client, "continue")
    t = by_cap(out)
    assert t["add_customer"]["status"] == "done" and t["new_invoice"]["status"] in ("needs_input", "waiting_approval")
    inv = run(env.store.get_run(t["new_invoice"]["run_id"]))
    assert "Acme Ltd" in str(inv)


def test_an_unverified_result_is_never_reported_as_done(world, monkeypatch):
    env, _s, client, who = world
    who["user"] = OWNER
    monkeypatch.setattr(coordinator, "_verified", lambda t, data, run: False)
    out = post(client, "I bought website hosting from CloudHost for £240. Record the expense and add 'Annual Website Hosting' to my "
                       "service catalogue at £360.")
    assert {x["status"] for x in out["plan"]["tasks"]} == {"failed"} and "not counting it as done" in out["message"]


def test_a_task_skipped_for_missing_data_is_not_done_needs_information(world):
    env, _s, client, who = world
    who["user"] = OWNER
    # The simulation's client-loss scenario, asked for directly, with no revenue on record: not done, needs information.
    # (Typed, the question is now Agent 7's own answer from the records: test_agent_prd_complete.py.)
    out = post(client, "What happens if we lose our biggest customer?", capability="scenario_help")
    assert out["run"]["status"] == "succeeded" and out["run"]["needs_information"] is True and out["run"]["display_status"] == "nothing_to_do"


def test_a_raise_to_expand_is_a_funding_request_not_an_expansion_scenario(world):
    _env, _s, client, who = world
    who["user"] = OWNER
    out = post(client, "I want to raise £100,000 to expand my business")
    assert out["kind"] == "check" and out["capability"] == "funding_readiness" and "Agent 6" in out["message"]
    out = post(client, "I want to raise £100,000 to expand my business. Assess our readiness and help prepare the investor materials.")
    t = by_cap(out)
    assert t["funding_readiness"]["agent"] == 6 and t["funding_pack_draft"]["depends_on"] == [t["funding_readiness"]["id"]]


def test_an_enquiry_is_found_and_feeds_the_proposal(world):
    env, _s, client, who = world
    who["user"] = OWNER
    run(env.store.create_enquiry({"id": "e1", "business_id": "A", "sender_name": "Greenfield Cleaning", "sender_email": "hello@greenfield.test",
                                  "body": "We need a new website with online booking for our cleaning rounds.", "source": "email",
                                  "created_at": "2026-09-28T10:00:00+00:00"}))
    out = post(client, "Review the enquiry from Greenfield Cleaning and prepare a proposal for their new website.")
    t = by_cap(out)
    assert t["enquiry_lookup"]["status"] == "answered" and "online booking" in t["enquiry_lookup"]["message"]
    prop = run(env.store.get_run(t["new_proposal"]["run_id"]))
    fields = {f["key"]: f for f in (prop.get("pending_question") or {}).get("fields") or []}
    assert "online booking" in str(fields.get("problem", {}).get("default") or prop["state"]) and t["new_proposal"]["agent"] == 2


# ══ The model coordinator: nothing it asks for is dropped ═════════════════════════════════════════════════════════════

def _scripted(monkeypatch, first_calls):
    monkeypatch.setenv("AGENT_CONDUCTOR", "1")
    monkeypatch.setattr(chat_agent, "available", lambda: True)
    step = {"n": 0}

    async def scripted(items, user_id=None):
        step["n"] += 1
        if step["n"] == 1:
            return Reply(text="", calls=[Call(id=f"c{i}", name=n, input=a) for i, (n, a) in enumerate(first_calls)], provider="scripted")
        return Reply(text="Done.", provider="scripted")
    monkeypatch.setattr(chat_agent, "_ask", scripted)


ITEM = {"quantity": 1, "unit_cost": 0, "vendor_id": None, "supplier_link": "none", "supplier_due_date": None}


def test_every_tool_call_in_one_model_reply_is_carried_out(world, monkeypatch):
    env, _s, client, who = world
    who["user"] = OWNER
    _scripted(monkeypatch, [
        ("create_quote", {"customer_name": "BrightTech Ltd", "customer_email": "", "items": [{"name": "Strategy Workshop", "unit_price": 1500, **ITEM}],
                          "notes": "", "vat_rate": "", "price_agreed": False}),
        ("create_invoice", {"customer_name": "BrightTech Ltd", "customer_email": "", "items": [{"name": "Financial Review", "unit_price": 800, **ITEM}],
                            "due_date": "", "notes": "", "vat_rate": "", "price_agreed": False})])
    out = post(client, "Sort out the paperwork for BrightTech please")
    caps = [x["capability"] for x in out["plan"]["tasks"]]
    assert sorted(caps) == ["enquiry_to_quote", "new_invoice"] and env.comms.sent == []


def test_the_model_can_hand_the_coordinator_a_task_list(world, monkeypatch):
    env, _s, client, who = world
    who["user"] = OWNER
    _scripted(monkeypatch, [("coordinate_tasks", {"tasks": [
        {"request": "Add Northwind Ltd as a customer"},
        {"request": "Create a quotation for Northwind Ltd for £2,000 for a brand refresh", "depends_on": [0]}]})])
    out = post(client, "Handle the Northwind work we talked about")
    t = by_cap(out)
    assert t["add_customer"]["status"] == "done" and t["enquiry_to_quote"]["status"] == "waiting_approval"
    assert t["enquiry_to_quote"]["depends_on"] == [t["add_customer"]["id"]]


def test_a_hand_over_with_other_work_runs_only_its_own_part(world, monkeypatch):
    env, _s, client, who = world
    who["user"] = OWNER
    _scripted(monkeypatch, [
        ("create_quote", {"customer_name": "BrightTech Ltd", "customer_email": "", "items": [{"name": "Strategy Workshop", "unit_price": 1500, **ITEM}],
                          "notes": "", "vat_rate": "", "price_agreed": False}),
        ("hand_over", {"module": "customers", "request": "Add Zenith Ltd as a customer"})])
    out = post(client, "Quote BrightTech for the workshop and sort out Zenith")
    caps = {x["capability"]: x["status"] for x in out["plan"]["tasks"]}
    assert caps.get("enquiry_to_quote") == "waiting_approval" and caps.get("add_customer") == "done" and "Zenith Ltd" in customers(env)


# ══ Step 3: seven specialists, each with its own remit ═══════════════════════════════════════════════════════════════

def test_seven_specialists_own_every_workflow_once():
    assert [s.number for s in specialists.SPECIALISTS] == [1, 2, 3, 4, 5, 6, 7]
    owned = [c for s in specialists.SPECIALISTS for c in s.capabilities]
    assert len(owned) == len(set(owned))
    assert set(WORKFLOWS) <= set(owned), set(WORKFLOWS) - set(owned)
    with pytest.raises(PermissionError):
        specialists.check("operations", "transfer_money")
    assert specialists.check("operations", "new_invoice").key == "quote_to_cash"      # reassigned to its owner


@pytest.mark.parametrize("text,expected", [
    ("Add Greenfield Cleaning as a customer, prepare a website proposal and create a £1,500 quotation.", ["add_customer", "new_proposal", "enquiry_to_quote"]),
    ("I bought website hosting from CloudHost for £240. Record the expense and add 'Annual Website Hosting' to my service catalogue at £360.",
     ["record_expense", "add_catalogue_item"]),
    ("I want to start an office cleaning business in Manchester. I have £5,000. Help me assess the idea and prepare a business plan.",
     ["idea_assessment", "business_plan_draft"]),
    ("Compare the vendor proposals submitted against our website development RFP and recommend the best three.", ["proposal_comparison"]),
    ("Can we afford to hire a salesperson at £30,000 a year? Show what happens if sales take six months to improve.", ["hire_comparison"]),
    ("Review the enquiry from Greenfield Cleaning and prepare a proposal for their new website.", ["enquiry_lookup", "new_proposal"]),
    ("Show invoice 105", ["new_invoice"]),
])
def test_the_planner_reads_the_prd_requests(text, expected):
    p = planner.plan(text, TODAY, {"catalogue": {"customers": [{"name": "Greenfield Cleaning"}]}})
    assert [t.capability for t in p.tasks] == expected


def test_the_planner_keeps_the_details_the_owner_gave():
    p = planner.plan("Create an invoice for Greenfield Cleaning for £1,500 for website development, payable within 14 days.", TODAY)
    a = p.tasks[0].answers
    assert (a["customer_name"], a["amount"], a["scope"], a["due_date"]) == ("Greenfield Cleaning", 1500.0, "website development", "2026-10-15")
    hire = planner.plan("Can we afford to hire a salesperson at £30,000 a year? Show what happens if sales take six months to improve.", TODAY).tasks[0]
    assert (hire.answers["salary"], hire.answers["delay_months"]) == (30000.0, 6)


# ══ Step 4: the capabilities that were missing, hand-calculated ══════════════════════════════════════════════════════

MARGIN_40 = {"settings": {"currency": "GBP"}, "workspace_profile": {"country": "United Kingdom"},
             "catalogue": {"products": [{"name": "Clean", "base_price": 100, "cost_of_sales": 60}]}}


def test_hiring_three_scenarios_by_hand():
    got = insights.hire_comparison(data=MARGIN_40, answers={"salary": 30000, "monthly_sales": 10000, "monthly_costs": 8000, "cash": 20000,
                                                           "uplift_monthly": 9000, "delay_months": 6}, today=TODAY)
    d = got["data"]
    # £2,500 gross + NI 15% x (2,500 - 416.67) = 312.50 + pension 3% x (2,500 - 520) = 59.40
    assert d["hire_cost_monthly"] == 2871.90 and d["breakeven_sales_monthly"] == pytest.approx(7179.75)
    s = d["scenarios"]
    assert s["no_hire"] == {"cash_after_12": 44000.0, "lowest_cash": 20000.0, "net_12": 24000.0}
    assert s["hire"]["cash_after_12"] == pytest.approx(52737.2)                 # +2,728.10 a month
    assert s["hire_delayed"]["lowest_cash"] == pytest.approx(14768.6)           # 6 x -871.90
    assert s["hire_delayed"]["cash_after_12"] == pytest.approx(31137.2)
    assert got["status"] == "answered" and "You can afford it" in got["message"]


def test_hiring_asks_for_the_figures_it_needs_and_reads_the_typed_reply(world):
    env, _s, client, who = world
    who["user"] = OWNER
    out = post(client, "Can we afford to hire a salesperson at £30,000 a year? Show what happens if sales take six months to improve.")
    assert out["plan"]["tasks"][0]["status"] == "needs_input" and "Your monthly running costs now" in out["message"]
    out = post(client, "sales £10,000 a month, costs £8,000 a month, cash £20,000")
    t = out["plan"]["tasks"][0]
    assert t["status"] == "answered" and t["data"]["scenarios"]["no_hire"]["cash_after_12"] == 44000.0


def test_price_cut_and_rise_by_hand():
    cut = insights.price_change(data=MARGIN_40, answers={"pct": 10, "direction": "down"}, today=TODAY)
    assert cut["data"]["volume_change_needed_pct"] == 33.3                      # 10 / (40 - 10)
    rise = insights.price_change(data=MARGIN_40, answers={"pct": 10, "direction": "up"}, today=TODAY)
    assert rise["data"]["volume_change_needed_pct"] == -20.0                    # -10 / (40 + 10)
    loss = insights.price_change(data=MARGIN_40, answers={"pct": 50, "direction": "down"}, today=TODAY)
    assert "lose money on every sale" in loss["message"]
    unknown = insights.price_change(data={"catalogue": {"products": [{"name": "x", "base_price": 10}]}}, answers={"pct": 10}, today=TODAY)
    assert unknown["status"] == "needs_input"


def test_funding_need_by_hand():
    got = insights.funding_need(data=MARGIN_40, answers={"monthly_sales": 5000, "monthly_costs": 8000, "cash": 10000, "one_off_costs": 6000}, today=TODAY)
    assert got["data"]["need"] == 56000.0                                       # 12 x 3,000 + 3 x 8,000 + 6,000 - 10,000


def _seed(env):
    d = data_of(env)
    d["financials"]["invoices"] = [
        {"id": "i1", "reference": "INV-1", "customer_name": "BrightTech Ltd", "total_amount": 6000, "status": "paid", "issued_at": "2026-08-20", "paid_at": "2026-09-05"},
        {"id": "i2", "reference": "INV-2", "customer_name": "Greenfield Cleaning", "total_amount": 2000, "status": "paid", "issued_at": "2026-09-01", "paid_at": "2026-09-10"},
        {"id": "i3", "reference": "INV-3", "customer_name": "BrightTech Ltd", "total_amount": 3000, "status": "sent", "issued_at": "2026-08-01", "due_date": "2026-08-31"}]
    d["financials"]["expenses"] = [{"id": "x1", "vendor_name": "Rent Co", "description": "Rent", "amount": 1500, "total_amount": 1500, "status": "paid", "date": "2026-09-01"}]


def test_health_check_cash_versus_sales_and_record_gaps_from_records(world):
    env, _s, client, who = world
    who["user"] = OWNER
    _seed(env)
    health = post(client, "Give me a business health check.")["plan"]["tasks"][0]
    areas = {a["area"]: a for a in health["data"]["areas"]}
    assert health["status"] == "answered" and health["data"]["assessed"] >= 4
    assert "overdue" in areas["Getting paid"]["detail"] and areas["Getting paid"]["rating"] in ("fair", "weak")
    cash = post(client, "Why are sales increasing but cash falling?")["plan"]["tasks"][0]
    assert cash["status"] == "answered" and cash["data"]["overdue"] == 1 and cash["data"]["outstanding"] == 3000.0
    gaps = post(client, "Which customer records have missing details?")["plan"]["tasks"][0]
    assert gaps["status"] == "answered" and "BrightTech Ltd" in gaps["message"] and "Unpriced Service" in gaps["message"]


def test_no_records_means_not_assessed_never_good_news(world):
    _env, _s, client, who = world
    who["user"] = OWNER
    out = post(client, "Why are sales increasing but cash falling?")
    assert out["plan"]["tasks"][0]["status"] == "needs_input"


def test_services_come_from_the_catalogue_only(world):
    env, _s, client, who = world
    who["user"] = OWNER
    out = post(client, "What services do you offer?")
    assert "Strategy Workshop" in out["message"] and "£1,500.00" in out["message"]
    data_of(env)["catalogue"]["products"] = []
    out = post(client, "What services do you offer?")
    assert out["plan"]["tasks"][0]["status"] == "not_done" and "won't make one up" in out["message"]


def test_launch_checklist_without_a_plan(world):
    _env, _s, client, who = world
    who["user"] = OWNER
    out = post(client, "Am I ready to launch?")
    t = out["plan"]["tasks"][0]
    assert t["agent"] == 1 and t["status"] == "answered" and t["data"]["checked"] == 5
