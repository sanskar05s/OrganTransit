"""Transport event logging, timeline access, and summary analytics."""
import asyncio
from datetime import datetime, timedelta, timezone
import logging
import math

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query

from deps import _read_with_retry, get_current_user
from rules import ACCEL_MAX, LDR_OPEN, MODE_THRESHOLDS, TILT_MAX
from supabase_client import supabase

router = APIRouter(prefix="/transports", tags=["events"])
logger = logging.getLogger(__name__)

CREATED = "created"
STARTED = "started"
COMPLETED = "completed"
ABORTED = "aborted"
MODE_CHANGED = "mode_changed"
SYSTEM_TOGGLED = "system_toggled"
DETAILS_UPDATED = "details_updated"
SHARE_CODE_CREATED = "share_code_created"
SHARE_CODE_REVOKED = "share_code_revoked"
VIEWER_JOINED = "viewer_joined"
VIEWER_REMOVED = "viewer_removed"
ROUTE_SET = "route_set"
ALERT_OPENED = "alert_opened"
ALERT_RESOLVED = "alert_resolved"
DEVICE_OFFLINE = "device_offline"
DEVICE_ONLINE = "device_online"
DEVICE_REBOOTED = "device_rebooted"
SENSOR_FAULT = "sensor_fault"
SENSOR_RECOVERED = "sensor_recovered"

EVENT_TYPES = frozenset({
    CREATED, STARTED, COMPLETED, ABORTED, MODE_CHANGED, SYSTEM_TOGGLED,
    DETAILS_UPDATED, SHARE_CODE_CREATED, SHARE_CODE_REVOKED, VIEWER_JOINED,
    VIEWER_REMOVED, ROUTE_SET, ALERT_OPENED, ALERT_RESOLVED, DEVICE_OFFLINE,
    DEVICE_ONLINE, DEVICE_REBOOTED, SENSOR_FAULT, SENSOR_RECOVERED,
})
FAMILY_EVENT_TYPES = frozenset({
    CREATED, STARTED, COMPLETED, ABORTED, MODE_CHANGED, ALERT_OPENED,
    ALERT_RESOLVED, DEVICE_OFFLINE, DEVICE_ONLINE, SENSOR_FAULT, SENSOR_RECOVERED,
})


def log_trip_event(trip_id, kind, actor_id=None, payload=None):
    try:
        supabase.table("ambulance_events").insert({
            "trip_id": trip_id, "type": kind, "actor_id": actor_id, "payload": payload or {},
        }).execute()
    except Exception as exc:
        logger.warning("Trip event write failed (%s)", type(exc).__name__)


def log_event(transport_id: str, event_type: str, actor_id: str | None = None, payload: dict | None = None) -> None:
    """Best-effort append. Payloads and DB exception text are never logged."""
    try:
        supabase.table("transport_events").insert({
            "transport_id": transport_id,
            "type": event_type,
            "actor_id": actor_id,
            "payload": payload or {},
        }).execute()
    except Exception as exc:
        logger.warning("Transport event write failed (transport=%s, type=%s, error=%s)",
                       transport_id, event_type, type(exc).__name__)


def _load_access(transport_id: str, user: dict) -> tuple[dict, bool]:
    result = _read_with_retry(lambda: supabase.table("transports").select(
        "id,doctor_id,status,started_at,ended_at,temp_mode"
    ).eq("id", transport_id).execute())
    if not result.data:
        raise HTTPException(status_code=404, detail="transport not found")
    transport = result.data[0]
    if user.get("role") == "doctor" and transport.get("doctor_id") == user["id"]:
        return transport, False
    if user.get("role") == "patient_family":
        viewer = _read_with_retry(lambda: supabase.table("transport_viewers").select("profile_id")
                                  .eq("transport_id", transport_id).eq("profile_id", user["id"]).execute())
        if viewer.data:
            return transport, True
    raise HTTPException(status_code=404, detail="transport not found")


@router.get("/{transport_id}/events")
async def list_transport_events(
    transport_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    before: int | None = Query(default=None, gt=0),
    user: dict = Depends(get_current_user),
):
    try:
        _transport, is_family = await asyncio.to_thread(_load_access, transport_id, user)

        def read_page():
            def query_once():
                query = supabase.table("transport_events").select("id,transport_id,ts,type,actor_id,payload")
                query = query.eq("transport_id", transport_id)
                if is_family:
                    query = query.in_("type", list(FAMILY_EVENT_TYPES))
                if before is not None:
                    query = query.lt("id", before)
                return query.order("id", desc=True).limit(limit).execute()
            return _read_with_retry(query_once).data or []

        return {"events": await asyncio.to_thread(read_page)}
    except httpx.TransportError:
        raise HTTPException(status_code=503, detail="database temporarily unavailable") from None


