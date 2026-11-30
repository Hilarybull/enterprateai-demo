import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace


from app.modules.agent import reply_jobs, chat_actions, router
from app.modules.agent.router import AgentRequestIn
from test_agent import Env, OWNER, run


def saved_run(env, *, job_id="job", workflow="business_plan_draft", run_id="run", owner=OWNER):
    stamp=datetime.now(timezone.utc).isoformat()
    value={"id":run_id,"business_id":"A","requester_id":owner,"workflow_key":workflow,"capability":workflow,
        "title":"Saved result","status":"succeeded","created_at":stamp,"updated_at":stamp,"summary":"Ready for review",
        "state":{"reply_job_id":job_id,"draft":{"id":"draft","status":"pending"},"outcome":{}}}
    env.store.runs[run_id]=value
    return value


def test_interrupted_reply_recovers_its_exact_saved_result_without_starting_or_charging_again():
    env=Env();saved_run(env)
    env.businesses["A"]["data"]["agent_reply_jobs"]={"job":{"state":"failed","user_id":OWNER,"created_at":datetime.now(timezone.utc).isoformat()}}
    result=run(reply_jobs.status(env.orch,{"id":OWNER},"A","job"))
    assert result["state"] == "complete"
    assert result["result"]["run"]["review"]["draft_id"] == "draft"
    assert len(env.store.runs) == 1 and not env.meter.charges


def test_legacy_validation_recovery_requires_one_unique_task_in_the_original_request_window():
    env=Env();saved=saved_run(env,job_id=None,workflow="idea_validation")
    job={"state":"failed","user_id":OWNER,"user_message":"Start the idea validation",
         "created_at":(datetime.now(timezone.utc)-timedelta(seconds=5)).isoformat()}
    env.businesses["A"]["data"]["agent_reply_jobs"]={"job":job}
    assert run(reply_jobs.status(env.orch,{"id":OWNER},"A","job"))["state"] == "complete"
    saved_run(env,job_id=None,workflow="idea_validation",run_id="other")
    assert run(reply_jobs.status(env.orch,{"id":OWNER},"A","job"))["state"] == "failed"


def test_stopped_jobs_and_other_peoples_tasks_are_never_recovered():
    env=Env();saved_run(env,owner="other-person")
    job={"state":"failed","user_id":OWNER,"created_at":datetime.now(timezone.utc).isoformat()}
    env.businesses["A"]["data"]["agent_reply_jobs"]={"job":job}
    assert run(reply_jobs.status(env.orch,{"id":OWNER},"A","job"))["state"] == "failed"
    saved_run(env);job["stop_requested"]=True
    assert run(reply_jobs.status(env.orch,{"id":OWNER},"A","job"))["state"] == "failed"


def test_chat_recovery_only_returns_the_owners_result_for_that_chat():
    env=Env();saved_run(env)
    env.businesses["A"]["data"]["agent_reply_jobs"]={"job":{"state":"failed","user_id":OWNER,"chat_id":"original-chat","created_at":datetime.now(timezone.utc).isoformat()}}
    assert run(reply_jobs.recovered_for_chat(env.orch,{"id":OWNER},"A","another-chat"))["items"] == []
    found=run(reply_jobs.recovered_for_chat(env.orch,{"id":OWNER},"A","original-chat"))["items"]
    assert len(found) == 1 and found[0]["result"]["run"]["review"]["draft_id"] == "draft"


def test_validation_preview_reads_the_saved_result_and_links_to_its_populated_inputs(monkeypatch):
    env=Env();monkeypatch.setattr(router,"get_orchestrator",lambda:env.orch)
    data=env.businesses["A"]["data"]
    data["agent_drafts"]=[{"id":"draft","kind":"idea_validation","ref":"history","status":"pending","run_id":"run","title":"Shoe polishing service"}]
    data["validation_history"]=[{"id":"history","title":"Shoe polishing service","score":45,"result":{"summary":"Test demand first","gaps":["Customer interviews"]}}]
    result=run(chat_actions.preview({"id":OWNER},"A",draft_id="draft"))
    assert "45/100" in result["text"] and "Customer interviews" in result["text"]
    assert result["draft_id"] == "draft" and result["editable"] is False
    assert "history_id=history" in result["edit_to"]
    assert "view=results" in result["to"] and "view=results" not in result["edit_to"]


def test_reply_scope_is_available_to_work_and_does_not_leak_after_it():
    async def scenario():
        env=Env();seen=[]
        async def handler(body,user):
            seen.append(reply_jobs.current_job("A"))
            return {"kind":"answer","message":"Done"}
        result=await reply_jobs.start(env.orch,{"id":OWNER},AgentRequestIn(business_id="A",text="Prepare a result",defer_reply=True),handler)
        await reply_jobs.drain()
        assert seen == [result["job_id"]]
        assert reply_jobs.current_job("A") is None
    asyncio.run(scenario())
