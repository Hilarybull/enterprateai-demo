"""One chat-credit decision for the final outcome, across all specialist handovers."""
import contextvars
import functools
import inspect
import secrets
import typing

_scope = contextvars.ContextVar("agent_reply_billing",default=None)


class ControlReply(Exception):
    """Release a held chat credit when the final result is an action/status message."""


def scope():
    value=_scope.get()
    return value if value and not value.get("closed") else None


def billable(result):
    if not isinstance(result,dict) or result.get("credit_free"):
        return False
    if result.get("kind") == "multi":
        return any(billable(item) for item in result.get("results") or [])
    return result.get("kind") == "answer" and bool(str(result.get("message") or "").strip())


async def hold(orch,user,feature):
    current=scope()
    if current is not None and current.get("manager") is None:
        manager=orch.rt.meter.charge(user["id"],feature,key=f"chat:{secrets.token_hex(8)}")
        await manager.__aenter__()
        current["manager"]=manager


def shared_reply(fn):
    @functools.wraps(fn)
    async def wrapper(*args,**kwargs):
        if scope() is not None:
            return await fn(*args,**kwargs)
        current={"manager":None,"closed":False}
        token=_scope.set(current)
        exited=False
        try:
            result=await fn(*args,**kwargs)
            manager=current["manager"]
            if manager is not None:
                exited=True
                if billable(result):
                    await manager.__aexit__(None,None,None)
                else:
                    reason=ControlReply("No separate charge for an action or unsuccessful reply")
                    await manager.__aexit__(ControlReply,reason,None)
            return result
        except BaseException as exc:
            if current["manager"] is not None and not exited:
                await current["manager"].__aexit__(type(exc),exc,exc.__traceback__)
            raise
        finally:
            current["closed"]=True
            _scope.reset(token)
    hints=typing.get_type_hints(fn)
    signature=inspect.signature(fn)
    wrapper.__signature__=signature.replace(parameters=[parameter.replace(annotation=hints.get(name,parameter.annotation)) for name,parameter in signature.parameters.items()],return_annotation=hints.get("return",signature.return_annotation))
    return wrapper
