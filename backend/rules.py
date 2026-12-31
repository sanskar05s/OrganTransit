import math


MODE_THRESHOLDS = {
    "cold": (2.0, 8.0),
    "perfusion": (20.0, 37.0),
    "demo": (25.0, 30.0),
}
ACCEL_MAX = 1.5
TILT_MAX = 45.0
LDR_OPEN = 2000


def evaluate(values: dict, temp_mode: str) -> list[tuple[str, str]]:
    low, high = MODE_THRESHOLDS.get(temp_mode, MODE_THRESHOLDS["cold"])
    checks = []
    temp = values.get("temp")
    if temp is not None and not low <= temp <= high:
        checks.append(("temperature", f"Temperature {temp}\u00b0C out of safe range ({low}-{high}\u00b0C)"))

    acceleration = [values.get(key) for key in ("ax", "ay", "az")]
    magnitude = None
    if all(value is not None for value in acceleration):
        magnitude = math.sqrt(sum(value ** 2 for value in acceleration))
    peak_g = values.get("peak_g")
    shock = max(value for value in (magnitude, peak_g) if value is not None) if magnitude is not None or peak_g is not None else None
    if shock is not None and shock > ACCEL_MAX:
        checks.append(("acceleration", f"High acceleration detected: {shock:.2f}g"))

    tilt = values.get("tilt")
    if tilt is not None and tilt > TILT_MAX:
        checks.append(("tiltAngle", f"Tilt angle exceeded safe limit: {tilt}\u00b0"))
    ldr = values.get("ldr")
    if ldr is not None and ldr < LDR_OPEN:
        checks.append(("boxStatus", "Box tampering detected \u2014 lid is OPEN"))
    return checks
