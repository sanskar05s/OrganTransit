begin;

alter table public.transports
  add column if not exists organ_type text,
  add column if not exists origin_name text,
  add column if not exists destination_name text,
  add column if not exists case_ref text,
  add column if not exists notes text;

do $$
begin
  if not exists (select 1 from pg_constraint where conrelid = 'public.transports'::regclass and conname = 'transports_organ_type_check') then
    alter table public.transports add constraint transports_organ_type_check
      check (organ_type is null or organ_type in ('kidney', 'liver', 'heart', 'lung', 'pancreas', 'intestine', 'cornea', 'other'));
  end if;
  if not exists (select 1 from pg_constraint where conrelid = 'public.transports'::regclass and conname = 'transports_origin_name_length_check') then
    alter table public.transports add constraint transports_origin_name_length_check
      check (origin_name is null or char_length(origin_name) <= 120);
  end if;
  if not exists (select 1 from pg_constraint where conrelid = 'public.transports'::regclass and conname = 'transports_destination_name_length_check') then
    alter table public.transports add constraint transports_destination_name_length_check
      check (destination_name is null or char_length(destination_name) <= 120);
  end if;
  if not exists (select 1 from pg_constraint where conrelid = 'public.transports'::regclass and conname = 'transports_case_ref_length_check') then
    alter table public.transports add constraint transports_case_ref_length_check
      check (case_ref is null or char_length(case_ref) <= 60);
  end if;
  if not exists (select 1 from pg_constraint where conrelid = 'public.transports'::regclass and conname = 'transports_notes_length_check') then
    alter table public.transports add constraint transports_notes_length_check
      check (notes is null or char_length(notes) <= 500);
  end if;
end;
$$;

commit;
