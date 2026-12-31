"""Standalone sensor worker: python worker.py"""
import asyncio
import logging
import os
import socket
import time
import uuid
from datetime import datetime, timezone

from poller import READING_KEYS, evaluate_alerts
from events import DEVICE_OFFLINE, DEVICE_ONLINE, DEVICE_REBOOTED, SENSOR_FAULT, SENSOR_RECOVERED, log_event
from sensor_health import SENSOR_GROUP_FIELDS, evaluate_health
from sources import make_source
from supabase_client import supabase
from config import settings
from upload_sequence import classify_upload
from blynk_profiles import report_backend_profile
from ambulance_worker import process_trips

logger = logging.getLogger(__name__)
FAILURE_THRESHOLD = 3


def _seed_reading_window(transport_id: str) -> list[dict]:
    result = (supabase.table("sensor_readings")
              .select(",".join(READING_KEYS))
              .eq("transport_id", transport_id)
              .order("ts", desc=True).limit(2).execute())
    return list(reversed(result.data or []))


def _update_sensor_health(transport: dict, values: dict, reading_windows: dict) -> None:
    transport_id = transport["id"]
    if transport_id not in reading_windows:
        reading_windows[transport_id] = _seed_reading_window(transport_id)
    window = reading_windows[transport_id]
    window.append({key: values.get(key) for key in READING_KEYS})
    del window[:-3]

    stored = transport.get("sensor_health") or {}
    previous = {
        sensor: (stored.get(sensor) or {}).get("state", "unknown")
        if isinstance(stored.get(sensor), dict) else "unknown"
        for sensor in SENSOR_GROUP_FIELDS
    }
    states = evaluate_health(window, previous)
    if states == previous:
        return

    now = datetime.now(timezone.utc).isoformat()
    health = {}
    for sensor, state in states.items():
        old_entry = stored.get(sensor) or {}
        old_state = previous[sensor]
        since = old_entry.get("since") if state == old_state else (now if state != "unknown" else None)
        health[sensor] = {"state": state, "since": since}
    try:
        (supabase.table("transports").update({"sensor_health": health})
         .eq("id", transport_id).execute())
    except Exception as exc:
        if "terminal transport" in str(exc).lower():
            return
        raise
    transport["sensor_health"] = health

    for sensor, state in states.items():
        old_state = previous[sensor]
        if state in {"stale", "fault"} and state != old_state:
            log_event(transport_id, SENSOR_FAULT, payload={
                "sensor": sensor, "state": state, "previous": old_state,
            })
        elif state == "ok" and old_state in {"stale", "fault"}:
            log_event(transport_id, SENSOR_RECOVERED, payload={"sensor": sensor})


def _set_device_state(transport_id: str, online: bool, error: str | None):
    current = (supabase.table("transports").select("device_online, last_error")
               .eq("id", transport_id).execute())
    if not current.data:
        return
    row = current.data[0]
    if row.get("device_online") is online and row.get("last_error") == error:
        return
    supabase.table("transports").update({"device_online": online, "last_error": error}).eq("id", transport_id).execute()
    if row.get("device_online") is not online:
        log_event(transport_id, DEVICE_ONLINE if online else DEVICE_OFFLINE)


async def process_transport(
    transport: dict,
    failure_counts: dict | None = None,
    reading_windows: dict | None = None,
    route_cache: dict | None = None,
    sequence_states: dict | None = None,
    source_cache: dict | None = None,
):
    failure_counts = failure_counts if failure_counts is not None else {}
    reading_windows = reading_windows if reading_windows is not None else {}
    sequence_states = sequence_states if sequence_states is not None else {}
    transport_id = transport["id"]
    secrets_result = (supabase.table("transport_secrets").select("blynk_auth_token, blynk_pin_map")
                      .eq("transport_id", transport_id).execute())
    secret_row = secrets_result.data[0] if secrets_result.data else None
    simulate_faults = os.getenv("SIMULATE_SENSOR_FAULTS", "").strip().lower() == "true"
    route = None
    if transport.get("source_type") == "simulated" and route_cache is not None:
        route_rows = (supabase.table("transport_routes").select("geometry,fetched_at")
                      .eq("transport_id", transport_id).execute())
        if route_rows.data:
            stored_route = route_rows.data[0]
            cached_route = route_cache.get(transport_id)
            if not cached_route or cached_route.get("fetched_at") != stored_route.get("fetched_at"):
                route_cache[transport_id] = stored_route
            route = route_cache.get(transport_id)
        else:
            route_cache.pop(transport_id, None)
    is_simulated = transport.get("source_type") == "simulated"
    source = source_cache.get(transport_id) if source_cache is not None and is_simulated else None
    if source is None:
        source = (make_source(transport, secret_row, simulate_faults, route)
                  if route is not None else make_source(transport, secret_row, simulate_faults))
        if source_cache is not None and is_simulated:
            source_cache[transport_id] = source
    else:
        for name, value in (("mode", transport.get("temp_mode", "cold")),
                            ("started_at", transport.get("started_at")),
                            ("faults", simulate_faults), ("route", route)):
            if hasattr(source, name):
                setattr(source, name, value)
    result = await source.read() if hasattr(source.read, "__call__") and asyncio.iscoroutinefunction(source.read) else source.read()
    if not result.ok:
        count = failure_counts.get(transport_id, 0) + 1
        failure_counts[transport_id] = count
        if count >= FAILURE_THRESHOLD:
            _set_device_state(transport_id, False, result.error or "device read failed")
        return False

    failure_counts.pop(transport_id, 0)
    values = result.values
    pending_sequence_state = None
    sequence_decision = None
    sequence = values.get("upload_seq")
    if sequence is not None:
        try:
            sequence = int(sequence)
        except (TypeError, ValueError):
            sequence = None
    if sequence is not None:
        decision, missed, new_state, stale = classify_upload(
            sequence_states.get(transport_id), sequence, time.monotonic(),
            settings.blynk_upload_interval_s * 2.5,
        )
        if decision == "duplicate":
            if stale:
                _set_device_state(transport_id, False, "device upload stale")
            return False
        pending_sequence_state = new_state
        sequence_decision = decision
        values["upload_seq"] = sequence
        values["missed_uploads"] = missed
        if decision == "baseline":
            sequence_states[transport_id] = pending_sequence_state
            return False

    # v2 health bits invalidate stale values before persistence and rules.
    values = dict(values)
    dev_status = values.get("dev_status")
    if dev_status is not None:
        try:
            status_bits = int(dev_status)
        except (TypeError, ValueError):
            status_bits = 0
        if not status_bits & 1:
            values.update(temp=None, hum=None)
        if not status_bits & 2:
            values.update(ax=None, ay=None, az=None, tilt=None, peak_g=None)
        if not status_bits & 4:
            values.update(lat=None, lng=None, speed_kmh=None)
        if not status_bits & 8:
            values["ldr"] = None
    elif values.get("gps_valid") is False or values.get("gps_valid") == 0:
        values.update(lat=None, lng=None, speed_kmh=None)
    box_status = "OPEN" if values.get("ldr") is not None and values["ldr"] < 2000 else (
        "CLOSED" if values.get("ldr") is not None else None
    )
    try:
        supabase.table("sensor_readings").insert({
            "transport_id": transport_id,
            **{key: values.get(key) for key in READING_KEYS},
            "box_status": box_status,
        }).execute()
    except Exception as exc:
        if "terminal transport" in str(exc).lower():
            return False
        raise
    if sequence is not None and pending_sequence_state is not None:
        sequence_states[transport_id] = pending_sequence_state
        if sequence_decision == "reboot":
            log_event(transport_id, DEVICE_REBOOTED, payload={"upload_seq": sequence})
    _update_sensor_health(transport, values, reading_windows)
    await evaluate_alerts(transport_id, transport.get("temp_mode", "cold"), values)
    _set_device_state(transport_id, True, None)
    return True


