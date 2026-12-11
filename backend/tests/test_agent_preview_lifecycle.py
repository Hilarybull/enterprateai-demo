import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from app.modules.agent import chat_actions,router
from app.modules.agent import goal_router, validation_fill


@pytest.mark.parametrize("status", ["pending", "accepted"])
def test_validation_review_shows_findings_without_internal_scoring_trace(monkeypatch, status):
    data={'agent_drafts':[{'id':'draft','kind':'idea_validation','status':status,'ref':'idea'}],
          'validation_history':[{'id':'idea','title':'Bicycle repairs','score':46,'verdict':'Developing Fit',
              'result':{'trace':{'secret_engine_marker':'internal'},'risk_flags':[{'note':'Test customer demand','dimension':'internal_dimension'}],
                        'experiments':[{'name':'Pricing test','method':'Offer paid repairs','sample_size':30}]}}]}
    orch=SimpleNamespace(rt=SimpleNamespace(business=SimpleNamespace(load=AsyncMock(return_value=data))))
    monkeypatch.setattr(router,'get_orchestrator',lambda:orch)
    result=asyncio.run(chat_actions.preview({'id':'owner'},'A',draft_id='draft'))
    assert result['accepted'] is (status == 'accepted')
    assert 'Test customer demand' in result['text'] and 'Pricing test' in result['text']
    assert 'internal' not in result['text'] and 'Trace' not in result['text']


@pytest.mark.parametrize('tool',['send_quotation','send_invoice','send_contract','send_receipt','send_proposal','send_purchase_order','send_credit_note','send_payment_reminder'])
def test_completed_workflow_preview_never_reopens_approval(monkeypatch,tool):
    approvals=AsyncMock(return_value=[])
    orch=SimpleNamespace(rt=SimpleNamespace(business=SimpleNamespace(load=AsyncMock(return_value={})),
        store=SimpleNamespace(get_run=AsyncMock(return_value={'id':'run','business_id':'A','status':'succeeded','title':tool}),list_approvals=approvals)))
    monkeypatch.setattr(router,'get_orchestrator',lambda:orch)
    result=asyncio.run(chat_actions.preview({'id':'owner'},'A',run_id='run'))
    assert result['found'] is False and result['editable'] is False
    approvals.assert_awaited_once_with(business_id='A',status='pending')


@pytest.mark.parametrize('kind',['idea_validation','business_plan','sales_letter'])
@pytest.mark.parametrize('status',['accepted','rejected','replaced'])
def test_completed_draft_is_not_presented_for_approval_again(monkeypatch,kind,status):
    orch=SimpleNamespace(rt=SimpleNamespace(business=SimpleNamespace(load=AsyncMock(return_value={
        'agent_drafts':[{'id':'draft','kind':kind,'status':status}]}))))
    monkeypatch.setattr(router,'get_orchestrator',lambda:orch)
    assert asyncio.run(chat_actions.preview({'id':'owner'},'A',draft_id='draft'))['found'] is False


def test_adopting_idea_fields_preserves_the_scored_snapshot(monkeypatch):
    saved = {"id": "idea", "score": 43, "payload": {"step3": {"economic_buyer": "Commuter"}}}
    data = {"agent_drafts": [{"id": "draft", "kind": "idea_validation", "ref": "idea", "status": "accepted"}],
            "validation_history": [saved]}
    business = SimpleNamespace(load=AsyncMock(return_value=data), mutate=AsyncMock(side_effect=lambda _, fn: fn(data)))
    monkeypatch.setattr(goal_router, "_business_for", AsyncMock())
    monkeypatch.setattr(goal_router, "get_orchestrator", lambda: SimpleNamespace(rt=SimpleNamespace(business=business)))
    owner = {"id": "owner"}
    form, paths = validation_fill.take(saved["payload"], {"step3": {"beachhead_segment": "Rail commuters"}})
    fill = AsyncMock(return_value=(form, paths))
    monkeypatch.setattr(validation_fill, "fill", fill)
    from app.modules.agent import research
    monkeypatch.setattr(research, "_default_llm", lambda _: object())
    proposed = asyncio.run(goal_router.review_idea_inputs("A", "draft", goal_router.IdeaDraftInputsIn(), owner))
    assert proposed["suggestions"][0]["field"] == "beachhead_segment"
    assert "reviewed_payload" not in saved
    choice = goal_router.IdeaDraftInputsIn(fields={"step3": {"beachhead_segment": "Rail commuters", "economic_buyer": "Overwrite"}})
    result = asyncio.run(goal_router.review_idea_inputs("A", "draft", choice, owner))
    assert result["adopted"] == ["step3.beachhead_segment"]
    assert saved["reviewed_payload"]["step3"] == {"economic_buyer": "Commuter", "beachhead_segment": "Rail commuters"}
    assert saved["score"] == 43 and saved["payload"] == {"step3": {"economic_buyer": "Commuter"}}
