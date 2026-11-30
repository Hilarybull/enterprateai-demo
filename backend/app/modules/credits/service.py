from __future__ import annotations

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any

import anyio
from fastapi import HTTPException

from app.core.supabase import get_supabase_client, sb_select, sb_delete

logger = logging.getLogger(__name__)

PLAN_ORDER = ("explorer", "starter_insight", "decision_engine", "growth_navigator", "strategic_business_os")
PLAN_RANK = {plan: index for index, plan in enumerate(PLAN_ORDER)}
LEGACY_PLAN_ALIASES = {
    "free_trial": "explorer",
    "insight_starter": "starter_insight",
    "strategic_intelligence": "growth_navigator",
}
DEFAULT_MIN_PLAN = "explorer"


def normalise_plan_key(plan_key: str | None) -> str:
    plan = (plan_key or "").strip()
    if not plan:
        return "explorer"
    return LEGACY_PLAN_ALIASES.get(plan, plan)


def _plan_rank(plan_key: str | None) -> int:
    return PLAN_RANK.get(normalise_plan_key(plan_key), 0)


def _meets_min_plan(plan_key: str | None, minimum_plan: str | None) -> bool:
    return _plan_rank(plan_key) >= _plan_rank(minimum_plan or DEFAULT_MIN_PLAN)


async def _current_plan_for_user(user_id: str) -> tuple[str, str]:
    sub = await _get_subscription(user_id)
    plan_code = normalise_plan_key((sub or {}).get("plan_key") or "explorer")
    status = str((sub or {}).get("status") or "")
    return plan_code, status


async def entitled_plan(user_id: str) -> str:
    """QA PF1: what the account can use, by the one resolver /plans/my uses (E8): the subscription, then admin
    grants (full access counts as the top plan; an early-access account too). Every paid action is checked
    against this, never the subscription row alone, so a "Full access (test grant)" account is never refused."""
    try:
        from app.modules.plans.access import effective_access
        return normalise_plan_key((await effective_access(user_id))["effective_plan"])
    except Exception:      # noqa: BLE001 - without the resolver, the subscription alone
        plan_code, _status = await _current_plan_for_user(user_id)
        return plan_code


PLAN_LABELS = {"explorer": "Explorer", "starter_insight": "Starter", "decision_engine": "Decision Engine",
               "growth_navigator": "Growth Navigator", "strategic_business_os": "Strategic Business OS"}


def not_entitled_detail(feature_code: str, config: dict | None, plan_code: str) -> dict:
    """What a refusal says (QA PF1): the plan it needs and the one the account is on, in words. Never a code."""
    minimum = normalise_plan_key((config or {}).get("minimum_plan") or DEFAULT_MIN_PLAN)
    name = str((config or {}).get("feature_name") or "This feature")
    need, have = PLAN_LABELS.get(minimum, minimum), PLAN_LABELS.get(plan_code, plan_code)
    return {"error": "FEATURE_NOT_ENTITLED", "feature_code": feature_code, "feature_name": name,
            "minimum_plan": minimum, "minimum_plan_label": need, "plan": plan_code, "plan_label": have,
            "message": f"{name} is included from the {need} plan. You're on {have}.", "upgrade": True}


# ---------------------------------------------------------------------------
# RPC helpers (call stored Postgres functions for atomic operations)
# ---------------------------------------------------------------------------

def _rpc_sync(fn_name: str, params: dict) -> Any:
    client = get_supabase_client()
    res = client.rpc(fn_name, params).execute()
    return res.data


async def _rpc(fn_name: str, params: dict) -> Any:
    # On a pooled connection: a new client for each reserve, commit and release cost over a second apiece.
    from app.core.supabase import sb_rpc
    return await sb_rpc(fn_name, params)


# ---------------------------------------------------------------------------
# Wallet / balance
# ---------------------------------------------------------------------------

async def get_wallet(user_id: str) -> dict | None:
    rows = await sb_select(
        "credit_wallets",
        filters=[("user_id", "eq", user_id)],
        single=True,
    )
    return rows


def _needs_initial_allocation(wallet: dict | None) -> bool:
    # Some deployed grant functions leave the legacy flag false on INSERT.
    # Lifetime issuance is durable even after the user spends the allocation.
    return not wallet or (wallet.get("free_allocation_issued") is False
                          and not wallet.get("lifetime_credits_issued"))


