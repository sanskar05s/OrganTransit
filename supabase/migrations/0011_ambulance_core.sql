begin;

create table if not exists public.ambulances (
  id uuid primary key default gen_random_uuid(),
  call_sign text not null unique check (call_sign ~ '^[A-Z0-9-]{2,12}$'),
  created_by uuid references public.profiles,
  created_at timestamptz not null default now(),
  active boolean not null default true
);

create table if not exists public.ambulance_trips (
  id uuid primary key default gen_random_uuid(),
  code text not null unique check (code ~ '^AT-[0-9]{8}-[A-Z0-9]{4}$'),
  ambulance_id uuid not null references public.ambulances,
  created_by uuid not null references public.profiles,
  created_at timestamptz not null default now(),
  status text not null default 'pending' check (status in ('pending','active','paused','arrived','completed','aborted')),
  scenario text not null check (scenario in ('stable','gradual_deterioration','sudden_emergency','recovery_after_intervention')),
  seed integer not null,
  time_scale integer not null default 1 check (time_scale in (1,2,5,10)),
  patient_label text not null check (patient_label ~ '^Patient [A-Z]+$'),
  age_years integer not null check (age_years between 16 and 100),
  complaint text not null,
  incident_name text,
  department text check (department in ('emergency','icu','ot')),
  link_up boolean not null default true,
  comm_state text check (comm_state in ('online','offline')),
  offline_since timestamptz,
  started_at timestamptz,
  ended_at timestamptz,
  ended_reason text,
  active_since timestamptz,
  sim_before_s double precision not null default 0 check (sim_before_s >= 0),
  revision bigint not null default 0
);
create unique index if not exists ambulance_one_open on public.ambulance_trips (ambulance_id)
  where status in ('pending','active','paused','arrived');
create unique index if not exists ambulance_open_label on public.ambulance_trips (patient_label)
  where status in ('pending','active','paused','arrived');

create table if not exists public.ambulance_readings (
  id bigint generated always as identity primary key,
  trip_id uuid not null references public.ambulance_trips on delete cascade,
  ts timestamptz not null default now(),
  sim_t_s double precision not null,
  hr integer, spo2 integer, sbp integer, dbp integer, rr integer, temp_c double precision,
  consciousness text check (consciousness in ('A','C','V','P','U')),
  on_oxygen boolean, rhythm text, glucose_mmol double precision,
  news2 integer, news2_complete boolean, parts jsonb, level text,
  lat double precision, lng double precision, speed_kmh double precision,
  remaining_m double precision, eta_s double precision,
  received_at timestamptz not null default now(),
  unique(trip_id,sim_t_s)
);
create index if not exists ambulance_reading_time on public.ambulance_readings(trip_id, ts desc, id);

create table if not exists public.ambulance_latest (
  trip_id uuid primary key references public.ambulance_trips on delete cascade,
  ts timestamptz not null default now(),
  sim_t_s double precision not null,
  hr integer, spo2 integer, sbp integer, dbp integer, rr integer, temp_c double precision,
  consciousness text check (consciousness in ('A','C','V','P','U')),
  on_oxygen boolean, rhythm text, glucose_mmol double precision,
  news2 integer, news2_complete boolean, parts jsonb, level text,
  lat double precision, lng double precision, speed_kmh double precision,
  remaining_m double precision, eta_s double precision,
  open_alert_severity text,
  updated_at timestamptz not null default now()
);

create table if not exists public.ambulance_alerts (
  id bigint generated always as identity primary key,
  trip_id uuid not null references public.ambulance_trips on delete cascade,
  ts timestamptz not null default now(),
  alert_key text not null,
  severity text not null check (severity in ('attention','urgent','critical')),
  message text not null, payload jsonb not null default '{}',
  resolved boolean not null default false, resolved_at timestamptz
);
create unique index if not exists ambulance_open_alert on public.ambulance_alerts(trip_id,alert_key) where not resolved;

create table if not exists public.ambulance_interventions (
  id bigint generated always as identity primary key,
  trip_id uuid not null references public.ambulance_trips on delete cascade,
  ts timestamptz not null default now(),
  sim_t_s double precision not null,
  type text not null check (type in ('oxygen','medication','iv_fluids','procedure','observation')),
  detail text check (char_length(detail)<=200),
  recorded_by uuid references public.profiles,
  on_behalf_of_crew boolean not null default true
);
create index if not exists ambulance_intervention_history on public.ambulance_interventions(trip_id,id);

