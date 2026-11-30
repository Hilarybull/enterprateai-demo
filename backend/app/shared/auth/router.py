from __future__ import annotations

import json
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from app.shared import limits
from app.shared.auth.password_rules import check_new_password
from app.shared.turnstile import require_human
from app.core.config import get_settings
from app.core.supabase import sb_delete, sb_insert, sb_select, sb_update
from app.shared.auth.google import verify_google_id_token
from app.shared.auth.schemas import ChangePasswordRequest, DeleteAccountRequest, ForgotPasswordRequest, GoogleAuthRequest, LoginRequest, RegisterRequest, ResetPasswordRequest, SetPasswordRequest, TokenResponse, UpdateProfileRequest, UserPublic
from app.shared.auth.security import create_access_token, decode_token, hash_password, verify_password
from app.shared.auth.deps import forget_user, get_current_user
from app.shared.email.resend import send_password_reset_email, send_password_otp_email, send_email_verification_email

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])
DEMO_USER_ID = "demo@enterprate.ai"
DEMO_USER_EMAIL = "demo@enterprate.ai"
DEMO_USER_PASSWORD = "enterprateai-demo-access"

# Attempts: (how many, in how many seconds). Wrong passwords are counted for the address and account together, so someone
# guessing from elsewhere can't lock the real owner out, with a higher ceiling on each alone for guessing that moves around.
LOGIN_PAIR, LOGIN_EMAIL, LOGIN_IP = (10, 900), (50, 900), (200, 900)
RESET_ASK_EMAIL, RESET_ASK_IP = (3, 3600), (20, 3600)
RESET_TRY_IP = (20, 900)
OTP_TRY = (5, 600)
OTP_SEND = (5, 3600)
REGISTER_IP = (20, 3600)
DEMO_IP = (30, 3600)
TOO_MANY = "Too many attempts. Please wait a few minutes and try again."


def _within(key: str, rule: tuple[int, int]) -> None:
    if not limits.hit(key, *rule):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=TOO_MANY)


async def _resolve_referral_attribution(new_user_id: str, ref_click_id: str | None, ref_code: str | None) -> None:
    """Attempt to link a new user to a referrer. Silent on failure — never blocks registration."""
    try:
        from app.modules.referral import service as ref_svc
        from app.modules.referral.service import create_attribution

        # Resolve referrer via click_id or code
        referrer_user_id: str | None = None
        click_id: str | None = None
        method = "click"

        if ref_click_id:
            click = await sb_select("referral_clicks", filters=[("id", "eq", ref_click_id)], single=True)
            if click:
                expiry_raw = click.get("expires_at")
                if expiry_raw:
                    expiry = datetime.fromisoformat(expiry_raw.replace("Z", "+00:00"))
                    if expiry > datetime.now(timezone.utc):
                        referrer_user_id = click.get("participant_user_id")
                        click_id = click["id"]
                        # Mark click as converted
                        await sb_update("referral_clicks", filters=[("id", "eq", click_id)], payload={"converted": True})

        if not referrer_user_id and ref_code:
            participant = await ref_svc.get_participant_by_code(ref_code)
            if participant:
                referrer_user_id = participant["user_id"]
                method = "manual_code"

        if not referrer_user_id:
            return

        # Self-referral check
        if referrer_user_id == new_user_id:
            await ref_svc.flag_fraud(
                entity_type="user",
                entity_id=new_user_id,
                rule="self_referral",
                severity="high",
                evidence={"ref_code": ref_code, "ref_click_id": ref_click_id},
            )
            return

        # Only new users qualify — check referrer is an active participant
        participant_row = await sb_select(
            "referral_participants",
            filters=[("user_id", "eq", referrer_user_id), ("status", "eq", "active")],
            single=True,
        )
        if not participant_row:
            return

        await create_attribution(
            referred_user_id=new_user_id,
            referrer_user_id=referrer_user_id,
            click_id=click_id,
            method=method,
        )
        logger.info("Referral attribution: %s referred by %s", new_user_id, referrer_user_id)
    except Exception as exc:
        logger.warning("Referral attribution failed for new user %s: %s", new_user_id, exc)