async def _welcome_reference(user_id: str) -> str:
    """The welcome allocation belongs to this signup, not a previously deleted account."""
    user = await sb_select("users", filters=[("id","eq",user_id)], columns="created_at", single=True)
    created = (user or {}).get("created_at")
    if not created:
        return "welcome:initial"  # Compatibility for older account records.
    signup = datetime.fromisoformat(str(created).replace("Z","+00:00"))
    if signup.tzinfo is None:
        signup = signup.replace(tzinfo=timezone.utc)
    signup = signup.astimezone(timezone.utc).isoformat(timespec="microseconds")
    receipts = await sb_select("stripe_credit_grants",filters=[("user_id","eq",user_id),("reference","like","welcome:%")],columns="reference,created_at") or []
    for receipt in receipts:
        stamp = receipt.get("created_at")
        if not stamp:
            return receipt["reference"]  # An undated legacy receipt is not safe to repeat.
        issued = datetime.fromisoformat(str(stamp).replace("Z","+00:00"))
        if issued.tzinfo is None:
            issued = issued.replace(tzinfo=timezone.utc)
        if issued >= datetime.fromisoformat(signup):
            return receipt["reference"]  # Already issued during this account's lifetime.
    # Stale trial policy flags must not expire a recreated account's new allocation.
    for table,column,extra in (("stripe_credit_grants","created_at",[("reference","eq","trial:expired")]),
                               ("trial_credit_upgrades","upgraded_at",[])):
        try:
            await sb_delete(table,filters=[("user_id","eq",user_id),(column,"lt",signup),*extra])
        except Exception as error:
            if not any(code in str(error) for code in ("PGRST205","42P01")):
                raise
    return "welcome:initial:" + uuid.uuid5(uuid.NAMESPACE_URL,f"{user_id}:{signup}").hex


async def ensure_wallet(user_id: str) -> dict:
    """Return existing wallet, or create one with the correct plan allocation."""
    wallet = await get_wallet(user_id)
    if not _needs_initial_allocation(wallet):
        return wallet

    # Once only (the owner, 31 Oct: a new user had 100, not the one-time 50): the first sign-in's requests arrive together
    # and each found no wallet, so each granted the welcome credits. One at a time per account, and never a second grant.
    async with _wallet_locks.setdefault(user_id, asyncio.Lock()):
        wallet = await get_wallet(user_id)
        if not _needs_initial_allocation(wallet):
            return wallet
        initial_credits, plan_code = await _initial_credits_for_user(user_id)
        reason = f"{plan_code} initial credit allocation"
        reference = "welcome:initial"
        subscription = await _get_subscription(user_id) if plan_code != "explorer" else None
        if (subscription or {}).get("stripe_subscription_id"):
            subscription_id = subscription["stripe_subscription_id"]
            reference = "subscription:" + subscription_id
            reason = f"{plan_code} subscription credit allocation [{subscription_id}]"
        elif plan_code == "explorer":
            reference = await _welcome_reference(user_id)
        given = await sb_select("credit_transactions", filters=[("user_id", "eq", user_id), ("description", "eq", reason)], columns="id", limit=1)
        if not given:
            await _rpc("grant_stripe_credits_once", {
                "p_user_id": user_id,
                "p_reference": reference,
                "p_amount": initial_credits,
                "p_reason": reason,
            })
        wallet = await get_wallet(user_id)
        if _needs_initial_allocation(wallet):
            raise HTTPException(status_code=503,detail={"code":"CREDIT_WALLET_INITIALIZING","message":"Your welcome credits couldn't be prepared yet. Please retry shortly."})
    return wallet  # type: ignore[return-value]


_wallet_locks: dict[str, asyncio.Lock] = {}


async def _get_subscription(user_id: str) -> dict | None:
    try:
        return await sb_select("user_subscriptions", filters=[("user_id", "eq", user_id)], single=True)
    except Exception:
        return None


async def _get_plan_config(plan_code: str) -> dict | None:
    try:
        return await sb_select("plan_credit_config", filters=[("plan_code", "eq", plan_code)], single=True)
    except Exception:
        return None