create table if not exists public.ambulance_events (
  id bigint generated always as identity primary key,
  trip_id uuid not null references public.ambulance_trips on delete cascade,
  ts timestamptz not null default now(), type text not null,
  actor_id uuid references public.profiles, payload jsonb not null default '{}'
);
create index if not exists ambulance_event_history on public.ambulance_events(trip_id,id desc);

create or replace function public.enforce_ambulance_trip_lifecycle() returns trigger
language plpgsql set search_path = public, pg_temp as $$
begin
  if tg_op = 'INSERT' then
    if new.status <> 'pending' then raise exception 'trip must start pending'; end if;
    new.started_at := null;
    new.ended_at := null;
    return new;
  end if;
  if old.status in ('completed','aborted') then raise exception 'terminal trip'; end if;
  if (new.id,new.code,new.ambulance_id,new.created_by,new.created_at,new.seed)
    is distinct from (old.id,old.code,old.ambulance_id,old.created_by,old.created_at,old.seed)
    then raise exception 'immutable trip fields'; end if;
  if old.status not in ('pending','paused') and
     (new.scenario,new.time_scale) is distinct from (old.scenario,old.time_scale)
    then raise exception 'simulation locked'; end if;
  new.started_at := old.started_at;
  new.ended_at := old.ended_at;
  new.revision := old.revision + 1;
  if old.status <> new.status then
    if not ((old.status='pending' and new.status in ('active','aborted'))
      or (old.status='active' and new.status in ('paused','arrived','aborted'))
      or (old.status='paused' and new.status in ('active','aborted'))
      or (old.status='arrived' and new.status='completed'))
    then raise exception 'illegal ambulance transition'; end if;
    if new.status='active' and old.status='pending' then new.started_at := new.active_since; end if;
    if new.status in ('completed','aborted') then new.ended_at := now(); end if;
  end if;
  return new;
end;
$$;
drop trigger if exists ambulance_lifecycle on public.ambulance_trips;
create trigger ambulance_lifecycle before insert or update on public.ambulance_trips
  for each row execute function public.enforce_ambulance_trip_lifecycle();

create or replace function public.guard_ambulance_child() returns trigger
language plpgsql set search_path = public, pg_temp as $$
declare
  state text;
  connected boolean;
begin
  select status,link_up into state,connected from public.ambulance_trips where id=new.trip_id for share;
  if state in ('completed','aborted') then raise exception 'terminal trip'; end if;
  if tg_table_name in ('ambulance_readings','ambulance_latest','ambulance_alerts')
    and (state <> 'active' or not connected) then raise exception 'trip inactive'; end if;
  if tg_table_name='ambulance_interventions' and state='pending' then raise exception 'trip inactive'; end if;
  return new;
end;
$$;
drop trigger if exists guard_trip on public.ambulance_readings;
create trigger guard_trip before insert or update on public.ambulance_readings
  for each row execute function public.guard_ambulance_child();
drop trigger if exists guard_trip on public.ambulance_latest;
create trigger guard_trip before insert or update on public.ambulance_latest
  for each row execute function public.guard_ambulance_child();
drop trigger if exists guard_trip on public.ambulance_alerts;
create trigger guard_trip before insert or update on public.ambulance_alerts
  for each row execute function public.guard_ambulance_child();
drop trigger if exists guard_trip on public.ambulance_interventions;
create trigger guard_trip before insert or update on public.ambulance_interventions
  for each row execute function public.guard_ambulance_child();
drop trigger if exists prevent_update on public.ambulance_events;
create trigger prevent_update before update on public.ambulance_events
  for each row execute function public.reject_transport_event_update();
drop trigger if exists prevent_delete on public.ambulance_events;
create trigger prevent_delete before delete on public.ambulance_events
  for each row execute function public.reject_transport_event_delete();
drop trigger if exists prevent_update on public.ambulance_interventions;
create trigger prevent_update before update on public.ambulance_interventions
  for each row execute function public.reject_transport_event_update();
drop trigger if exists prevent_delete on public.ambulance_interventions;
create trigger prevent_delete before delete on public.ambulance_interventions
  for each row execute function public.reject_transport_event_delete();

alter table public.ambulances enable row level security;
revoke all on public.ambulances from public, anon, authenticated;
grant select on public.ambulances to authenticated;
grant select,insert on public.ambulances to service_role;
drop policy if exists ambulances_doctor on public.ambulances;
create policy ambulances_doctor on public.ambulances for select to authenticated
  using (exists (select 1 from public.profiles where id=auth.uid() and role='doctor'));

