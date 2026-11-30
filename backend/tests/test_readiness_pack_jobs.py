import asyncio
from unittest.mock import AsyncMock
import pytest
from app.modules.agent import readiness_packs
from app.modules.agent.readiness_chat import pack_status
from app.modules.readiness import materials
from test_agent import Env, OWNER, run
from test_readiness import funding_case, launch, assess, F, L


@pytest.mark.parametrize("topic",["funding","launch"])
def test_pack_prepares_all_documents_and_repeat_is_idempotent(topic):
    env=Env(plan="decision_engine")
    svc,cid = funding_case(env,documents=False) if topic=="funding" else launch(env)
    kind=F if topic=="funding" else L
    assess(svc,cid,kind)
    async def scenario():
        card=await readiness_packs.start(env.orch,{"id":OWNER},"A",topic,cid)
        assert card["pack"]["status"] == "preparing"
        await asyncio.gather(*list(readiness_packs._TASKS))
        docs=await svc.store.list("artifacts","A",subject_id=cid)
        assert {doc["kind"] for doc in docs} == set(materials.KINDS[kind])
        assert len(docs) == len(materials.KINDS[kind])
        assert env.businesses["A"]["data"]["readiness_pack_jobs"][readiness_packs.key(topic,cid)]["status"] == "prepared"
        await readiness_packs.start(env.orch,{"id":OWNER},"A",topic,cid)
        await asyncio.gather(*list(readiness_packs._TASKS))
        assert len(await svc.store.list("artifacts","A",subject_id=cid)) == len(docs)
        assert not env.meter.charges
    run(scenario())


def test_partial_pack_failure_is_persisted_and_retry_finishes_without_losing_saved_document(monkeypatch):
    env=Env(plan="decision_engine")
    svc,cid=funding_case(env,documents=False)
    assess(svc,cid)
    generate=svc.generate_material
    calls=[]
    async def unreliable(*args,**kwargs):
        calls.append(args[4])
        if len(calls)==2: raise RuntimeError("Connection failed")
        return await generate(*args,**kwargs)
    monkeypatch.setattr(svc,"generate_material",unreliable)
    async def scenario():
        await readiness_packs.start(env.orch,{"id":OWNER},"A","funding",cid)
        await asyncio.gather(*list(readiness_packs._TASKS))
        job=env.businesses["A"]["data"]["readiness_pack_jobs"][readiness_packs.key("funding",cid)]
        assert job["status"] == "failed" and job["completed"] == 1
        before=await svc.store.list("artifacts","A",subject_id=cid)
        await readiness_packs.start(env.orch,{"id":OWNER},"A","funding",cid)
        await asyncio.gather(*list(readiness_packs._TASKS))
        after=await svc.store.list("artifacts","A",subject_id=cid)
        assert len(after)==6
        assert before[0]["id"] in {doc["id"] for doc in after}
        assert not env.meter.charges
    run(scenario())


def test_prepared_packs_are_in_the_shared_document_list_without_cross_workspace_leaks():
    from app.modules.agent.readiness_packs import document_rows
    env=Env(plan="decision_engine")
    svc,cid=funding_case(env,documents=False)
    assess(svc,cid)
    run(svc.generate_material(OWNER,"A",F,cid,"executive_summary"))
    rows=run(document_rows(env.orch,{"id":OWNER},"A"))
    assert any(row["kind"]=="funding_pack_draft" and cid in row["to"] for row in rows)
    from app.modules.readiness.service import Denied
    with pytest.raises(Denied):
        run(document_rows(env.orch,{"id":OWNER},"B"))


def test_only_full_readiness_preparation_queues_the_included_pack(monkeypatch):
    from app.modules.agent import goal_router, assessment_summary, converse_launch
    env=Env(plan="decision_engine")
    calls=[]
    monkeypatch.setattr(goal_router,"get_orchestrator",lambda:env.orch)
    monkeypatch.setattr(assessment_summary,"feed",AsyncMock(return_value={}))
    monkeypatch.setattr(converse_launch,"_fill_rest",AsyncMock(return_value={}))
    async def prepare(*args,**kwargs): calls.append((args[3],args[4]));return {}
    monkeypatch.setattr(readiness_packs,"start",prepare)
    async def scenario():
        for goal,topic in [("need_funding","funding"),("launch","launch")]:
            record={"id":goal,"case_id":"case","goal":goal,"status":"review","items":[],"answers":{}}
            goal_router._fill_case_later({"id":OWNER},"A",goal,record,"case")
            await goal_router.filling(goal)
            goal_router._fill_case_later({"id":OWNER},"A",goal,{**record,"id":goal+"-options","only":["route_loan"]},"case")
            await goal_router.filling(goal+"-options")
        assert calls == [("funding","case"),("launch","case")]
    run(scenario())


@pytest.mark.parametrize("topic,kind",[("funding",F),("launch",L)])
def test_a_new_review_assessment_refreshes_pack_documents_even_when_the_figures_are_unchanged(topic,kind):
    env=Env(plan="decision_engine")
    svc,cid=funding_case(env,documents=False) if topic=="funding" else launch(env)
    assess(svc,cid,kind)
    async def scenario():
        await readiness_packs.start(env.orch,{"id":OWNER},"A",topic,cid)
        await asyncio.gather(*list(readiness_packs._TASKS))
        before=await svc.store.list("artifacts","A",subject_id=cid)
        await svc.request_assessment(OWNER,"A",kind,cid,idempotency_key="new-owner-review")
        card=await readiness_packs.start(env.orch,{"id":OWNER},"A",topic,cid)
        assert card["pack"]["status"] == "preparing"
        await asyncio.gather(*list(readiness_packs._TASKS))
        after=await svc.store.list("artifacts","A",subject_id=cid)
        assert len(after) > len(before)
        assert len([doc for doc in after if doc.get("status") != "superseded"]) == len(materials.KINDS[kind])
        assert not env.meter.charges
    run(scenario())
