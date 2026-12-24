begin;

alter table public.alerts add column if not exists ai_explanation text;
alter table public.alerts add column if not exists ai_explained_at timestamptz;

drop policy if exists "ai_messages_insert_participants" on public.ai_messages;

commit;