async def _get_plan_feature_entitlement(plan_code: str, feature_code: str) -> dict | None:
    try:
        return await sb_select(
            "plan_feature_entitlements",
            filters=[("plan_code", "eq", normalise_plan_key(plan_code)), ("feature_code", "eq", feature_code)],
            single=True,
        )
    except Exception:
        return None


_FEATURE_TO_MODULE: dict[str, str] = {
    # blueprint module
    "business_plan": "blueprint",
    "business_plan_full": "blueprint",
    "business_plan_section": "blueprint",
    "proposal_full": "blueprint",
    "proposal_section": "blueprint",
    "sales_letter_full": "blueprint",
    "sales_letter_section": "blueprint",
    "live_plan_import_extract": "blueprint",
    "live_plan_scenario_adopt": "blueprint",
    "live_plan_kpi_refresh": "blueprint",
    "live_plan_narrative_refresh": "blueprint",
    "live_plan_full_refresh": "blueprint",
    "email_share": "blueprint",
    # validation module
    "idea_validation": "validation",
    "service_validation": "validation",
    "suggest_field": "validation",
    "market_data_refresh": "validation",
    # simulation module
    "scenario_ai_interpretation": "simulation",
    "run_simulation": "simulation",
}


async def _has_platform_grant(user_id: str, feature_code: str) -> bool:
    module_key = _FEATURE_TO_MODULE.get(feature_code)
    if not module_key:
        # Unknown feature — fall back to checking all grants for this user
        try:
            rows = await sb_select("user_platform_grants", filters=[("user_id", "eq", user_id)], columns="module_key,feature_key")
            return len(rows) > 0
        except Exception:
            return False
    # Also accept cross-module grants: marketplace grants cover blueprint proposal features
    _CROSS_MODULE: dict[str, list[str]] = {
        "blueprint": ["marketplace"],
    }
    modules_to_check = [module_key] + _CROSS_MODULE.get(module_key, [])
    try:
        rows = await sb_select(
            "user_platform_grants",
            filters=[("user_id", "eq", user_id)],
            columns="module_key,feature_key",
        )
        for row in rows:
            if row.get("module_key") not in modules_to_check:
                continue
            # Empty feature_key = whole module granted; matching = specific feature granted
            if not row.get("feature_key") or row.get("feature_key") == feature_code:
                return True
        return False
    except Exception:
        return False


async def _feature_entitled(plan_code: str, feature_code: str, minimum_plan: str | None) -> bool:
    entitlement = await _get_plan_feature_entitlement(plan_code, feature_code)
    if entitlement is not None:
        return bool(entitlement.get("enabled", True))
    return _meets_min_plan(plan_code, minimum_plan)


def _is_credit_controlled(config: dict | None) -> bool:
    if not config:
        return True
    return bool(config.get("credit_controlled", True))


async def _initial_credits_for_user(user_id: str) -> tuple[int, str]:
    """Return (credits, plan_code) for a brand-new wallet based on the user's current plan."""
    sub = await _get_subscription(user_id)
    plan_code = normalise_plan_key((sub or {}).get("plan_key") or "explorer")
    plan_cfg = await _get_plan_config(plan_code)
    credits = WELCOME_CREDITS if plan_code == "explorer" else int((plan_cfg or {}).get("credits_per_period") or 0)
    return credits, plan_code


# One 200-credit allocation during the 14-day trial. Paid allocations never include unused trial credit.
WELCOME_CREDITS = 200
WELCOME_DAYS: int | None = 14
WELCOME_EXPIRED_REASON = "Welcome credits expired after 14-day trial"


