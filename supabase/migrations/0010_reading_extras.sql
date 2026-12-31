begin;

alter table public.sensor_readings
  add column if not exists peak_g double precision,
  add column if not exists speed_kmh double precision,
  add column if not exists gps_valid boolean,
  add column if not exists dev_status integer,
  add column if not exists upload_seq integer,
  add column if not exists missed_uploads integer;

comment on column public.sensor_readings.peak_g is
  'Maximum acceleration magnitude since the last successful firmware batch, capped to the latest 60 seconds.';
comment on column public.sensor_readings.upload_seq is
  'Firmware upload attempt sequence; restarts at zero after a device reboot.';
comment on column public.sensor_readings.missed_uploads is
  'Number of upload attempts between this accepted reading and the previous accepted reading.';

commit;
