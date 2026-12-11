"""Agent audit 05: how the Agent reads and behaves in conversation. Written up in an advisor's voice (voice.py) without ever
changing a fact; proactive about what needs the owner (attention.py); clean English when there is no AI model."""
from datetime import date

import pytest

from agent_trading_seed import seed
from app.modules.agent import attention, coordinator, voice
from app.modules.agent.chat_agent import _tidy, social_reply
from app.modules.agent.planner import Plan, Task
from test_agent import OWNER, Env, run
from test_goal_onboarding import world  # noqa: F401  (the fixture)

TODAY = date(2026, 10, 1)


# ── What needs the owner ──────────────────────────────────────────────────────────────────────────────────────────────

def test_what_needs_attention_is_read_from_the_records_most_urgent_first():
    env = Env()
    d = seed(env)
    found = attention.items(d, TODAY, waiting_approval=2)
    assert [x["key"] for x in found] == ["overdue", "approvals", "rfqs", "concentration"]
    assert found[0]["title"] == "£6,000.00 overdue from BrightTech Ltd" and found[0]["detail"] == "1 invoice, the oldest 6 days late"
    assert found[2]["detail"] == "the first from Harbour Hotels, needed by 5 Oct"
    assert attention.items({}, TODAY) == []


def test_a_greeting_leads_with_what_matters_and_offers_the_first_step():
    env = Env()
    found = attention.items(seed(env), TODAY, waiting_approval=1)
    said = social_reply("Good morning", [], found)
    assert said.startswith("Good morning. Three things need your attention:")
    assert "1. **£6,000.00 overdue from BrightTech Ltd**" in said and said.endswith("I can draft the payment reminders for your approval.")
    assert social_reply("thanks", [], found).startswith("You're welcome. Before you go, **£6,000.00 overdue")
    assert social_reply("hi", [], []) == "Hello. Nothing urgent needs your attention right now. What would you like to work on?"
    # in the middle of a task it keeps the thread, not a briefing
    assert social_reply("hi", [{"role": "agent", "text": "Which customer is it for?"}], found).endswith("pick up where we left off whenever you're ready.")


def test_the_greeting_reaches_the_owner_through_the_chat(world):
    env, _s, client, who = world
    who["user"] = OWNER
    seed(env)
    out = client.post("/agent/requests", json={"business_id": "A", "source_channel": "text", "text": "hello"}).json()
    assert out["message"].startswith("Hello.") and "£6,000.00 overdue from BrightTech Ltd" in out["message"]


# ── Clean English and layout without a model ──────────────────────────────────────────────────────────────────────────

def test_no_dashes_but_the_sentence_still_reads():
    assert _tidy("Between £1,000–£2,000 a month") == "Between £1,000 to £2,000 a month"
    assert _tidy("| Supplier | — |") == "| Supplier | None |"
    assert _tidy("Chase it now — today") == "Chase it now, today"


def test_several_tasks_are_reported_by_outcome_in_plain_sentences():
    tasks = [Task(id="t1", capability="add_customer", text="Add Greenfield Cleaning as a customer", status="done", message="Saved."),
             Task(id="t2", capability="enquiry_to_quote", text="create a £1,500 quotation", status="waiting_approval",
                  message="Drafted for your review. Nothing has been sent."),
             Task(id="t3", capability="new_proposal", text="prepare a website proposal", status="needs_input",
                  message="I still need: email address for Greenfield Cleaning.")]
    text = coordinator.reply_text(Plan(text="", tasks=tasks, review_before_send=True))
    assert text.startswith("1 of the 3 is done, and 2 need you.")
    assert "**Done**\n- **Add Greenfield Cleaning as a customer** (Business Operations): Saved." in text
    assert "**Waiting for your approval**\n- **Create a £1,500 quotation** (Quote-to-Cash): Drafted for your review." in text
    assert text.count("Nothing has been sent") == 1 and "drafts are below for you to review first" in text
    assert "I split this" not in text


