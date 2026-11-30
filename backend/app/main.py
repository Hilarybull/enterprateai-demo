from __future__ import annotations

import asyncio
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import logging
import os
import urllib3.util.retry

# GLOBAL MONKEYPATCH: pytrends uses 'method_whitelist' which was renamed to 'allowed_methods' 
# in urllib3 >= 2.0.0. This global patch ensures compatibility across all engines.
# We apply it very aggressively to ensure no imports bypass it.
try:
    orig_retry_init = urllib3.util.retry.Retry.__init__
    def patched_retry_init(self, *args, **kwargs):
        if 'method_whitelist' in kwargs:
            # Always map method_whitelist to allowed_methods if the latter is supported
            # and the former is what's being passed (as in pytrends)
            kwargs['allowed_methods'] = kwargs.pop('method_whitelist')
        return orig_retry_init(self, *args, **kwargs)
    urllib3.util.retry.Retry.__init__ = patched_retry_init
except Exception as e:
    logging.getLogger(__name__).warning(f"Failed to apply global urllib3 patch: {e}")

from app.core.config import get_settings
from app.core.database import connect_to_mongo, close_mongo_connection
from app.core.supabase import keep_pool_warm, read_cache
from app.modules.blueprint.router import router as blueprint_router
from app.modules.blueprint.share_preview_router import share_preview_router
from app.modules.business_assistant.router import router as business_assistant_router
from app.modules.business_registration.router import router as registration_router
from app.modules.idea_validation.router import router as validation_router
from app.modules.scenario_intelligence.router import router as scenario_intelligence_router
from app.modules.simulation.router import router as simulation_router
from app.modules.workspace_profile.router import router as workspace_profile_router
from app.modules.service_ideas.router import router as service_ideas_router
from app.modules.upgrade.router import router as upgrade_router
from app.modules.workspace_access.router import router as workspace_access_router
from app.modules.admin.router import router as admin_router
from app.modules.plans.router import router as plans_router
from app.modules.marketplace.router import router as marketplace_router
from app.modules.addons.router import router as addons_router
from app.modules.agent.router import router as agent_router, start_scheduler as start_agent_scheduler, stop_scheduler as stop_agent_scheduler
from app.modules.readiness.router import router as readiness_router
from app.modules.agent.goal_router import router as goal_router
from app.modules.marketplace.directory_router import router as marketplace_directory_router
from app.modules.tenders.router import router as tenders_router, start_scheduler as start_tender_scheduler, stop_scheduler as stop_tender_scheduler
from app.modules.activation.router import router as activation_router, start_scheduler as start_activation_scheduler, stop_scheduler as stop_activation_scheduler
from app.modules.support.router import router as support_router
from app.modules.reports.router import router as reports_router
from app.modules.credits.router import router as credits_router
from app.modules.live_plan.router import router as live_plan_router
from app.modules.referral.router import router as referral_router, click_router as referral_click_router
from app.modules.demo.router import router as demo_router
from app.modules.blog.router import router as blog_router
from app.modules.research.router import router as research_router
from app.modules.integrations.router import router as integrations_router
from app.modules.proposals.router import router as proposals_router
from app.shared.auth.router import router as auth_router
from app.shared.utils.logging import configure_logging
from app.shared.utils.middleware import request_logging_middleware
from app.shared.utils.errors import CatchAllErrors

logger = logging.getLogger(__name__)


_WEAK_SECRETS = {"", "CHANGE_ME", "changeme", "secret"}


def _check_signing_secret(settings) -> None:
    """With the default signing secret anyone can forge a sign-in for any account. Production refuses to start on it;
    a hosted deployment not marked as production says so loudly, as it may be one that's simply missing the setting."""
    weak = settings.jwt_secret_key in _WEAK_SECRETS or len(settings.jwt_secret_key) < 16
    if weak and settings.environment == "production":
        raise RuntimeError("JWT_SECRET_KEY must be set to a long random value before production can start.")
    if weak and any(os.environ.get(k) for k in ("RENDER", "RAILWAY_ENVIRONMENT", "RAILWAY_ENVIRONMENT_NAME", "RAILWAY_PROJECT_ID")):
        logger.critical("JWT_SECRET_KEY is not set on this deployment: anyone can forge a sign-in. Set it now.")