def welcome_expires_at(wallet: dict | None) -> datetime | None:
    if WELCOME_DAYS is None:
        return None      # never: the welcome credits don't expire
    try:
        opened = datetime.fromisoformat(str((wallet or {}).get("created_at")).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return opened + timedelta(days=WELCOME_DAYS)


def welcome_left(wallet: dict | None) -> int:
    """Remaining trial credit, capped by the available wallet balance."""
    w = wallet or {}
    if w.get("trial_allocation_used_baseline") is not None:
        used = max(0,int(w.get("lifetime_credits_used") or 0)-int(w["trial_allocation_used_baseline"]))
        return max(0,min(int(w.get("available_credits") or 0),int(w.get("trial_allocation_amount") or 200)-used))
    return max(0, min(int(w.get("available_credits") or 0), WELCOME_CREDITS - int(w.get("lifetime_credits_used") or 0)))


async def expire_welcome_credits(user_id: str, wallet: dict | None, plan_code: str, now: datetime | None = None) -> dict | None:
    """Expire the unused trial allocation atomically at the account's trial end."""
    now = now or datetime.now(timezone.utc)
    from app.modules.plans.access import resolve_subscription
    subscription = await resolve_subscription(user_id)
    ends = datetime.fromisoformat(subscription.current_period_end.replace("Z", "+00:00")) if subscription.status in ("trial", "expired") and subscription.current_period_end else None
    if ends and ends.tzinfo is None:
        ends = ends.replace(tzinfo=timezone.utc)
    left = welcome_left(wallet)
    if plan_code != "explorer" or not wallet or not ends or now < ends or left <= 0:
        return wallet
    try:
        result = await _rpc("expire_trial_credits_once", {"p_user_id": user_id})
        if not isinstance(result, dict) or not result.get("ok"):
            raise RuntimeError("Trial credit expiry could not be confirmed")
        return {**wallet, "available_credits": int(result["balance"])}
    except Exception:      # noqa: BLE001 - the balance is shown as it stands; tried again on the next read
        logger.warning("welcome credits could not be expired for %s", user_id, exc_info=True)
        return wallet


async def get_balance(user_id: str) -> int:
    """The credits available (for a member under a team plan: the team's pool, within their allowance). An account with no wallet yet is given its starting allocation here:
    a brand-new account that goes straight to a task (from the homepage) must not be told it is out
    of credits just because no page has opened its wallet yet."""
    from app.modules.plans.team import allowance_of, payer_for
    payer, team = await payer_for(user_id)
    if team:
        pool = await get_wallet(payer)
        left = allowance_of(team["member"])["left"]
        have = int((pool or {}).get("available_credits") or 0)
        return have if left is None else min(have, left)
    wallet = await get_wallet(user_id)
    if _needs_initial_allocation(wallet):
        try:
            wallet = await ensure_wallet(user_id)
        except Exception:      # A provisioning failure is unknown, not an exhausted balance.
            logger.warning("credit wallet could not be opened for %s", user_id, exc_info=True)
            raise
    if wallet and int(wallet.get("available_credits") or 0) > 0:
        sub = await _get_subscription(user_id)
        wallet = await expire_welcome_credits(user_id, wallet, normalise_plan_key((sub or {}).get("plan_key") or "explorer"))
    return wallet["available_credits"] if wallet else 0


async def get_balance_info(user_id: str) -> dict:
    """Return full credit info: balance + plan allocation + reset date."""
    from app.modules.plans.team import allowance_of, payer_for
    payer, team = await payer_for(user_id)
    if team:
        # A member: the team's pool and their own monthly allowance from it.
        pool = await get_wallet(payer) or {}
        a = allowance_of(team["member"])
        have = int(pool.get("available_credits") or 0)
        return {"available_credits": have if a["left"] is None else min(have, a["left"]), "held_credits": 0,
                "lifetime_credits_issued": 0, "lifetime_credits_used": a["used"], "next_reset_at": pool.get("next_reset_at"),
                "monthly_allocation": a["monthly"] or 0, "plan_code": team["plan"], "plan": team["plan"],
                "pooled": True, "allowance": a["monthly"], "allowance_used": a["used"], "pool_available": have,
                "welcome_expires_at": None, "welcome_left": 0}
    wallet, sub = await asyncio.gather(get_wallet(user_id), _get_subscription(user_id))
    if _needs_initial_allocation(wallet):
        wallet = await ensure_wallet(user_id)
    plan_code = normalise_plan_key((sub or {}).get("plan_key") or "explorer")
    wallet = await expire_welcome_credits(user_id, wallet, plan_code)
    plan_cfg = await _get_plan_config(plan_code)
    monthly_allocation = int((plan_cfg or {}).get("credits_per_period") or 0)
    from app.modules.plans.access import resolve_subscription
    trial = await resolve_subscription(user_id)
    ends = datetime.fromisoformat(trial.current_period_end.replace("Z", "+00:00")) if trial.status in ("trial", "expired") and trial.current_period_end else None
    return {
        # Trial dates use account signup time, independently of when the wallet was opened.
        "welcome_expires_at": ends.isoformat() if ends and ends > datetime.now(timezone.utc) and welcome_left(wallet) > 0 else None,
        "welcome_left": welcome_left(wallet) if plan_code == "explorer" else 0,
        "available_credits": wallet["available_credits"] if wallet else 0,
        "held_credits": wallet["held_credits"] if wallet else 0,
        "lifetime_credits_issued": wallet["lifetime_credits_issued"] if wallet else 0,
        "lifetime_credits_used": wallet["lifetime_credits_used"] if wallet else 0,
        "next_reset_at": wallet.get("next_reset_at") if wallet else None,
        "monthly_allocation": 0 if plan_code == "explorer" else monthly_allocation,
        "trial_ends_at": ends.isoformat() if ends else None,
        "trial_status": trial.status,
        "plan_code": plan_code,
        "plan": plan_code,
    }


async def reset_monthly_credits(user_id: str, plan_code: str, next_reset_at: str | None = None) -> dict:
    """Issue a fresh monthly allocation — called on Stripe invoice.paid."""
    return await provision_plan_credits(
        user_id, plan_code,
        reason=f"{plan_code} monthly credit renewal",
    )


# ---------------------------------------------------------------------------
# Feature config
# ---------------------------------------------------------------------------

# The smallest charge on the system. Anything that is charged at all costs at least this much;
# a price of 0 still means free. Applied wherever a price is read, so the price list, the
# checks before a charge and the charge itself always agree, whatever the stored row says.
MIN_CREDIT_CHARGE = 2


def charged(cost: Any) -> int:
    """What a stored price actually costs: 0 stays free, anything else is at least the minimum."""
    try:
        cost = int(cost or 0)
    except (TypeError, ValueError):
        cost = 0
    return 0 if cost <= 0 else max(MIN_CREDIT_CHARGE, cost)


def _with_minimum(row: dict | None) -> dict | None:
    if row and "credit_cost" in row:
        row = {**row, "credit_cost": charged(row.get("credit_cost"))}
    return row


async def get_feature_config(feature_code: str) -> dict | None:
    """The live price list's row, or the migrations' own when the row is missing (QA PF1): never "not found"
    for a feature the product sells."""
    from app.modules.credits.catalogue import default_config
    try:
        row = await sb_select("credit_feature_config", filters=[("feature_code", "eq", feature_code)], single=True)
    except Exception:      # noqa: BLE001 - the price list can't be read: the migrations' prices stand
        row = None
    return _with_minimum(row or default_config(feature_code))


async def get_all_features() -> list[dict]:
    # The live list as stored (the admin edits these rows); the catalogue only stands in for a single missing row.
    return [_with_minimum(r) for r in await sb_select("credit_feature_config", order="feature_code") or []]


async def update_feature_config(feature_code: str, updates: dict) -> dict | None:
    from app.core.supabase import sb_update
    allowed = {"credit_cost", "feature_name", "enabled", "minimum_plan", "credit_controlled", "refundable_on_failure"}
    payload = {k: v for k, v in updates.items() if k in allowed}
    if "credit_cost" in payload:
        payload["credit_cost"] = charged(payload["credit_cost"])      # 0 (free) or at least the minimum, never 1
    if not payload:
        return None
    await sb_update("credit_feature_config", payload=payload, filters=[("feature_code", "eq", feature_code)])
    return await get_feature_config(feature_code)


# ---------------------------------------------------------------------------
# Atomic reserve / commit / release
# ---------------------------------------------------------------------------

async def _trial_credit_error(user_id: str, config: dict) -> dict | None:
    from app.modules.plans.team import team_of
    if await team_of(user_id):
        return None  # Paid/team coverage is checked against its pool and allowance below.
    from app.modules.plans.access import resolve_subscription, effective_access
    sub = await resolve_subscription(user_id)
    if sub.status not in ("trial", "expired"):
        return None
    access = await effective_access(user_id)
    if access.get("full_access") or access.get("team_owner"):
        return None
    if sub.status == "expired" and _is_credit_controlled(config):
        return {"ok": False, "error": "TRIAL_EXPIRED", "upgrade": True, "message": "Your 14-day trial has ended. Upgrade to continue."}
    if _is_credit_controlled(config) and await get_balance(user_id) <= 0:
        return {"ok": False, "error": "INSUFFICIENT_CREDITS", "available": 0, "required": max(1, int(config.get("credit_cost") or 0)),
                "upgrade": True, "message": "Your 200 trial AI credits are used up. Upgrade to keep using AI. Other tools remain available until your trial ends."}
    return None

async def reserve_credits(
    user_id: str,
    feature_code: str,
    generation_id: str | None = None,
) -> dict:
    """
    Reserve credits for a feature. Returns:
      {"ok": True, "transaction_id": ..., "generation_id": ...}  on success
      {"ok": False, "error": "INSUFFICIENT_CREDITS", "available": N, "required": N}
      {"ok": False, "error": "WALLET_NOT_FOUND"}
      {"ok": False, "error": "FEATURE_NOT_FOUND"}
      {"ok": False, "error": "FEATURE_DISABLED"}
    """
    config = await get_feature_config(feature_code)
    if not config:
        return {"ok": False, "error": "FEATURE_NOT_FOUND"}
    if not config["enabled"]:
        return {"ok": False, "error": "FEATURE_DISABLED"}
    trial_error = await _trial_credit_error(user_id, config)
    if trial_error:
        return trial_error

    credit_cost = int(config.get("credit_cost") or 0)
    plan_code = await entitled_plan(user_id)
    entitled = await _feature_entitled(plan_code, feature_code, config.get("minimum_plan")) or await _has_platform_grant(user_id, feature_code)
    if not entitled:
        return {"ok": False, **not_entitled_detail(feature_code, config, plan_code)}

    gen_id = generation_uuid(generation_id)
    # A member under a team plan draws on the team's pooled credits, within the allowance the owner set (the pricing
    # PDF, 19 Oct 2026: "2,000 pooled AI credits"). Anyone else pays from their own wallet.
    from app.modules.plans.team import allowance_of, payer_for
    payer, team = await payer_for(user_id)
    idempotency_key = f"{payer}:{feature_code}:{gen_id}"
    if team and _is_credit_controlled(config) and credit_cost > 0:
        a = allowance_of(team["member"])
        if a["monthly"] is not None and a["used"] + credit_cost > a["monthly"]:
            return {"ok": False, "error": "MEMBER_ALLOWANCE_USED", "available": a["left"], "required": credit_cost,
                    "message": f"You've used {a['used']} of the {a['monthly']} AI credits your team gives you this month. "
                               "Ask the workspace owner for more. Nothing was charged."}

    if not _is_credit_controlled(config) or credit_cost <= 0:
        return {
            "ok": True,
            "no_hold": True,
            "transaction_id": None,
            "generation_id": gen_id,
            "credit_cost": credit_cost,
            "credit_controlled": _is_credit_controlled(config),
            "plan": plan_code,
            "minimum_plan": config.get("minimum_plan") or DEFAULT_MIN_PLAN,
        }

    result = await _rpc("reserve_credits", {
        "p_user_id": payer,
        "p_feature_code": feature_code,
        "p_credit_cost": credit_cost,
        "p_generation_id": gen_id,
        "p_idempotency_key": idempotency_key,
    })

    if isinstance(result, dict):
        result["generation_id"] = gen_id
        result["credit_cost"] = credit_cost
        result["credit_controlled"] = True
        result["plan"] = plan_code
        result["minimum_plan"] = config.get("minimum_plan") or DEFAULT_MIN_PLAN
        result["payer"] = payer
    return result


async def commit_credits(
    generation_id: str,
    user_id: str,
    feature_code: str,
    no_hold: bool = False,
) -> dict:
    """Confirm a successful AI generation — finalize credit deduction."""
    if no_hold:
        return {"ok": True, "no_hold": True}
    from app.modules.plans.team import payer_for, record_use
    payer, team = await payer_for(user_id)
    generation_id = generation_uuid(generation_id)
    idempotency_key = f"{payer}:{feature_code}:{generation_id}"
    out = await _rpc("commit_credits", {
        "p_generation_id": generation_id,
        "p_idempotency_key": idempotency_key,
    })
    if team and isinstance(out, dict) and out.get("ok") and not out.get("already_committed"):
        try:      # what a member used, counted against their monthly allowance
            cfg = await get_feature_config(feature_code)
            await record_use(team, charged((cfg or {}).get("credit_cost")))
        except Exception:      # noqa: BLE001 - the charge stands; the count is caught up on the next one
            logger.warning("member credit use not recorded for %s", user_id, exc_info=True)
    return out


async def release_credits(
    generation_id: str,
    user_id: str,
    feature_code: str,
    no_hold: bool = False,
) -> dict:
    """Return held credits if generation failed."""
    if no_hold:
        return {"ok": True, "no_hold": True}
    from app.modules.plans.team import payer_for
    payer, _team = await payer_for(user_id)
    generation_id = generation_uuid(generation_id)
    idempotency_key = f"{payer}:{feature_code}:{generation_id}"
    return await _rpc("release_credits", {
        "p_generation_id": generation_id,
        "p_idempotency_key": idempotency_key,
    })


# ---------------------------------------------------------------------------
# Plan provisioning (called on checkout completion / plan change)
# ---------------------------------------------------------------------------

async def provision_plan_credits(user_id: str, plan_code: str, reason: str = "") -> dict:
    """
    Grant the correct credits for plan_code to user_id.
    Safe to call on plan change — always grants the full allocation.
    """
    plan_code = normalise_plan_key(plan_code)
    plan_cfg = await _get_plan_config(plan_code)
    credits = int((plan_cfg or {}).get("credits_per_period") or 0)
    if credits <= 0:
        return {"ok": True, "granted": 0}
    return await grant_credits(
        user_id,
        credits,
        grant_type="allocation",
        reason=reason or f"{plan_code} plan credit allocation",
    )


# ---------------------------------------------------------------------------
# Grant credits (allocation / promotion / admin)
# ---------------------------------------------------------------------------

async def grant_credits(
    user_id: str,
    amount: int,
    grant_type: str = "allocation",
    reason: str = "Manual grant",
    next_reset_at: str | None = None,
) -> dict:
    return await _rpc("grant_credits", {
        "p_user_id": user_id,
        "p_amount": amount,
        "p_type": grant_type,
        "p_reason": reason,
        "p_next_reset_at": next_reset_at,
    })


# ---------------------------------------------------------------------------
# Admin deduction
# ---------------------------------------------------------------------------

async def deduct_credits_admin(user_id: str, amount: int, reason: str) -> dict:
    """Admin-only: remove credits from a wallet without affecting lifetime_credits_issued."""
    return await _rpc("admin_deduct_credits", {
        "p_user_id": user_id,
        "p_amount": abs(amount),
        "p_reason": reason,
    })


# ---------------------------------------------------------------------------
# Transaction history
# ---------------------------------------------------------------------------

async def get_transactions(
    user_id: str,
    limit: int = 50,
    start_date: str | None = None,
    end_date: str | None = None,
    feature_code: str | None = None,
    transaction_type: str | None = None,
    status: str | None = None,
) -> list[dict]:
    filters: list[tuple[str, str, Any]] = [("user_id", "eq", user_id)]
    if feature_code:
        filters.append(("feature_code", "eq", feature_code))
    if transaction_type:
        filters.append(("transaction_type", "eq", transaction_type))
    if status:
        filters.append(("status", "eq", status))
    if start_date:
        filters.append(("created_at", "gte", start_date))
    if end_date:
        filters.append(("created_at", "lte", end_date))
    return await sb_select(
        "credit_transactions",
        filters=filters,
        order="created_at",
        desc=True,
        limit=limit,
    )


# ---------------------------------------------------------------------------
# Check credits (non-atomic, for pre-flight UI display only)
# ---------------------------------------------------------------------------

async def check_credits(user_id: str, feature_code: str) -> dict:
    """
    Non-atomic check: returns whether the user can afford the feature.
    Do NOT use this as the actual gate — use reserve_credits for that.
    """
    config = await get_feature_config(feature_code)
    if not config:
        return {"allowed": False, "can_afford": False, "reason": "FEATURE_NOT_FOUND"}
    trial_error = await _trial_credit_error(user_id, config)
    if trial_error:
        return {**trial_error, "allowed": False, "can_afford": False, "reason": trial_error["error"]}

    balance = await get_balance(user_id)
    cost = int(config.get("credit_cost") or 0)
    plan_code = await entitled_plan(user_id)
    entitled = await _feature_entitled(plan_code, feature_code, config.get("minimum_plan")) or await _has_platform_grant(user_id, feature_code)
    credit_controlled = _is_credit_controlled(config)
    allowed = bool(config.get("enabled", True)) and entitled and (not credit_controlled or balance >= cost)
    return {
        # QA PF1: the plan is checked before any credits are shown. Refused, it says why, in words.
        **({"refusal": not_entitled_detail(feature_code, config, plan_code)} if not entitled else {}),
        "feature_name": config.get("feature_name"),
        "cost_shown": cost if credit_controlled else 0,      # what a confirmation shows is what is charged
        "allowed": allowed,
        "can_afford": allowed,
        "entitled": entitled,
        "credit_controlled": credit_controlled,
        "available_credits": balance,
        "available": balance,
        "required_credits": cost,
        "required": cost,
        "remaining_after_action": balance - cost if credit_controlled else balance,
        "minimum_plan": config.get("minimum_plan") or DEFAULT_MIN_PLAN,
        "plan": plan_code,
        "plan_code": plan_code,
        "feature_code": feature_code,
    }


# ---------------------------------------------------------------------------
# Credit guard context manager
# ---------------------------------------------------------------------------

def generation_uuid(key: Any) -> str:
    """The wallet's idempotency key is a UUID column (credit_transactions.generation_id). A caller's own key (a research
    run's "rr_…") becomes a stable UUID from it, so the same action is still charged once (QA R9-1: an "rr_" id made
    every live research run fail at the reserve, and the run then reported "nothing found")."""
    text = str(key or "").strip()
    if not text:
        return str(uuid.uuid4())
    try:
        return str(uuid.UUID(text))
    except ValueError:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"enterprate:charge:{text}"))


