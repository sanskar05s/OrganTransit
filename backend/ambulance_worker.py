"""Work on active synthetic trips under the existing worker lease."""
import logging
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException

import ambulance_db as db
from ambulance_rules import evaluate, SEVERITIES
from events import log_trip_event
from news2 import score
from route_follower import telemetry
from sim_clock import sim_elapsed
from sim_clock import transition_fields
from vitals_sim import PatientProfile, vitals_at

logger = logging.getLogger(__name__)


def update_alerts(tid, result, values, now):
    alerts = list(db.pages(db.history("alerts", tid).eq("resolved", False).order("id")))
    by_key = {row["alert_key"]: row for row in alerts}
    for action in evaluate(result, alerts, values):
        op = action.pop("action")
        key = action["alert_key"]
        fields = {**action, "payload": {"good": int(op == "count")}}
        table = db.supabase.table("ambulance_alerts")
        if op == "open":
            try:
                db.execute(table.insert({**fields, "trip_id": tid, "ts": now.isoformat()}))
            except HTTPException as exc:
                if exc.status_code == 409 and db.one(db.history("alerts", tid).eq("alert_key", key).eq("resolved", False)):
                    continue
                raise
        else:
            if op == "resolve":
                fields.update(resolved=True, resolved_at=now.isoformat())
            db.execute(table.update(fields).eq("id", by_key[key]["id"]).eq("resolved", False))
        if op == "resolve":
            del by_key[key]
        else:
            by_key[key] = fields
        event = {"open":"alert_opened", "escalate":"alert_escalated", "resolve":"alert_resolved"}.get(op)
        if event:
            log_trip_event(tid, event, payload={"key":key, "severity":action["severity"]})
    return max((row["severity"] for row in by_key.values()), key=SEVERITIES.index, default=None)


def process_trip(trip, now, cache):
    if trip["status"] != "active":
        return
    tid = trip["id"]
    online = trip["link_up"]
    state = "online" if online else "offline"
    previous = trip.get("comm_state")
    if previous != state:
        trip = db.change(trip, {"comm_state": state, "offline_since": None if online else now.isoformat()})
        if previous or not online:
            log_trip_event(tid, "comm_restored" if online else "comm_lost")
    if not online:
        return

    t = sim_elapsed(trip, now)
    profile = PatientProfile(trip["seed"], trip["age_years"], trip["complaint"])
    interventions = cache.setdefault(tid, [])
    query = db.history("interventions", tid, "id,sim_t_s,type").order("id")
    if interventions:
        query = query.gt("id", interventions[-1]["id"])
    interventions.extend(list(db.pages(query)))
    values = vitals_at(profile, trip["scenario"], t, [(i["sim_t_s"], i["type"]) for i in interventions])
    result = score(values)
    route = db.one(db.history("routes", tid))
    movement = telemetry(route, t, trip["time_scale"]) if route else None
    arriving = movement is not None and movement["remaining_m"] <= 30
    if arriving:
        movement = telemetry(route, route["duration_s"], trip["time_scale"])
    reading = dict(values, trip_id=tid, ts=now.isoformat(), sim_t_s=t, news2=result.total,
                   news2_complete=result.complete, parts=result.parts, level=result.level,
                   lat=None, lng=None, speed_kmh=None, remaining_m=None, eta_s=None)
    if movement:
        reading.update({key: movement[key] for key in ("lat", "lng", "speed_kmh", "remaining_m", "eta_s")})
    db.execute(db.supabase.table("ambulance_readings").insert(reading))
    severity = update_alerts(tid, result, values, now)
    db.execute(db.supabase.table("ambulance_latest").upsert(
        dict(reading, updated_at=now.isoformat(), open_alert_severity=severity), on_conflict="trip_id"))
    if arriving:
        db.change(trip, transition_fields(trip, "arrived", now))
        log_trip_event(tid, "arrived")


def process_trips(now, cache):
    trips = list(db.pages(db.supabase.table("ambulance_trips").select("*").eq("status","active").order("id")))
    for closed in cache.keys() - {row["id"] for row in trips}:
        del cache[closed]

    def run(trip):
        try:
            process_trip(trip, now, cache)
        except HTTPException as exc:
            if exc.status_code != 409:
                logger.warning("Ambulance cycle failed (%s)", exc.status_code)
        except Exception as exc:
            logger.warning("Ambulance cycle failed (%s)", type(exc).__name__)

    if trips:
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(run, trips))