@router.post("/register", response_model=UserPublic)
async def register(payload: RegisterRequest, request: Request) -> UserPublic:
    _within(f"register:{limits.client_ip(request)}", REGISTER_IP)
    await require_human(request)
    await check_new_password(payload.password)
    settings = get_settings()
    existing = await sb_select("users", filters=[("email", "eq", payload.email.lower())], single=True)
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")
    verification_token = secrets.token_urlsafe(32)
    user_doc = {
        "id": payload.email.lower(),
        "email": payload.email.lower(),
        "password_hash": hash_password(payload.password),
        "name": payload.full_name,
        "email_verified": False,
        "email_verification_token": verification_token,
    }
    await sb_insert("users", user_doc)
    await _record_signup_choices(user_doc["id"], opted_in=bool(payload.marketing_opt_in), timezone_name=payload.timezone)
    await _resolve_referral_attribution(user_doc["id"], payload.ref_click_id, payload.ref_code)
    # A failed send isn't fatal: the user can request a new link from the
    # "check your inbox" screen or when they try to sign in.
    await _send_verification(user_doc["email"], verification_token, payload.full_name)
    return UserPublic(id=user_doc["id"], email=user_doc["email"], email_verification_sent=True)


async def _record_signup_choices(user_id: str, *, opted_in: bool, timezone_name: str | None) -> None:
    """The "send me tips" choice and the person's timezone. Kept apart from creating the account, so
    sign-up never depends on it (or on the columns for it being there yet)."""
    patch: dict = {}
    if timezone_name:
        patch["timezone"] = timezone_name[:64]
    if opted_in:
        patch.update({"marketing_email_status": "subscribed", "marketing_permission_source": "signup_checkbox_v1", "marketing_last_change_source": "signup_checkbox_v1",
                      "marketing_permission_wording": "tips-v1", "marketing_permission_at": datetime.now(timezone.utc).isoformat()})
    if not patch:
        return
    try:
        await sb_update("users", filters=[("id", "eq", user_id)], payload=patch)
    except Exception as exc:      # noqa: BLE001
        logger.warning("Sign-up choices could not be saved for %s: %s", user_id, exc)


async def _mark_verified(user_id: str) -> None:
    # Prepare the shared account wallet before the first signed-in page loads.
    # Balance/task entry points retry safely if provisioning is temporarily unavailable.
    try:
        from app.modules.credits.service import ensure_wallet
        await ensure_wallet(user_id)
    except Exception:
        logger.warning("Welcome credits provisioning will retry for %s", user_id, exc_info=True)
    try:
        await sb_update("users", filters=[("id", "eq", user_id)], payload={"verified_at": datetime.now(timezone.utc).isoformat()})
    except Exception as exc:      # noqa: BLE001
        logger.warning("verified_at could not be saved for %s: %s", user_id, exc)
    from app.modules.activation.router import queue_welcome
    await queue_welcome(user_id)


def _verify_url(token: str) -> str:
    # frontend_url may alias CORS_ORIGINS, which can be a comma-separated list
    frontend = get_settings().frontend_url
    if isinstance(frontend, list):
        frontend = frontend[0]
    base = str(frontend).split(",")[0].strip().rstrip("/")
    return f"{base}/verify-email?token={token}"


async def _send_verification(email: str, token: str, name: str | None) -> bool:
    try:
        await send_email_verification_email(to_email=email, verify_url=_verify_url(token), name=name)
        return True
    except Exception as e:
        logger.warning("Verification email send failed for %s: %s", email, e)
        return False


# email → last resend time; stops the endpoint being used to spam an inbox.
_last_verification_resend: dict[str, datetime] = {}
_RESEND_COOLDOWN = timedelta(seconds=60)


@router.post("/resend-verification")
async def resend_verification(payload: ForgotPasswordRequest) -> dict:
    """Send a fresh verification link. Always returns the same response so it
    can't be used to discover which emails have accounts."""
    email = payload.email.lower()
    now = datetime.now(timezone.utc)
    last = _last_verification_resend.get(email)
    if last and now - last < _RESEND_COOLDOWN:
        return {"sent": True}
    _last_verification_resend[email] = now

    user = await sb_select("users", filters=[("id", "eq", email)], single=True)
    if user and user.get("email_verified") is False:
        token = user.get("email_verification_token") or secrets.token_urlsafe(32)
        if token != user.get("email_verification_token"):
            await sb_update("users", filters=[("id", "eq", email)], payload={"email_verification_token": token})
        await _send_verification(email, token, user.get("name"))
    return {"sent": True}


@router.get("/verify-email")
async def verify_email(token: str) -> dict:
    user = await sb_select("users", filters=[("email_verification_token", "eq", token)], single=True)
    if not user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired verification link.")
    await sb_update(
        "users",
        filters=[("id", "eq", user["id"])],
        payload={"email_verified": True, "email_verification_token": None},
    )
    await _mark_verified(user["id"])
    return {"verified": True, "email": user["email"]}


