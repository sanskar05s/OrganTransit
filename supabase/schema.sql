-- ============================================================
-- Organ Transport Monitor — Supabase schema
-- Run once in the Supabase SQL editor (or via `supabase db push`).
-- Structure: all TABLES first (dependency order), then FUNCTIONS
-- + triggers, then POLICIES last — this avoids any table needing
-- to exist before another one that references it.
-- ============================================================

create extension if not exists pgcrypto;

-- ============================================================
-- PART A — TABLES
-- ============================================================

-- One row per user, extends auth.users. Replaces getUsers()/
-- saveUsers() in app.js entirely — no more plaintext passwords
-- in localStorage.
create table profiles (
  id          uuid primary key references auth.users (id) on delete cascade,
  role        text not null default 'patient_family' check (role in ('doctor', 'patient_family')),
  full_name   text not null default '',
  created_at  timestamptz not null default now()
);
alter table profiles enable row level security;

-- Gates who can become a doctor. Replaces "just click the Doctor
-- radio button" — see the bootstrapping note at the bottom.
create table doctor_invite_codes (
  code     text primary key,
  used     boolean not null default false,
  used_by  uuid references profiles (id),
  used_at  timestamptz
);
alter table doctor_invite_codes enable row level security;
-- No policies on this table at all — invisible to anon/authenticated.
-- Only redeem_doctor_invite() below (SECURITY DEFINER) can touch it.

-- One row per organ transport mission.
create table transports (
  id              uuid primary key default gen_random_uuid(),
  doctor_id       uuid not null references profiles (id),
  status          text not null default 'pending' check (status in ('pending', 'active', 'completed', 'aborted')),
  temp_mode       text not null default 'cold' check (temp_mode in ('cold', 'perfusion', 'demo')),
  system_active   boolean not null default false,
  source_type     text not null default 'blynk' check (source_type in ('blynk', 'simulated')),
  device_online   boolean,
  sensor_health   jsonb,
  last_error      text,
  start_location  jsonb,
  end_location    jsonb,
  created_at      timestamptz not null default now(),
  started_at      timestamptz,
  ended_at        timestamptz,
  transport_code  text unique,
  ended_reason    text,
  organ_type      text constraint transports_organ_type_check
                    check (organ_type is null or organ_type in ('kidney', 'liver', 'heart', 'lung', 'pancreas', 'intestine', 'cornea', 'other')),
  origin_name     text constraint transports_origin_name_length_check
                    check (origin_name is null or char_length(origin_name) <= 120),
  destination_name text constraint transports_destination_name_length_check
                    check (destination_name is null or char_length(destination_name) <= 120),
  case_ref        text constraint transports_case_ref_length_check
                    check (case_ref is null or char_length(case_ref) <= 60),
  notes           text constraint transports_notes_length_check
                    check (notes is null or char_length(notes) <= 500)
);
alter table transports enable row level security;

-- A single worker lease prevents multiple pollers from processing the same queue.
create table worker_leases (
  name        text primary key,
  holder      text not null,
  expires_at  timestamptz not null
);
alter table worker_leases enable row level security;

-- Links a patient-family account to a specific transport. Replaces
-- the current "there is exactly one global device, every patient
-- family login sees it" model.
create table transport_viewers (
  transport_id  uuid not null references transports (id) on delete cascade,
  profile_id    uuid not null references profiles (id) on delete cascade,
  joined_at     timestamptz not null default now(),
  primary key (transport_id, profile_id)
);
alter table transport_viewers enable row level security;

