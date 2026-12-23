# Lifecycle migration checks

Apply `0002_transport_lifecycle.sql` first. Replace each `<TRANSPORT_UUID>` with an existing test transport ID and run the statements individually. Each statement should fail with an illegal transition or terminal-row error. A failed statement does not change its row.

```sql
update public.transports set status = 'completed' where id = '<PENDING_TRANSPORT_UUID>';
update public.transports set status = 'pending' where id = '<ACTIVE_TRANSPORT_UUID>';
update public.transports set ended_reason = 'attempted edit' where id = '<COMPLETED_TRANSPORT_UUID>';
insert into public.transports (doctor_id, status) values ('<DOCTOR_PROFILE_UUID>', 'active');
```

Run one negative statement at a time inside a transaction, then roll it back (including after the expected trigger error):

```sql
begin;
-- Run one statement from the test block above here.
rollback;
```

## Verify after applying

These queries are read-only. The first should show only the doctor-owned and family-linked SELECT policies for `transports`; the second should return the lifecycle trigger; the third should return all three realtime tables.

```sql
select policyname, cmd
from pg_policies
where schemaname = 'public' and tablename = 'transports'
order by policyname;

select tgname
from pg_trigger
where tgrelid = 'public.transports'::regclass
  and not tgisinternal
  and tgname = 'transports_lifecycle_guard';

select tablename
from pg_publication_tables
where pubname = 'supabase_realtime'
  and schemaname = 'public'
  and tablename in ('transports', 'sensor_readings', 'alerts')
order by tablename;
```
