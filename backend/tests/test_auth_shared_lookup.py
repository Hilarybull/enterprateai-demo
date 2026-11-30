import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest
from app.shared.auth import deps


def test_simultaneous_auth_checks_share_one_user_query(monkeypatch):
    async def scenario():
        query = AsyncMock(return_value={"id":"owner"})
        monkeypatch.setattr(deps,"sb_select",query)
        values = await asyncio.gather(*(deps._load_user("token","owner") for _ in range(4)))
        assert all(value["id"] == "owner" for value in values)
        query.assert_awaited_once()
        assert "token" not in deps._user_reads
    asyncio.run(scenario())


def test_failed_auth_lookup_is_shared_then_can_be_retried(monkeypatch):
    async def scenario():
        query=AsyncMock(side_effect=httpx.ReadTimeout("Unavailable"))
        monkeypatch.setattr(deps,"sb_select",query)
        results=await asyncio.gather(deps._load_user("token","owner"),deps._load_user("token","owner"),return_exceptions=True)
        assert all(isinstance(value,httpx.ReadTimeout) for value in results)
        query.assert_awaited_once()
        query.side_effect=None
        query.return_value={"id":"owner"}
        assert await deps._load_user("token","owner") == {"id":"owner"}
        assert query.await_count == 2
    asyncio.run(scenario())


def test_disconnected_auth_caller_does_not_cancel_other_callers(monkeypatch):
    async def scenario():
        gate=asyncio.Event()
        async def query(*args,**kwargs):
            await gate.wait()
            return {"id":"owner"}
        monkeypatch.setattr(deps,"sb_select",query)
        first=asyncio.create_task(deps._load_user("token","owner"))
        second=asyncio.create_task(deps._load_user("token","owner"))
        await asyncio.sleep(0)
        first.cancel()
        with pytest.raises(asyncio.CancelledError): await first
        gate.set()
        assert await second == {"id":"owner"}
    asyncio.run(scenario())
