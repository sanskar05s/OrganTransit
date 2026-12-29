begin;

create table if not exists public.transport_routes (
  transport_id uuid primary key references public.transports (id) on delete cascade,
  origin_lat double precision not null,
  origin_lng double precision not null,
  dest_lat double precision not null,
  dest_lng double precision not null,
  dest_name text,
  geometry jsonb not null,
  distance_m double precision not null,
  duration_s double precision not null,
  fetched_at timestamptz not null default now(),
  source text not null default 'ors' check (source in ('ors', 'demo'))
);

alter table public.transport_routes enable row level security;
grant select on public.transport_routes to authenticated;
grant select, insert, update on public.transport_routes to service_role;

do $$
begin
  if not exists (
    select 1 from pg_policies
    where schemaname = 'public' and tablename = 'transport_routes'
      and policyname = 'transport_routes_select_doctor'
  ) then
    execute 'create policy transport_routes_select_doctor on public.transport_routes for select to authenticated
      using (exists (
        select 1 from public.transports t
        where t.id = transport_routes.transport_id and t.doctor_id = auth.uid()
      ))';
  end if;
  if not exists (
    select 1 from pg_policies
    where schemaname = 'public' and tablename = 'transport_routes'
      and policyname = 'transport_routes_select_family'
  ) then
    execute 'create policy transport_routes_select_family on public.transport_routes for select to authenticated
      using (exists (
        select 1 from public.transport_viewers tv
        where tv.transport_id = transport_routes.transport_id and tv.profile_id = auth.uid()
      ))';
  end if;
end;
$$;

create or replace function public.reject_terminal_transport_route_write()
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

drop trigger if exists transport_routes_terminal_guard on public.transport_routes;
create trigger transport_routes_terminal_guard
  before insert or update on public.transport_routes
  for each row execute function public.reject_terminal_transport_route_write();

commit;
