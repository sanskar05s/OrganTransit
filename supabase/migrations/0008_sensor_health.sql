begin;

alter table public.transports
  add column if not exists sensor_health jsonb;

comment on column public.transports.sensor_health is
  'Per-sensor health state and since timestamp; NULL means unknown before enough readings.';

commit;
