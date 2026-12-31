"""Simulation time is derived solely from trip state and a supplied UTC time."""
from datetime import datetime


def parse_time(value):
    return value if isinstance(value, datetime) else datetime.fromisoformat(value.replace("Z", "+00:00"))


def sim_elapsed(trip, now):
    if trip["status"] == "pending":
        return 0
    elapsed = trip["sim_before_s"]
    if trip["status"] == "active":
        elapsed += trip["time_scale"] * max(0, (now - parse_time(trip["active_since"])).total_seconds())
    return elapsed


def transition_fields(trip, target, now):
    return {"status": target, "sim_before_s": sim_elapsed(trip, now),
            "active_since": now.isoformat() if target == "active" else None}