-- How a family member gets linked without a doctor manually adding
-- their user id — doctor generates a code, family redeems it.
create table transport_share_codes (
  code          text primary key,
  transport_id  uuid not null references transports (id) on delete cascade,
  created_at    timestamptz not null default now(),
  id            uuid not null unique default gen_random_uuid(),
  created_by    uuid references profiles (id) on delete set null,
  expires_at    timestamptz not null default (now() + interval '24 hours'),
  max_uses      integer not null default 2 constraint transport_share_codes_max_uses_check check (max_uses between 1 and 2),
  use_count     integer not null default 0 constraint transport_share_codes_use_count_check check (use_count >= 0 and use_count <= max_uses),
  revoked_at    timestamptz,
  allowed_emails text[] not null default '{}' constraint transport_share_codes_allowed_email_count_check check (cardinality(allowed_emails) in (0, 2))
);
create unique index if not exists transport_share_codes_id_uidx on public.transport_share_codes (id);
create index idx_transport_share_codes_transport on transport_share_codes (transport_id);
alter table public.transport_share_codes enable row level security;
revoke all on public.transport_share_codes from anon;
revoke insert, update, delete, truncate, references, trigger, maintain
  on public.transport_share_codes from authenticated;

-- Blynk token, pin map, ORS key. RLS enabled, ZERO policies for
-- anon/authenticated — only the backend's service_role key can
-- read this table. This is the entire fix for "token sitting in
-- localStorage and going out as a URL query param."
create table transport_secrets (
  transport_id      uuid primary key references transports (id) on delete cascade,
  blynk_auth_token  text,
  blynk_pin_map     jsonb,
  ors_api_key       text
);
alter table transport_secrets enable row level security;

-- Permanent sensor history — replaces the 1000-row in-memory array
-- in app.js that dies on refresh.
create table sensor_readings (
  id            bigint generated always as identity primary key,
  transport_id  uuid not null references transports (id) on delete cascade,
  ts            timestamptz not null default now(),
  temp          double precision,
  hum           double precision,
  ax            double precision,
  ay            double precision,
  az            double precision,
  tilt          double precision,
  lat           double precision,
  lng           double precision,
  ldr           integer,
  box_status    text check (box_status in ('OPEN', 'CLOSED')),
  peak_g        double precision,
  speed_kmh     double precision,
  gps_valid     boolean,
  dev_status    integer,
  upload_seq    integer,
  missed_uploads integer
);
create index idx_sensor_readings_transport_ts on sensor_readings (transport_id, ts desc);
alter table sensor_readings enable row level security;
comment on column sensor_readings.peak_g is
  'Maximum acceleration magnitude since the last successful firmware batch, capped to the latest 60 seconds.';
comment on column sensor_readings.upload_seq is
  'Firmware upload attempt sequence; restarts at zero after a device reboot.';
comment on column sensor_readings.missed_uploads is
  'Number of upload attempts between this accepted reading and the previous accepted reading.';

create table transport_routes (
  transport_id  uuid primary key references transports (id) on delete cascade,
  origin_lat    double precision not null,
  origin_lng    double precision not null,
  dest_lat      double precision not null,
  dest_lng      double precision not null,
  dest_name     text,
  geometry      jsonb not null,
  distance_m    double precision not null,
  duration_s    double precision not null,
  fetched_at    timestamptz not null default now(),
  source        text not null default 'ors' check (source in ('ors', 'demo'))
);
alter table transport_routes enable row level security;

create table alerts (
  id            bigint generated always as identity primary key,
  transport_id  uuid not null references transports (id) on delete cascade,
  ts            timestamptz not null default now(),
  type          text not null check (type in ('temperature', 'acceleration', 'tiltAngle', 'boxStatus')),
  message       text not null,
  resolved      boolean not null default false,
  resolved_at   timestamptz,
  ai_explanation text,
  ai_explained_at timestamptz
);
create index idx_alerts_transport_ts on alerts (transport_id, ts desc);
alter table alerts enable row level security;

-- Optional: persists AI chat instead of losing it on every "reset".
create table ai_messages (
  id            bigint generated always as identity primary key,
  transport_id  uuid not null references transports (id) on delete cascade,
  user_id       uuid not null references profiles (id),
  role          text not null check (role in ('user', 'assistant')),
  content       text not null,
  ts            timestamptz not null default now()
);
create index idx_ai_messages_transport_ts on ai_messages (transport_id, ts);
alter table ai_messages enable row level security;

