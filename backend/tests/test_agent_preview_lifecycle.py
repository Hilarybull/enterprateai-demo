import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from app.modules.agent import chat_actions,router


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