alter table public.ambulance_trips enable row level security;
revoke all on public.ambulance_trips from public, anon, authenticated;
grant select on public.ambulance_trips to authenticated;
grant select,insert,update on public.ambulance_trips to service_role;
drop policy if exists ambulance_trips_doctor on public.ambulance_trips;
create policy ambulance_trips_doctor on public.ambulance_trips for select to authenticated
  using (exists (select 1 from public.profiles where id=auth.uid() and role='doctor'));

alter table public.ambulance_latest enable row level security;
revoke all on public.ambulance_latest from public, anon, authenticated;
grant select on public.ambulance_latest to authenticated;
grant select,insert,update on public.ambulance_latest to service_role;
drop policy if exists ambulance_latest_doctor on public.ambulance_latest;
create policy ambulance_latest_doctor on public.ambulance_latest for select to authenticated
  using (exists (select 1 from public.profiles where id=auth.uid() and role='doctor'));

alter table public.ambulance_readings enable row level security;
revoke all on public.ambulance_readings from public, anon, authenticated;
grant select on public.ambulance_readings to authenticated;
grant select,insert on public.ambulance_readings to service_role;
drop policy if exists ambulance_readings_doctor on public.ambulance_readings;
create policy ambulance_readings_doctor on public.ambulance_readings for select to authenticated
  using (exists (select 1 from public.profiles where id=auth.uid() and role='doctor'));

alter table public.ambulance_alerts enable row level security;
revoke all on public.ambulance_alerts from public, anon, authenticated;
grant select on public.ambulance_alerts to authenticated;
grant select,insert,update on public.ambulance_alerts to service_role;
drop policy if exists ambulance_alerts_doctor on public.ambulance_alerts;
create policy ambulance_alerts_doctor on public.ambulance_alerts for select to authenticated
  using (exists (select 1 from public.profiles where id=auth.uid() and role='doctor'));

alter table public.ambulance_interventions enable row level security;
revoke all on public.ambulance_interventions from public, anon, authenticated;
grant select on public.ambulance_interventions to authenticated;
grant select,insert on public.ambulance_interventions to service_role;
drop policy if exists ambulance_interventions_doctor on public.ambulance_interventions;
create policy ambulance_interventions_doctor on public.ambulance_interventions for select to authenticated
  using (exists (select 1 from public.profiles where id=auth.uid() and role='doctor'));

alter table public.ambulance_events enable row level security;
revoke all on public.ambulance_events from public, anon, authenticated;
grant select on public.ambulance_events to authenticated;
grant select,insert on public.ambulance_events to service_role;
drop policy if exists ambulance_events_doctor on public.ambulance_events;
create policy ambulance_events_doctor on public.ambulance_events for select to authenticated
  using (exists (select 1 from public.profiles where id=auth.uid() and role='doctor'));

do $$
declare
  item text;
begin
  if exists (select from pg_publication where pubname='supabase_realtime') then
    foreach item in array array['ambulance_trips','ambulance_latest','ambulance_readings','ambulance_alerts','ambulance_interventions','ambulance_events'] loop
      if not exists (select from pg_publication_tables where pubname='supabase_realtime'
          and schemaname='public' and tablename=item) then
        execute format('alter publication supabase_realtime add table public.%I', item);
      end if;
    end loop;
  end if;
end;
$$;

create or replace function public.reset_ambulance_trip(p_trip uuid, p_actor uuid) returns uuid
language plpgsql security definer set search_path = public, pg_temp as $$
declare
  original public.ambulance_trips%rowtype;
  replacement uuid;
begin
  select * into original from public.ambulance_trips where id=p_trip for update;
  if not found or original.status not in ('pending','active','paused') then
    raise exception 'illegal ambulance transition';
  end if;
  update public.ambulance_trips set status='aborted', ended_reason='reset', active_since=null,
    sim_before_s=sim_before_s + case when status='active'
      then greatest(0,extract(epoch from now()-active_since))*time_scale else 0 end
    where id=p_trip and status=original.status;
  insert into public.ambulance_trips(code,ambulance_id,created_by,scenario,seed,time_scale,
    patient_label,age_years,complaint,incident_name)
  values ('AT-'||to_char(now() at time zone 'UTC','YYYYMMDD')||'-'||upper(left(gen_random_uuid()::text,4)),
    original.ambulance_id,p_actor,original.scenario,original.seed,original.time_scale,
    original.patient_label,original.age_years,original.complaint,original.incident_name)
  returning id into replacement;
  return replacement;
end;
$$;
revoke all on function public.reset_ambulance_trip(uuid,uuid) from public,anon,authenticated;
grant execute on function public.reset_ambulance_trip(uuid,uuid) to service_role;

commit;
