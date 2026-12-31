from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import math

from blynk import blynk_get_all
from poller import resolve_pins
from routing import point_along_polyline


def _distance_km(first: tuple[float, float], second: tuple[float, float]) -> float:
    radius_km = 6371.0088
    lat1, lng1 = map(math.radians, first)
    lat2, lng2 = map(math.radians, second)
    dlat, dlng = lat2 - lat1, lng2 - lng1
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2
    return 2 * radius_km * math.asin(min(1.0, math.sqrt(a)))


@dataclass
class ReadingResult:
    values: dict
    ok: bool
    error: str | None = None


class BlynkSource:
    def __init__(self, token: str, pins: dict | None = None):
        self.token = token
        self.pins = resolve_pins(pins)

    async def read(self, now=None) -> ReadingResult:
        if not self.token:
            return ReadingResult({}, False, "no data from device")
        values = await blynk_get_all(self.token, self.pins)
        if any(value is not None for value in values.values()):
            return ReadingResult(values, True)
        return ReadingResult(values, False, "no data from device")


class SimulatedSource:
    ROUTE = (
        (19.0760, 72.8777), (19.0880, 72.8770), (19.1000, 72.8763),
        (19.1120, 72.8755), (19.1240, 72.8747), (19.1360, 72.8738),
        (19.1480, 72.8729), (19.1600, 72.8720), (19.1720, 72.8710),
        (19.1840, 72.8700), (19.1960, 72.8689), (19.2080, 72.8678),
        (19.2200, 72.8667), (19.2320, 72.8655), (19.2440, 72.8643),
        (19.2560, 72.8631), (19.2680, 72.8618), (19.2800, 72.8605),
        (19.2920, 72.8592), (19.3040, 72.8578), (19.3160, 72.8564),
        (19.3280, 72.8550), (19.3400, 72.8535), (19.3520, 72.8520),
        (19.3640, 72.8505), (19.3760, 72.8490), (19.3880, 72.8474),
        (19.4000, 72.8458), (19.4120, 72.8442), (19.4240, 72.8425),
    )

    def __init__(self, seed: str, mode: str, started_at, faults: bool = False, route: dict | None = None):
        self.seed, self.mode, self.started_at = str(seed), mode, started_at
        self.faults = faults
        self.route = route
        self.upload_sequence = 0

    def read(self, now=None) -> ReadingResult:
        current = now or datetime.now(timezone.utc)
        if isinstance(current, str):
            current = datetime.fromisoformat(current.replace("Z", "+00:00"))
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        start = self.started_at
        if isinstance(start, str):
            start = datetime.fromisoformat(start.replace("Z", "+00:00"))
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        tick = max(0, int((current - start).total_seconds()))
        digest = hashlib.sha256(f"{self.seed}:{tick}".encode()).digest()
        noise = (int.from_bytes(digest[:4], "big") / 0xFFFFFFFF - 0.5) * 0.4
        low, high = {"cold": (2, 8), "perfusion": (20, 37), "demo": (25, 30)}.get(self.mode, (2, 8))
        temp = (low + high) / 2 + noise
        phase = tick % (123 if self.faults else 83)
        if phase >= 60 and phase < 70:
            temp = high + 2.0 + noise
        ax, ay, az, ldr, tilt = 0.02 + noise / 10, -0.01, 1.0, 3000, 4.0
        if 70 <= phase < 73:
            ax, ay, az = 0.0, 0.0, 1.8
        elif 73 <= phase < 78:
            ldr = 800
        if 78 <= phase < 83:
            tilt = 55.0
        hum = 55 + digest[4] % 16
        if self.faults and 83 <= phase < 103:
            temp = hum = None
        route_geometry = (self.route or {}).get("geometry")
        route_fetched_at = (self.route or {}).get("fetched_at")
        route_start = None
        if route_geometry and route_fetched_at:
            try:
                route_start = datetime.fromisoformat(str(route_fetched_at).replace("Z", "+00:00"))
                if route_start.tzinfo is None:
                    route_start = route_start.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError):
                route_start = None
        if route_start and len(route_geometry) >= 2:
            elapsed = max(0.0, (current - route_start).total_seconds())
            lat, lng = point_along_polyline(route_geometry, (40_000 / 3600) * elapsed)
            future = point_along_polyline(route_geometry, (40_000 / 3600) * (elapsed + 1))
        else:
            route_progress = tick / 120.0
            route_index = int(route_progress) % len(self.ROUTE)
            fraction = route_progress - int(route_progress)
            start_point = self.ROUTE[route_index]
            end_point = self.ROUTE[(route_index + 1) % len(self.ROUTE)]
            lat = start_point[0] + (end_point[0] - start_point[0]) * fraction
            lng = start_point[1] + (end_point[1] - start_point[1]) * fraction
            next_progress = (tick + 1) / 120.0
            next_index = int(next_progress) % len(self.ROUTE)
            next_fraction = next_progress - int(next_progress)
            next_start, next_end = self.ROUTE[next_index], self.ROUTE[(next_index + 1) % len(self.ROUTE)]
            future = (next_start[0] + (next_end[0] - next_start[0]) * next_fraction,
                      next_start[1] + (next_end[1] - next_start[1]) * next_fraction)
        gps_valid = not (self.faults and 103 <= phase < 123)
        if not gps_valid:
            lat = lng = None
        magnitude = math.sqrt(ax * ax + ay * ay + az * az)
        temp_hum_ok = temp is not None and hum is not None
        motion_ok = all(value is not None for value in (ax, ay, az, tilt))
        lid_ok = ldr is not None
        dev_status = (int(temp_hum_ok) | (int(motion_ok) << 1) | (int(gps_valid) << 2) | (int(lid_ok) << 3))
        speed_kmh = round(_distance_km((lat, lng), future) * 3600, 2) if gps_valid else None
        upload_seq = self.upload_sequence
        self.upload_sequence += 1
        values = {"temp": round(temp, 2) if temp is not None else None, "hum": hum,
                  "ax": round(ax, 2), "ay": ay, "az": az, "ldr": ldr,
                  "tilt": tilt, "lat": lat, "lng": lng,
                  "peak_g": round(magnitude, 3), "gps_valid": gps_valid,
                  "speed_kmh": speed_kmh, "dev_status": dev_status,
                  "fw_version": 200, "upload_seq": upload_seq}
        return ReadingResult(values, True)


def make_source(transport: dict, secrets: dict | None, faults: bool = False, route: dict | None = None):
    if transport.get("source_type", "blynk") == "simulated":
        return SimulatedSource(transport["id"], transport.get("temp_mode", "cold"), transport.get("started_at"), faults, route)
    return BlynkSource((secrets or {}).get("blynk_auth_token", ""), (secrets or {}).get("blynk_pin_map"))
