begin;

alter table public.transport_share_codes
  add column if not exists id uuid default gen_random_uuid(),
  add column if not exists created_by uuid references public.profiles(id) on delete set null,
  add column if not exists expires_at timestamptz not null default (now() + interval '24 hours'),
  add column if not exists max_uses integer not null default 2,
  add column if not exists use_count integer not null default 0,
  add column if not exists revoked_at timestamptz,
  add column if not exists allowed_emails text[] not null default '{}';

update public.transport_share_codes set id = gen_random_uuid() where id is null;
alter table public.transport_share_codes alter column id set default gen_random_uuid();
alter table public.transport_share_codes alter column id set not null;

create unique index if not exists transport_share_codes_id_uidx
  on public.transport_share_codes (id);
create index if not exists idx_transport_share_codes_transport
  on public.transport_share_codes (transport_id);

do $$
begin
  if not exists (
    select 1 from pg_constraint
    where conrelid = 'public.transport_share_codes'::regclass
      and conname = 'transport_share_codes_max_uses_check'
  ) then
    alter table public.transport_share_codes
      add constraint transport_share_codes_max_uses_check check (max_uses between 1 and 2);
  end if;
  if not exists (
    select 1 from pg_constraint
    where conrelid = 'public.transport_share_codes'::regclass
      and conname = 'transport_share_codes_use_count_check'
  ) then
    alter table public.transport_share_codes
      add constraint transport_share_codes_use_count_check check (use_count >= 0 and use_count <= max_uses);
  end if;
  if not exists (
    select 1 from pg_constraint
    where conrelid = 'public.transport_share_codes'::regclass
      and conname = 'transport_share_codes_allowed_email_count_check'
  ) then
    alter table public.transport_share_codes
      add constraint transport_share_codes_allowed_email_count_check
      check (cardinality(allowed_emails) in (0, 2));
  end if;
end;
$$;

drop policy if exists share_codes_doctor_manage on public.transport_share_codes;
drop policy if exists share_codes_select_doctor on public.transport_share_codes;
create policy share_codes_select_doctor on public.transport_share_codes for select
  using (exists (
    select 1 from public.transports t
    where t.id = transport_share_codes.transport_id and t.doctor_id = auth.uid()
  ));

alter table public.transport_share_codes enable row level security;
revoke all on public.transport_share_codes from anon;
revoke insert, update, delete, truncate, references, trigger, maintain
  on public.transport_share_codes from authenticated;

create or replace function public.redeem_share_code(p_code text, p_profile uuid, p_email text)
returns uuid
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  v_code public.transport_share_codes%rowtype;
  v_status text;
  v_viewer_count integer;
  v_inserted integer;
begin
  select * into v_code
  from public.transport_share_codes
  where code = p_code
    and revoked_at is null
    and expires_at > now()
    and use_count < max_uses
    and exists (
      select 1 from unnest(allowed_emails) e
      where lower(btrim(e)) = lower(btrim(p_email))
    )
  for update;

  if not found then
    raise exception 'invalid code';
  end if;

  select status into v_status
  from public.transports
  where id = v_code.transport_id
  for update;
  if not found or v_status in ('completed', 'aborted') then
    raise exception 'invalid code';
  end if;

  if exists (
    select 1 from public.transport_viewers
    where transport_id = v_code.transport_id and profile_id = p_profile
  ) then
    return v_code.transport_id;
  end if;

  select count(*) into v_viewer_count
  from public.transport_viewers
  where transport_id = v_code.transport_id;
  if v_viewer_count >= 2 then
    raise exception 'invalid code';
  end if;

  insert into public.transport_viewers (transport_id, profile_id)
  values (v_code.transport_id, p_profile)
  on conflict do nothing;
  get diagnostics v_inserted = row_count;

  if v_inserted = 1 then
    update public.transport_share_codes
    set use_count = use_count + 1
    where id = v_code.id;
  end if;

  return v_code.transport_id;
end;
$$;

revoke all on function public.redeem_share_code(text, uuid, text) from public, anon, authenticated;
grant execute on function public.redeem_share_code(text, uuid, text) to service_role;
do $$
begin
  if to_regprocedure('public.join_transport(text)') is not null then
    revoke execute on function public.join_transport(text) from public, anon, authenticated;
  end if;
end;
$$;

grant select, insert, update, delete on public.transport_share_codes to service_role;
grant select, insert, delete on public.transport_viewers to service_role;
grant select on public.profiles, public.transports to service_role;

commit;
