import asyncio
from unittest.mock import AsyncMock
import pytest
from app.modules.agent import assessment_summary, chat_agent, converse, readiness_chat, router
from app.modules.agent.router import AgentRequestIn
from test_agent import Env, OWNER


@pytest.fixture
def world(monkeypatch):
    env=Env()
    user={"id":OWNER,"email":OWNER}
    subjects=[{"id":"new","title":"New case","data":{"funding_options":[]}},
              {"id":"pinned","title":"Pinned loan","data":{"funding_options":[{"title":"Saved lender","route":"loan","text":"Working capital","source":{"url":"https://lender.example/loan","publisher":"Lender"}}]}},
              {"id":"other","title":"Other case","data":{"funding_options":[{"title":"Other grant","source":{"url":"https://other.example/grant"}}]}}]
    monkeypatch.setattr(router,"_subjects_with_summary",AsyncMock(return_value=subjects))
    monkeypatch.setattr(assessment_summary,"current",AsyncMock(return_value={"case_id":"pinned"}))
    monkeypatch.setattr(converse,"options_found",lambda *args,**kwargs:None)
    return env,user,subjects


def test_saved_options_follow_current_case_with_source_and_no_ai_charge(world,monkeypatch):
    env,user,_=world
    ask=AsyncMock(side_effect=AssertionError("Must not call model"))
    monkeypatch.setattr(chat_agent,"_ask",ask)
    body=AgentRequestIn(business_id="A",text="what are my funding options?")
    out=asyncio.run(chat_agent.turn(env.orch,user,body,env.businesses["A"]["data"]))
    assert out["cards"][0]["case_id"] == "pinned"
    options=out["cards"][0]["options"]
    assert [o["url"] for o in options] == ["https://lender.example/loan"]
    assert not env.meter.charges
    ask.assert_not_called()


def test_no_options_is_distinct_from_failed_lookup_and_never_starts_research(world):
    env,user,_=world
    out=asyncio.run(readiness_chat.saved_funding_options_reply(env.orch,user,"A","new"))
    assert "no sourced funding options saved" in out["message"]
    assert out["cards"][0]["options"] == []
    assert not env.meter.charges


def test_paid_preparation_searches_missing_sources_without_another_confirmation(world,monkeypatch):
    env,user,_=world
    env.businesses['A']['data']['funding_preparation_bundles']={'new':{'charged':60}}
    search=AsyncMock(return_value={'message':'Searching included funding sources','cards':[{'type':'progress'}]})
    monkeypatch.setattr(converse,'_ask_do_all',search)
    out=asyncio.run(readiness_chat.saved_funding_options_reply(env.orch,user,'A','new'))
    search.assert_awaited_once()
    assert search.call_args.kwargs['only']==converse.OPTIONS_ONLY
    assert out['message']=='Searching included funding sources'
    assert not env.meter.charges


def test_fresh_source_quote_keeps_the_paid_case_coverage(world,monkeypatch):
    from app.modules.agent import goal_router,research
    env,user,_=world
    monkeypatch.setattr(goal_router,'get_orchestrator',lambda:env.orch)
    monkeypatch.setattr(env.orch.rt.meter,'plan',AsyncMock(return_value='decision_engine'))
    monkeypatch.setattr(research,'priced_plan',lambda *a,**k:{'topics':[{'label':'Funding sources','topic':'route_loan'}], 'items':[],'waiting':[],'price':20})
    monkeypatch.setattr(research,'health',lambda:{'connected':True})
    monkeypatch.setattr(research,'reuse_for',lambda *a,**k:None)
    data={'funding_preparation_bundles':{'new':{'charged':60}}}
    out=asyncio.run(goal_router._premium_quote(user,'need_funding',{'premium_next_action':{'label':'Research'},'blockers':[]},{},data,only=['materials'],fresh=True,case_id='new'))
    assert out['allowed'] and out['cost']==out['max']==0


def test_failed_lookup_and_retry_do_not_charge_or_claim_no_options(world,monkeypatch):
    env,user,_=world
    monkeypatch.setattr(router,"_subjects_with_summary",AsyncMock(side_effect=RuntimeError("Database unavailable")))
    for _ in range(2):
        body=AgentRequestIn(business_id="A",text="Show my funding options again")
        out=asyncio.run(chat_agent.turn(env.orch,user,body,env.businesses["A"]["data"]))
        assert "couldn't load" in out["message"] and "no credits" in out["message"]
        assert "cards" not in out
    assert not env.meter.charges


def test_explicit_case_never_shows_another_cases_sources(world):
    env,user,_=world
    out=asyncio.run(readiness_chat.saved_funding_options_reply(env.orch,user,"A","other"))
    assert out["cards"][0]["case_id"] == "other"
    assert [o["url"] for o in out["cards"][0]["options"]] == ["https://other.example/grant"]
