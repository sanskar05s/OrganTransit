begin;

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
