"""The team's retest of 21 Dec (Claude in Chrome, workspace Realtouch Research and Consulting): what it found, held."""
import inspect
import re
from datetime import datetime, timezone
from pathlib import Path

from test_goal_onboarding import world  # noqa: F401
from test_round14_converse_idea import talk  # noqa: F401
from app.modules.agent import chat_agent, converse, orchestrator, procurement, reply_billing, router

FRONT = Path(__file__).resolve().parents[2] / "frontend" / "src"


# ── G-01: "Nothing was charged" while 2 credits went ──────────────────────────────────────────────────────────────────

def test_a_reply_that_could_not_be_written_is_never_charged():
    out = router._no_answer()
    assert out["credit_free"] is True and not reply_billing.billable(out)
    assert "Nothing was charged" in out["message"]


def test_the_ai_service_being_down_is_said_plainly_and_never_charged():
    class RateLimitError(Exception):
        status_code = 429
    for exc in (Exception("Error code: 400 - Your credit balance is too low to access the Anthropic API"),
                RateLimitError("rate limited"), Exception("Error code: 529 overloaded_error"),
                Exception("insufficient_quota")):
        said = chat_agent._provider_unavailable(exc)
        assert said and "isn't available right now" in said and "OpenAI" not in said, exc
        out = router._no_answer(exc)
        assert out["message"] == said and not reply_billing.billable(out)
    assert chat_agent._provider_unavailable(ValueError("a bug in our code")) is None


def test_the_provider_down_reply_in_the_agent_turn_is_free():
    src = inspect.getsource(chat_agent.turn)
    assert '"credit_free": True, "message": unavailable' in src


# ── C-02: "maybe the 15th" became 15 December, already gone ───────────────────────────────────────────────────────────

def test_every_model_prompt_is_given_today_in_words():
    now = datetime(2026, 12, 21, 9, 45, tzinfo=timezone.utc)
    said = converse.today_said(now)
    assert said.startswith("Monday 21 December 2026.") and "after today" in said
    from app.modules.agent import converse_idea, converse_launch
    for mod in (converse, converse_launch, converse_idea):
        assert '"TODAY": today_said(now)' in inspect.getsource(mod), mod.__name__
    assert 'context["today"] = today_said(' in inspect.getsource(chat_agent.turn)


# ── B-04: the same "I'd start with this" added to four replies, after a question ───────────────────────────────────────

def test_the_next_step_is_never_added_after_a_question_or_when_already_said():
    case = {"summary": {"next_action": {"title": "Check the amount and date in Your answers, then save."}}}
    asked = "What's the grant for? If it's the van, it helps to know whether it'll be electric."
    assert converse.with_next_step(asked, case) == asked
    already = "The step still open: check the amount and date in Your answers, then save. Worth doing today."
    assert converse.with_next_step(already, case) == already
    plain = "Your case is at 84/100."
    assert "I'd start with this: check the amount and date" in converse.with_next_step(plain, case)


# ── A-01, A-04: a choice's default was filled in without asking ───────────────────────────────────────────────────────

def test_which_idea_and_what_the_plan_is_for_have_no_default_to_fill_in():
    for fn in (orchestrator.Orchestrator._idea_questions, orchestrator.Orchestrator._plan_questions):
        src = inspect.getsource(fn)
        assert '"default": "business"' not in src, fn.__name__


def test_a_plan_for_it_is_for_the_idea_being_talked_about():
    src = inspect.getsource(orchestrator.Orchestrator._plan_questions)
    assert '"plan_for": "new", "idea": idea' in src and "for it" in src
    assert "return None      # nothing left to ask" in src


def test_the_chat_takes_a_typed_idea_as_the_new_one_and_understands_everyday_choices():
    chat = (FRONT / "components" / "BusinessAssistant.jsx").read_text(encoding="utf-8")
    assert "planning: /\\b(me|myself|us" in chat      # "just for me" is "Me and my team, to plan"
    assert "Pick one: ${" not in chat      # never a run-on list of the options


# ── G-02: a new chat inherited the last chat's open question ──────────────────────────────────────────────────────────

def test_a_new_chat_starts_a_new_thread():
    src = inspect.getsource(chat_agent.turn)
    assert 'getattr(body, "history", None) == []' in src and "turns = []" in src


# ── C-01, D-01: two buttons with the same words; "I found 6" then five listed ────────────────────────────────────────

def test_launch_plan_buttons_are_told_apart():
    from app.modules.agent import converse_launch
    src = inspect.getsource(converse_launch)
    assert "short.count(s) > 1" in src


def test_can_i_apply_is_matched_to_the_business_and_the_count_shown_is_said():
    src = inspect.getsource(procurement)
    pattern = re.search(r'matches_business = bool\(re\.search\(r"(.+?)", text', src).group(1)
    assert re.search(pattern, "what tenders can I apply for?", re.I)
    assert 'f"Here are {len(lines)} of them" if total > len(lines)' in src


def test_the_case_card_never_ends_in_two_full_stops():
    page = (FRONT / "pages" / "AgentCentrePage.jsx").read_text(encoding="utf-8")
    assert page.count('next_action.title).replace(/\\.+$/, "")}.`') == 2


# ── A-03: the idea's risk was answered with a customer's share of revenue ────────────────────────────────────────────

def test_the_biggest_risk_asked_about_an_idea_is_the_ideas_own(talk):
    env, ask, model, client = talk
    model.replies += [{"say": "Fair."}, {"say": "Your biggest risk is that demand is unproven."}]
    ask("Is my service idea worth it?")
    out = ask("what's my biggest risk?")
    assert "demand is unproven" in out["message"] and len(model.prompts) == 2


def test_only_a_bare_risk_question_in_an_open_topic_is_the_topics():
    from app.modules.agent import coordinator
    now = datetime(2026, 12, 21, 9, 30, tzinfo=timezone.utc)
    known = {"agent_conversations": {"u": {"topic": "idea", "at": now.isoformat()}}}
    for said in ("what's my biggest risk?", "whats the main risk", "So, what are the risks with this idea?"):
        assert coordinator.topic_risk(said, known, "u", now) == "idea", said
        assert coordinator.topic_risk(said, {}, "u", now) is None
    for said in ("what's my biggest customer risk?", "what is my cash risk", "run a risk check"):
        assert coordinator.topic_risk(said, known, "u", now) is None, said
