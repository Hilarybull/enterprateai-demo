"""The browser QA of 22 Dec 2026 on 80f1f740: what it found, held here. A stand-in model; no real model, search or charge."""
from test_goal_onboarding import world, run  # noqa: F401
from test_round14_converse_funding import _Model, no_background_connections, talk as funding_talk, _case  # noqa: F401
from test_round14_converse_launch import talk as launch_talk, _make_plan, _plans  # noqa: F401
from app.modules.agent import converse, goals
from app.modules.agent.orchestrator import _generic_ask


# Critical: "I run a cleaning company" opened a launch chat, and every later message got the launch plan list
def test_running_a_business_is_never_launching_one():
    for said in ("I run a commercial cleaning company in London with 12 staff.",
                 "Hi, I'm Tom, I run a small bookkeeping practice in Leeds. do I need to register for VAT?", "we're running a busy salon"):
        assert (goals.resolve(text=said) or {}).get("goal_key") != "launch", said
    for said in ("I want to run a cafe in Leeds", "thinking of starting a bakery", "help me launch my business", "start running a coffee van"):
        assert (goals.resolve(text=said) or {}).get("goal_key") == "launch", said


def test_the_plan_list_never_replaces_an_answer(launch_talk):
    env, ask, model = launch_talk
    _make_plan(env)
    _make_plan(env, name="Mobile detailing")
    model.replies += [{"say": "Done.", "plan": None}, {"say": "The UK VAT threshold is **£90,000** of taxable turnover a year.", "plan": None}]
    assert ask("Let's launch in Lagos")["message"].startswith("You have 2 launch plans")      # asked about launching: which plan
    out = ask("whats the VAT threshold in the UK")
    assert out["message"].startswith("The UK VAT threshold") and "launch plans" not in out["message"]


def test_whats_left_is_answered_never_turned_into_the_research_offer(launch_talk):
    env, ask, model = launch_talk
    made = _make_plan(env)
    model.replies += [{"say": "Your plan is at an early stage.", "plan": str(made["id"])},
                      {"say": "Three things are left: your customer, your price and your opening date. I'll research the rest for you.",
                       "plan": str(made["id"]), "do_all": True}]
    ask("How ready is my launch?")
    out = ask("what's left?")
    assert out["message"].startswith("Three things are left")
    assert not any(str(a.get("label") or "").startswith("Start") for a in out.get("actions") or [])
    assert "open_items" in model.prompts[1]["PLANS"][0] or "things_to_do" in model.prompts[1]["PLANS"][0]


# B-02: a bare answer that would overwrite the saved case is shown first; the owner's own words are saved at once
def test_a_bare_answer_changing_the_case_is_asked_first(funding_talk):
    env, ask, model, cid = funding_talk
    model.replies += [{"say": "Is it still the same amount?"}, {"say": "Updated.", "change": {"target_amount": 20000}}]
    ask("How ready am I for funding?")
    out = ask("about 20k")
    assert out["message"].startswith("Shall I change your case: amount £50,000 to £20,000")
    assert [a["label"] for a in out["actions"]][:2] == ["Apply", "Cancel"] and float(_case(env, cid)["target_amount"]) == 50000
    ask("Apply")
    assert float(_case(env, cid)["target_amount"]) == 20000


def test_a_correction_in_their_own_words_is_saved_at_once(funding_talk):
    env, ask, model, cid = funding_talk
    model.replies += [{"say": "You're getting there."}, {"say": "Done.", "change": {"target_amount": 35000}}]
    ask("How ready am I for funding?")
    out = ask("actually make it 35k")
    assert float(_case(env, cid)["target_amount"]) == 35000 and out["message"].startswith("Updated amount")


# A-02: "something with food" is asked about, never priced
def test_a_vague_idea_is_not_an_idea_yet():
    for said in ("something with food", "something in tech", "idk something with kids"):
        assert _generic_ask(said), said
    for said in ("home cooked west african meals delivered to office workers in manchester", "a bakery", "coffee cart", "something like a dog grooming van"):
        assert not _generic_ask(said), said


# B-04: numbered steps kept as lines; the same next step never added twice
def test_replies_keep_their_lines_and_the_next_step_is_said_once():
    assert converse.tidy("Here's how:\n\n\n1.  **Finish the forecast.**\n2. Get  quotes.") == "Here's how:\n\n1. **Finish the forecast.**\n2. Get quotes."
    case = {"summary": {"next_action": {"title": "Complete the monthly cash forecast: opening cash, receipts and payments"}}}
    said = converse.with_next_step("Nothing bad happens if you leave it.", case, [])
    assert "start with this" in said
    turns = [{"role": "agent", "text": said}]
    assert converse.with_next_step("You can come back any time.", case, [], turns=turns) == "You can come back any time."
    assert converse.with_next_step("Your monthly cash forecast is the main gap.", case, []) == "Your monthly cash forecast is the main gap."


def test_whats_left_is_recognised():
    for said in ("what's left?", "whats left", "what do I still need to do?", "what else is outstanding", "what's next?"):
        assert converse.asks_left(said), said
    assert not converse.asks_left("how much is left in my account after the loan")
