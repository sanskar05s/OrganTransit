begin;

-- Replace the existing RPC on deployed databases; a new trip inherits its planned route.
create or replace function public.reset_ambulance_trip(p_trip uuid, p_actor uuid) returns uuid
language plpgsql security definer set search_path = public, pg_temp as $$
declare
  original public.ambulance_trips%rowtype;
  replacement uuid;
begin
  select * into original from public.ambulance_trips where id=p_trip for update;
  if not found or original.status not in ('pending','active','paused') then
    raise exception 'illegal ambulance transition';
  end if;
  update public.ambulance_trips set status='aborted', ended_reason='reset', active_since=null,
    sim_before_s=sim_before_s + case when status='active'
      then greatest(0,extract(epoch from now()-active_since))*time_scale else 0 end
    where id=p_trip and status=original.status;
  insert into public.ambulance_trips(code,ambulance_id,created_by,scenario,seed,time_scale,
    patient_label,age_years,complaint,incident_name)
  values ('AT-'||to_char(now() at time zone 'UTC','YYYYMMDD')||'-'||upper(left(gen_random_uuid()::text,4)),
    original.ambulance_id,p_actor,original.scenario,original.seed,original.time_scale,
    original.patient_label,original.age_years,original.complaint,original.incident_name)
  returning id into replacement;
  insert into public.ambulance_routes (trip_id,origin_lat,origin_lng,dest_lat,dest_lng,
    incident_name,geometry,distance_m,duration_s,source)
  select replacement,origin_lat,origin_lng,dest_lat,dest_lng,
    incident_name,geometry,distance_m,duration_s,source
    from public.ambulance_routes where trip_id=p_trip;
  return replacement;
end;
$$;
revoke all on function public.reset_ambulance_trip(uuid,uuid) from public,anon,authenticated;
grant execute on function public.reset_ambulance_trip(uuid,uuid) to service_role;

commit;
