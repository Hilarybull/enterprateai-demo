# Application fixes release — 1 December 2026

Includes the current application fixes for agent understanding and follow-ups, invoice/quotation costs and suppliers, approval persistence and feedback, chat result recovery, idea-specific validation context, document presentation, trial credits and simulation display. Environment files and deployment secrets are not part of this release.

## Follow-up fixes

Invoice and quotation price edits retain internal costs and supplier links. Document previews use the current approval and offer approval without sending even when the customer email is missing. Quotation creation keeps supplied email and zero VAT across follow-ups, and permits preparing a draft before adding an email. Public sandbox launch entries are paused.

Renewal payment delivery now refreshes access from the current Stripe subscription as well as allocating credits. A delayed subscription event no longer leaves a recovered subscriber on expired access. Replayed payments use the current subscription status, and unverifiable updates request redelivery.

Verification: 63 focused document/backend tests, 74 approval/chat interface tests and 65 public-route tests passed; the frontend build passed. Payment/signup/entitlement checks passed 25 tests, followed by 22 payment lifecycle checks including renewal recovery, ended-subscription replay and retry. The local invoice was checked through price edits, approval without sending, scrolling, refreshing, reopening and a 390-pixel viewport. The final live quotation retest remains outstanding because Chrome disconnected. No real customer email or payment was sent. No additional migration is required for these follow-up fixes.

## Database migrations

Apply against each environment database in numerical order where not already applied:

1. `backend/migrations/059_fourteen_day_trial.sql` — 200-credit welcome allocation, fourteen-day trial and credit expiry handling.
2. `backend/migrations/060_forecast_snapshots.sql` — saved baseline forecasts.
3. `backend/migrations/061_readiness_and_monday_controls.sql` — agent readiness settings; pauses automated Monday claim reminders.
4. `backend/migrations/062_fresh_existing_free_trials.sql` — one fresh 200-credit, fourteen-day allocation for eligible existing free accounts. This is a backfill, not just a new-account schema change. Paid subscriptions are excluded and purchased/administrator credits are retained.

These build on the database's existing migrations through 058. Do not rerun all older migrations blindly. The SQL uses Supabase roles including `service_role`, `anon` and `authenticated`. No live database migration was applied by this code release.

## Verification and limits

Both isolated frontend release builds passed. The migration SQL was executed and replayed successfully in an isolated PostgreSQL runtime, including protection of paid accounts and preservation of purchased/administrator credits. The current simulation passed 1,117 tests; the focused agent/signup/document checks passed 81 tests and the admin email/invoice checks passed 70 tests. The independent checker was updated to reflect the documented projection-1.7 full percentage changes; no application model arithmetic was changed for that checker repair. Focused chat recovery and quotation checks passed. The repository-wide frontend test attempt ended in a test-worker permission/stack error; it is not claimed as a full-suite pass. Live browser reconnection was unavailable, so a complete live post-release pass remains outstanding.