create table transport_events (
  id            bigint generated always as identity primary key,
  transport_id  uuid not null references transports (id) on delete cascade,
  ts            timestamptz not null default now(),
  type          text not null,
  actor_id      uuid references profiles (id),
  payload       jsonb not null default '{}'::jsonb
);
create index idx_transport_events_transport_id_desc on transport_events (transport_id, id desc);
alter table transport_events enable row level security;

-- ============================================================
-- PART B — FUNCTIONS + TRIGGER
-- ============================================================

create or replace function enforce_transport_lifecycle()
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

create trigger transports_lifecycle_guard
  before insert or update on transports
  for each row execute function enforce_transport_lifecycle();

create or replace function reject_terminal_transport_child_insert()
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

create trigger alerts_reject_terminal_transport_insert
  before insert on alerts
  for each row execute function reject_terminal_transport_child_insert();

create trigger sensor_readings_reject_terminal_transport_insert
  before insert on sensor_readings
  for each row execute function reject_terminal_transport_child_insert();

create or replace function reject_terminal_transport_route_write()
returns trigger
language plpgsql
set search_path = public
as $$
declare
  parent_status text;
begin
  select status into parent_status from public.transports where id = new.transport_id;
  if parent_status is null then
    raise exception 'transport not found';
  end if;
  if parent_status in ('completed', 'aborted') then
    raise exception 'cannot change route for a terminal transport';
  end if;
  return new;
end;
$$;

create trigger transport_routes_terminal_guard
  before insert or update on transport_routes
  for each row execute function reject_terminal_transport_route_write();

create or replace function reject_transport_event_update()
returns trigger
language plpgsql
set search_path = public
as $$
begin
  raise exception 'events are append-only';
end;
$$;

create or replace function reject_transport_event_delete()
returns trigger
language plpgsql
set search_path = public
as $$
begin
  -- PostgreSQL documents pg_trigger_depth() as the current trigger nesting
  -- level. A direct row delete runs at level 1; an FK cascade reaches this
  -- trigger nested under the parent delete at a greater level.
  if pg_trigger_depth() <= 1 then
    raise exception 'events are append-only';
  end if;
  return old;
end;
$$;

create trigger transport_events_no_update
  before update on transport_events
  for each row execute function reject_transport_event_update();
create trigger transport_events_no_direct_delete
  before delete on transport_events
  for each row execute function reject_transport_event_delete();

