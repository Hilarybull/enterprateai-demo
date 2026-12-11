"""Agent audit 05: accuracy first. The Agent quotes the system's own figures, reads complete totals rather than adding up a
page, and no figure reaches the owner unless it is in the records, the facts or a tool result. Hand-checked on the trading
business (tests/agent_trading_seed.py, 1 Oct 2026):
  invoiced 12,000 + 6,000 + 3,000 + 2,000 + 6,000 + 9,000 = 38,000; received 23,000; still owed 15,000 (INV-5 BrightTech 6,000,
  due 25 Sep, overdue 6 days; INV-6 Greenfield 9,000, due 20 Oct, not yet due)
"""
from datetime import date
from types import SimpleNamespace

import pytest

from agent_trading_seed import seed
from app.core.config import get_settings
from app.modules.agent import chat_agent, conductor, facts
from app.modules.agent.chat_records import read_records
from app.shared.llm import tool_chat
from test_agent import OWNER, Env, run

TODAY = date(2026, 10, 1)
USER = {"id": OWNER, "email": OWNER}


def test_the_facts_are_the_systems_own_account_of_the_business():
    env = Env()
    got = facts.snapshot(seed(env), TODAY)
    assert got["counts"] == {"customers": 3, "catalogue_items": 3, "suppliers": 0, "employees": 2, "invoices": 6, "quotations": 0, "expenses": 7}
    gbp = got["invoices_by_currency"]["GBP"]
    assert (gbp["invoiced"], gbp["received"], gbp["outstanding"], gbp["overdue"]) == (38000.0, 23000.0, 15000.0, 6000.0)
    assert (gbp["unpaid_invoices"], gbp["overdue_invoices"]) == (2, 1)
    owed = {o["customer"]: (o["owes"], o["overdue"]) for o in got["owed_by_customer"]}
    assert owed == {"Greenfield Cleaning": (9000.0, 0.0), "BrightTech Ltd": (6000.0, 6000.0)}
    assert got["cash_on_record"] == 17400.0 and got["monthly"]["costs_including_salaries"] == 7610.47


def test_records_come_with_complete_totals_filters_and_newest_first():
    env = Env()
    seed(env)
    page = run(read_records(env.orch, USER, "A", {"section": "invoices", "limit": 2}))
    assert page["total"] == 6 and len(page["records"]) == 2 and page["next_offset"] == 2
    assert page["records"][0]["reference"] == "INV-6"                           # issued 20 Sep: the newest
    assert page["totals"]["by_currency"]["GBP"]["outstanding"] == 15000.0      # every invoice, not just the 2 shown
    unpaid = run(read_records(env.orch, USER, "A", {"section": "invoices", "status": "unpaid"}))
    assert [r["reference"] for r in unpaid["records"]] == ["INV-6", "INV-5"] and unpaid["totals"]["count"] == 2
    late = run(read_records(env.orch, USER, "A", {"section": "invoices", "status": "overdue"}))
    assert [(r["reference"], r["amount_due_now"], r["days_overdue"]) for r in late["records"]] == [("INV-5", 6000.0, 6)]
    bright = run(read_records(env.orch, USER, "A", {"section": "invoices", "name": "brighttech"}))
    assert bright["total"] == 3 and bright["totals"]["by_currency"]["GBP"]["total"] == 24000.0
    summary = run(read_records(env.orch, USER, "A", {"section": "summary"}))
    assert summary["summary"]["invoices_by_currency"]["GBP"]["outstanding"] == 15000.0



def test_paid_ledger_sales_reach_agent_financials_and_can_be_looked_up():
    env = Env()
    data = seed(env)
    data["financials"]["sales_ledger"] = [
        {"reference": "SALE-1", "date": "2026-10-01", "paid": True, "total": 23000,
         "cost_of_sales": 250, "currency": "GBP", "customer_name": "Ledger customer"},
        {"reference": "SALE-2", "date": "2026-09-30", "paid": False, "total": 400, "currency": "GBP"},
        {"reference": "SALE-3", "date": "2026-10-02", "paid": True, "total": 500, "currency": "GBP"},
        {"reference": "SALE-4", "date": "2026-10-01", "paid": True, "archived": True, "total": 1000},
    ]
    snapshot = facts.snapshot(data, TODAY)
    assert snapshot["revenue_all_time"] == 46000
    assert snapshot["cash_on_record"] == 40150
    assert snapshot["invoices_by_currency"]["GBP"]["received"] == 23000
    page = run(read_records(env.orch, USER, "A", {"section": "sales_ledger", "status": "unpaid", "limit": 1}))
    assert [row["reference"] for row in page["records"]] == ["SALE-2"]
    assert page["totals"]["by_currency"]["GBP"]["outstanding"] == 400