@asynccontextmanager
async def credit_guard(user_id: str, feature_code: str, generation_id: str | None = None):
    """
    Usage:
        async with credit_guard(user_id, "idea_validation"):
            result = await run_ai_call(...)

    Atomically reserves credits before the AI call, commits on success,
    releases on failure. Raises HTTP 402 if the user has insufficient credits.
    """
    gen_id = generation_uuid(generation_id)
    reservation = await reserve_credits(user_id, feature_code, gen_id)

    if not reservation.get("ok"):
        err = reservation.get("error", "UNKNOWN")
        if err == "MEMBER_ALLOWANCE_USED":
            raise HTTPException(status_code=402, detail={**{k: v for k, v in reservation.items() if k != "ok"}, "feature_code": feature_code})
        if err == "INSUFFICIENT_CREDITS":
            available = reservation.get("available", 0)
            required = reservation.get("required", 0)
            raise HTTPException(
                status_code=402,
                detail={
                    "error": "INSUFFICIENT_CREDITS",
                    "message": f"Not enough credits. You have {available} credits but this feature requires {required}.",
                    "available": available,
                    "required": required,
                    "feature_code": feature_code,
                },
            )
        if err == "WALLET_NOT_FOUND":
            # Auto-provision wallet (first use)
            await ensure_wallet(user_id)
            reservation = await reserve_credits(user_id, feature_code, gen_id)
            if not reservation.get("ok"):
                raise HTTPException(
                    status_code=402,
                    detail={"error": reservation.get("error"), "feature_code": feature_code},
                )
        elif err == "FEATURE_NOT_ENTITLED":
            raise HTTPException(status_code=403, detail={k: v for k, v in reservation.items() if k != "ok"})
        else:
            raise HTTPException(
                status_code=403,
                detail={"error": err, "feature_code": feature_code,
                        "message": "This isn't available on your account just now. Nothing was charged."},
            )

    no_hold = bool(reservation.get("no_hold"))
    _success = False
    try:
        yield gen_id
        _success = True
    finally:
        try:
            if _success:
                await commit_credits(gen_id, user_id, feature_code, no_hold=no_hold)
            else:
                await release_credits(gen_id, user_id, feature_code, no_hold=no_hold)
        except Exception as _cleanup_err:
            from app.shared.telemetry_outbox import defer_credit_settlement
            await defer_credit_settlement("commit" if _success else "release", gen_id, user_id, feature_code, no_hold)
            import logging as _log
            _log.getLogger(__name__).error(
                "credit_guard cleanup failed (gen=%s user=%s feature=%s success=%s): %s",
                gen_id, user_id, feature_code, _success, _cleanup_err,
            )