create or replace function acquire_worker_lease(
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
revoke all on function acquire_worker_lease(text, text, integer) from public, anon, authenticated;
grant execute on function acquire_worker_lease(text, text, integer) to service_role;

-- Every new auth.users row gets a matching profiles row, always
-- starting as patient_family.
create or replace function handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  insert into profiles (id, role, full_name)
  values (new.id, 'patient_family', coalesce(new.raw_user_meta_data ->> 'full_name', ''));
  return new;
end;
$$;

create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function handle_new_user();

-- Upgrades the caller to doctor if the code is valid and unused.
create or replace function redeem_doctor_invite(invite_code text)
returns void
language plpgsql
security definer
set search_path = public
as $$
declare
  v_used boolean;
begin
  select used into v_used from doctor_invite_codes where code = invite_code for update;
  if v_used is null then
    raise exception 'invalid invite code';
  end if;
  if v_used then
    raise exception 'invite code already used';
  end if;

  update doctor_invite_codes set used = true, used_by = auth.uid(), used_at = now() where code = invite_code;
  update profiles set role = 'doctor' where id = auth.uid();
end;
$$;
grant execute on function redeem_doctor_invite(text) to authenticated;

-- Links the caller to a transport via a share code.
create or replace function join_transport(share_code text)
returns void
language plpgsql
security definer
set search_path = public
as $$
declare
  v_transport_id uuid;
begin
  select transport_id into v_transport_id from transport_share_codes where code = share_code;
  if v_transport_id is null then
    raise exception 'invalid share code';
  end if;

  insert into transport_viewers (transport_id, profile_id)
  values (v_transport_id, auth.uid())
  on conflict do nothing;
end;
$$;
do $$
begin
  if to_regprocedure('public.join_transport(text)') is not null then
    revoke execute on function public.join_transport(text) from public, anon, authenticated;
  end if;
end;
$$;

create or replace function redeem_share_code(p_code text, p_profile uuid, p_email text)
returns uuid
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  v_code transport_share_codes%rowtype;
  v_status text;
  v_viewer_count integer;
  v_inserted integer;
begin
  select * into v_code
  from transport_share_codes
  where code = p_code
    and revoked_at is null
    and expires_at > now()
    and use_count < max_uses
    and exists (
      select 1 from unnest(allowed_emails) e
      where lower(btrim(e)) = lower(btrim(p_email))
    )
  for update;
  if not found then raise exception 'invalid code'; end if;

  select status into v_status from transports where id = v_code.transport_id for update;
  if not found or v_status in ('completed', 'aborted') then raise exception 'invalid code'; end if;
  if exists (select 1 from transport_viewers where transport_id = v_code.transport_id and profile_id = p_profile) then
    return v_code.transport_id;
  end if;

  select count(*) into v_viewer_count from transport_viewers where transport_id = v_code.transport_id;
  if v_viewer_count >= 2 then raise exception 'invalid code'; end if;

  insert into transport_viewers (transport_id, profile_id)
  values (v_code.transport_id, p_profile) on conflict do nothing;
  get diagnostics v_inserted = row_count;
  if v_inserted = 1 then
    update transport_share_codes set use_count = use_count + 1 where id = v_code.id;
  end if;
  return v_code.transport_id;
end;
$$;
revoke all on function redeem_share_code(text, uuid, text) from public, anon, authenticated;
grant execute on function redeem_share_code(text, uuid, text) to service_role;

-- ============================================================
-- PART C — POLICIES (all tables now exist, order doesn't matter)
-- ============================================================

create policy "profiles_select_own" on profiles for select
  using (id = auth.uid());
-- No update policy on purpose — role only changes via redeem_doctor_invite().

create policy "transports_select_doctor_own" on transports for select
  using (doctor_id = auth.uid());

create policy "transports_select_family_linked" on transports for select
  using (exists (
    select 1 from transport_viewers tv
    where tv.transport_id = transports.id and tv.profile_id = auth.uid()
  ));

-- No authenticated INSERT or UPDATE policies: transport writes go through FastAPI.

create policy "viewers_select_doctor" on transport_viewers for select
  using (exists (select 1 from transports t where t.id = transport_viewers.transport_id and t.doctor_id = auth.uid()));

create policy "viewers_select_self" on transport_viewers for select
  using (profile_id = auth.uid());

create policy "share_codes_select_doctor" on transport_share_codes for select
  using (exists (select 1 from transports t where t.id = transport_share_codes.transport_id and t.doctor_id = auth.uid()));

grant select, insert, update, delete on transport_share_codes to service_role;
grant select, insert, delete on transport_viewers to service_role;
grant select, insert on transport_events to service_role;
grant select on transport_events to authenticated;
grant select on transport_routes to authenticated;
grant select, insert, update on transport_routes to service_role;
grant select on profiles, transports to service_role;

create policy "readings_select_doctor_own" on sensor_readings for select
  using (exists (select 1 from transports t where t.id = sensor_readings.transport_id and t.doctor_id = auth.uid()));

create policy "readings_select_family_linked" on sensor_readings for select
  using (exists (
    select 1 from transport_viewers tv
    where tv.transport_id = sensor_readings.transport_id and tv.profile_id = auth.uid()
  ));
-- No insert policy: only service_role (FastAPI, after polling Blynk) writes here.

create policy "alerts_select_doctor_own" on alerts for select
  using (exists (select 1 from transports t where t.id = alerts.transport_id and t.doctor_id = auth.uid()));

create policy "alerts_select_family_linked" on alerts for select
  using (exists (
    select 1 from transport_viewers tv
    where tv.transport_id = alerts.transport_id and tv.profile_id = auth.uid()
  ));

create policy "transport_events_select_doctor" on transport_events for select
  using (exists (
    select 1 from transports t
    where t.id = transport_events.transport_id and t.doctor_id = auth.uid()
  ));

create policy "transport_events_select_family" on transport_events for select
  using (
    type in ('created', 'started', 'completed', 'aborted', 'mode_changed',
             'alert_opened', 'alert_resolved', 'device_offline', 'device_online',
             'sensor_fault', 'sensor_recovered')
    and exists (
      select 1 from transport_viewers tv
      where tv.transport_id = transport_events.transport_id and tv.profile_id = auth.uid()
    )
  );

create policy "transport_routes_select_doctor" on transport_routes for select to authenticated
  using (exists (
    select 1 from transports t
    where t.id = transport_routes.transport_id and t.doctor_id = auth.uid()
  ));

create policy "transport_routes_select_family" on transport_routes for select to authenticated
  using (exists (
    select 1 from transport_viewers tv
    where tv.transport_id = transport_routes.transport_id and tv.profile_id = auth.uid()
  ));
-- No insert, update, or delete policies: event writes are backend-only.

-- No insert policy: only service_role writes alerts.

create policy "ai_messages_select_participants" on ai_messages for select
  using (
    exists (select 1 from transports t where t.id = ai_messages.transport_id and t.doctor_id = auth.uid())
    or exists (select 1 from transport_viewers tv where tv.transport_id = ai_messages.transport_id and tv.profile_id = auth.uid())
  );

-- AI writes are backend-only; browsers retain participant SELECT access.

-- transport_secrets and doctor_invite_codes intentionally have
-- ZERO policies — RLS enabled + no policy = fully denied to
-- anon/authenticated. Only service_role bypasses RLS.

do $$
declare
  table_name text;
begin
  if exists (select 1 from pg_publication where pubname = 'supabase_realtime') then
    foreach table_name in array array['transports', 'sensor_readings', 'alerts', 'transport_events'] loop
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

-- ============================================================
-- BOOTSTRAPPING: the first doctor can't invite themselves.
-- After deploying, seed one code by hand in the SQL editor:
--
--   insert into doctor_invite_codes (code) values ('replace-me-once');
--
-- Then have that first person sign up (lands as patient_family)
-- and call: select redeem_doctor_invite('replace-me-once');
-- From then on, that doctor can insert further codes the same way,
-- or you can build a small "generate invite code" admin action.
-- ============================================================

-- 0011_ambulance_core.sql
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
+begin;

create table if not exists public.ambulance_routes (
  trip_id uuid primary key references public.ambulance_trips on delete cascade,
  origin_lat double precision not null,
  origin_lng double precision not null,
  dest_lat double precision not null,
  dest_lng double precision not null,
  incident_name text,
  geometry jsonb not null,
  distance_m double precision not null check (distance_m >= 0),
  duration_s double precision not null check (duration_s > 0),
  fetched_at timestamptz not null default now(),
  source text not null default 'ors' check (source in ('ors', 'demo'))
);

alter table public.ambulance_routes enable row level security;
revoke all on public.ambulance_routes from public, anon, authenticated;
grant select on public.ambulance_routes to authenticated;
grant select, insert, update on public.ambulance_routes to service_role;

do $$
begin
  if not exists (
    select 1 from pg_policies
    where schemaname='public' and tablename='ambulance_routes'
      and policyname='ambulance_routes_doctor'
  ) then
    execute 'create policy ambulance_routes_doctor on public.ambulance_routes
      for select to authenticated using (exists (
        select 1 from public.profiles p
        where p.id=auth.uid() and p.role=''doctor''
      ))';
  end if;
end;
$$;

drop trigger if exists guard_trip on public.ambulance_routes;
create trigger guard_trip before insert or update on public.ambulance_routes
  for each row execute function public.guard_ambulance_child();

do $$
begin
  if not exists (select 1 from pg_publication_tables
                 where pubname='supabase_realtime' and schemaname='public'
                   and tablename='ambulance_routes') then
    alter publication supabase_realtime add table public.ambulance_routes;
  end if;
end;
$$;

commit;

begin;

-- Replace the existing RPC on deployed databases; a new trip inherits its planned route.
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
  insert into public.ambulance_routes (trip_id,origin_lat,origin_lng,dest_lat,dest_lng,
    incident_name,geometry,distance_m,duration_s,source)
  select replacement,origin_lat,origin_lng,dest_lat,dest_lng,
    incident_name,geometry,distance_m,duration_s,source
    from public.ambulance_routes where trip_id=p_trip;
  return replacement;
end;
$$;
revoke all on function public.reset_ambulance_trip(uuid,uuid) from public,anon,authenticated;
grant execute on function public.reset_ambulance_trip(uuid,uuid) to service_role;

commit;

begin;

create table if not exists public.ambulance_viewers (
  trip_id uuid not null references public.ambulance_trips(id) on delete cascade,
  profile_id uuid not null references public.profiles(id) on delete cascade,
  joined_at timestamptz not null default now(),
  primary key (trip_id, profile_id)
);
create index if not exists ambulance_viewers_profile_idx on public.ambulance_viewers(profile_id);

create table if not exists public.ambulance_share_codes (
  id uuid primary key default gen_random_uuid(),
  code text not null unique,
  trip_id uuid not null references public.ambulance_trips(id) on delete cascade,
  created_by uuid references public.profiles(id) on delete set null,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  allowed_emails text[] not null check (cardinality(allowed_emails) = 2),
  max_uses integer not null default 2 check (max_uses between 1 and 2),
  use_count integer not null default 0 check (use_count between 0 and max_uses),
  revoked_at timestamptz
);
create index if not exists ambulance_share_codes_trip_idx on public.ambulance_share_codes(trip_id);

alter table public.ambulance_viewers enable row level security;
alter table public.ambulance_share_codes enable row level security;
revoke all on public.ambulance_viewers, public.ambulance_share_codes from public, anon, authenticated;
grant select, insert, delete on public.ambulance_viewers to service_role;
grant select, insert, update on public.ambulance_share_codes to service_role;

create or replace function public.redeem_ambulance_share_code(p_code text, p_profile uuid, p_email text)
returns uuid language plpgsql security definer set search_path = public, pg_temp as $$
declare
  found_code public.ambulance_share_codes%rowtype;
  state text;
  inserted integer;
begin
  select * into found_code from public.ambulance_share_codes
  where code = p_code and revoked_at is null and expires_at > now()
    and use_count < max_uses
    and exists (select 1 from unnest(allowed_emails) e where lower(btrim(e)) = lower(btrim(p_email)))
  for update;
  if not found then raise exception 'invalid code'; end if;
  if not exists (select 1 from public.profiles where id = p_profile and role = 'patient_family') then
    raise exception 'invalid code';
  end if;
  select status into state from public.ambulance_trips where id = found_code.trip_id for update;
  if state not in ('pending','active','paused','arrived') then raise exception 'invalid code'; end if;
  if exists (select 1 from public.ambulance_viewers
             where trip_id = found_code.trip_id and profile_id = p_profile) then
    return found_code.trip_id;
  end if;
  if (select count(*) from public.ambulance_viewers where trip_id = found_code.trip_id) >= 2 then
    raise exception 'invalid code';
  end if;
  insert into public.ambulance_viewers(trip_id,profile_id)
    values(found_code.trip_id,p_profile) on conflict do nothing;
  get diagnostics inserted = row_count;
  if inserted = 1 then
    update public.ambulance_share_codes set use_count = use_count + 1 where id = found_code.id;
  end if;
  return found_code.trip_id;
end;
$$;
revoke all on function public.redeem_ambulance_share_code(text,uuid,text) from public, anon, authenticated;
grant execute on function public.redeem_ambulance_share_code(text,uuid,text) to service_role;

commit;
