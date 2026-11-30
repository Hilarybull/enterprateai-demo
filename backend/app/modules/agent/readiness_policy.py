"""Platform drafting policy, controlled by superadmin; approvals remain human decisions."""
from app.core.supabase import sb_select, sb_upsert

DEFAULT = {"suggestions_enabled": True, "drafting_mode": "labelled_estimates"}
MODES = {"records_only", "sourced_research", "labelled_estimates"}
_last_good = None

async def load():
    global _last_good
    try:
        row = await sb_select("platform_agent_settings", filters=[("key", "eq", "readiness")], single=True)
        policy = (row or {}).get("settings") or {}
    except Exception:
        return dict(_last_good or DEFAULT)
    result = {"suggestions_enabled": policy.get("suggestions_enabled", True) is True,
            "drafting_mode": policy.get("drafting_mode") if policy.get("drafting_mode") in MODES else DEFAULT["drafting_mode"]}
    _last_good = result
    return dict(result)

async def save(policy, actor):
    global _last_good
    if policy.get("drafting_mode") not in MODES or not isinstance(policy.get("suggestions_enabled"), bool):
        raise ValueError("Choose a drafting mode and whether suggestions are enabled.")
    from datetime import datetime, timezone
    await sb_upsert("platform_agent_settings", payload={"key":"readiness", "settings":policy, "updated_by":actor, "updated_at":datetime.now(timezone.utc).isoformat()}, on_conflict="key")
    _last_good = dict(policy)
    return policy
