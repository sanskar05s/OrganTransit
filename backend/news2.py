"""Adult NEWS2 scale 1 scoring for synthetic, illustrative demo vitals only.

This implementation is decision-support demonstration code, not a medical
device and not clinically validated. It does not implement SpO2 scale 2.
Thresholds reproduce the Royal College of Physicians NEWS2 Chart 1.
"""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Any


def level_for(total, red=False):
    if total >= 7:
        return "high"
    if total >= 5:
        return "medium"
    return "low_medium" if red else "low"


SCORED_INPUTS = {
    "rr": "rr",
    "spo2": "spo2",
    "sbp": "sbp",
    "hr": "pulse",
    "consciousness": "consciousness",
    "temp_c": "temp",
    "on_oxygen": "air_or_o2",
}


@dataclass(frozen=True)
class News2Result:
    total: int
    parts: dict[str, int | None]
    red_params: list[str]
    level: str
    complete: bool
    missing: list[str]


def _numeric_score(value: Any, bands: tuple[tuple[float, int], ...]) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("NEWS2 measurements must be numeric")
    return next(points for maximum, points in bands if value <= maximum)


def _temperature_score(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("temperature must be numeric")
    rounded = Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if rounded <= Decimal("35.0"):
        return 3
    if rounded <= Decimal("36.0"):
        return 1
    if rounded <= Decimal("38.0"):
        return 0
    if rounded <= Decimal("39.0"):
        return 1
    return 2


def score(vitals: dict[str, Any]) -> News2Result:
    """Score available measurements; missing fields remain unscored."""
    age = vitals.get("age_years")
    if age is not None and age < 16:
        raise ValueError("NEWS2 is adult-only; age must be at least 16")

    parts: dict[str, int | None] = {
        "rr": _numeric_score(vitals.get("rr"), ((8, 3), (11, 1), (20, 0), (24, 2), (float("inf"), 3))),
        "spo2": _numeric_score(vitals.get("spo2"), ((91, 3), (93, 2), (95, 1), (float("inf"), 0))),
        "air_or_o2": None if vitals.get("on_oxygen") is None else (2 if vitals["on_oxygen"] else 0),
        "sbp": _numeric_score(vitals.get("sbp"), ((90, 3), (100, 2), (110, 1), (219, 0), (float("inf"), 3))),
        "pulse": _numeric_score(vitals.get("hr"), ((40, 3), (50, 1), (90, 0), (110, 1), (130, 2), (float("inf"), 3))),
        "consciousness": None if vitals.get("consciousness") is None else
            (0 if vitals["consciousness"] == "A" else 3 if vitals["consciousness"] in {"C", "V", "P", "U"}
             else _invalid_consciousness()),
        "temp": _temperature_score(vitals.get("temp_c")),
    }
    missing = [part for field, part in SCORED_INPUTS.items() if vitals.get(field) is None]
    if vitals.get("on_oxygen") is not None and not isinstance(vitals["on_oxygen"], bool):
        raise ValueError("on_oxygen must be a boolean or None")
    total = sum(part for part in parts.values() if part is not None)
    red_params = [name for name, part in parts.items() if part == 3]
    level = level_for(total, bool(red_params))
    return News2Result(total, parts, red_params, level, not missing, missing)


def _invalid_consciousness():
    raise ValueError("consciousness must be A, C, V, P, U, or None")
