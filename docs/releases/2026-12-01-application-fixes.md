# Application fixes release — 1 December 2026

Includes the current application fixes for agent understanding and follow-ups, invoice/quotation costs and suppliers, approval persistence and feedback, chat result recovery, idea-specific validation context, document presentation, trial credits and simulation display. Environment files and deployment secrets are not part of this release.

## Database migrations

Apply against each environment database in numerical order where not already applied:

1. `backend/migrations/059_fourteen_day_trial.sql` — 200-credit welcome allocation, fourteen-day trial and credit expiry handling.
2. `backend/migrations/060_forecast_snapshots.sql` — saved baseline forecasts.
3. `backend/migrations/061_readiness_and_monday_controls.sql` — agent readiness settings; pauses automated Monday claim reminders.
4. `backend/migrations/062_fresh_existing_free_trials.sql` — one fresh 200-credit, fourteen-day allocation for eligible existing free accounts. This is a backfill, not just a new-account schema change. Paid subscriptions are excluded and purchased/administrator credits are retained.

These build on the database's existing migrations through 058. Do not rerun all older migrations blindly. The SQL uses Supabase roles including `service_role`, `anon` and `authenticated`. No live database migration was applied by this code release.

## Verification and limits

Both isolated frontend release builds passed. The migration SQL was executed and replayed successfully in an isolated PostgreSQL runtime, including protection of paid accounts and preservation of purchased/administrator credits. The current simulation passed 1,117 tests; the focused agent/signup/document checks passed 81 tests and the admin email/invoice checks passed 70 tests. The independent checker was updated to reflect the documented projection-1.7 full percentage changes; no application model arithmetic was changed for that checker repair. Focused chat recovery and quotation checks passed. The repository-wide frontend test attempt ended in a test-worker permission/stack error; it is not claimed as a full-suite pass. Live browser reconnection was unavailable, so a complete live post-release pass remains outstanding.
