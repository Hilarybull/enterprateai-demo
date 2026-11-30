import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from app.modules.agent import readiness_chat, research, converse
from app.modules.readiness import service


@pytest.fixture
def selected(monkeypatch):
    action = {"title": "Resolve this item", "status": "open", "section": "goal", "detail": "The forecast is in GBP and the case is in NGN."}
    subject = {"revision": 5, "actions": [action], "data": {"currency": "NGN", "purpose": "Food"},
               "profile_definition": {"sections": [{"key": "goal", "fields": [{"key": "purpose", "label": "Purpose"}]}]}}
    svc = SimpleNamespace(get_subject=AsyncMock(return_value=subject), update_subject=AsyncMock())
    monkeypatch.setattr(service, "service_for", lambda orch: svc)
    model = SimpleNamespace(generate_text=AsyncMock(return_value=SimpleNamespace(text=json.dumps({"message": "What GBP to NGN rate and date should I use?", "drafts": {}}))))
    monkeypatch.setattr(research, "_default_llm", lambda uid: model)
    async def paid(orch, user, call): return await call()
    monkeypatch.setattr(converse, "paid_reply", paid)
    async def said(orch, user, bid, text, message, actions, now, **kwargs): return {"message": message, **kwargs}
    monkeypatch.setattr(converse, "_said", said)
    monkeypatch.setattr(readiness_chat, "remaining_card", AsyncMock(return_value={"type": "readiness_tasks"}))
    orch = SimpleNamespace(rt=SimpleNamespace(business=SimpleNamespace(load=AsyncMock(return_value={}))))
    item = {"topic": "funding", "case_id": "case", "title": action["title"], "detail": "stale browser detail"}
    return orch, svc, model, item


def test_selected_conflict_uses_live_issue_and_asks_for_missing_conversion_without_general_research(selected):
    orch, svc, model, item = selected
    result = asyncio.run(readiness_chat.work_on_item(orch, {"id": "owner"}, "business", "Help resolve this", item))
    assert "rate and date" in result["message"]
    prompt = json.loads(model.generate_text.call_args.kwargs["prompt"])
    assert prompt["item"]["detail"] == "The forecast is in GBP and the case is in NGN."
    svc.update_subject.assert_not_called()
    svc.get_subject.assert_awaited_once_with("owner", "business", "funding_case", "case", None)


def test_selected_draft_is_saved_for_review_and_unrelated_fields_are_discarded(selected):
    orch, svc, model, item = selected
    model.generate_text.return_value.text = json.dumps({"message": "Prepared", "drafts": {"purpose": "Food stock", "currency": "GBP"}})
    asyncio.run(readiness_chat.work_on_item(orch, {"id": "owner"}, "business", "Draft it", item))
    changes = svc.update_subject.call_args.args[5]
    assert changes == {"agent_drafts": {"purpose": {"value": "Food stock", "source": "Suggested by the agent; awaiting your review", "requested_by_user": True}}}


def test_stale_selected_action_refreshes_without_running_the_agent(selected):
    orch, svc, model, item = selected
    svc.get_subject.return_value["actions"] = []
    result = asyncio.run(readiness_chat.work_on_item(orch, {"id": "owner"}, "business", "Draft it", item))
    assert "changed" in result["message"]
    model.generate_text.assert_not_called()


@pytest.mark.parametrize("code,category",[("C4.A","evidence"),("C4.B","attest")])
def test_evidence_and_reviewer_items_do_not_call_or_charge_the_model(selected,code,category):
    orch,svc,model,item=selected
    subject=svc.get_subject.return_value
    subject["actions"][0]["code"]=code
    subject["profile_definition"]["sections"][0][category]=[code]
    item["code"]=code
    out=asyncio.run(readiness_chat.work_on_item(orch,{"id":"owner"},"business","Complete this",item))
    assert "evidence" in out["message"].lower()
    model.generate_text.assert_not_called()
    svc.update_subject.assert_not_called()


def test_in_place_draft_returns_card_without_creating_a_chat_turn(selected, monkeypatch):
    orch, svc, model, item = selected
    said = AsyncMock()
    monkeypatch.setattr(converse, "_said", said)
    model.generate_text.return_value.text = json.dumps({"message":"Prepared", "drafts":{"purpose":"Stock"}})
    out = asyncio.run(readiness_chat.work_on_item(orch, {"id":"owner"}, "business", "Draft it", {**item,"revision":5}, in_place=True))
    assert out["draft_paths"] == ["purpose"] and out["card"]["type"] == "readiness_tasks"
    said.assert_not_called()


def test_in_place_stale_revision_does_not_generate_or_save(selected):
    orch, svc, model, item = selected
    out = asyncio.run(readiness_chat.work_on_item(orch, {"id":"owner"}, "business", "Draft it", {**item,"revision":4}, in_place=True))
    assert "changed" in out["message"]
    model.generate_text.assert_not_called()
    svc.update_subject.assert_not_called()


def test_computed_timing_gap_is_drafted_with_correct_type_and_existing_risks(selected):
    orch, svc, model, item = selected
    subject = svc.get_subject.return_value
    subject["actions"][0].update(code="C8.B",section="documents")
    subject["profile_definition"]["sections"] = [{"key":"documents","fields":[{"key":"risks","label":"Risks"}]}]
    subject["assessment"] = {"result":{"metrics":{"funding_timing_gap":{"exists":True,"text":"Cash is short before the grant arrives."}}}}
    subject["data"]["risks"] = [{"id":"existing","risk":"Supplier delay","action":"Order early"}]
    item["code"] = "C8.B"
    out = asyncio.run(readiness_chat.work_on_item(orch,{"id":"owner"},"business","Draft it",item,in_place=True))
    risks = svc.update_subject.call_args.args[5]["agent_drafts"]["risks"]["value"]
    assert risks[0]["id"] == "existing"
    assert risks[1]["kind"] == "funding_timing" and risks[1]["action"].startswith("Proposed action")
    assert out["draft_paths"] == ["risks"]
    model.generate_text.assert_not_called()
