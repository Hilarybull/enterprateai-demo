"""QA 19 Dec: the defects traced from the two testers' own sessions on the hosted demo (Apex Consulting and Altmosphere
Consulting), each held here so it cannot come back.

  * "need a receipt" started a receipt for every paid invoice (4), and "receipt" again 4 more for the same invoices;
  * "can you create a quotation?" put a line called "quotation?" on the quotation, at £2,000;
  * a proposal's customer was saved as "try again";
  * "cost is £500" on a catalogue item was saved as its selling price;
  * "1 x Short stay" (a catalogue item) was read as nothing;
  * "where's the invoice I just asked you to create" started another invoice instead of saying where the first one stood.
"""
from datetime import date

import pytest

from app.modules.agent import extraction, intent
from test_agent import Env

TODAY = date(2026, 12, 19)
RECORDS = {"items": [{"id": "p-short", "name": "Short stay", "base_price": 150}, {"id": "p-audit", "name": "AI Evaluation Audit", "base_price": 4000}],
           "customers": [{"id": "c-loken", "name": "Loken Ltd"}], "vendors": []}


def _paid(env, n):
    env.fin["invoices"] = [{"id": f"i{k}", "customer_name": f"Customer {k}", "customer_email": f"c{k}@example.test", "total_amount": 100 * k,
                            "status": "paid", "reference": f"INV-{k}", "payments": [{"id": f"pay{k}", "amount": 100 * k, "paid_at": env.now.isoformat()}]}
                           for k in range(1, n + 1)]


def _receipt_runs(env):
    return [r for r in env.store.runs.values() if r.get("workflow_key") == "receipt_send"]


def test_asking_for_a_receipt_with_several_payments_waiting_asks_which_one_and_starts_none():
    env = Env()
    _paid(env, 4)
    out = env.submit(capability="receipt_send", channel="text", text="need a receipt")
    assert out.get("kind") == "needs_input", out
    options = out["fields"][0]["options"]
    assert [o["value"] for o in options] == ["i1", "i2", "i3", "i4"]
    assert "INV-2" in options[1]["label"] and "Customer 2" in options[1]["label"]
    assert _receipt_runs(env) == []                                   # nothing started before the owner says which


def test_a_receipt_is_never_started_twice_for_the_same_payment():
    env = Env()
    _paid(env, 1)
    first = env.submit(capability="receipt_send", channel="text", text="need a receipt")
    assert len(_receipt_runs(env)) == 1, first
    again = env.submit(capability="receipt_send", channel="text", text="receipt")
    assert len(_receipt_runs(env)) == 1                               # the one waiting for approval is pointed to, not copied
    assert again.get("duplicate") or "already" in (again.get("message") or "")      # the waiting one is pointed to


def test_only_the_payments_without_a_receipt_waiting_are_offered():
    env = Env()
    _paid(env, 3)
    env.submit(capability="receipt_send", channel="ui_action", params={"invoice_id": "i2"})
    out = env.submit(capability="receipt_send", channel="text", text="I need a receipt")
    assert [o["value"] for o in out["fields"][0]["options"]] == ["i1", "i3"]


@pytest.mark.parametrize("message", ["can you create a quotation?", "create a quotation", "I need an invoice", "make a new quote for Loken Ltd"])
def test_the_document_asked_for_is_never_one_of_its_lines(message):
    span = next(w for w in ("quotation?", "quotation", "invoice", "quote") if w in message)
    raw = {"fields": {"items": {"value": [{"name": span, "quantity": 1, "unit_price": None, "span": span}], "confidence": 0.9, "span": span}}}
    assert "items" not in extraction.check("enquiry_to_quote", raw, message, RECORDS, TODAY)


@pytest.mark.parametrize("reply", ["try again", "Try again.", "quotation, not invoice...", "complete", "where is it"])
def test_a_reply_about_the_conversation_is_never_a_customer_name(reply):
    raw = {"fields": {"customer_name": {"value": reply, "confidence": 0.9, "span": reply}}}
    assert "customer_name" not in extraction.check("new_proposal", raw, reply, RECORDS, TODAY)


