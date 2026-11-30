import asyncio
from types import SimpleNamespace
import pytest
from app.modules.agent import converse
from app.modules.agent.reply_billing import shared_reply, scope
from test_agent import Env,OWNER


@pytest.mark.parametrize("kind,free",[("answer",True),("workflow",False),("needs_confirmation",False),("unavailable",False)])
def test_control_and_failed_outcomes_release_the_chat_hold(kind,free):
    env=Env()
    @shared_reply
    async def request():
        await converse.paid_reply(env.orch,{"id":OWNER},lambda:written("Specialist reply"))
        return {"kind":kind,"credit_free":free,"message":"Control message"}
    asyncio.run(request())
    assert not env.meter.charges
    assert env.meter.balances[OWNER]==100
    assert scope() is None


async def written(text):
    return SimpleNamespace(text=text)


def test_specialist_handovers_share_one_charge_for_a_written_reply():
    env=Env()
    @shared_reply
    async def request():
        await converse.paid_reply(env.orch,{"id":OWNER},lambda:written("First specialist"))
        await converse.paid_reply(env.orch,{"id":OWNER},lambda:written("Second specialist"))
        return {"kind":"answer","message":"A useful final answer"}
    asyncio.run(request())
    assert len(env.meter.charges)==1
    assert env.meter.balances[OWNER]==98


def test_failed_specialist_releases_hold_and_does_not_leak_scope():
    env=Env()
    @shared_reply
    async def request():
        await converse.paid_reply(env.orch,{"id":OWNER},lambda:written("Started reading"))
        raise RuntimeError("Lookup failed")
    with pytest.raises(RuntimeError):asyncio.run(request())
    assert not env.meter.charges and scope() is None