def _start_error_reporting(settings) -> None:
    if not settings.sentry_dsn:
        return
    try:
        import sentry_sdk

        sentry_sdk.init(dsn=settings.sentry_dsn, environment=settings.environment, send_default_pii=False, traces_sample_rate=0)
    except Exception:      # noqa: BLE001 - never a reason not to start
        logger.warning("Error reporting could not start", exc_info=True)


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.environment)
    _check_signing_secret(settings)
    _start_error_reporting(settings)
    if settings.environment == "development":
        logger.info(
            "Config loaded env=%s cors_origins=%s supabase_enabled=%s",
            settings.environment,
            settings.cors_origins,
            bool(settings.supabase_url and settings.supabase_service_role_key),
        )
        logger.info(
            "LLM providers configured claude=%s gemini=%s openai=%s",
            bool(settings.claude_api_key),
            bool(settings.gemini_api_key),
            bool(settings.openai_api_key),
        )

    app = FastAPI(title=settings.app_name)
    # Added before CORS so it sits inside it: unhandled errors become JSON responses
    # that still carry CORS headers (otherwise the browser reports a network error).
    app.add_middleware(CatchAllErrors)

    if settings.environment == "development":
        allow_origins = list(dict.fromkeys(settings.cors_origins + [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:8001",
            "http://127.0.0.1:8001",
        ]))
        cors_kwargs = dict(
            allow_origins=allow_origins,
            allow_credentials=False,
            allow_methods=["*"],
            allow_headers=["*"],
        )
        # Allow any localhost port in dev and Render preview domains as a safe fallback.
        cors_kwargs["allow_origin_regex"] = r"(^https?://(localhost|127\.0\.0\.1)(:\d+)?$)|(^https?://.*\.onrender\.com$)"
    else:
        # Production: allow any origin (no cookies), to avoid blocked auth/signup across Render domains,
        # until CORS_STRICT says CORS_ORIGINS is the full list of this deployment's sites.
        cors_kwargs = dict(
            allow_origins=settings.cors_origins if settings.cors_strict and settings.cors_origins else ["*"],
            allow_credentials=False,
            allow_methods=["*"],
            allow_headers=["*"],
        )
    @app.middleware("http")
    async def security_headers(request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        if settings.environment == "production":
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return response

    @app.middleware("http")
    async def one_read_per_request(request, call_next):
        # A page load asks for the same rows several times over; each is fetched once.
        if request.method != "GET":
            return await call_next(request)
        with read_cache():
            return await call_next(request)

    app.add_middleware(CORSMiddleware, **cors_kwargs)

    if settings.environment == "development":
        app.middleware("http")(request_logging_middleware)

    app.include_router(auth_router)
    app.include_router(validation_router)
    app.include_router(workspace_profile_router)
    app.include_router(registration_router)
    app.include_router(share_preview_router)
    app.include_router(blueprint_router)
    # The separate assistant chat endpoint is gone: the chat bubble and the Agent box are one
    # Agent, and every message goes to /agent/requests (which writes the answer when one is needed).
    app.include_router(simulation_router)
    app.include_router(scenario_intelligence_router)
    app.include_router(upgrade_router)
    app.include_router(service_ideas_router)
    app.include_router(workspace_access_router)
    app.include_router(admin_router)
    app.include_router(plans_router)
    app.include_router(marketplace_router)
    app.include_router(addons_router)
    app.include_router(agent_router)
    app.include_router(readiness_router)
    app.include_router(goal_router)
    app.include_router(marketplace_directory_router)
    app.include_router(activation_router)
    app.include_router(tenders_router)
    app.include_router(support_router)
    app.include_router(reports_router)
    app.include_router(credits_router)
    app.include_router(live_plan_router)
    app.include_router(referral_router)
    app.include_router(referral_click_router)
    app.include_router(demo_router)
    app.include_router(blog_router)
    app.include_router(research_router)
    app.include_router(integrations_router)
    app.include_router(proposals_router)

    @app.on_event("startup")
    async def startup():
        # Keep startup fast for Railway health checks.
        # MongoDB is still lazily initialized when first needed.
        asyncio.create_task(connect_to_mongo())
        # Open database connections now and keep them open, so requests don't each pay
        # for a new one.
        if settings.supabase_url and settings.supabase_service_role_key:
            from app.shared.telemetry_outbox import start as start_telemetry
            start_telemetry()
            app.state.supabase_warm_task = asyncio.create_task(keep_pool_warm())
        # Agent workflows wait on due dates and payments; this wakes the ones that are due.
        start_agent_scheduler()
        start_tender_scheduler()
        start_activation_scheduler()      # welcome events and activation campaigns have independent switches
        if settings.supabase_url and settings.supabase_service_role_key:
            from app.modules.marketplace.directory_router import start_workspace_sweep
            start_workspace_sweep()
        # Flag receipts that were sent but are missing from the books (logged, never blocking).
        if settings.supabase_url and settings.supabase_service_role_key:
            from app.modules.agent.integrity import check_all_at_startup
            from app.modules.agent.router import get_orchestrator
            app.state.receipt_check_task = asyncio.create_task(check_all_at_startup(get_orchestrator().rt))

    @app.on_event("shutdown")
    async def shutdown():
        from app.modules.agent.reply_jobs import drain as drain_replies
        await drain_replies()
        from app.modules.agent.readiness_packs import drain as drain_packs
        await drain_packs()
        from app.shared.telemetry_outbox import stop as stop_telemetry
        await stop_telemetry()
        stop_agent_scheduler()
        stop_tender_scheduler()
        stop_activation_scheduler()
        from app.modules.marketplace.directory_router import stop_workspace_sweep
        stop_workspace_sweep()
        warm_task = getattr(app.state, "supabase_warm_task", None)
        if warm_task:
            warm_task.cancel()
        await close_mongo_connection()

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok"}

    @app.get("/health/research")
    async def health_research() -> dict:
        """QA R9-1: can the premium research run here? {search, model}: "ok", "missing" (not configured) or "failing"
        (its last live call failed). No keys or values are shown."""
        from app.modules.agent import research
        return research.health()

    @app.get("/")
    async def root() -> dict:
        return {"status": "ok"}

    @app.head("/")
    async def root_head() -> None:
        return None

    return app


app = create_app()