def _read_all(table: str, transport_id: str, columns: str, order_columns: tuple[str, ...]):
    rows = []
    offset = 0
    while True:
        def query_once():
            query = supabase.table(table).select(columns).eq("transport_id", transport_id)
            for column in order_columns:
                query = query.order(column)
            return query.range(offset, offset + 999).execute()
        page = _read_with_retry(query_once).data or []
        rows.extend(page)
        if len(page) < 1000:
            return rows
        offset += 1000


def _parse_ts(value) -> datetime | None:
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _iso(value) -> str | None:
    parsed = _parse_ts(value)
    return parsed.isoformat().replace("+00:00", "Z") if parsed else None


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _event_payload(event: dict) -> dict:
    payload = event.get("payload") or {}
    if isinstance(payload, dict):
        return payload
    return {}


def _mode_changes(events: list[dict], fallback: str):
    changes = []
    for event in events:
        if event.get("type") != MODE_CHANGED:
            continue
        ts = _parse_ts(event.get("ts"))
        payload = _event_payload(event)
        if ts and payload.get("to") in MODE_THRESHOLDS:
            changes.append((ts, payload.get("from"), payload["to"]))
    changes.sort(key=lambda item: item[0])
    initial = changes[0][1] if changes and changes[0][1] in MODE_THRESHOLDS else fallback
    return initial, changes


def _haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    value = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6371.0088 * 2 * math.atan2(math.sqrt(value), math.sqrt(max(0.0, 1.0 - value)))