def test_a_real_customer_name_is_still_read():
    raw = {"fields": {"customer_name": {"value": "Tanzanite College", "confidence": 0.95, "span": "Tanzanite College"}}}
    assert extraction.check("new_proposal", raw, "Tanzanite College", RECORDS, TODAY)["customer_name"]["value"] == "Tanzanite College"


def test_a_catalogue_item_given_by_its_id_is_read_when_its_name_was_written():
    message = "1 x Short stay"
    raw = {"fields": {"items": {"value": [{"name": "p-short", "product_id": "p-short", "quantity": 1, "unit_price": None, "span": "1 x Short stay"}],
                                "confidence": 0.95, "span": "1 x Short stay"}}}
    got = extraction.check("enquiry_to_quote", raw, message, RECORDS, TODAY)["items"]["value"]
    assert got == [{"product_id": "p-short", "name": "Short stay", "said": "1 x Short stay", "quantity": 1, "unit_price": ""}]


def test_a_cost_is_read_as_the_cost_never_the_price():
    keys = {f["key"] for f in extraction.schema_for("update_record")}
    assert {"base_price", "cost_of_sales"} <= keys
    raw = {"fields": {"cost_of_sales": {"value": 500, "confidence": 0.95, "span": "cost is £500"}}}
    read = extraction.check("update_record", raw, "cost is £500", RECORDS, TODAY)
    assert read["cost_of_sales"]["value"] == 500.0 and "base_price" not in read
    assert "cost" in extraction._SYSTEM and "never the price" in extraction._SYSTEM


def test_the_record_change_form_fills_a_said_cost_as_the_cost():
    from app.modules.agent.moredocs import _SAID_AS_COST
    assert _SAID_AS_COST.search("cost is £500") and _SAID_AS_COST.search("it costs me 20") and _SAID_AS_COST.search("cost of sales 30")
    assert not _SAID_AS_COST.search("change the price to £70")


@pytest.mark.parametrize("text", ["where's the invoice i just asked you to create", "where is the invoice", "why are you not creating the quotation?",
                                  "did you create the invoice?", "Why haven't you made the receipt", "any update on the quote?"])
def test_asking_about_work_in_progress_never_starts_it_again(text):
    assert intent.is_status_question(text)
    assert intent.is_question(text)
    supported = ["new_invoice", "enquiry_to_quote", "receipt_send"]
    assert intent.rule_capability(text, supported) is None


@pytest.mark.parametrize("text,cap", [("create an invoice for Joe", "new_invoice"), ("can you create a quotation?", "enquiry_to_quote"),
                                      ("need a receipt", "receipt_send"), ("send a receipt", "receipt_send")])
def test_real_requests_still_start_their_task(text, cap):
    assert not intent.is_status_question(text)
    assert intent.rule_capability(text, ["new_invoice", "enquiry_to_quote", "receipt_send"]) == cap


def test_the_agent_is_told_to_keep_what_was_said_and_report_work_in_progress():
    from app.modules.agent.chat_agent import SYSTEM
    for words in ("This conversation is your memory", "status question, never a new request", "Never start a second copy",
                  "never present another customer's draft"):
        assert words in SYSTEM
    assert "—" not in SYSTEM and "–" not in SYSTEM


def test_a_reminder_already_waiting_for_approval_is_never_prepared_twice():
    """Found by the sweep after the testers' sessions: the receipt defect's twin, for payment reminders."""
    env = Env()
    env.fin["invoices"] = [{"id": "o1", "customer_name": "Late One", "customer_email": "o1@example.test", "total_amount": 300, "status": "sent",
                            "reference": "INV-3", "due_date": "2026-11-01", "issued_at": "2026-10-01"}]
    first = env.submit(capability="payment_followup", channel="text", text="send a payment reminder")
    reminders = lambda: [r for r in env.store.runs.values() if r.get("workflow_key") == "payment_followup"]      # noqa: E731
    if not reminders():
        pytest.skip(f"no reminder was due in this fixture: {first.get('message')}")
    assert len(reminders()) == 1
    again = env.submit(capability="payment_followup", channel="text", text="send a payment reminder")
    assert len(reminders()) == 1
    assert again.get("duplicate") or "already" in (again.get("message") or "")      # the waiting one is pointed to