@router.post("/accept-marketplace-team-invite")
async def accept_marketplace_team_invite(payload: dict, request: Request) -> dict:
    """Verify an invited teammate's control of their email and sign them in directly to Claims."""
    _within(f"marketplace-team-invite:{limits.client_ip(request)}", (10, 900))
    if not get_settings().marketplace_claim_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")
    invite_token = str(payload.get("token") or "").strip()
    if len(invite_token) < 32 or len(invite_token) > 200:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This invitation link is invalid or has expired.")
    from app.modules.agent.router import get_orchestrator
    from app.modules.marketplace.directory import NotFound as MarketplaceNotFound, service_for
    try:
        email = await service_for(get_orchestrator()).consume_team_invitation(invite_token)
    except MarketplaceNotFound as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This invitation link is invalid or has expired.") from exc

    user = await sb_select("users", filters=[("id", "eq", email)], single=True)
    new_account = user is None
    if not user:
        user = {"id": email, "email": email, "name": email.split("@", 1)[0], "password_hash": None,
                "auth_provider": "email_invitation", "email_verified": True, "email_verification_token": None,
                "created_at": datetime.now(timezone.utc).isoformat()}
        try:
            await sb_insert("users", user)
        except Exception:
            # A simultaneous click may have created the same email account after our first read.
            user = await sb_select("users", filters=[("id", "eq", email)], single=True)
            if not user:
                raise
    if user.get("email_verified") is False:
        await sb_update("users", filters=[("id", "eq", email)], payload={"email_verified": True, "email_verification_token": None})
        await _mark_verified(email)
    if user.get("is_blocked"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account is suspended. Contact support.")
    if new_account:
        await _mark_verified(email)
    return {"access_token": create_access_token(subject=email), "token_type": "bearer", "email": email}


@router.post("/marketplace-claim-link")
async def marketplace_claim_link(payload: dict, request: Request) -> dict:
    """The one-click claim link emailed to a business's listed address (the owner, 14 Nov): opening it verifies that
    address, signs its owner in (making the account if there isn't one), hands them the profile and makes their workspace."""
    _within(f"marketplace-claim-link:{limits.client_ip(request)}", (10, 900))
    if not get_settings().marketplace_claim_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")
    token = str(payload.get("token") or "").strip()
    unusable = "This claim link has already been used or has expired. Sign in, or open the business's profile to claim it."
    if len(token) < 20 or len(token) > 200:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=unusable)
    from app.modules.agent.router import get_orchestrator
    from app.modules.marketplace import directory as mk
    svc = mk.service_for(get_orchestrator())
    try:
        email = await svc.claim_link_email(token)
    except mk.NotFound as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=unusable) from exc
    except mk.Conflict as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"message": exc.message, **exc.detail}) from exc

    user = await sb_select("users", filters=[("id", "eq", email)], single=True)
    new_account = user is None
    if not user:
        user = {"id": email, "email": email, "name": email.split("@", 1)[0], "password_hash": None,
                "auth_provider": "marketplace_claim_link", "email_verified": True, "email_verification_token": None,
                "created_at": datetime.now(timezone.utc).isoformat()}
        try:
            await sb_insert("users", user)
        except Exception:
            user = await sb_select("users", filters=[("id", "eq", email)], single=True)      # a second click made it first
            if not user:
                raise
    if user.get("is_blocked"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account is suspended. Contact support.")
    if user.get("email_verified") is False:
        await sb_update("users", filters=[("id", "eq", email)], payload={"email_verified": True, "email_verification_token": None})
        await _mark_verified(email)
    try:
        done = await svc.claim_by_email_link({"id": email, "email": email}, token)
    except mk.NotFound as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=unusable) from exc
    except mk.Conflict as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"message": exc.message, **exc.detail}) from exc
    except mk.Forbidden as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc) or "This link was sent to another address.") from exc
    except mk.RateLimited as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Too many claims today. Try again tomorrow.") from exc
    return {"access_token": create_access_token(subject=email), "token_type": "bearer", "email": email, "new_account": new_account, **done}


