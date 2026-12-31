"""Deterministic ambulance facts and safe CSV rows; no AI calls."""
import csv
from datetime import timedelta, timezone
from io import StringIO

from news2 import level_for
from sim_clock import parse_time, sim_elapsed

FIELDS = ("hr", "spo2", "sbp", "dbp", "rr", "temp_c")
SNAPSHOT = ("ts", "sim_t_s", "hr", "spo2", "sbp", "dbp", "rr", "temp_c",
            "consciousness", "on_oxygen", "rhythm", "news2", "level")
LEVELS = ("low", "low_medium", "medium", "high")
CSV_COLUMNS = [
    ("Timestamp", "ts"), ("SimTime(s)", "sim_t_s"), ("HR", "hr"),
    ("SpO2", "spo2"), ("SBP", "sbp"), ("DBP", "dbp"), ("RR", "rr"),
    ("Temp(C)", "temp_c"), ("Consciousness", "consciousness"),
    ("OnOxygen", "on_oxygen"), ("Rhythm", "rhythm"), ("NEWS2", "news2"),
    ("NEWS2Complete", "news2_complete"), ("Lat", "lat"), ("Lng", "lng"),
    ("Speed(km/h)", "speed_kmh"),
]


def _utc(value):
    if not value:
        return None
    parsed = parse_time(value)
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def _snapshot(row, extra=()):
    if not row:
        return None
    snapshot = {key: row.get(key) for key in (*SNAPSHOT, *extra)}
    snapshot["level"] = _level(row)
    return snapshot


def _level(row):
    if row.get("news2") is None:
        return None
    red = any(value == 3 for value in (row.get("parts") or {}).values())
    return level_for(row["news2"], red)


def build_summary(trip, unit, route, readings, alerts, interventions, events, names, now):
    readings = sorted(readings, key=lambda row: (_utc(row["ts"]), row["id"]))
    alerts = sorted(alerts, key=lambda row: (row["ts"], row["id"]))
    start = _utc(trip.get("started_at"))
    end = _utc(trip.get("ended_at")) or now
    duration = max(0, (end - start).total_seconds()) if start else None
    ranges = {}
    for field in FIELDS:
        values = [row for row in readings if row.get(field) is not None]
        low = min(values, key=lambda row: row[field]) if values else None
        high = max(values, key=lambda row: row[field]) if values else None
        ranges[field] = {"min": low[field] if low else None, "min_ts": low["ts"] if low else None,
                         "max": high[field] if high else None, "max_ts": high["ts"] if high else None}
    maximum = max((row for row in readings if row.get("news2") is not None),
                  key=lambda row: row["news2"], default=None)
    seconds = {level: 0.0 for level in LEVELS}
    transitions = []
    gaps = []
    covered = 0.0
    previous_level = None
    for index, row in enumerate(readings):
        level = _level(row)
        if level is not None and previous_level is not None and level != previous_level:
            transitions.append({"ts": row["ts"], "from": previous_level, "to": level})
        if level is not None:
            previous_level = level
        if index + 1 < len(readings):
            nxt = readings[index + 1]
            gap = max(0.0, (_utc(nxt["ts"]) - _utc(row["ts"])).total_seconds())
            attributed = min(gap, 10.0)
            covered += attributed
            if level:
                seconds[level] += attributed
            if gap > 10:
                gaps.append({"from": (_utc(row["ts"]) + timedelta(seconds=10)).isoformat(),
                             "to": nxt["ts"], "seconds": gap - 10})
    span = (_utc(readings[-1]["ts"]) - _utc(readings[0]["ts"])).total_seconds() if len(readings) > 1 else 0
    severity_counts = {key: sum(row["severity"] == key for row in alerts)
                       for key in ("attention", "urgent", "critical")}
    return {
        "trip_id": trip["id"], "code": trip["code"], "status": trip["status"],
        "ambulance": {"call_sign": unit.get("call_sign") if unit else None},
        "patient": {"label": trip["patient_label"], "age_years": trip["age_years"], "complaint": trip["complaint"]},
        "scenario": trip["scenario"], "time_scale": trip["time_scale"], "simulated": True,
        "started_at": trip.get("started_at"), "ended_at": trip.get("ended_at"),
        "duration_s": duration, "sim_duration_s": sim_elapsed(trip, now),
        "department": trip.get("department"), "incident_name": trip.get("incident_name"),
        "initial": _snapshot(readings[0]) if readings else None,
        "latest": _snapshot(readings[-1], ("lat", "lng", "remaining_m", "eta_s")) if readings else None,
        "ranges": ranges,
        "news2": {"max": maximum["news2"] if maximum else None,
                  "max_ts": maximum["ts"] if maximum else None,
                  "seconds_by_level": seconds, "transitions": transitions[:50]},
        "alerts": {"total": len(alerts), "by_severity": severity_counts,
                   "open": [row["alert_key"] for row in alerts if not row["resolved"]],
                   "history": [{"key": row["alert_key"], "severity": row["severity"], "opened_at": row["ts"],
                                "resolved_at": row.get("resolved_at")} for row in alerts[:50]]},
        "interventions": [{"ts": row["ts"], "sim_t_s": row["sim_t_s"], "type": row["type"],
                           "detail": row.get("detail"), "recorded_by_name": names.get(row.get("recorded_by")),
                           "on_behalf_of_crew": row["on_behalf_of_crew"]} for row in interventions],
        "connection": {"online_pct": round(100 * covered / span, 2) if span > 0 else None,
                       "gaps": gaps[:50]},
        "route": {"distance_km": round(route["distance_m"] / 1000, 3) if route else None,
                  "planned_duration_s": route["duration_s"] if route else None,
                  "source": route["source"] if route else None},
    }


def safe_cell(value):
    if value is None:
        return ""
    text = str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@")) else text


def csv_lines(rows):
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow([name for name, _ in CSV_COLUMNS])
    yield buffer.getvalue()
    for row in rows:
        buffer.seek(0)
        buffer.truncate()
        writer.writerow([safe_cell(_utc(row["ts"]).isoformat().replace("+00:00", "Z")
                                   if key == "ts" else row.get(key)) for _, key in CSV_COLUMNS])
        yield buffer.getvalue()
