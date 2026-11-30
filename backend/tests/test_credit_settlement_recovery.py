import asyncio
from unittest.mock import AsyncMock
import pytest
from app.modules.credits import service
from app.shared import telemetry_outbox as outbox

@pytest.mark.parametrize("succeeded",[False,True])
def test_credit_cleanup_survives_an_outage_and_replays_once(monkeypatch,tmp_path,succeeded):
    monkeypatch.setenv("TELEMETRY_OUTBOX_PATH",str(tmp_path/"outbox.sqlite3"))
    monkeypatch.setattr(outbox,"start",lambda:None)
    monkeypatch.setattr(service,"reserve_credits",AsyncMock(return_value={"ok":True}))
    settlement=AsyncMock(side_effect=RuntimeError("database unavailable"))
    monkeypatch.setattr(service,"commit_credits" if succeeded else "release_credits",settlement)
    async def attempt():
        async with service.credit_guard("owner","chat_message","one-reply"):
            if not succeeded:raise ValueError("no reply")
    if succeeded:asyncio.run(attempt())
    else:
        with pytest.raises(ValueError):asyncio.run(attempt())
    with outbox._db() as db:assert db.execute("SELECT count(*) FROM credit_settlements").fetchone()[0]==1
    restored=AsyncMock(return_value={"ok":True})
    monkeypatch.setattr(service,"commit_credits" if succeeded else "release_credits",restored)
    assert asyncio.run(outbox.flush_once())
    assert asyncio.run(outbox.flush_once())
    assert restored.await_count==1