@router.post("/login", response_model=TokenResponse)
async def login(payload: LoginRequest, request: Request) -> TokenResponse:
    email, ip = payload.email.lower(), limits.client_ip(request)
    pair = f"login:{email}:{ip}"
    if limits.over(pair, *LOGIN_PAIR) or limits.over(f"login:{email}", *LOGIN_EMAIL) or limits.over(f"login-ip:{ip}", *LOGIN_IP):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=TOO_MANY)
    user = await sb_select("users", filters=[("id", "eq", email)], single=True)
    if not user or not verify_password(payload.password, user["password_hash"]):
        for key, rule in ((pair, LOGIN_PAIR), (f"login:{email}", LOGIN_EMAIL), (f"login-ip:{ip}", LOGIN_IP)):
            limits.note(key, rule[1])
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    limits.clear(pair)
    if user.get("email_verified") is False:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Email not verified. Please check your inbox and click the verification link.")
    if user.get("is_blocked"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account suspended. Contact support at tech.support@enterprateai.com")
    token = create_access_token(subject=user["id"])
    return TokenResponse(access_token=token)


@router.post("/demo", response_model=TokenResponse)
async def demo_login(request: Request) -> TokenResponse:
    settings = get_settings()
    if not settings.demo_login_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="The demo isn't available here.")
    _within(f"demo:{limits.client_ip(request)}", DEMO_IP)
    user = await _ensure_demo_user(
        email=(settings.demo_email or DEMO_USER_EMAIL).lower().strip(),
        password=(settings.demo_password or DEMO_USER_PASSWORD),
    )
    token = create_access_token(subject=user["id"])
    # Ensure demo user has a pre-seeded workspace with sample data (non-fatal)
    try:
        await _ensure_demo_workspace(user["id"])
    except Exception as e:
        logger.warning("Demo workspace seed failed (non-fatal): %s", e)
    return TokenResponse(access_token=token)


async def _ensure_demo_user(*, email: str, password: str) -> dict:
    user = await sb_select("users", filters=[("id", "eq", email)], single=True)
    if user and verify_password(password, user.get("password_hash", "")):
        return user

    password_hash = hash_password(password)
    record = {
        "id": email,
        "email": email,
        "password_hash": password_hash,
        "is_blocked": False,
        "email_verified": True,
    }
    if user:
        await sb_update("users", filters=[("id", "eq", email)], payload=record)
        updated = await sb_select("users", filters=[("id", "eq", email)], single=True)
        if updated:
            return updated
    else:
        await sb_insert("users", record)
        created = await sb_select("users", filters=[("id", "eq", email)], single=True)
        if created:
            return created

    return record


_DEMO_MODULE_KEYS = [
    "dashboard", "validation", "blueprint", "simulation",
    "catalogue", "financials", "integrations", "registration", "live_plan",
]


