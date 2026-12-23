begin;

alter table public.transports add column if not exists started_at timestamptz;
alter table public.transports add column if not exists ended_at timestamptz;
alter table public.transports add column if not exists transport_code text;
alter table public.transports add column if not exists ended_reason text;

do $$
begin
  if not exists (
    select 1
    from pg_constraint c
    join pg_attribute a on a.attrelid = c.conrelid and a.attnum = any(c.conkey)
    where c.conrelid = 'public.transports'::regclass
      and c.contype = 'u'
      and cardinality(c.conkey) = 1
      and a.attname = 'transport_code'
  ) and not exists (
    select 1 from pg_indexes
    where schemaname = 'public'
      and tablename = 'transports'
      and indexdef ilike '%unique%'
      and (indexdef ilike '%(transport_code)%' or indexdef ilike '%("transport_code")%')
  ) then
    execute 'create unique index transports_transport_code_unique on public.transports (transport_code) where transport_code is not null';
  end if;
end;
$$;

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

drop trigger if exists transports_lifecycle_guard on public.transports;
create trigger transports_lifecycle_guard
  before insert or update on public.transports
  for each row execute function public.enforce_transport_lifecycle();

create or replace function public.reject_terminal_transport_child_insert()
returns trigger
language plpgsql
set search_path = public
as $$
declare
  parent_status text;
begin
  select status into parent_status from public.transports where id = new.transport_id;
  if parent_status in ('completed', 'aborted') then
    raise exception 'cannot add records to a terminal transport';
  end if;
  return new;
end;
$$;

drop trigger if exists alerts_reject_terminal_transport_insert on public.alerts;
create trigger alerts_reject_terminal_transport_insert
  before insert on public.alerts
  for each row execute function public.reject_terminal_transport_child_insert();

drop trigger if exists sensor_readings_reject_terminal_transport_insert on public.sensor_readings;
create trigger sensor_readings_reject_terminal_transport_insert
  before insert on public.sensor_readings
  for each row execute function public.reject_terminal_transport_child_insert();

drop policy if exists "transports_insert_doctor" on public.transports;
drop policy if exists "transports_update_doctor_own" on public.transports;
drop policy if exists "alerts_update_doctor_resolve" on public.alerts;

do $$
declare
  table_name text;
begin
  if exists (select 1 from pg_publication where pubname = 'supabase_realtime') then
    foreach table_name in array array['transports', 'sensor_readings', 'alerts'] loop
      if not exists (
        select 1 from pg_publication_tables
        where pubname = 'supabase_realtime'
          and schemaname = 'public'
          and tablename = table_name
      ) then
        execute format('alter publication supabase_realtime add table public.%I', table_name);
      end if;
    end loop;
  end if;
end;
$$;

commit;
