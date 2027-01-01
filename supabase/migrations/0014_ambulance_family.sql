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