def _build_summary(transport: dict, readings: list[dict], events: list[dict], alerts: list[dict], now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    ordered = []
    for row in readings:
        ts = _parse_ts(row.get("ts"))
        if ts:
            ordered.append((ts, row))
    ordered.sort(key=lambda item: (item[0], item[1].get("id", 0)))
    first_ts = ordered[0][0] if ordered else None
    last_ts = ordered[-1][0] if ordered else None
    started = _parse_ts(transport.get("started_at"))
    ended = _parse_ts(transport.get("ended_at"))
    end_for_duration = ended or now
    duration = max(0.0, (end_for_duration - started).total_seconds()) if started else 0.0
    interval_end = ended or now
    intervals = []
    gaps = []
    for index, (ts, row) in enumerate(ordered):
        next_ts = ordered[index + 1][0] if index + 1 < len(ordered) else interval_end
        delta = max(0.0, (next_ts - ts).total_seconds())
        attributed = min(delta, 15.0)
        intervals.append((ts, row, attributed, delta))
        if delta > 15:
            gaps.append({
                "from": (ts + timedelta(seconds=15)).isoformat().replace("+00:00", "Z"),
                "to": next_ts.isoformat().replace("+00:00", "Z"),
                "seconds": round(delta - 15.0, 3),
            })

    covered = sum(item[2] for item in intervals)
    coverage = min(100.0, covered / duration * 100.0) if duration > 0 else (100.0 if ordered else 0.0)
    initial_mode, changes = _mode_changes(events, transport.get("temp_mode") or "cold")
    stored_mode = transport.get("temp_mode") or "cold"
    current_mode = stored_mode if stored_mode in MODE_THRESHOLDS else (changes[-1][2] if changes else "cold")
    current_band = MODE_THRESHOLDS.get(current_mode, MODE_THRESHOLDS["cold"])
    active_mode = initial_mode
    change_index = 0
    temperatures = []
    out_seconds = 0.0
    excursions = []
    current_excursion = None
    max_g = None
    shock_events = 0
    shock_active = False
    max_tilt = None
    tilt_seconds = 0.0
    lid_seconds = 0.0
    lid_events = 0
    lid_active = False
    gps_points = []

    for ts, row, seconds, delta in intervals:
        while change_index < len(changes) and changes[change_index][0] <= ts:
            active_mode = changes[change_index][2]
            change_index += 1
        band = MODE_THRESHOLDS.get(active_mode, MODE_THRESHOLDS["cold"])
        temp = _number(row.get("temp"))
        if temp is not None:
            temperatures.append(temp)
        is_out = temp is not None and not band[0] <= temp <= band[1] and seconds > 0
        if is_out:
            out_seconds += seconds
            if current_excursion and (ts - current_excursion["_last_ts"]).total_seconds() <= 15:
                current_excursion["end"] = (ts + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")
                current_excursion["seconds"] += seconds
                current_excursion["peak"] = max(current_excursion["peak"], temp)
                current_excursion["_last_ts"] = ts
            else:
                current_excursion = {
                    "start": ts.isoformat().replace("+00:00", "Z"),
                    "end": (ts + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z"),
                    "peak": temp, "seconds": seconds, "_last_ts": ts,
                }
                excursions.append(current_excursion)
        else:
            current_excursion = None

        axes = [_number(row.get(axis)) for axis in ("ax", "ay", "az")]
        magnitude = math.sqrt(sum(axis ** 2 for axis in axes)) if all(axis is not None for axis in axes) else None
        is_shock = magnitude is not None and magnitude > ACCEL_MAX
        if magnitude is not None:
            max_g = magnitude if max_g is None else max(max_g, magnitude)
        if is_shock and not shock_active:
            shock_events += 1
        shock_active = is_shock and seconds > 0 and delta <= 15

        tilt = _number(row.get("tilt"))
        if tilt is not None:
            max_tilt = tilt if max_tilt is None else max(max_tilt, tilt)
            if tilt > TILT_MAX:
                tilt_seconds += seconds

        ldr = _number(row.get("ldr"))
        lid_open = ldr is not None and ldr < LDR_OPEN
        if lid_open and not lid_active:
            lid_events += 1
        if lid_open:
            lid_seconds += seconds
        lid_active = lid_open and seconds > 0 and delta <= 15

        lat, lng = _number(row.get("lat")), _number(row.get("lng"))
        if lat is not None and lng is not None and -90 <= lat <= 90 and -180 <= lng <= 180 and (lat != 0 or lng != 0):
            gps_points.append((ts, (lat, lng)))

    distance = 0.0
    for (ts_a, point_a), (ts_b, point_b) in zip(gps_points, gps_points[1:]):
        elapsed = (ts_b - ts_a).total_seconds()
        if elapsed <= 0:
            continue
        hop = _haversine_km(point_a, point_b)
        if hop / elapsed * 3600 <= 200:
            distance += hop

    by_type = {}
    for alert in alerts:
        alert_type = str(alert.get("type", "unknown"))
        by_type[alert_type] = by_type.get(alert_type, 0) + 1
    excursion_output = [{key: value for key, value in item.items() if not key.startswith("_")} for item in excursions[:50]]
    return {
        "transport_id": transport["id"],
        "status": transport.get("status"),
        "started_at": _iso(transport.get("started_at")),
        "ended_at": _iso(transport.get("ended_at")),
        "duration_s": round(duration, 3),
        "readings": {
            "count": len(ordered), "first_ts": _iso(first_ts), "last_ts": _iso(last_ts),
            "coverage_pct": round(coverage, 2), "gaps": gaps[:50],
        },
        "temperature": {
            "min": min(temperatures) if temperatures else None,
            "max": max(temperatures) if temperatures else None,
            "avg": round(sum(temperatures) / len(temperatures), 3) if temperatures else None,
            "mode": current_mode, "band": list(current_band),
            "seconds_out_of_range": round(out_seconds, 3), "excursions": excursion_output,
        },
        "shock": {"max_g": round(max_g, 3) if max_g is not None else None, "events": shock_events},
        "tilt": {"max_deg": max_tilt, "seconds_over": round(tilt_seconds, 3)},
        "lid": {"seconds_open": round(lid_seconds, 3), "events": lid_events},
        "distance_km": round(distance, 3) if len(gps_points) >= 2 else None,
        "alerts": {"total": len(alerts), "by_type": by_type, "open": sum(not bool(a.get("resolved")) for a in alerts)},
    }


@router.get("/{transport_id}/summary")
async def transport_summary(transport_id: str, user: dict = Depends(get_current_user)):
    try:
        transport, _is_family = await asyncio.to_thread(_load_access, transport_id, user)
        readings = await asyncio.to_thread(
            _read_all, "sensor_readings", transport_id,
            "id,ts,temp,hum,ax,ay,az,tilt,lat,lng,ldr", ("ts", "id"),
        )
        events = await asyncio.to_thread(
            _read_all, "transport_events", transport_id, "id,ts,type,payload", ("id",),
        )
        alerts = await asyncio.to_thread(
            _read_all, "alerts", transport_id, "id,ts,type,resolved", ("ts", "id"),
        )
        return _build_summary(transport, readings, events, alerts)
    except HTTPException:
        raise
    except httpx.TransportError:
        raise HTTPException(status_code=503, detail="database temporarily unavailable") from None
    except Exception as exc:
        logger.warning("Transport summary read failed (%s)", type(exc).__name__)
        raise HTTPException(status_code=503, detail="database temporarily unavailable") from None
