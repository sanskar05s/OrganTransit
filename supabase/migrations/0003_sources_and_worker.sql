begin;

alter table public.transports
  add column if not exists source_type text not null default 'blynk';
alter table public.transports add column if not exists device_online boolean;
alter table public.transports add column if not exists last_error text;

do $$
begin
  if not exists (
    select 1 from pg_constraint
    where conrelid = 'public.transports'::regclass
      and conname = 'transports_source_type_check'
  ) then
    alter table public.transports
      add constraint transports_source_type_check check (source_type in ('blynk', 'simulated'));
  end if;
end;
$$;

create table if not exists public.worker_leases (
  name text primary key,
  holder text not null,
  expires_at timestamptz not null
);
alter table public.worker_leases enable row level security;

create or replace function public.enforce_transport_lifecycle()
returns trigger
language plpgsql
set search_path = public
as $$
begin
  if tg_op = 'INSERT' then
    if new.status <> 'pending' then
      raise exception 'new transports must start pending';
    end if;
    new.started_at := null;
    new.ended_at := null;
    return new;
  end if;

  if new.doctor_id is distinct from old.doctor_id
     or new.created_at is distinct from old.created_at then
    raise exception 'transport owner and creation time are immutable';
  end if;
  if old.transport_code is not null and new.transport_code is distinct from old.transport_code then
    raise exception 'assigned transport codes are immutable';
  end if;
  if new.source_type is distinct from old.source_type then
    raise exception 'transport source is immutable';
  end if;
  if old.status in ('completed', 'aborted') then
    raise exception 'terminal transports are read-only';
  end if;

  new.started_at := old.started_at;
  new.ended_at := old.ended_at;
  if new.status is distinct from old.status then
    if not (
      (old.status = 'pending' and new.status in ('active', 'aborted'))
      or (old.status = 'active' and new.status in ('completed', 'aborted'))
    ) then
      raise exception 'illegal transport status transition: % -> %', old.status, new.status;
    end if;
    if new.status = 'active' then
      new.started_at := now();
    elsif new.status in ('completed', 'aborted') then
      new.ended_at := now();
    end if;
  end if;
  return new;
end;
$$;

create or replace function public.acquire_worker_lease(
  p_name text,
  p_holder text,
  p_ttl_seconds integer
)
returns boolean
language plpgsql
security definer
set search_path = public
as $$
declare
  lease_acquired boolean;
begin
  insert into public.worker_leases (name, holder, expires_at)
  values (p_name, p_holder, now() + make_interval(secs => p_ttl_seconds))
  on conflict (name) do update
    set holder = excluded.holder,
        expires_at = excluded.expires_at
    where public.worker_leases.expires_at <= now()
       or public.worker_leases.holder = p_holder
  returning holder = p_holder and expires_at > now() into lease_acquired;

  return coalesce(lease_acquired, false);
end;
$$;

revoke all on function public.acquire_worker_lease(text, text, integer) from public, anon, authenticated;
grant execute on function public.acquire_worker_lease(text, text, integer) to service_role;

commit;
