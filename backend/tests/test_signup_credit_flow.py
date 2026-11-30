"""HTTP signup through authenticated balance; only external boundaries are replaced."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from app.shared.auth import router as auth, deps
from app.modules.credits import router as credit_routes, service
from app.modules.plans import access, team
from app.modules.activation import router as activation


@pytest.fixture
def signup_store(monkeypatch):
    tables = {name: [] for name in ('users', 'credit_wallets', 'credit_transactions', 'stripe_credit_grants')}
    state = {'tables': tables, 'fail_grant': False}

    def matches(row, filters):
        for key, op, value in filters or []:
            actual = row.get(key)
            if op == 'eq' and actual != value: return False
            if op == 'lt' and (actual is None or actual >= value): return False
            if op == 'like' and not str(actual or '').startswith(value.rstrip('%')): return False
        return True

    async def select(table, filters=None, single=False, **kwargs):
        rows = [deepcopy(row) for row in tables.get(table, []) if matches(row, filters)]
        return (rows[0] if rows else None) if single else rows

    async def insert(table, payload):
        row = deepcopy(payload)
        row.setdefault('created_at', datetime.now(timezone.utc).isoformat())
        tables.setdefault(table, []).append(row)
        return [deepcopy(row)]

    async def update(table, filters, payload):
        for row in tables.get(table, []):
            if matches(row, filters): row.update(payload)

    async def delete(table, filters):
        tables[table] = [row for row in tables.get(table, []) if not matches(row, filters)]

    async def rpc(name, params):
        assert name == 'grant_stripe_credits_once'
        if state['fail_grant']: raise RuntimeError('temporary database outage')
        uid, ref = params['p_user_id'], params['p_reference']
        if any(row['user_id'] == uid and row['reference'] == ref for row in tables['stripe_credit_grants']):
            return {'ok': True, 'granted': False}
        await insert('stripe_credit_grants', {'user_id': uid, 'reference': ref})
        amount = params['p_amount']
        # Reproduce the deployed insert path, which leaves the legacy flag false.
        await insert('credit_wallets', dict(user_id=uid, available_credits=amount, held_credits=0,
                     lifetime_credits_issued=amount, lifetime_credits_used=0, free_allocation_issued=False))
        await insert('credit_transactions', dict(user_id=uid, credits=amount, status='completed',
                     transaction_type='allocation', description=params['p_reason']))
        return {'ok': True, 'granted': True}

    for module in (auth, deps, service, access):
        monkeypatch.setattr(module, 'sb_select', select)
    monkeypatch.setattr(auth, 'sb_insert', insert)
    monkeypatch.setattr(auth, 'sb_update', update)
    monkeypatch.setattr(service, 'sb_delete', delete)
    monkeypatch.setattr(service, '_rpc', rpc)
    monkeypatch.setattr(service, '_get_plan_config', AsyncMock(return_value={'credits_per_period': 0}))
    monkeypatch.setattr(team, 'payer_for', AsyncMock(side_effect=lambda uid: (uid, None)))
    monkeypatch.setattr(auth, 'require_human', AsyncMock())
    monkeypatch.setattr(auth, '_within', lambda *args: None)
    monkeypatch.setattr(auth, '_resolve_referral_attribution', AsyncMock())
    monkeypatch.setattr(auth, '_send_verification', AsyncMock(return_value=True))
    monkeypatch.setattr(activation, 'queue_welcome', AsyncMock())
    monkeypatch.setattr(auth.get_settings(), 'google_client_id', 'test-google-client')
    service._wallet_locks.clear()
    deps._user_cache.clear()
    app = FastAPI()
    app.include_router(auth.router)
    app.include_router(credit_routes.router)
    state['app'] = app
    return state


@pytest.mark.parametrize('method', ['email', 'google'])
@pytest.mark.parametrize('recreated', [False, True])
def test_full_signup_verification_login_and_first_balance(signup_store, monkeypatch, method, recreated):
    async def scenario():
        state = signup_store
        tables = state['tables']
        # Two separate accounts prove the grant is per signup, not a named-account repair.
        for index in range(2):
            email = f'{method}-{recreated}-{index}@example.com'.lower()
            if recreated:
                tables['stripe_credit_grants'].append(dict(user_id=email, reference='welcome:initial',
                    created_at=(datetime.now(timezone.utc)-timedelta(days=30)).isoformat()))
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=state['app']), base_url='http://test') as client:
                if method == 'email':
                    payload = dict(email=email, password='SafeExample!7324', full_name='New founder')
                    registered = await client.post('/auth/register', json=payload)
                    assert registered.status_code == 200, registered.text
                    assert (await client.post('/auth/register', json=payload)).status_code == 409
                    assert (await client.post('/auth/login', json=payload)).status_code == 403
                    user = next(row for row in tables['users'] if row['id'] == email)
                    token = user['email_verification_token']
                    assert (await client.get('/auth/verify-email', params={'token': token})).status_code == 200
                    assert (await client.get('/auth/verify-email', params={'token': token})).status_code == 400
                    signed_in = await client.post('/auth/login', json=payload)
                else:
                    monkeypatch.setattr(auth, 'verify_google_id_token', lambda **kw: SimpleNamespace(email=email, sub=email, name='New founder', picture=None))
                    signed_in = await client.post('/auth/google', json={'credential': 'x'*30, 'intent': 'signup'})
                assert signed_in.status_code == 200, signed_in.text
                headers = {'Authorization': 'Bearer '+signed_in.json()['access_token']}
                assert (await client.get('/auth/me', headers=headers)).json()['id'] == email
                balances = await asyncio.gather(*(client.get('/credits/balance', headers=headers) for _ in range(6)))
                user = next(row for row in tables['users'] if row['id'] == email)
                end = datetime.fromisoformat(user['created_at']) + timedelta(days=14)
                for response in balances:
                    assert response.status_code == 200, response.text
                    info = response.json()
                    assert info['available_credits'] == info['welcome_left'] == 200
                    assert info['trial_status'] == 'trial'
                    assert datetime.fromisoformat(info['trial_ends_at']) == end
                wallet = next(row for row in tables['credit_wallets'] if row['user_id'] == email)
                wallet.update(available_credits=0, lifetime_credits_used=200)
                assert (await client.get('/credits/balance', headers=headers)).json()['available_credits'] == 0
                assert len([row for row in tables['credit_transactions'] if row['user_id'] == email]) == 1
    asyncio.run(scenario())


def test_verification_outage_retries_on_first_balance(signup_store):
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=signup_store['app']), base_url='http://test') as client:
            payload = dict(email='retry@example.com', password='SafeExample!7324')
            assert (await client.post('/auth/register', json=payload)).status_code == 200
            user = signup_store['tables']['users'][0]
            signup_store['fail_grant'] = True
            assert (await client.get('/auth/verify-email', params={'token':user['email_verification_token']})).status_code == 200
            token = (await client.post('/auth/login', json=payload)).json()['access_token']
            headers = {'Authorization':'Bearer '+token}
            with pytest.raises(RuntimeError, match='temporary database outage'):
                await client.get('/credits/balance', headers=headers)
            signup_store['fail_grant'] = False
            assert (await client.get('/credits/balance', headers=headers)).json()['available_credits'] == 200
            assert len(signup_store['tables']['credit_transactions']) == 1
    asyncio.run(scenario())