async def _ensure_demo_workspace(user_id: str) -> None:
    # Unlock every module for the demo account through user_platform_grants (a
    # feature-visibility override), NOT a user_subscriptions row. That table is
    # what Stripe writes and the credit system treats as the real plan, so a
    # fake Starter row was an unpaid upgrade plus its monthly credit allocation.
    try:
        # Remove the fake subscription earlier versions created: never billed
        # through Stripe and set to run until 2099.
        existing_sub = await sb_select("user_subscriptions", filters=[("user_id", "eq", user_id)], single=True)
        if (
            existing_sub
            and not existing_sub.get("stripe_subscription_id")
            and str(existing_sub.get("current_period_end") or "").startswith("2099")
        ):
            await sb_delete("user_subscriptions", filters=[("user_id", "eq", user_id)])
    except Exception:
        pass

    try:
        existing_rows = await sb_select(
            "user_platform_grants",
            filters=[("user_id", "eq", user_id)],
            columns="module_key,feature_key",
        )
    except Exception:
        existing_rows = []
    existing_keys = {r["module_key"] for r in (existing_rows or []) if not r.get("feature_key")}
    docs = [
        {"id": str(uuid4()), "user_id": user_id, "module_key": module_key, "feature_key": ""}
        for module_key in _DEMO_MODULE_KEYS
        if module_key not in existing_keys
    ]
    if docs:
        try:
            await sb_insert("user_platform_grants", docs)
        except Exception:
            pass

    demo_data = {
        "workspace_profile": {
            "company_name": "Apex Consulting Ltd",
            "tagline": "Strategic growth for ambitious businesses",
            "about_company": "Apex Consulting is a London-based advisory firm helping ambitious SMEs unlock growth through data-driven strategy, financial planning, and operational excellence. We have supported over 40 businesses across retail, tech, and professional services.",
            "primary_industry": "Business Consulting",
            "business_type": "limited_company",
            "operating_stage": "growth",
            "delivery_model": "hybrid",
            "city": "London",
            "country": "United Kingdom",
            "email": "hello@apexconsulting.co.uk",
            "phone_number": "+44 20 7946 0123",
            "website": "www.apexconsulting.co.uk",
            "target_customer_type": "b2b",
            "primary_revenue_model": "project_based",
            "key_offering_focus": "Strategic advisory and growth planning for UK SMEs",
            "vision": "To be the go-to growth partner for ambitious UK SMEs",
            "mission": "Helping businesses unlock their full potential through practical, data-driven strategy",
            "employee_count": 8,
            "core_values": ["Integrity", "Results-first", "Partnership"],
            "services": [
                {"service_name": "Strategy Sprint", "price": 2500, "unit": "project", "description": "4-week intensive strategy and planning session"},
                {"service_name": "Business Plan", "price": 1500, "unit": "document", "description": "Investor-ready business plan with financial projections"},
                {"service_name": "Market Analysis", "price": 800, "unit": "report", "description": "Competitor and market sizing deep-dive report"},
            ],
        },
        "business_profile": {
            "business_name": "Apex Consulting Ltd",
            "primary_industry": "Business Consulting",
            "location": "London, United Kingdom",
            "currency": "GBP",
            "business_type": "limited_company",
        },
        "catalogue": {
            "products": [
                {"id": "prod-001", "name": "Strategy Sprint", "category": "Service", "price": 2500, "base_price": 2500, "currency": "GBP", "unit": "project", "description": "4-week intensive strategy session", "active": True},
                {"id": "prod-002", "name": "Business Plan", "category": "Service", "price": 1500, "base_price": 1500, "currency": "GBP", "unit": "document", "description": "Investor-ready business plan with financials", "active": True},
                {"id": "prod-003", "name": "Market Analysis Report", "category": "Service", "price": 800, "base_price": 800, "currency": "GBP", "unit": "report", "description": "Deep-dive competitor and market sizing analysis", "active": True},
                {"id": "prod-004", "name": "Growth Advisory Retainer", "category": "Retainer", "price": 1200, "base_price": 1200, "currency": "GBP", "unit": "month", "description": "Ongoing monthly advisory and support", "active": True},
            ],
            "customers": [
                {"id": "cust-001", "name": "Meridian Tech Ltd", "email": "accounts@meridiantech.co.uk", "phone": "+44 7700 900111", "type": "business", "city": "London", "country": "UK", "active": True},
                {"id": "cust-002", "name": "Parkview Retail Group", "email": "finance@parkviewretail.com", "phone": "+44 7700 900222", "type": "business", "city": "Manchester", "country": "UK", "active": True},
                {"id": "cust-003", "name": "BlueSky Ventures", "email": "info@bluesky.vc", "phone": "+44 7700 900333", "type": "business", "city": "Edinburgh", "country": "UK", "active": True},
            ],
            "vendors": [
                {"id": "vend-001", "name": "CloudForce Hosting", "email": "billing@cloudforce.io", "category": "Software", "active": True},
                {"id": "vend-002", "name": "London Office Supplies", "email": "orders@lossupplies.co.uk", "category": "Office", "active": True},
            ],
        },
        "financials": {
            "invoices": [
                {
                    "id": "inv-001", "number": "INV-001",
                    "customer_id": "cust-001", "customer_name": "Meridian Tech Ltd",
                    "date": "2026-06-15", "due_date": "2026-07-15", "status": "paid",
                    "currency": "GBP",
                    "product_ids": ["prod-001"],
                    "product_names": ["Strategy Sprint"],
                    "items": [{"product_id": "prod-001", "name": "Strategy Sprint", "quantity": 1, "unit_price": 2500, "total_amount": 2500}],
                    "subtotal_amount": 2500, "total_amount": 2500,
                },
                {
                    "id": "inv-002", "number": "INV-002",
                    "customer_id": "cust-002", "customer_name": "Parkview Retail Group",
                    "date": "2026-07-01", "due_date": "2026-08-01", "status": "sent",
                    "currency": "GBP",
                    "product_ids": ["prod-002"],
                    "product_names": ["Business Plan"],
                    "items": [{"product_id": "prod-002", "name": "Business Plan", "quantity": 1, "unit_price": 1500, "total_amount": 1500}],
                    "subtotal_amount": 1500, "total_amount": 1500,
                },
                {
                    "id": "inv-003", "number": "INV-003",
                    "customer_id": "cust-003", "customer_name": "BlueSky Ventures",
                    "date": "2026-07-28", "due_date": "2026-08-28", "status": "draft",
                    "currency": "GBP",
                    "product_ids": ["prod-003", "prod-002"],
                    "product_names": ["Market Analysis Report", "Business Plan"],
                    "items": [
                        {"product_id": "prod-003", "name": "Market Analysis Report", "quantity": 1, "unit_price": 800, "total_amount": 800},
                        {"product_id": "prod-002", "name": "Business Plan", "quantity": 1, "unit_price": 1500, "total_amount": 1500},
                    ],
                    "subtotal_amount": 2300, "total_amount": 2300,
                },
            ],
            "expenses": [
                {"id": "exp-001", "description": "CloudForce Hosting", "price": 120, "currency": "GBP", "category": "Software", "date": "2026-07-01", "status": "paid"},
                {"id": "exp-002", "description": "Office Supplies Q3", "price": 85, "currency": "GBP", "category": "Office", "date": "2026-07-15", "status": "paid"},
                {"id": "exp-003", "description": "LinkedIn Premium", "price": 60, "currency": "GBP", "category": "Marketing", "date": "2026-08-01", "status": "pending"},
            ],
        },
    }

    try:
        now = datetime.now(timezone.utc).isoformat()
        existing = await sb_select("workspaces", filters=[("user_id", "eq", user_id)], limit=1, single=True)
        if existing:
            # Keep any existing workspace intact so demo login cannot overwrite
            # a user's real workspace if they reuse the same email elsewhere.
            return
        else:
            await sb_insert("workspaces", {
                "id": str(uuid4()),
                "user_id": user_id,
                "name": "Apex Consulting Ltd",
                "data": demo_data,
                "created_at": now,
                "updated_at": now,
            })
    except Exception as e:
        logger.warning("Demo workspace upsert failed: %s", e)


