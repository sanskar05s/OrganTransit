begin;

create table if not exists public.transport_events (
  id bigint generated always as identity primary key,
  transport_id uuid not null references public.transports (id) on delete cascade,
  ts timestamptz not null default now(),
  type text not null,
  actor_id uuid references public.profiles (id),
  payload jsonb not null default '{}'::jsonb
);
create index if not exists idx_transport_events_transport_id_desc
  on public.transport_events (transport_id, id desc);
alter table public.transport_events enable row level security;

create or replace function public.reject_transport_event_update()
returns trigger
language plpgsql
set search_path = public
as $$
begin
  raise exception 'events are append-only';
end;
$$;

create or replace function public.reject_transport_event_delete()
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

drop trigger if exists transport_events_no_update on public.transport_events;
create trigger transport_events_no_update
  before update on public.transport_events
  for each row execute function public.reject_transport_event_update();
drop trigger if exists transport_events_no_direct_delete on public.transport_events;
create trigger transport_events_no_direct_delete
  before delete on public.transport_events
  for each row execute function public.reject_transport_event_delete();

drop policy if exists transport_events_select_doctor on public.transport_events;
create policy transport_events_select_doctor on public.transport_events for select
  using (exists (
    select 1 from public.transports t
    where t.id = transport_events.transport_id and t.doctor_id = auth.uid()
  ));
drop policy if exists transport_events_select_family on public.transport_events;
create policy transport_events_select_family on public.transport_events for select
  using (
    type in ('created', 'started', 'completed', 'aborted', 'mode_changed',
             'alert_opened', 'alert_resolved', 'device_offline', 'device_online',
             'sensor_fault', 'sensor_recovered')
    and exists (
      select 1 from public.transport_viewers tv
      where tv.transport_id = transport_events.transport_id and tv.profile_id = auth.uid()
    )
  );

grant select, insert on public.transport_events to service_role;
grant select on public.transport_events to authenticated;

do $$
begin
  if exists (select 1 from pg_publication where pubname = 'supabase_realtime')
     and not exists (
       select 1 from pg_publication_tables
       where pubname = 'supabase_realtime'
         and schemaname = 'public'
         and tablename = 'transport_events'
     ) then
    alter publication supabase_realtime add table public.transport_events;
  end if;
end;
$$;

commit;
