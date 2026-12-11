-- Coordinate Agent workflow advancement across API and worker processes.
ALTER TABLE public.agent_workflow_runs
  ADD COLUMN IF NOT EXISTS lease_owner text,
  ADD COLUMN IF NOT EXISTS lease_until timestamptz;

NOTIFY pgrst, 'reload schema';