@router.post("/google", response_model=TokenResponse)
async def google_auth(payload: GoogleAuthRequest) -> TokenResponse:
    settings = get_settings()
    if not settings.google_client_id:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Google auth not configured")

    identity = verify_google_id_token(credential=payload.credential, audience=settings.google_client_id)

    # Upsert user by email to keep user_id stable across auth methods.
    existing = await sb_select("users", filters=[("id", "eq", identity.email)], single=True)
    is_new_user = not existing
    if not existing and payload.intent == "signin":
        # Signing in, with no account for this email (a deleted one included): said, with the way to create one (the owner,
        # 31 Oct: "deleted the account and I'm still able to sign in with Google instead of being told to create one")
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"error": "NO_ACCOUNT", "message": "There's no EnterprateAI account for this Google email. Create an account to get started."})
    if not existing:
        await sb_insert(
            "users",
            {
                "id": identity.email,
                "email": identity.email,
                "auth_provider": "google",
                "google_sub": identity.sub,
                "name": identity.name,
                "picture": identity.picture,
                "email_verified": True,
            },
        )
        await _mark_verified(identity.email)
    else:
        await sb_update(
            "users",
            filters=[("id", "eq", identity.email)],
            payload={"auth_provider": existing.get("auth_provider") or "google", "google_sub": identity.sub, "name": identity.name, "picture": identity.picture, "email_verified": True, "email_verification_token": None},
        )
        if existing.get("email_verified") is False:
            await _mark_verified(identity.email)

    if is_new_user:
        await _resolve_referral_attribution(identity.email, payload.ref_click_id, payload.ref_code)

    token = create_access_token(subject=identity.email)
    return TokenResponse(access_token=token)


def _user_public(user: dict) -> UserPublic:
    return UserPublic(
        id=user["id"],
        email=user["email"],
        name=user.get("name"),
        picture=user.get("picture"),
        auth_provider=user.get("auth_provider"),
        has_password=bool(user.get("password_hash")),
    )


@router.get("/me", response_model=UserPublic)
async def me(user=Depends(get_current_user)) -> UserPublic:
    return _user_public(user)


@router.patch("/me", response_model=UserPublic)
async def update_profile(payload: UpdateProfileRequest, user=Depends(get_current_user)) -> UserPublic:
    updates: dict = {}
    if payload.name is not None:
        updates["name"] = payload.name.strip() or None
    if payload.picture is not None:
        picture = payload.picture.strip()
        if picture and not re.match(r"^data:image/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+$", picture):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Choose a PNG, JPG or WebP image.")
        updates["picture"] = picture or None
    if updates:
        await sb_update("users", filters=[("id", "eq", user["id"])], payload=updates)
        user = {**user, **updates}
    return _user_public(user)


# ── account settings: other devices, a copy of your data, closing the account ──

_EXPORT_HIDDEN = ("password", "hash", "token", "otp", "secret", "google_sub")


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def logout(request: Request) -> Response:
    """Ends this sign-in on the server too, so a copy of its token stops working. Always succeeds: signing out is never refused."""
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        try:
            claims = decode_token(auth.split(" ", 1)[1].strip())
            limits.revoke(claims.get("jti"), float(claims.get("exp") or 0))
        except Exception:      # noqa: BLE001 - already invalid
            pass
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/me/sign-out-others")
async def sign_out_other_devices(user=Depends(get_current_user)) -> dict:
    """Every other sign-in stops working. This device gets a fresh one and stays signed in."""
    now = datetime.now(timezone.utc).replace(microsecond=0)
    try:
        await sb_update("users", filters=[("id", "eq", user["id"])], payload={"sessions_valid_after": now.isoformat()})
    except Exception as exc:      # noqa: BLE001
        if "sessions_valid_after" in str(exc) or "PGRST204" in str(exc) or "42703" in str(exc):
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                                detail={"code": "not_set_up", "message": "Signing out other devices isn't set up on this server yet."})
        raise
    forget_user(user["id"])
    return {"access_token": create_access_token(subject=user["id"]), "token_type": "bearer", "signed_out_at": now.isoformat()}


