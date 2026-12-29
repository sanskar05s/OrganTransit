"""Pure route projection and ETA calculations. Distances are metres and times seconds."""
from datetime import datetime, timedelta, timezone
import math

EARTH_RADIUS_M = 6_371_008.8
MIN_SPEED_KMH = 10.0
MAX_SPEED_KMH = 200.0
ARRIVED_WITHIN_M = 100.0
OFF_ROUTE_AFTER_M = 150.0


def haversine_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    value = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.atan2(math.sqrt(value), math.sqrt(max(0.0, 1 - value)))


def _valid_point(value) -> bool:
    return (isinstance(value, (tuple, list)) and len(value) == 2
            and all(isinstance(part, (int, float)) and math.isfinite(part) for part in value)
            and -90 <= value[0] <= 90 and -180 <= value[1] <= 180)


def project_point_on_polyline(
    point: tuple[float, float], polyline: list[tuple[float, float]],
) -> tuple[tuple[float, float], float, float]:
    """Return snapped lat/lng, along-route metres, and cross-track metres."""
    if not _valid_point(point) or len(polyline) < 2 or not all(_valid_point(p) for p in polyline):
        raise ValueError("point and polyline must contain valid latitude/longitude pairs")
    lat0, lon0 = map(math.radians, point)
    scale_x = EARTH_RADIUS_M * math.cos(lat0)
    scale_y = EARTH_RADIUS_M

    def local(p):
        return ((math.radians(p[1]) - lon0) * scale_x, (math.radians(p[0]) - lat0) * scale_y)

    best = None
    along_before = 0.0
    for start, end in zip(polyline, polyline[1:]):
        ax, ay = local(start)
        bx, by = local(end)
        dx, dy = bx - ax, by - ay
        denom = dx * dx + dy * dy
        fraction = 0.0 if denom == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / denom))
        snapped = (start[0] + (end[0] - start[0]) * fraction,
                   start[1] + (end[1] - start[1]) * fraction)
        sx, sy = local(snapped)
        cross_track = math.hypot(sx, sy)
        along = along_before + haversine_m(start, snapped)
        candidate = (cross_track, snapped, along)
        if best is None or candidate[0] < best[0]:
            best = candidate
        along_before += haversine_m(start, end)
    return best[1], best[2], best[0]


def remaining_m(polyline: list[tuple[float, float]], along_m: float) -> float:
    total = sum(haversine_m(a, b) for a, b in zip(polyline, polyline[1:]))
    return max(0.0, total - max(0.0, along_m))


def point_along_polyline(polyline: list[tuple[float, float]], distance_m: float) -> tuple[float, float]:
    if not polyline or not all(_valid_point(point) for point in polyline):
        raise ValueError("polyline must contain valid latitude/longitude pairs")
    left = max(0.0, distance_m)
    for start, end in zip(polyline, polyline[1:]):
        segment = haversine_m(start, end)
        if left <= segment or segment == 0:
            fraction = 0.0 if segment == 0 else left / segment
            return (start[0] + (end[0] - start[0]) * fraction,
                    start[1] + (end[1] - start[1]) * fraction)
        left -= segment
    return tuple(polyline[-1])


def _timestamp(value) -> datetime | None:
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _gps_point(row: dict) -> tuple[float, float] | None:
    lat, lng = row.get("lat"), row.get("lng")
    if not _valid_point((lat, lng)) or (lat == 0 and lng == 0):
        return None
    return float(lat), float(lng)


def calculate_eta(
    route: dict | None,
    readings: list[dict],
    now: datetime | None = None,
) -> dict:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    updated_at = None
    if not route:
        return {"status": "no_route", "remaining_km": None, "eta_seconds": None, "eta_at": None,
                "speed_kmh_used": None, "basis": None, "off_route_m": None, "updated_at": None}

    recent = []
    cutoff = now - timedelta(seconds=120)
    for row in readings:
        ts, point = _timestamp(row.get("ts")), _gps_point(row)
        if ts and point and cutoff <= ts <= now:
            recent.append((ts, point))
    recent.sort(key=lambda item: item[0])
    if not recent:
        return {"status": "no_gps", "remaining_km": None, "eta_seconds": None, "eta_at": None,
                "speed_kmh_used": None, "basis": None, "off_route_m": None, "updated_at": None}

    geometry = route.get("geometry") or []
    try:
        _snapped, along, off_route_m = project_point_on_polyline(recent[-1][1], geometry)
    except (TypeError, ValueError):
        return {"status": "no_gps", "remaining_km": None, "eta_seconds": None, "eta_at": None,
                "speed_kmh_used": None, "basis": None, "off_route_m": None, "updated_at": None}
    remaining = remaining_m(geometry, along)
    updated_at = recent[-1][0].isoformat().replace("+00:00", "Z")
    if remaining < ARRIVED_WITHIN_M:
        return {"status": "arrived", "remaining_km": round(remaining / 1000, 3), "eta_seconds": 0,
                "eta_at": now.isoformat().replace("+00:00", "Z"), "speed_kmh_used": None,
                "basis": None, "off_route_m": round(off_route_m, 1), "updated_at": updated_at}
    if off_route_m > OFF_ROUTE_AFTER_M:
        return {"status": "off_route", "remaining_km": round(remaining / 1000, 3), "eta_seconds": None,
                "eta_at": None, "speed_kmh_used": None, "basis": None,
                "off_route_m": round(off_route_m, 1), "updated_at": updated_at}

    valid_hops = []
    if len(recent) >= 3:
        for (ts_a, point_a), (ts_b, point_b) in zip(recent, recent[1:]):
            elapsed = (ts_b - ts_a).total_seconds()
            if elapsed <= 0:
                continue
            hop = haversine_m(point_a, point_b)
            if hop / elapsed * 3.6 <= MAX_SPEED_KMH:
                valid_hops.append((hop, elapsed))
    elapsed = sum(item[1] for item in valid_hops)
    speed = sum(item[0] for item in valid_hops) / elapsed * 3.6 if elapsed > 0 else 0.0
    if len(recent) >= 3 and speed >= 5:
        basis = "recent_speed"
        speed = max(MIN_SPEED_KMH, speed)
    else:
        basis = "route_average"
        duration_s = float(route.get("duration_s") or 0)
        distance_m = float(route.get("distance_m") or 0)
        speed = max(MIN_SPEED_KMH, distance_m / duration_s * 3.6 if duration_s > 0 else MIN_SPEED_KMH)
    eta_seconds = remaining / (speed / 3.6)
    return {"status": "ok", "remaining_km": round(remaining / 1000, 3), "eta_seconds": round(eta_seconds),
            "eta_at": (now + timedelta(seconds=eta_seconds)).isoformat().replace("+00:00", "Z"),
            "speed_kmh_used": round(speed, 2), "basis": basis, "off_route_m": round(off_route_m, 1),
            "updated_at": updated_at}
