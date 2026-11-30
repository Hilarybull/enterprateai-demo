"""From the demo call: a brand-new account (verified with an email code on the homepage) asked for
an invoice and was told "You're out of AI Credits". It had its 200 starting credits coming, but a
wallet was only ever opened when a page asked for the balance in full, and the task ran first."""
import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock
import pytest

from app.modules.credits import service


def test_a_balance_asked_for_before_any_wallet_exists_opens_the_wallet_with_the_starting_credits(monkeypatch):
    from app.modules.plans import access
    monkeypatch.setattr(access, "resolve_subscription", AsyncMock(return_value=access.SubscriptionOut(plan_key="explorer",status="trial",current_period_end=(datetime.now(timezone.utc)+timedelta(days=14)).isoformat())))
    monkeypatch.setattr(service,"_get_subscription",AsyncMock(return_value=None))
    wallets: dict[str, dict] = {}
    opened = []

    async def get_wallet(user_id):
        return wallets.get(user_id)

    async def ensure_wallet(user_id):
        opened.append(user_id)
        wallets[user_id] = {"available_credits": 200, "held_credits": 0}
        return wallets[user_id]
    monkeypatch.setattr(service, "get_wallet", get_wallet)
    monkeypatch.setattr(service, "ensure_wallet", ensure_wallet)
    assert asyncio.run(service.get_balance("brand.new@example.test")) == 200      # not 0: the first task is not turned away
    assert opened == ["brand.new@example.test"]
    wallets["brand.new@example.test"]["available_credits"] = 196
    assert asyncio.run(service.get_balance("brand.new@example.test")) == 196 and len(opened) == 1      # an existing wallet is read as it is
    wallets["spent@example.test"] = {"available_credits": 0, "held_credits": 0}
    assert asyncio.run(service.get_balance("spent@example.test")) == 0 and len(opened) == 1          # used up is still used up: nothing is topped up


def test_a_wallet_that_cannot_be_opened_is_not_misreported_as_spent_credits(monkeypatch):
    async def get_wallet(user_id):
        return None

    async def ensure_wallet(user_id):
        raise RuntimeError("database unavailable")
    monkeypatch.setattr(service, "get_wallet", get_wallet)
    monkeypatch.setattr(service, "ensure_wallet", ensure_wallet)
    with pytest.raises(RuntimeError, match="database unavailable"):
        asyncio.run(service.get_balance("anyone@example.test"))


@pytest.fixture
def allocation_store(monkeypatch):
    state={"wallet":None,"receipts":[],"granted":[],"deletes":[],"signup":"2026-11-29T21:55:09+00:00"}
    async def wallet(uid): return state["wallet"]
    async def select(table,**kwargs):
        if table=="users": return {"created_at":state["signup"]}
        if table=="stripe_credit_grants": return list(state["receipts"])
        return []
    async def delete(table,**kwargs): state["deletes"].append((table,kwargs["filters"]))
    async def rpc(name,args):
        assert name=="grant_stripe_credits_once"
        reference=args["p_reference"]
        if any(receipt["reference"]==reference for receipt in state["receipts"]): return {"ok":True,"granted":False}
        state["receipts"].append({"reference":reference,"created_at":"2026-11-29T22:00:00+00:00"})
        state["granted"].append(args["p_amount"])
        state["wallet"]={"available_credits":200,"held_credits":0,"free_allocation_issued":True,"lifetime_credits_issued":200,"lifetime_credits_used":0}
        return {"ok":True,"granted":True}
    monkeypatch.setattr(service,"get_wallet",wallet)
    monkeypatch.setattr(service,"sb_select",select)
    monkeypatch.setattr(service,"sb_delete",delete)
    monkeypatch.setattr(service,"_rpc",rpc)
    monkeypatch.setattr(service,"_initial_credits_for_user",AsyncMock(return_value=(200,"explorer")))
    monkeypatch.setattr(service,"_wallet_locks",{})
    return state


def test_recreated_account_receives_its_allocation_despite_receipts_from_before_signup(allocation_store):
    state=allocation_store
    state["receipts"]=[{"reference":"welcome:initial","created_at":"2026-11-29T20:58:49+00:00"}]
    async def first_requests(): return await asyncio.gather(*[service.ensure_wallet("same-email") for _ in range(6)])
    wallets=asyncio.run(first_requests())
    assert all(wallet["available_credits"]==200 for wallet in wallets)
    assert state["granted"]==[200]
    assert state["receipts"][-1]["reference"].startswith("welcome:initial:")
    assert all(("user_id","eq","same-email") in filters and any(op=="lt" for _,op,_ in filters) for _,filters in state["deletes"])
    state["wallet"].update(available_credits=0,lifetime_credits_used=200)
    assert asyncio.run(service.ensure_wallet("same-email"))["available_credits"]==0
    assert state["granted"]==[200]


def test_a_precreated_unfunded_wallet_gets_its_first_allocation(allocation_store):
    state=allocation_store
    state["wallet"]={"available_credits":0,"free_allocation_issued":False,"lifetime_credits_issued":0,"lifetime_credits_used":0}
    assert asyncio.run(service.ensure_wallet("fresh"))["available_credits"]==200
    assert state["granted"]==[200]


def test_an_existing_receipt_from_this_signup_cannot_be_granted_twice(allocation_store):
    from fastapi import HTTPException
    allocation_store["receipts"]=[{"reference":"welcome:initial","created_at":"2026-11-29T21:56:00+00:00"}]
    with pytest.raises(HTTPException) as error:
        asyncio.run(service.ensure_wallet("same-account"))
    assert error.value.status_code==503 and allocation_store["granted"]==[]


@pytest.mark.parametrize("balance", [0, 200])
def test_issued_wallet_with_legacy_false_flag_is_not_reallocated(monkeypatch, balance):
    wallet = {"available_credits": balance, "lifetime_credits_issued": 200,
              "free_allocation_issued": False}
    monkeypatch.setattr(service, "get_wallet", AsyncMock(return_value=wallet))
    rpc = AsyncMock()
    monkeypatch.setattr(service, "_rpc", rpc)
    assert asyncio.run(service.ensure_wallet("owner")) == wallet
    rpc.assert_not_called()


def test_deletion_removes_trial_receipts_but_retains_payment_idempotency(monkeypatch):
    from app.shared.auth import purge
    calls=[]
    monkeypatch.setattr(purge,"sb_select",AsyncMock(return_value=[]))
    async def delete(table,filters): calls.append((table,filters))
    monkeypatch.setattr(purge,"sb_delete",delete)
    monkeypatch.setattr(purge,"sb_update",AsyncMock())
    asyncio.run(purge.purge_account("owner"))
    receipts=[filters for table,filters in calls if table=="stripe_credit_grants"]
    assert len(receipts)==3
    assert all(("user_id","eq","owner") in filters for filters in receipts)
    assert {filters[1][2] for filters in receipts}=={"welcome:%","trial:%","trial-refresh:%"}
    assert ("trial_credit_upgrades",[("user_id","eq","owner")]) in calls