@router.get("/me/export")
async def export_my_data(user=Depends(get_current_user)) -> Response:
    """Everything held about the person and the businesses they own, as one file. No password hashes or sign-in secrets."""
    account = {k: v for k, v in user.items() if not any(word in k for word in _EXPORT_HIDDEN)}
    workspaces = await sb_select("workspaces", filters=[("user_id", "eq", user["id"])]) or []
    try:
        memberships = await sb_select("workspace_members", filters=[("user_id", "eq", user["id"])]) or []
    except Exception:      # noqa: BLE001
        memberships = []
    body = json.dumps({"exported_at": datetime.now(timezone.utc).isoformat(), "account": account, "businesses_you_own": workspaces, "team_memberships": memberships},
                      default=str, indent=2, ensure_ascii=False)
    return Response(content=body, media_type="application/json", headers={"Content-Disposition": 'attachment; filename="enterprateai-my-data.json"'})


@router.post("/me/delete", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_my_account(payload: DeleteAccountRequest, user=Depends(get_current_user)) -> Response:
    """Close the account for good. The person types their email address to confirm."""
    email = str(user.get("email") or "").lower()
    if payload.confirm.strip().lower() != email:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Type your email address exactly to confirm.")
    if email in ("tech.support@enterprateai.com", "demo") or user.get("id") == "demo":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account can't be deleted from here.")
    # Everything the account owns goes with it: workspaces and their data, credits, plan, documents (the owner, 31 Oct)
    from app.shared.auth.purge import purge_account
    try:      # Marketplace profiles these workspaces hold go back to being claimable; this never stops the account closing
        from app.modules.marketplace.directory_router import get_service
        for ws in await sb_select("workspaces", filters=[("user_id", "eq", user["id"])], columns="id") or []:
            await get_service().release_workspace(str(ws["id"]), actor=user["id"])
    except Exception:      # noqa: BLE001
        logger.warning("account delete: Marketplace profiles not released for %s", user["id"], exc_info=True)
    await purge_account(user["id"], email)
    await sb_delete("users", filters=[("id", "eq", user["id"])])
    forget_user(user["id"])
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/me/password", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def change_password(payload: ChangePasswordRequest, user=Depends(get_current_user)) -> Response:
    if user.get("auth_provider") == "google" and not user.get("password_hash"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Password change is not available for Google accounts")
    if not verify_password(payload.current_password, user.get("password_hash") or ""):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect")
    await check_new_password(payload.new_password)
    await sb_update("users", filters=[("id", "eq", user["id"])], payload={"password_hash": hash_password(payload.new_password)})
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/me/set-password", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def set_first_password(payload: SetPasswordRequest, user=Depends(get_current_user)) -> Response:
    """The first password on an account that has none: one made by a verified email code (a task saved from the
    homepage), so it can sign in with a password next time. An account that has a password changes it with the
    current one (/me/password) or by email (/forgot-password), never here."""
    if user.get("password_hash"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This account already has a password. Change it in Account settings.")
    await check_new_password(payload.new_password)
    await sb_update("users", filters=[("id", "eq", user["id"])], payload={"password_hash": hash_password(payload.new_password)})
    forget_user(user["id"])      # the next /auth/me says has_password
    return Response(status_code=status.HTTP_204_NO_CONTENT)


_OTP_EXPIRY_MINUTES = 10


@router.post("/me/send-password-otp", status_code=status.HTTP_200_OK)
async def send_password_otp(user=Depends(get_current_user)) -> dict:
    """Send a 6-digit OTP to the user's email to verify identity before changing password."""
    _within(f"otp-send:{user['id']}", OTP_SEND)
    otp = str(secrets.randbelow(900000) + 100000)  # 100000–999999
    expires_at = (datetime.now(timezone.utc) + timedelta(minutes=_OTP_EXPIRY_MINUTES)).isoformat()
    await sb_update(
        "users",
        filters=[("id", "eq", user["id"])],
        payload={"reset_token": otp, "reset_token_expires_at": expires_at},
    )
    await send_password_otp_email(to_email=user["email"], otp_code=otp)
    return {"detail": "Verification code sent to your email."}


@router.post("/me/change-password-otp", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def change_password_with_otp(payload: dict, user=Depends(get_current_user)) -> Response:
    """Verify OTP then update password — no current_password required."""
    otp_code = str(payload.get("otp_code", "")).strip()
    new_password = str(payload.get("new_password", "")).strip()
    if not otp_code or not new_password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="otp_code and new_password are required.")
    if len(new_password) < 8:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Password must be at least 8 characters.")
    _within(f"otp-try:{user['id']}", OTP_TRY)
    stored_otp = user.get("reset_token")
    expires_str = user.get("reset_token_expires_at")
    if not stored_otp or not secrets.compare_digest(str(stored_otp), otp_code):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid verification code.")
    if expires_str:
        expires_at = datetime.fromisoformat(expires_str)
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) > expires_at:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Verification code has expired. Please request a new one.")
    await check_new_password(new_password)
    await sb_update(
        "users",
        filters=[("id", "eq", user["id"])],
        payload={"password_hash": hash_password(new_password), "reset_token": None, "reset_token_expires_at": None},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


_RESET_TOKEN_EXPIRY_MINUTES = 60


@router.post("/forgot-password", status_code=status.HTTP_200_OK)
async def forgot_password(payload: ForgotPasswordRequest, request: Request) -> dict:
    settings = get_settings()
    _within(f"reset-ask-ip:{limits.client_ip(request)}", RESET_ASK_IP)
    if not limits.hit(f"reset-ask:{payload.email.lower()}", *RESET_ASK_EMAIL):
        return {"detail": "If that email is registered, a reset link has been sent."}      # the same answer: no inbox flooded, nothing revealed
    user = await sb_select("users", filters=[("id", "eq", payload.email.lower())], single=True)
    # Always return success to avoid email enumeration
    if not user:
        return {"detail": "If that email is registered, a reset link has been sent."}

    token = secrets.token_urlsafe(32)
    expires_at = (datetime.now(timezone.utc) + timedelta(minutes=_RESET_TOKEN_EXPIRY_MINUTES)).isoformat()
    await sb_update(
        "users",
        filters=[("id", "eq", user["id"])],
        payload={"reset_token": token, "reset_token_expires_at": expires_at},
    )

    reset_url = f"{str(settings.frontend_url).split(',')[0].strip().rstrip('/')}/reset-password?token={token}"
    await send_password_reset_email(
        to_email=user["email"],
        reset_url=reset_url,
        expires_in_minutes=_RESET_TOKEN_EXPIRY_MINUTES,
    )
    return {"detail": "If that email is registered, a reset link has been sent."}


@router.post("/reset-password", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def reset_password(payload: ResetPasswordRequest, request: Request) -> Response:
    _within(f"reset-try:{limits.client_ip(request)}", RESET_TRY_IP)
    # A reset link's token is long. The 6-digit change-password code shares that column and is never accepted here, signed out:
    # it could be guessed
    if len(str(payload.token or "")) < 20:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired reset link.")
    user = await sb_select("users", filters=[("reset_token", "eq", payload.token)], single=True)
    if not user or not user.get("reset_token_expires_at"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired reset link.")

    expires_at = datetime.fromisoformat(user["reset_token_expires_at"])
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) > expires_at:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This reset link has expired. Please request a new one.")

    await check_new_password(payload.new_password)
    await sb_update(
        "users",
        filters=[("id", "eq", user["id"])],
        payload={
            "password_hash": hash_password(payload.new_password),
            "reset_token": None,
            "reset_token_expires_at": None,
        },
    )
    # A reset ends every older sign-in: it may be why they reset it
    try:
        await sb_update("users", filters=[("id", "eq", user["id"])], payload={"sessions_valid_after": datetime.now(timezone.utc).replace(microsecond=0).isoformat()})
    except Exception:      # noqa: BLE001 - the password is changed; only a database without this column gets here
        logger.warning("reset: older sign-ins could not be ended", exc_info=True)
    forget_user(user["id"])
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/restrictions")
async def get_my_restrictions(user=Depends(get_current_user)) -> list:
    """Returns platform-level module/feature restrictions set by an admin for the current user."""
    from app.core.supabase import sb_select as _sb_select
    try:
        return await _sb_select(
            "user_platform_restrictions",
            filters=[("user_id", "eq", user["id"])],
            columns="module_key,feature_key",
        )
    except Exception:
        return []


@router.get("/grants")
async def get_my_grants(user=Depends(get_current_user)) -> list:
    """Returns platform-level module/feature grants set by an admin for the current user."""
    from app.core.supabase import sb_select as _sb_select
    try:
        return await _sb_select(
            "user_platform_grants",
            filters=[("user_id", "eq", user["id"])],
            columns="module_key,feature_key",
        )
    except Exception:
        return []
