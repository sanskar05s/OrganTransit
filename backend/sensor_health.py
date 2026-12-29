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
        if all(sample == "good" for sample in samples):
            result[sensor] = "ok"
        elif all(sample == "missing" for sample in samples):
            result[sensor] = "stale"
        elif "partial" in samples or all(sample == "bad" for sample in samples):
            result[sensor] = "fault"
        else:
            result[sensor] = previous
    return result
