-- One fresh allocation for existing free accounts. Purchased/admin credits are retained.
begin;
-- Older subscription schemas predate the explicit trial-start column.
alter table public.user_subscriptions add column if not exists trial_started_at timestamptz;
alter table public.credit_wallets add column if not exists trial_allocation_started_at timestamptz;
alter table public.credit_wallets add column if not exists trial_allocation_used_baseline bigint;
alter table public.credit_wallets add column if not exists trial_allocation_amount integer;

create or replace function public.refresh_free_trial_once(p_user_id text,p_reference text)
returns jsonb language plpgsql set search_path=public,pg_temp as $$
declare w credit_wallets%rowtype; unused integer:=0; issued integer:=0; started timestamptz:=now();
begin
 if exists(select 1 from user_subscriptions where user_id=p_user_id and plan_key not in ('explorer','free_trial') and status in ('active','trial','trialing','past_due','unpaid')) then
  return jsonb_build_object('ok',false,'error','PAID_SUBSCRIPTION');
 end if;
 insert into stripe_credit_grants(user_id,reference) values(p_user_id,p_reference) on conflict do nothing;
 if not found then return jsonb_build_object('ok',true,'refreshed',false); end if;
 select * into w from credit_wallets where user_id=p_user_id for update;
 if found then
  if w.trial_allocation_used_baseline is not null then
   unused:=least(w.available_credits,greatest(0,coalesce(w.trial_allocation_amount,200)-(w.lifetime_credits_used-w.trial_allocation_used_baseline)-w.held_credits));
  elsif not exists(select 1 from stripe_credit_grants where user_id=p_user_id and reference='trial:expired') then
   select coalesce(sum(credits),0) into issued from credit_transactions where user_id=p_user_id and status='completed' and transaction_type='allocation' and description in ('explorer initial credit allocation','free_trial initial credit allocation','Trial credit increase to 200');
   unused:=least(w.available_credits,greatest(0,issued-w.lifetime_credits_used-w.held_credits));
  end if;
  if unused>0 then perform admin_deduct_credits(p_user_id,unused,'Old unused trial allocation replaced by fresh trial'); end if;
 end if;
 perform grant_credits(p_user_id,200,'allocation','Fresh 200-credit trial allocation ['||p_reference||']',null);
 update credit_wallets set trial_allocation_started_at=started,trial_allocation_used_baseline=lifetime_credits_used,trial_allocation_amount=200 where user_id=p_user_id;
 delete from stripe_credit_grants where user_id=p_user_id and reference='trial:expired';
 delete from trial_credit_upgrades where user_id=p_user_id;
 insert into user_subscriptions(user_id,plan_key,billing_period,status,current_period_start,current_period_end,trial_started_at,updated_at)
 values(p_user_id,'explorer','monthly','trial',started,started+interval '14 days',started,started)
 on conflict(user_id) do update set plan_key='explorer',status='trial',current_period_start=excluded.current_period_start,current_period_end=excluded.current_period_end,trial_started_at=excluded.trial_started_at,updated_at=excluded.updated_at;
 return jsonb_build_object('ok',true,'refreshed',true,'credits',200,'trial_end',started+interval '14 days');
end; $$;
revoke all on function public.refresh_free_trial_once(text,text) from public,anon,authenticated;
grant execute on function public.refresh_free_trial_once(text,text) to service_role;

-- Keep the existing expiry/upgrade functions, but use the fresh period's usage counter.
do $$ begin
 if to_regprocedure('public.expire_trial_credits_before_refresh(text)') is null then
  alter function public.expire_trial_credits_once(text) rename to expire_trial_credits_before_refresh;
 end if;
end $$;
create or replace function public.expire_trial_credits_once(p_user_id text)
returns jsonb language plpgsql set search_path=public,pg_temp as $$
declare w credit_wallets%rowtype; unused integer;
begin
 select * into w from credit_wallets where user_id=p_user_id for update;
 if not found or w.trial_allocation_used_baseline is null then return expire_trial_credits_before_refresh(p_user_id); end if;
 insert into stripe_credit_grants(user_id,reference) values(p_user_id,'trial:expired') on conflict do nothing;
 if not found then return jsonb_build_object('ok',true,'balance',w.available_credits); end if;
 unused:=least(w.available_credits,greatest(0,coalesce(w.trial_allocation_amount,200)-(w.lifetime_credits_used-w.trial_allocation_used_baseline)-w.held_credits));
 if unused>0 then perform admin_deduct_credits(p_user_id,unused,'Unused refreshed trial credits expired'); end if;
 return jsonb_build_object('ok',true,'balance',w.available_credits-unused);
end; $$;
revoke all on function public.expire_trial_credits_once(text) from public,anon,authenticated;
grant execute on function public.expire_trial_credits_once(text) to service_role;

-- Paid upgrades discard the unused refreshed allocation before granting paid credits.
do $$ begin
 if to_regprocedure('public.grant_stripe_credits_before_refresh(text,text,integer,text)') is null then
  alter function public.grant_stripe_credits_once(text,text,integer,text) rename to grant_stripe_credits_before_refresh;
 end if;
end $$;
create or replace function public.grant_stripe_credits_once(p_user_id text,p_reference text,p_amount integer,p_reason text)
returns jsonb language plpgsql set search_path=public,pg_temp as $$
begin
 if p_reference like 'subscription:%' and exists(select 1 from credit_wallets where user_id=p_user_id and trial_allocation_used_baseline is not null)
 and not exists(select 1 from stripe_credit_grants where user_id=p_user_id and reference=p_reference) then
  perform expire_trial_credits_once(p_user_id);
 end if;
 return grant_stripe_credits_before_refresh(p_user_id,p_reference,p_amount,p_reason);
end; $$;
revoke all on function public.grant_stripe_credits_once(text,text,integer,text) from public,anon,authenticated;
grant execute on function public.grant_stripe_credits_once(text,text,integer,text) to service_role;

do $$ declare u record; begin
 for u in select id::text as id from users loop
  perform refresh_free_trial_once(u.id,'trial-refresh:2026-11-29');
 end loop;
end $$;
notify pgrst,'reload schema';
commit;