# ── No unconfirmed figure reaches the owner ───────────────────────────────────────────────────────────────────────────

@pytest.fixture()
def model(monkeypatch):
    script, seen = [], []
    monkeypatch.setattr(get_settings(), "claude_api_key", "test-key", raising=False)

    async def ask(items, user_id=None):
        seen.append([dict(i) for i in items])
        return script.pop(0)
    monkeypatch.setattr(chat_agent, "_ask", ask)
    return script, seen


def say(env, words, history=None):
    return run(conductor.turn(env.orch, USER, SimpleNamespace(business_id="A", text=words, locale=None, history=history), env.businesses["A"]["data"]))


def test_a_wrong_figure_is_checked_and_corrected_before_the_owner_sees_it(model):
    script, seen = model
    env = Env()
    seed(env)
    script += [tool_chat.Reply(text="BrightTech owes you **£6,500.00**, which is overdue.", provider="claude"),
               tool_chat.Reply(text="BrightTech owes you **£6,000.00** on INV-5, now 6 days overdue. Shall I draft a reminder?", provider="claude")]
    out = say(env, "How much does BrightTech owe us?")
    assert out["message"].startswith("BrightTech owes you **£6,000.00**") and "6,500" not in out["message"]
    check = seen[1][-1]
    assert check["role"] == "user" and check["text"].startswith("SYSTEM CHECK (not from the owner)") and "6,500.00" in check["text"]
    facts_note = next(i for i in seen[0] if i.get("role") == "note")["text"]
    assert '"outstanding": 15000.0' in facts_note                             # the facts were in front of it


def test_a_figure_that_stays_unconfirmed_is_left_out_and_the_owner_is_told(model):
    script, _seen = model
    env = Env()
    seed(env)
    script += [tool_chat.Reply(text=f"Your margin is 47.5%. BrightTech owes £6,000.00. Shall I chase it?", provider="claude") for _ in range(3)]
    out = say(env, "How are we doing?")
    assert "47.5" not in out["message"] and "BrightTech owes £6,000.00." in out["message"]
    assert "I've left out a figure I couldn't confirm against your records" in out["message"]


def test_an_earlier_reply_never_vouches_for_its_own_figure(model):
    script, seen = model
    env = Env()
    seed(env)
    from app.modules.agent.router import TurnIn
    history = [TurnIn(role="user", content="what's owed?"), TurnIn(role="assistant", content="You're owed £21,750.00.")]
    script += [tool_chat.Reply(text="As I said, you're owed £21,750.00.", provider="claude"),
               tool_chat.Reply(text="You're owed **£15,000.00** in total, of which £6,000.00 is overdue.", provider="claude")]
    out = say(env, "remind me what's owed", history=history)
    assert "21,750" not in out["message"] and "£15,000.00" in out["message"] and len(seen) == 2


def test_saved_validation_score_preview_uses_the_edited_inputs_without_charging(monkeypatch):
    from fastapi import HTTPException
    from app.modules.idea_validation import router as validation

    saved = {"validation_history": [
        {"id": "idea-1", "type": "v4_validation", "journey": "comprehensive",
         "result": {"scores": {"potential_score": 48}}},
    ]}

    async def get_workspace(*, user_id, workspace_id):
        assert (user_id, workspace_id) == (OWNER, "A")
        return SimpleNamespace(data=saved)

    monkeypatch.setattr(validation, "get_workspace", get_workspace)

    def unexpected_charge(*args, **kwargs):
        pytest.fail("Score previews must never use the credit guard.")

    monkeypatch.setattr(validation, "credit_guard", unexpected_charge)
    body = validation.ValidationRescoreRequest(inputs={"step1": {"idea_name": "Repairs"}})
    preview = run(validation.preview_validation_score("A", "idea-1", body, USER))
    assert isinstance(preview["scores"]["potential_score"], (float, int))
    assert saved["validation_history"][0]["result"]["scores"]["potential_score"] == 48

    with pytest.raises(HTTPException) as error:
        run(validation.preview_validation_score("A", "other-idea", body, USER))
    assert error.value.status_code == 404