async def process_transports(
    transports: list[dict],
    failure_counts: dict | None = None,
    reading_windows: dict | None = None,
    route_cache: dict | None = None,
    sequence_states: dict | None = None,
    source_cache: dict | None = None,
):
    share_window = reading_windows is not None
    sequence_kwargs = {}
    if sequence_states is not None:
        sequence_kwargs["sequence_states"] = sequence_states
    if source_cache is not None:
        sequence_kwargs["source_cache"] = source_cache
    reading_windows = reading_windows if reading_windows is not None else {}
    for transport in transports:
        try:
            if share_window:
                if route_cache is None:
                    await process_transport(transport, failure_counts, reading_windows, **sequence_kwargs)
                else:
                    await process_transport(transport, failure_counts, reading_windows, route_cache, **sequence_kwargs)
            else:
                if route_cache is None:
                    await process_transport(transport, failure_counts, **sequence_kwargs)
                else:
                    await process_transport(transport, failure_counts, route_cache=route_cache, **sequence_kwargs)
        except Exception as exc:
            logger.warning("Worker transport %s failed (%s)", transport.get("id", "unknown"), type(exc).__name__)


def acquire_lease(holder: str) -> bool:
    result = supabase.rpc("acquire_worker_lease", {
        "p_name": "poller", "p_holder": holder, "p_ttl_seconds": 15,
    }).execute()
    data = result.data
    if isinstance(data, bool):
        return data
    if isinstance(data, list) and data:
        return bool(data[0])
    return bool(data)


def next_due(previous, now, interval):
    # Advance from the previous deadline, skipping missed slots.
    return previous + (int((now - previous) // interval) + 1) * interval


async def worker_loop():
    holder = f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    failure_counts = {}
    reading_windows = {}
    route_cache = {}
    sequence_states = {}
    source_cache = {}
    report_backend_profile(settings.blynk_backend_profile)
    cache = {}
    due = {"organ": time.monotonic(), "ambulance": time.monotonic() + 1}
    jobs = {}

    async def organs():
        rows = await asyncio.to_thread(lambda: supabase.table("transports").select("*").eq("status", "active")
                                       .eq("system_active", True).execute())
        await process_transports(rows.data or [], failure_counts, reading_windows, route_cache, sequence_states, source_cache)

    async def run(kind):
        try:
            if kind == "organ":
                await organs()
            else:
                await asyncio.to_thread(process_trips, datetime.now(timezone.utc), cache)
        except Exception as exc:
            logger.warning("%s cycle failed (%s)", kind, type(exc).__name__)

    while True:
        iteration_started = time.monotonic()
        try:
            if await asyncio.to_thread(acquire_lease, holder):
                for kind, period in (("organ", settings.blynk_poll_interval_s), ("ambulance", settings.vitals_interval_s)):
                    if iteration_started >= due[kind]:
                        due[kind] = next_due(due[kind], iteration_started, period)
                        if kind not in jobs or jobs[kind].done():
                            jobs[kind] = asyncio.create_task(run(kind))
                if jobs:
                    await asyncio.wait(jobs.values(), timeout=max(0, 1 - (time.monotonic() - iteration_started)))
            else:
                cache = {}
        except Exception as exc:
            logger.warning("Worker iteration failed (%s)", type(exc).__name__)
        await asyncio.sleep(max(0, 1 - (time.monotonic() - iteration_started)))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(worker_loop())