def test_full_answers_keep_their_layout_under_proper_headings():
    long = "Here's your business health check.\n\n| Area | Rating |\n|---|---|\n| Cash | Weak |"
    tasks = [Task(id="t1", capability="health_check", text="give me a health check", status="answered", message=long),
             Task(id="t2", capability="record_gaps", text="tell me which records have gaps", status="answered", message=long)]
    text = coordinator.reply_text(Plan(text="", tasks=tasks))
    assert text.startswith("Here are all two answers.") or text.startswith("Here are all 2 answers.")
    assert "### Business health check\n\n" in text and "### Records with missing details" in text and "see below" not in text


# ── The advisor's voice: a better read, never a different fact ────────────────────────────────────────────────────────

ANSWER = {"kind": "answer", "message": "Your records show **2 risks** to the business, most serious first:\n\n1. **Late payments**: 1 overdue invoice "
                                       "worth £6,000.00.\n2. **Little cash in reserve**: £17,400.00 covers about 2.3 months of costs.",
          "actions": [{"label": "Remind customers whose invoices are overdue"}]}


class Scripted(list):
    """Replies the 'model' gives, in order; what it was sent is kept in .payloads."""
    def __init__(self):
        super().__init__()
        self.payloads = []


@pytest.fixture()
def model(monkeypatch):
    replies = Scripted()

    async def write(system, payload, user_id):
        replies.payloads.append(payload)
        return replies.pop(0)
    monkeypatch.setattr(voice, "available", lambda: True)
    monkeypatch.setattr(voice, "_write", write)
    return replies


def test_the_voice_rewrites_an_answer_when_every_figure_is_one_it_was_given(model):
    env = Env()
    seed(env)
    model.append("Two things put the business at risk right now.\n\n1. **Late payments**: BrightTech owes **£6,000.00**, now overdue.\n"
                 "2. **A thin cash reserve**: **£17,400.00** covers about 2.3 months of costs.\n\nShall I draft the reminder for your approval?")
    out = run(voice.polish(env.orch, {"id": OWNER}, "A", dict(ANSWER), "where are my risks?"))
    assert out["voiced"] is True and out["message"].startswith("Two things put the business at risk")
    assert out["facts_message"] == ANSWER["message"] and out["actions"] == ANSWER["actions"]
    sent = model.payloads[0]
    assert sent["FACTS"]["answer_as_worked_out"] == ANSWER["message"] and sent["ATTENTION"][0]["what"].startswith("£6,000.00 overdue")


@pytest.mark.parametrize("bad", [
    "Two risks. BrightTech owes **£6,500.00**, overdue.",                     # a changed figure
    "Two risks. Your cash of £17,400.00 lasts 4.1 months.",                   # a new figure
    "I've sent the reminder to BrightTech for the £6,000.00.",                # a claim of an action never taken
    "<thinking>notes</thinking> Two risks.",                                  # tags
])
def test_the_voice_is_thrown_away_when_it_changes_a_fact(model, bad):
    env = Env()
    seed(env)
    model.append(bad)
    out = run(voice.polish(env.orch, {"id": OWNER}, "A", dict(ANSWER), "where are my risks?"))
    assert out["message"] == ANSWER["message"] and not out.get("voiced")


def test_a_question_the_owner_must_answer_is_never_dropped(model):
    env = Env()
    asked = {"kind": "answer", "message": "To compare hiring with not hiring I need a few figures that aren't on record yet. "
                                          "What are your monthly running costs now, and your monthly sales?" + " " * 60}
    model.append("Hiring looks promising. I'll work it out for you shortly.")
    out = run(voice.polish(env.orch, {"id": OWNER}, "A", dict(asked), "can we hire?"))
    assert out["message"] == asked["message"]


def test_without_an_ai_provider_the_answer_is_exactly_as_worked_out(monkeypatch):
    env = Env()
    monkeypatch.setattr(voice, "available", lambda: False)
    out = run(voice.polish(env.orch, {"id": OWNER}, "A", dict(ANSWER), "where are my risks?"))
    assert out == ANSWER


def test_short_answers_and_forms_are_left_alone(model):
    env = Env()
    short = {"kind": "answer", "message": "I can't find invoice 105 in your records."}
    form = {"kind": "workflow", "message": "", "run": {"id": "r1"}}
    assert run(voice.polish(env.orch, {"id": OWNER}, "A", dict(short), "show invoice 105")) == short
    assert run(voice.polish(env.orch, {"id": OWNER}, "A", dict(form), "invoice them")) == form
    assert model.payloads == []
