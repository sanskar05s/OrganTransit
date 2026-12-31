"""Pure deterministic ambulance movement on a stored, labelled route."""
import hashlib

from routing import haversine_m, point_along_polyline


def progress(route, sim_t):
    distance, duration = float(route["distance_m"]), float(route["duration_s"])
    if distance < 0 or duration <= 0:
        raise ValueError("route distance and duration must be positive")
    along = min(distance, max(0.0, float(sim_t)) * distance / duration)
    return along, distance - along


def position_at(route, sim_t):
    geometry = route["geometry"]
    if len(geometry) < 2:
        raise ValueError("route needs at least two points")
    along, _ = progress(route, sim_t)
    total = sum(haversine_m(a, b) for a, b in zip(geometry, geometry[1:]))
    fraction = along / route["distance_m"] if route["distance_m"] else 1.0
    return point_along_polyline(geometry, total * fraction)


def telemetry(route, sim_t, time_scale):
    along, remaining = progress(route, sim_t)
    lat, lng = position_at(route, sim_t)
    base_mps = route["distance_m"] / route["duration_s"]
    tick = int(max(0, sim_t) // 10)
    digest = hashlib.sha256(f"{route.get('trip_id','')}:{tick}".encode()).digest()
    noise = (int.from_bytes(digest[:2], "big") / 65535 - 0.5) * 0.04
    return {"lat": lat, "lng": lng, "speed_kmh": round(base_mps * 3.6 * (1 + noise), 2),
            "remaining_m": round(remaining, 2), "eta_s": round(remaining / base_mps / time_scale, 2)
            if base_mps > 0 and time_scale > 0 else None, "along_m": along}
