begin;
create table if not exists public.platform_agent_settings (
 key text primary key, settings jsonb not null default '{}'::jsonb,
 updated_by text, updated_at timestamptz not null default now()
);
alter table public.platform_agent_settings enable row level security;
revoke all on public.platform_agent_settings from public,anon,authenticated;
grant select,insert,update on public.platform_agent_settings to service_role;
insert into public.platform_agent_settings(key,settings)
values('readiness','{"suggestions_enabled":true,"drafting_mode":"labelled_estimates"}') on conflict do nothing;
insert into public.email_settings(kind,enabled) values('claim_weekly_reminder',false)
on conflict(kind) do update set enabled=false;
notify pgrst,'reload schema';
commit;
