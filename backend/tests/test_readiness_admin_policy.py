import asyncio
from unittest.mock import AsyncMock
import pytest
from fastapi import HTTPException
from app.modules.admin.router import require_admin
from app.modules.agent import readiness_policy
from app.modules.credits.service import welcome_left
from app.modules.scenario_intelligence.projection import current_month_view
from app.modules.scenario_intelligence.schemas import BusinessStateSnapshot
from datetime import date

def test_regular_users_cannot_change_platform_policy():
    with pytest.raises(HTTPException):require_admin({"id":"owner","email":"owner@example.test"})

def test_admin_choice_survives_a_database_outage(monkeypatch):
    monkeypatch.setattr(readiness_policy,"_last_good",None)
    monkeypatch.setattr(readiness_policy,"sb_select",AsyncMock(return_value={"settings":{"suggestions_enabled":False,"drafting_mode":"records_only"}}))
    assert not asyncio.run(readiness_policy.load())["suggestions_enabled"]
    monkeypatch.setattr(readiness_policy,"sb_select",AsyncMock(side_effect=RuntimeError("offline")))
    assert not asyncio.run(readiness_policy.load())["suggestions_enabled"]

def test_fresh_allowance_uses_current_trial_usage_not_lifetime_usage():
    assert welcome_left({"available_credits":250,"lifetime_credits_used":930,"trial_allocation_used_baseline":900,"trial_allocation_amount":200})==170

def test_current_month_has_actual_status_without_forecast():
    state=BusinessStateSnapshot(current_month_recorded={"month":"2026-11","revenue":700,"cost_of_sales":300,"expenses":500,"cash":100,"basis":"actual"})
    current=current_month_view(state,date(2026,11,29),100,None)
    assert current["state_label"]=="at risk"
    assert current["basis"]=="actual" and current["rest_of_month"]["costs"]==0
