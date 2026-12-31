"""Pure plausibility checks for transport sensor groups."""
from math import isfinite


SENSOR_GROUP_FIELDS = {
    "temp_hum": ("temp", "hum"),
    "motion": ("ax", "ay", "az", "tilt"),
    "gps": ("lat", "lng"),
    "lid": ("ldr",),
}

# Limits follow the installed parts and firmware: DHT22, MPU6050 configured
# and converted at +/-2 g in firmware/v1/v1.ino, ESP32 12-bit ADC for the LDR.
PLAUSIBLE_RANGES = {
    "temp": (-40.0, 80.0),
    "hum": (0.0, 100.0),
    "ax": (-2.0, 2.0),
    "ay": (-2.0, 2.0),
    "az": (-2.0, 2.0),
    "tilt": (0.0, 180.0),
    "lat": (-90.0, 90.0),
    "lng": (-180.0, 180.0),
    "ldr": (0.0, 4095.0),
}

# Step 2.8 extension point: use firmware gps_valid and dev_status when those
# fields are introduced; this module intentionally ignores them for now.


def _plausible(field: str, value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if not isfinite(value):
        return False
    low, high = PLAUSIBLE_RANGES[field]
    return low <= value <= high


def _sample_state(reading: dict, fields: tuple[str, ...]) -> str:
    values = [reading.get(field) for field in fields]
    present = [value is not None for value in values]
    if not any(present):
        return "missing"
    if not all(present):
        return "partial"
    if not all(_plausible(field, value) for field, value in zip(fields, values)):
        return "bad"
    if fields == ("lat", "lng") and values == [0, 0]:
        return "bad"
    return "good"


def _reported_group_state(reading: dict, sensor: str, fields: tuple[str, ...]) -> str | None:
    """Use v2 device health bits when present; None keeps the v1 inference path."""
    bit = {"temp_hum": 0, "motion": 1, "gps": 2, "lid": 3}[sensor]
    status = reading.get("dev_status")
    if status is not None and not isinstance(status, bool):
        try:
            status = int(status)
        except (TypeError, ValueError):
            return "fault"
        if status < 0 or status > 15:
            return "fault"
        if not status & (1 << bit):
            return "fault"
        if _sample_state(reading, fields) != "good":
            return "fault"
        return "ok"
    if sensor == "gps" and reading.get("gps_valid") is not None:
        if reading.get("gps_valid") not in (True, 1):
            return "fault"
        return "ok" if _sample_state(reading, fields) == "good" else "fault"
    return None


def evaluate_health(recent_readings, previous_state=None) -> dict[str, str]:
    """Return a state for each group from the latest three reading rows."""
    previous_state = previous_state or {}
    rows = list(recent_readings or [])[-3:]
    result = {}
    for sensor, fields in SENSOR_GROUP_FIELDS.items():
        previous = previous_state.get(sensor, "unknown")
        if isinstance(previous, dict):
            previous = previous.get("state", "unknown")
        if len(rows) < 3:
            result[sensor] = "unknown"
            continue
        samples = [_sample_state(row or {}, fields) for row in rows]
        reported = [_reported_group_state(row or {}, sensor, fields) for row in rows]
        if any(state == "fault" for state in reported):
            result[sensor] = "fault"
            continue
        if all(state == "ok" for state in reported):
            result[sensor] = "ok"
            continue
        if all(sample == "good" for sample in samples):
            result[sensor] = "ok"
        elif all(sample == "missing" for sample in samples):
            result[sensor] = "stale"
        elif "partial" in samples or all(sample == "bad" for sample in samples):
            result[sensor] = "fault"
        else:
            result[sensor] = previous
    return result
