"""QA 20 Dec: the team's findings on the live build, each held here so it cannot come back.

  * "want to validate an idea" ran a paid Idea Validation on the words "Want to validate an idea", never asking what the idea was;
  * funding went round in circles: "I need funding", then "I'd like a grant", was asked amount, purpose and currency again,
    with "I need funding" and "Am I ready to launch?" offered as buttons under the question;
  * the launch reply was a wall of text with a 16-item list under it;
  * "there are proposal requests on the marketplace" started a new proposal ("Which customer is it for?"), and the Agent
    said it couldn't see public Marketplace requests at all;
  * "what tenders can I apply for?" and "Show all open public tenders in this chat" found nothing, while the dashboard
    listed five.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.modules.agent import chat_agent, conductor, converse, intent
from app.modules.agent.orchestrator import _generic_ask
from test_agent import Env, run

NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)


# ── Idea validation asks what the idea is ──────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("said", ["Want to validate an idea", "want to validate an idea", "I would like to validate my business idea please",
                                  "Validate my idea", "can you check an idea"])
def test_a_bare_request_is_never_the_idea(said):
    assert _generic_ask(said)


def test_a_real_idea_is_still_an_idea():
    assert not _generic_ask("a drone cleaning service for offices in Abuja")


def test_the_request_words_are_never_saved_as_the_idea_and_the_agent_is_told_to_ask():
    env = Env()
    out = run(conductor._save_idea(env.orch, "A", {"description": "Want to validate an idea"}))
    assert out["saved"] is False and "ask" in out["note"].lower() and "idea" in out["note"].lower()
    saved = ((env.businesses["A"]["data"].get("quick_check_answers") or {}).get("test_idea") or {}).get("answers") or {}
    assert saved.get("description") != "Want to validate an idea"


def test_a_real_idea_with_the_request_is_saved():
    env = Env()
    out = run(conductor._save_idea(env.orch, "A", {"description": "Mobile shoe polishing for corporate offices"}))
    assert out["saved"] is True and out["idea"] == "Mobile shoe polishing for corporate offices"


def test_no_validation_starts_on_a_saved_request_instead_of_an_idea():
    known = {"quick_check_answers": {"test_idea": {"answers": {"description": "Want to validate an idea"}}}}
    out = run(conductor._idea_validation({"id": "u"}, "A", {"start": True}, None, known))
    assert out["saved"] is False and "ask what the idea is" in out["note"]


def test_the_idea_tools_tell_the_model_to_ask_first():
    tools = {t["name"]: t for t in chat_agent.TOOLS} if hasattr(chat_agent, "TOOLS") else {t["name"]: t for t in chat_agent._TOOLS}
    assert "never the request itself" in tools["save_idea"]["description"]
    assert "what the idea is" in tools["run_idea_validation"]["description"]


# ── Funding: what was said is kept, and only what is missing is asked ─────────────────────────────────────────────────────

def test_a_grant_said_after_i_need_funding_is_kept_and_only_the_amount_is_asked():
    turns = [{"role": "owner", "text": "I need funding"}, {"role": "agent", "text": "How much do you need?"}]
    need = converse.start_need({}, {}, "I'd like a grant.", turns, NOW, {})
    assert need == {"route_preference": "grant"}
    ask = converse.need_question(need, {})
    assert ask == "Got it, a grant. How much do you need?"
    assert "currency" not in ask.lower() and "what it's for" not in ask.lower()


def test_the_amount_answered_is_read_as_the_answer_and_then_only_the_purpose_is_asked():
    held = {"route_preference": "grant"}
    turns = [{"role": "agent", "text": "Got it, a grant. How much do you need?"}]
    need = converse.start_need(held, {}, "£20,000", turns, NOW, {})
    assert need["route_preference"] == "grant" and float(need["target_amount"]) == 20000 and need.get("currency") == "GBP"
    assert converse.need_question(need, {}).endswith("What will the money be for?")
    assert "a grant of £20,000" in converse.need_question(need, {})


def test_the_purpose_answered_completes_the_need():
    held = {"route_preference": "grant", "target_amount": 20000.0, "currency": "GBP"}
    turns = [{"role": "agent", "text": "Got it, a grant of £20,000. What will the money be for?"}]
    need = converse.start_need(held, {}, "stock for the new shop", turns, NOW, {})
    assert need["purpose"] == "stock for the new shop" and float(need["target_amount"]) == 20000


def test_a_reply_that_is_not_an_answer_is_never_taken_as_the_purpose():
    turns = [{"role": "agent", "text": "What will the money be for?"}]
    for said in ("why?", "not sure", "ok", "50000"):
        assert "purpose" not in converse.start_need({"target_amount": 1.0}, {}, said, turns, NOW, {})


class _Model:
    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    async def generate_text(self, **kw):
        self.prompts.append(json.loads(kw["prompt"]))
        return type("R", (), {"text": json.dumps(self.replies.pop(0))})()


def test_the_funding_conversation_keeps_the_grant_and_offers_no_unrelated_buttons(monkeypatch):
    env = Env()
    from app.modules.agent import router
    async def no_cases(*_a, **_k):
        return []
    monkeypatch.setattr(router, "_subjects_with_summary", no_cases)
    from app.modules.agent import assessment_summary
    async def nothing(*_a, **_k):
        return {}
    monkeypatch.setattr(assessment_summary, "current", nothing)
    async def free(orch, user, call):
        return await call()
    monkeypatch.setattr(converse, "paid_reply", free)
    owner = {"id": env.businesses["A"]["owner"]}
    say = lambda text, model: run(converse.turn(orch=env.orch, user=owner, business_id="A", text=text, llm=model, now=NOW))      # noqa: E731
    first = say("I need funding", _Model({"say": "Happy to help. How much do you need, what is it for, and which currency?", "change": {}}))
    assert first["message"] == "How much do you need?" and first["actions"] == []
    second = say("I'd like a grant.", _Model({"say": "How much do you need and what is it for?", "change": {"route_preference": "grant"}}))
    assert second["message"] == "Got it, a grant. How much do you need?" and second["actions"] == []
    convo = env.businesses["A"]["data"]["agent_conversations"][str(owner["id"])]
    assert convo["draft_need"] == {"route_preference": "grant"}
    third = say("£20,000", _Model({"say": "What is it for?", "change": {"target_amount": 20000}}))
    assert "What will the money be for?" in third["message"] and "How much" not in third["message"]


def test_no_next_step_buttons_go_under_a_question():
    assert converse.asks_owner("Got it, a grant. How much do you need?")
    assert converse.asks_owner("Which one should I use? **")
    assert not converse.asks_owner("Your funding case is at 40/100.")


# ── Launch: short replies, the long list folded ────────────────────────────────────────────────────────────────────────────

def test_replies_are_kept_short_and_never_preview_later_questions():
    assert "never list or preview the questions" in converse._MANNER and "two to four sentences" in converse._MANNER


def test_the_take_it_off_your_hands_paragraph_is_not_added_on_top_of_a_question():
    got = {}
    say, actions = converse.offer_things_left("Where will you sell it? Your launch score is 2/100 so far, with 16 things to do", got, [])
    assert "off your hands" not in say and actions[-1]["label"] == "Go ahead"
    say2, _ = converse.offer_things_left("Your launch score is 2/100 so far, with 16 things to do.", {}, [])
    assert "off your hands" in say2      # said once, when nothing else is being asked


def test_the_readiness_list_in_the_chat_is_folded():
    src = (Path(__file__).resolve().parents[2] / "frontend/src/components/agent/ReadinessTasks.jsx").read_text(encoding="utf-8")
    assert "const FOLDED = 3" in src and "Show all ${item.items.length} items" in src


# ── Marketplace: talked about, looked up, never a new proposal ─────────────────────────────────────────────────────────────

SUPPORTED = ["new_proposal", "enquiry_to_quote", "new_invoice", "new_contract"]


@pytest.mark.parametrize("said", ["there are proposal requests on the marketplace", "there are open proposal re",
                                  "what proposals are open on the marketplace?", "what tenders can I apply for?",
                                  "Show all open public tenders in this chat", "any open RFQs?"])
def test_marketplace_talk_is_looked_up_never_started_as_a_task(said):
    assert intent.asks_to_look(said)
    assert intent.rule_capability(said, SUPPORTED) is None


@pytest.mark.parametrize("said,cap", [("draft a proposal for Acme", "new_proposal"), ("send a proposal to Delta", "new_proposal"),
                                      ("write a proposal in response to the marketplace request from Acme", "new_proposal"),
                                      ("create a quotation for Bob", "enquiry_to_quote")])
def test_a_document_asked_for_still_starts(said, cap):
    assert intent.rule_capability(said, SUPPORTED) == cap


def test_the_agent_can_read_public_proposal_requests_with_links_and_not_its_own():
    class _Service:
        async def list_public_proposal_requests(self, **kw):
            return {"items": [{"id": "r1", "title": "Office cleaning", "company_name": "Delta", "description": "Weekly clean", "workspace_id": "B"},
                              {"id": "r2", "title": "Our own", "company_name": "Us", "workspace_id": "A"}], "total": 2}
    out = run(chat_agent._proposal_requests(_Service(), "A", "", 1))
    assert [i["title"] for i in out["items"]] == ["Office cleaning"]
    assert out["items"][0]["link"] == "/marketplace/request/r1" and out["browse_all"] == "/marketplace"


def test_the_marketplace_tool_offers_proposal_requests_and_the_prompt_says_to_look():
    tool = next(t for t in (getattr(chat_agent, "TOOLS", None) or chat_agent._TOOLS) if t["name"] == "marketplace_listings")
    assert {"proposal_requests", "inbound_requests"} <= set(tool["input_schema"]["properties"]["mode"]["enum"])
    assert "never a request to draft a proposal" in chat_agent.SYSTEM


# ── Tenders: filler words are never the search ────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("said", ["what tenders can I apply for?", "Show all open public tenders in this chat",
                                  "what tenders are available for me?", "View available tenders"])
def test_filler_words_are_never_searched_for(said):
    from app.modules.tenders.service import conversation_filters
    assert conversation_filters(said, None, None) == ("", "open")


def test_a_real_tender_search_keeps_its_words():
    from app.modules.tenders.service import conversation_filters
    assert conversation_filters("cleaning tenders in London", None, None) == ("cleaning London", "open")
