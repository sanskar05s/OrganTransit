"""Pure deterministic synthetic adult-vitals models for OrganTransit demos.

Values are illustrative, synthetic and not clinically validated. This module
does not read wall time or perform network/database I/O; callers supply the
simulation time. NEWS2 use is adults-only and SpO2 scale 1 only.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import math
from typing import Iterable

try:  # Supports both `python -m backend.vitals_sim` and imports from backend/.
    from .news2 import score
except ImportError:  # pragma: no cover - used by the backend's flat test layout.
    from news2 import score


SCENARIOS = {"stable", "gradual_deterioration", "sudden_emergency", "recovery_after_intervention"}
COMPLAINTS = {
    "chest pain", "shortness of breath", "road traffic accident", "fever and confusion", "fall with injury"
}
INTERVENTIONS = {"oxygen", "medication", "iv_fluids", "procedure", "observation"}
SIMULATION_BOUNDS = {
    "hr": (30, 220), "spo2": (50, 100), "sbp": (40, 260), "dbp": (20, 180),
    "rr": (4, 60), "temp_c": (30.0, 43.0),
}
_TAU_S = 60.0


@dataclass(frozen=True)
class PatientProfile:
    seed: int | str
    age_years: int
    complaint: str

    def __post_init__(self):
        if not 16 <= self.age_years <= 100:
            raise ValueError("age_years must be between 16 and 100")
        if self.complaint not in COMPLAINTS:
            raise ValueError("complaint must be a supported preset")

    @property
    def baseline(self) -> dict[str, int | float]:
        def sample(name: str, low: int, high: int) -> int:
            digest = hashlib.sha256(f"organtransit-profile:{self.seed}:{name}".encode()).digest()
            return low + int.from_bytes(digest[:4], "big") % (high - low + 1)

        hr = sample("hr", 62, 88)
        spo2 = sample("spo2", 96, 99)
        sbp = sample("sbp", 108, 135)
        dbp = min(sample("dbp", 64, 84), sbp - 30)
        rr = sample("rr", 12, 18)
        temp_c = 36.4 + (sample("temp", 0, 8) / 10)
        return {"hr": hr, "spo2": spo2, "sbp": sbp, "dbp": dbp, "rr": rr, "temp_c": round(temp_c, 1)}


def _noise(seed: int | str, sim_t_s: float, field: str, amplitude: float) -> float:
    tick = math.floor(max(0.0, sim_t_s))
    digest = hashlib.sha256(f"organtransit-vitals:{seed}:{tick}:{field}".encode()).digest()
    unit = int.from_bytes(digest[:4], "big") / 0xFFFFFFFF
    return (unit * 2.0 - 1.0) * amplitude


def _bounded_round(field: str, value: float) -> int | float:
    low, high = SIMULATION_BOUNDS[field]
    value = min(high, max(low, value))
    if field == "temp_c":
        return round(value, 1)
    return int(round(value))


def _event_parts(interventions: Iterable[tuple[float, str]], sim_t_s: float) -> list[tuple[float, str]]:
    events = []
    for when, kind in interventions:
        if kind not in INTERVENTIONS:
            raise ValueError(f"unsupported intervention: {kind}")
        if when < 0:
            raise ValueError("intervention simulation time cannot be negative")
        if when <= sim_t_s:
            events.append((float(when), kind))
    return sorted(events)


def vitals_at(
    profile: PatientProfile,
    scenario: str,
    sim_t_s: float,
    interventions: Iterable[tuple[float, str]] = (),
) -> dict:
    """Return deterministic vitals for a simulation second and intervention list."""
    if scenario not in SCENARIOS:
        raise ValueError("unsupported scenario")
    if not math.isfinite(sim_t_s) or sim_t_s < 0:
        raise ValueError("sim_t_s must be a finite non-negative number")
    events = _event_parts(interventions, sim_t_s)
    base = {key: float(value) for key, value in profile.baseline.items()}
    offsets = {key: 0.0 for key in base}
    on_oxygen = any(kind == "oxygen" for _, kind in events)

    if scenario == "gradual_deterioration":
        factor = min(1.0, sim_t_s / 720.0)
        offsets.update({"hr": 45 * factor, "spo2": -9 * factor, "sbp": -35 * factor,
                        "rr": 14 * factor, "temp_c": 1.8 * factor})
    elif scenario == "sudden_emergency" and sim_t_s >= 120:
        factor = min(1.0, (sim_t_s - 120.0) / 30.0)
        targets = {"hr": 150.0, "spo2": 82.0, "sbp": 70.0, "dbp": 40.0,
                   "rr": 30.0, "temp_c": base["temp_c"] + 0.2}
        for field, target in targets.items():
            offsets[field] = (target - base[field]) * factor
    elif scenario == "recovery_after_intervention":
        offset = {"hr": 24, "spo2": -4, "sbp": -12, "dbp": -8, "rr": 6, "temp_c": 1.0}
        first_active_intervention = next((when for when, kind in events if kind != "observation"), None)
        factor = 1.0 if first_active_intervention is None else math.exp(-(sim_t_s - first_active_intervention) / _TAU_S)
        offsets.update({field: amount * factor for field, amount in offset.items()})

    values = {field: base[field] + offsets[field] for field in base}
    consciousness = "A"
    if scenario == "gradual_deterioration" and sim_t_s >= 540:
        consciousness = "C"
    if scenario == "sudden_emergency" and sim_t_s >= 140:
        consciousness = "P"

    for when, kind in events:
        response = 1.0 - math.exp(-(sim_t_s - when) / _TAU_S)
        if kind == "oxygen":
            values["spo2"] += min(8.0, max(0.0, max(98, base["spo2"]) - values["spo2"])) * response
            values["rr"] -= min(4.0, max(0.0, values["rr"] - base["rr"])) * response
        elif kind == "iv_fluids":
            values["sbp"] += min(20.0, max(0.0, base["sbp"] + 10.0 - values["sbp"])) * response
            values["hr"] -= min(10.0, max(0.0, values["hr"] - base["hr"])) * response
        elif kind == "medication":
            for field in values:
                deviation = values[field] - base[field]
                values[field] -= deviation * 0.4 * response

    values["hr"] += _noise(profile.seed, sim_t_s, "hr", 1.0)
    values["spo2"] += _noise(profile.seed, sim_t_s, "spo2", 1.0)
    values["sbp"] += _noise(profile.seed, sim_t_s, "sbp", 2.0)
    values["dbp"] += _noise(profile.seed, sim_t_s, "dbp", 2.0)
    values["rr"] += _noise(profile.seed, sim_t_s, "rr", 1.0)
    values["temp_c"] += _noise(profile.seed, sim_t_s, "temp_c", 0.1)
    bounded = {field: _bounded_round(field, value) for field, value in values.items()}
    if on_oxygen:
        bounded["spo2"] = min(bounded["spo2"], max(98, profile.baseline["spo2"]))
        bounded["rr"] = max(bounded["rr"], profile.baseline["rr"])
    if any(kind == "iv_fluids" for _, kind in events):
        bounded["sbp"] = min(bounded["sbp"], profile.baseline["sbp"] + 10)
        bounded["hr"] = max(bounded["hr"], profile.baseline["hr"])
    bounded["dbp"] = min(bounded["dbp"], bounded["sbp"] - 1)
    bounded["consciousness"] = consciousness
    bounded["on_oxygen"] = on_oxygen
    bounded["rhythm"] = "vtach" if scenario == "sudden_emergency" and 120 <= sim_t_s < 180 else (
        "sinus_tachy" if bounded["hr"] > 100 else "sinus_brady" if bounded["hr"] < 50 else "sinus"
    )
    bounded["glucose_mmol"] = None
    return bounded


def main() -> None:
    parser = argparse.ArgumentParser(description="Print illustrative synthetic NEWS2 scenarios; no files or network.")
    parser.add_argument("--scenario", choices=sorted(SCENARIOS), default="gradual_deterioration")
    parser.add_argument("--minutes", type=float, default=15)
    parser.add_argument("--step", type=float, default=30)
    args = parser.parse_args()
    if args.minutes < 0 or args.step <= 0:
        parser.error("minutes must be non-negative and step must be positive")
    profile = PatientProfile(seed=1, age_years=40, complaint="chest pain")
    print("Simulated synthetic adult vitals (illustrative, not clinically validated)")
    print("time_s\thr\tspo2\tsbp/dbp\trr\ttemp_c\tACVPU\tNEWS2\tlevel")
    sim_t = 0.0
    end = args.minutes * 60.0
    while sim_t <= end:
        vitals = vitals_at(profile, args.scenario, sim_t)
        result = score({**vitals, "age_years": profile.age_years})
        print(f"{sim_t:g}\t{vitals['hr']}\t{vitals['spo2']}\t{vitals['sbp']}/{vitals['dbp']}\t"
              f"{vitals['rr']}\t{vitals['temp_c']:.1f}\t{vitals['consciousness']}\t{result.total}\t{result.level}")
        sim_t += args.step


if __name__ == "__main__":
    main()
