from __future__ import annotations

from functools import lru_cache
from typing import List

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


_BACKEND = __import__("pathlib").Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(
            ".env",
            ".env.local",
            "../.env",
            "../.env.local",
            "backend/.env",
            "backend/.env.local",
            # QA R9-1: the backend's own files, wherever the process is started from (a terminal, a process manager).
            str(_BACKEND / ".env"),
            str(_BACKEND / ".env.local"),
        ),
        env_file_encoding="utf-8",
        enable_decoding=False,
        extra="ignore",
    )

    app_name: str = "EnterprateAI"
    environment: str = "development"
    # Development and test only (ignored when ENVIRONMENT is production): raise the Agent's
    # plan limits so QA can run many tasks on a free workspace.
    agent_monthly_runs_override: int | None = Field(default=None, validation_alias=AliasChoices("AGENT_MONTHLY_RUNS_OVERRIDE",))
    agent_max_active_runs_override: int | None = Field(default=None, validation_alias=AliasChoices("AGENT_MAX_ACTIVE_RUNS_OVERRIDE",))
    # Adaptive Dashboard (PRD-AD-001). Off = the dashboard falls back to its previous
    # behaviour; nothing is migrated either way, so it can be switched back at any time.
    adaptive_dashboard_enabled: bool = Field(default=True, validation_alias=AliasChoices("ADAPTIVE_DASHBOARD_ENABLED",))
    # Funding Readiness and Launch Readiness. Off = the entry points disappear; drafts and
    # assessment history stay in the database, so either can be switched back on at any time.
    funding_readiness_enabled: bool = Field(default=True, validation_alias=AliasChoices("FUNDING_READINESS_ENABLED",))
    launch_readiness_enabled: bool = Field(default=True, validation_alias=AliasChoices("LAUNCH_READINESS_ENABLED",))
    # Marketplace Business Index and Claim (PRD-MKT-GTM-001). Off = the directory, claim and
    # profile-settings entry points close; verified links, businesses and audit history stay.
    marketplace_claim_enabled: bool = Field(default=True, validation_alias=AliasChoices("MARKETPLACE_CLAIM_ENABLED",))
    # Sending claim invitations by email. Off by default: outreach channels, templates and
    # cadence are a policy decision. Invitation links can still be created and shared by hand.
    marketplace_claim_invites_enabled: bool = Field(default=False, validation_alias=AliasChoices("MARKETPLACE_CLAIM_INVITES_ENABLED",))
    # Follow-up claim reminders can be disabled independently of the first email.
    marketplace_claim_reminders_enabled: bool = Field(default=True, validation_alias=AliasChoices("MARKETPLACE_CLAIM_REMINDERS_ENABLED",))
    # Who can see a directory profile nobody has claimed yet: admin_only | invite_only | public.
    # This is the starting value; a moderator can change it on the moderation page, and that
    # choice (kept with who made it and when) then wins. Claimed profiles are never affected.
    marketplace_unclaimed_visibility: str = Field(default="invite_only", validation_alias=AliasChoices("MARKETPLACE_UNCLAIMED_VISIBILITY",))
    # Activation and education emails (journeys A, B and C). Off by default; when first switched on
    # it still only reports what it would send (dry run) to an internal cohort.
    activation_emails_enabled: bool = Field(default=False, validation_alias=AliasChoices("ACTIVATION_EMAILS_ENABLED",))
    welcome_emails_enabled: bool = Field(default=False, validation_alias=AliasChoices("WELCOME_EMAILS_ENABLED",))
    activation_dry_run: bool = Field(default=True, validation_alias=AliasChoices("ACTIVATION_DRY_RUN",))
    activation_cohort: str = Field(default="internal", validation_alias=AliasChoices("ACTIVATION_COHORT",))      # internal | sample | all
    activation_internal_emails: str = Field(default="", validation_alias=AliasChoices("ACTIVATION_INTERNAL_EMAILS",))
    activation_sample_percent: int = Field(default=10, validation_alias=AliasChoices("ACTIVATION_SAMPLE_PERCENT",))
    activation_holdout_percent: int = Field(default=10, validation_alias=AliasChoices("ACTIVATION_HOLDOUT_PERCENT",))
    # Accounts verified before this date are historical: enrolled in small batches, and only with permission on record.
    activation_start_at: str = Field(default="", validation_alias=AliasChoices("ACTIVATION_START_AT",))
    activation_backlog_batch: int = Field(default=25, validation_alias=AliasChoices("ACTIVATION_BACKLOG_BATCH",))
    activation_api_base_url: str = Field(default="", validation_alias=AliasChoices("ACTIVATION_API_BASE_URL",))      # public API address, for one-click unsubscribe
    activation_reply_to: str = Field(default="", validation_alias=AliasChoices("ACTIVATION_REPLY_TO",))            # a monitored address: two emails ask for a reply
    activation_postal_address: str = Field(default="", validation_alias=AliasChoices("ACTIVATION_POSTAL_ADDRESS",))
    resend_webhook_secret: str = Field(default="", validation_alias=AliasChoices("RESEND_WEBHOOK_SECRET",))
    # A person looks at each newly published profile a business made itself: off | post_publish
    # (live at once, then reviewed) | pre_publish (not public until approved).
    marketplace_self_created_review: str = Field(default="post_publish", validation_alias=AliasChoices("MARKETPLACE_SELF_CREATED_REVIEW",))
    # Development and test only (ignored when ENVIRONMENT is production): extra accounts that may
    # index records, review claims and read the funnel. Comma-separated email addresses.
    marketplace_moderators: str = Field(default="", validation_alias=AliasChoices("MARKETPLACE_MODERATORS",))
    # Funding and launch scenarios (FR10 / LR10). Off = the checks work and scenarios say they are unavailable.
    readiness_scenarios_enabled: bool = Field(default=True, validation_alias=AliasChoices("READINESS_SCENARIOS_ENABLED",))
    # Sign-in and limits. REDIS_URL shares attempt counts and signed-out tokens between processes and across restarts.
    turnstile_secret_key: str | None = Field(default=None, validation_alias=AliasChoices("TURNSTILE_SECRET_KEY",))      # off until set
    redis_url: str | None = Field(default=None, validation_alias=AliasChoices("REDIS_URL",))
    client_ip_header: str | None = Field(default=None, validation_alias=AliasChoices("CLIENT_IP_HEADER",))      # overrides the host's own (see limits.client_ip)
    demo_login_enabled: bool = Field(default=True, validation_alias=AliasChoices("DEMO_LOGIN_ENABLED",))      # the public demo tour
    cors_strict: bool = Field(default=False, validation_alias=AliasChoices("CORS_STRICT",))      # production: only CORS_ORIGINS may call the API
    sentry_dsn: str | None = Field(default=None, validation_alias=AliasChoices("SENTRY_DSN",))
    # AI calls: how many at once in this process, how long one may wait for its turn, how long one may run, and an optional daily ceiling (0 = none)
    ai_max_concurrent: int = Field(default=30, validation_alias=AliasChoices("AI_MAX_CONCURRENT",))
    ai_queue_seconds: float = Field(default=60.0, validation_alias=AliasChoices("AI_QUEUE_SECONDS",))
    ai_http_seconds: float = Field(default=600.0, validation_alias=AliasChoices("AI_HTTP_SECONDS",))
    ai_daily_call_limit: int = Field(default=0, validation_alias=AliasChoices("AI_DAILY_CALL_LIMIT",))
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    backend_url: str | None = Field(default=None, validation_alias=AliasChoices("BACKEND_URL", "API_URL"))

    cors_origins: List[str] = Field(default_factory=lambda: ["http://localhost:5173"], validation_alias=AliasChoices("CORS_ORIGINS", "FRONTEND_URL"))

    mongo_uri: str = Field(default="mongodb://localhost:27017", validation_alias=AliasChoices("MONGO_URI", "MONGO_URL"))
    mongo_db: str = Field(default="enterprateai", validation_alias=AliasChoices("MONGO_DB", "DB_NAME"))
    supabase_url: str | None = Field(default=None, validation_alias=AliasChoices("SUPABASE_URL", "PUBLIC_SUPABASE_URL"))
    supabase_service_role_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_SERVICE_ROLE"),
    )

    jwt_secret_key: str = Field(default="CHANGE_ME", validation_alias=AliasChoices("JWT_SECRET_KEY", "JWT_SECRET"))
    jwt_algorithm: str = Field(default="HS256", validation_alias=AliasChoices("JWT_ALGORITHM", "JWT_ALGO"))
    jwt_access_token_exp_minutes: int = Field(default=60 * 24, validation_alias=AliasChoices("JWT_ACCESS_TOKEN_EXP_MINUTES", "JWT_EXP_MINUTES"))

    openai_api_key: str | None = None
    openai_model: str = "gpt-4.1-mini"
    # The Agent's intake turn: a fast model, read only for the values (the reply is written by code). Measured live on
    # 14 Oct 2026: gpt-4.1-mini about 2.5s; Claude Sonnet 6 to 7.5s; Haiku 3.1 to 3.5s; nano fast but put values in the wrong slot.
    intake_model: str = "gpt-4.1-mini"

    # Optional AI integration keys (not required for MVP routes)
    claude_api_key: str | None = Field(default=None, validation_alias=AliasChoices("CLAUDE_API_KEY", "ANTHROPIC_API_KEY"))
    # Use a stable, explicit model id by default to avoid provider-side "Not Found"
    # errors when aliases like "*-latest" are not supported for an API key.
    claude_model: str = Field(default="claude-opus-5-5", validation_alias=AliasChoices("CLAUDE_MODEL",))      # was a retired 2024 model
    # The one Agent conversation (31 Oct): on for every workspace when true; off, a workspace can still turn it on in its settings
    agent_conductor: bool = Field(default=False, validation_alias=AliasChoices("AGENT_CONDUCTOR",))
    # Claude model behind the one Agent conversation (chat_agent.py); OpenAI is its backup
    agent_model: str = Field(default="claude-opus-5-5", validation_alias=AliasChoices("AGENT_MODEL",))
    # How much the Agent thinks before it answers: "medium" gives considered, well-written replies (low was terse)
    agent_effort: str = Field(default="medium", validation_alias=AliasChoices("AGENT_EFFORT",))
    # The backup when Claude can't answer; empty means OPENAI_MODEL
    agent_openai_model: str | None = Field(default=None, validation_alias=AliasChoices("AGENT_OPENAI_MODEL",))
    gemini_api_key: str | None = Field(default=None, validation_alias=AliasChoices("GEMINI_API_KEY",))
    gemini_model: str = Field(default="gemini-1.5-flash", validation_alias=AliasChoices("GEMINI_MODEL",))
    allow_gemini_fallback: bool = Field(default=False, validation_alias=AliasChoices("ALLOW_GEMINI_FALLBACK",))
    emergent_llm_key: str | None = Field(default=None, validation_alias=AliasChoices("EMERGENT_LLM_KEY",))

    # Optional integrations (placeholders for future modules)
    serp_api_key: str | None = Field(default=None, validation_alias=AliasChoices("SERP_API_KEY", "SERPAPI_KEY"))
    serper_api_key: str | None = Field(default=None, validation_alias=AliasChoices("SERPER_API_KEY",))
    # What one search costs on the plan in use, for AI tracking (the providers bill per search, not per token).
    serpapi_cost_per_search_usd: float = Field(default=0.015, validation_alias=AliasChoices("SERPAPI_COST_PER_SEARCH_USD",))
    serper_cost_per_search_usd: float = Field(default=0.001, validation_alias=AliasChoices("SERPER_COST_PER_SEARCH_USD",))
    perplexity_api_key: str | None = Field(default=None, validation_alias=AliasChoices("PERPLEXITY_API_KEY",))
    companies_house_api_key: str | None = Field(default=None, validation_alias=AliasChoices("COMPANIES_HOUSE_API_KEY",))
    fred_api_key: str | None = Field(default=None, validation_alias=AliasChoices("FRED_API_KEY",))
    dataforseo_login: str | None = Field(default=None, validation_alias=AliasChoices("DATAFORSEO_LOGIN",))
    dataforseo_password: str | None = Field(default=None, validation_alias=AliasChoices("DATAFORSEO_PASSWORD",))
    google_places_api_key: str | None = Field(default=None, validation_alias=AliasChoices("GOOGLE_PLACES_API_KEY",))
    resend_api_key: str | None = Field(default=None, validation_alias=AliasChoices("RESEND_API_KEY",))
    resend_from_email: str | None = Field(default=None, validation_alias=AliasChoices("RESEND_FROM_EMAIL",))
    google_client_id: str | None = Field(default=None, validation_alias=AliasChoices("GOOGLE_CLIENT_ID",))
    google_client_secret: str | None = Field(default=None, validation_alias=AliasChoices("GOOGLE_CLIENT_SECRET",))

    # Third-party integrations — OAuth credentials
    qb_client_id: str | None = Field(default=None, validation_alias=AliasChoices("QB_CLIENT_ID", "QUICKBOOKS_CLIENT_ID"))
    qb_client_secret: str | None = Field(default=None, validation_alias=AliasChoices("QB_CLIENT_SECRET", "QUICKBOOKS_CLIENT_SECRET"))
    xero_client_id: str | None = Field(default=None, validation_alias=AliasChoices("XERO_CLIENT_ID",))
    xero_client_secret: str | None = Field(default=None, validation_alias=AliasChoices("XERO_CLIENT_SECRET",))
    zoho_client_id: str | None = Field(default=None, validation_alias=AliasChoices("ZOHO_CLIENT_ID",))
    zoho_client_secret: str | None = Field(default=None, validation_alias=AliasChoices("ZOHO_CLIENT_SECRET",))
    # Zoho apps are region-bound; default to EU so the hosted deployment matches the
    # EU Zoho console unless Railway overrides this explicitly.
    zoho_region: str = Field(default="eu", validation_alias=AliasChoices("ZOHO_REGION",))

    # Stripe
    stripe_secret_key: str | None = Field(default=None, validation_alias=AliasChoices("STRIPE_SECRET_KEY", "STRIPE_LIVE_KEY"))
    stripe_connect_client_id: str | None = Field(default=None, validation_alias=AliasChoices("STRIPE_CONNECT_CLIENT_ID", "STRIPE_CLIENT_ID"))
    stripe_webhook_secret: str | None = Field(default=None, validation_alias=AliasChoices("STRIPE_WEBHOOK_SECRET",))
    stripe_price_insight_starter_monthly: str | None = Field(default=None, validation_alias=AliasChoices("STRIPE_PRICE_INSIGHT_STARTER_MONTHLY",))
    stripe_price_insight_starter_annual: str | None = Field(default=None, validation_alias=AliasChoices("STRIPE_PRICE_INSIGHT_STARTER_ANNUAL",))
    stripe_price_decision_engine_monthly: str | None = Field(default=None, validation_alias=AliasChoices("STRIPE_PRICE_DECISION_ENGINE_MONTHLY",))
    stripe_price_decision_engine_annual: str | None = Field(default=None, validation_alias=AliasChoices("STRIPE_PRICE_DECISION_ENGINE_ANNUAL",))
    stripe_price_strategic_intelligence_monthly: str | None = Field(default=None, validation_alias=AliasChoices("STRIPE_PRICE_STRATEGIC_INTELLIGENCE_MONTHLY",))
    stripe_price_strategic_intelligence_annual: str | None = Field(default=None, validation_alias=AliasChoices("STRIPE_PRICE_STRATEGIC_INTELLIGENCE_ANNUAL",))
    stripe_price_strategic_business_os_monthly: str | None = Field(default=None, validation_alias=AliasChoices("STRIPE_PRICE_STRATEGIC_BUSINESS_OS_MONTHLY",))
    stripe_price_strategic_business_os_annual: str | None = Field(default=None, validation_alias=AliasChoices("STRIPE_PRICE_STRATEGIC_BUSINESS_OS_ANNUAL",))
    # Marketplace add-ons
    stripe_price_addon_featured_1: str | None = Field(default=None, validation_alias=AliasChoices("STRIPE_PRICE_ADDON_FEATURED_1",))
    # Decision Engine's extra seat: £15 a month, with 250 AI credits each month (the pricing PDF, 19 Oct 2026).
    stripe_price_addon_seat: str | None = Field(default=None, validation_alias=AliasChoices("STRIPE_PRICE_ADDON_SEAT",))
    stripe_price_addon_featured_5: str | None = Field(default=None, validation_alias=AliasChoices("STRIPE_PRICE_ADDON_FEATURED_5",))
    stripe_price_addon_featured_20: str | None = Field(default=None, validation_alias=AliasChoices("STRIPE_PRICE_ADDON_FEATURED_20",))
    stripe_price_addon_rfq_20: str | None = Field(default=None, validation_alias=AliasChoices("STRIPE_PRICE_ADDON_RFQ_20",))
    stripe_price_addon_rfq_50: str | None = Field(default=None, validation_alias=AliasChoices("STRIPE_PRICE_ADDON_RFQ_50",))
    stripe_price_addon_rfq_100: str | None = Field(default=None, validation_alias=AliasChoices("STRIPE_PRICE_ADDON_RFQ_100",))

    # Demo account
    demo_email: str | None = Field(default=None, validation_alias=AliasChoices("DEMO_EMAIL",))
    demo_password: str | None = Field(default=None, validation_alias=AliasChoices("DEMO_PASSWORD",))
    demo_notify_email: str | None = Field(default=None, validation_alias=AliasChoices("DEMO_NOTIFY_EMAIL",))
    frontend_url: str = Field(default="http://localhost:5173", validation_alias=AliasChoices("FRONTEND_URL", "CORS_ORIGINS"))

    # Proposal Intelligence remains disabled until its Phase 0 gate is approved.
    proposal_marketplace_exposure: bool = Field(default=False, validation_alias=AliasChoices("PROPOSAL_MARKETPLACE_EXPOSURE",))
    proposal_request_publishing: bool = Field(default=False, validation_alias=AliasChoices("PROPOSAL_REQUEST_PUBLISHING",))
    proposal_upload_submission: bool = Field(default=False, validation_alias=AliasChoices("PROPOSAL_UPLOAD_SUBMISSION",))
    proposal_generation: bool = Field(default=False, validation_alias=AliasChoices("PROPOSAL_GENERATION",))
    proposal_evaluation: bool = Field(default=False, validation_alias=AliasChoices("PROPOSAL_EVALUATION",))
    proposal_intelligence: bool = Field(default=False, validation_alias=AliasChoices("PROPOSAL_INTELLIGENCE",))
    proposal_award_orchestration: bool = Field(default=False, validation_alias=AliasChoices("PROPOSAL_AWARD_ORCHESTRATION",))
    proposal_feature_tenants: str = Field(default="", validation_alias=AliasChoices("PROPOSAL_FEATURE_TENANTS",))
    proposal_feature_cohorts: str = Field(default="", validation_alias=AliasChoices("PROPOSAL_FEATURE_COHORTS",))

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, v):
        if v is None:
            return v
        if isinstance(v, list):
            return v
        if isinstance(v, str):
            s = v.strip()
            if not s:
                return []
            return [part.strip() for part in s.split(",") if part.strip()]
        return v


@lru_cache
def _get_cached_settings() -> Settings:
    return Settings()


def get_settings(*, refresh: bool = False) -> Settings:
    if refresh:
        _get_cached_settings.cache_clear()
    return _get_cached_settings()
