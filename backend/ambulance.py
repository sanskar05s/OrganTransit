"""Doctor-only access to shared synthetic trips in the single-hospital demo."""
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID
import secrets
import string

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

import ambulance_db as db
from ambulance_report import build_summary, csv_lines
from ambulance_presets import INCIDENT_PRESETS, hospital
from ambulance_lifecycle import ACTIONS, OPEN, RESETTABLE, can_transition
from config import settings
from deps import require_doctor
from events import log_trip_event
from ors import get_route
from route_api import _demo_geometry
from routing import haversine_m
from sim_clock import sim_elapsed, transition_fields
from vitals_sim import COMPLAINTS, SCENARIOS

router = APIRouter(tags=["ambulance"], dependencies=[Depends(require_doctor)])
Scale = Literal[1, 2, 5, 10]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Unit(Body):
    call_sign: str = Field(pattern=r"^[A-Z0-9-]{2,12}$")


class Simulation(Body):
    scenario: str | None = None
    time_scale: Scale | None = None

    @field_validator("scenario")
    @classmethod
    def valid_scenario(cls, value):
        if value not in SCENARIOS:
            raise ValueError("Choose a simulation scenario")
        return value


class Dispatch(Simulation):
    ambulance_id: UUID
    scenario: str
    time_scale: Scale = 1
    complaint: str
    age_years: int | None = Field(None, ge=16, le=100)
    incident_name: str | None = Field(None, max_length=80, pattern=r"^[^\x00-\x1f]+$")
    origin_lat: float | None = Field(None, ge=-90, le=90)
    origin_lng: float | None = Field(None, ge=-180, le=180)
    dest_lat: float | None = Field(None, ge=-90, le=90)
    dest_lng: float | None = Field(None, ge=-180, le=180)

    @model_validator(mode="after")
    def coordinate_pairs(self):
        if (self.origin_lat is None) != (self.origin_lng is None):
            raise ValueError("Provide both origin coordinates")
        if (self.dest_lat is None) != (self.dest_lng is None):
            raise ValueError("Provide both destination coordinates")
        return self

    @field_validator("complaint")
    @classmethod
    def valid_complaint(cls, value):
        if value not in COMPLAINTS:
            raise ValueError("Choose a complaint preset")
        return value


class LinkState(Body):
    up: bool


class Department(Body):
    department: Literal["emergency", "icu", "ot"] | None


class Intervention(Body):
    type: Literal["oxygen", "medication", "iv_fluids", "procedure", "observation"]
    detail: str | None = Field(None, max_length=200, pattern=r"^[^\x00-\x1f]*$")


def next_label(taken):
    index = 0
    while True:
        index += 1
        n, suffix = index, ""
        while n:
            n, digit = divmod(n - 1, 26)
            suffix = chr(65 + digit) + suffix
        if "Patient " + suffix not in taken:
            return "Patient " + suffix


@router.post("/ambulance/units", status_code=201)
def create_unit(body: Unit, user=Depends(require_doctor)):
    return {"unit": db.execute(db.supabase.table("ambulances").insert({
        "call_sign": body.call_sign, "created_by": user["id"],
    }))[0]}


@router.get("/ambulance/units")
def units():
    return {"units": list(db.pages(db.supabase.table("ambulances").select("*").order("call_sign")))}


@router.get("/ambulance/presets")
def presets():
    return {"hospital": hospital(), "incident_presets": INCIDENT_PRESETS}


def plan_route(trip_id, body):
    if body.origin_lat is None:
        return None
    destination = (body.dest_lat, body.dest_lng)
    if destination[0] is None:
        place = hospital()
        if not place:
            return None
        destination = (place["lat"], place["lng"])
    origin = (body.origin_lat, body.origin_lng)
    if settings.ors_api_key:
        route = get_route(origin, destination, settings.ors_api_key)
        source = "ors"
    else:
        geometry = _demo_geometry(origin, destination)
        distance = sum(haversine_m(a, b) for a, b in zip(geometry, geometry[1:]))
        route = {"geometry": geometry, "distance_m": distance,
                 "duration_s": max(1.0, distance / (40_000 / 3600))}
        source = "demo"
    return db.execute(db.supabase.table("ambulance_routes").insert({
        "trip_id": trip_id, "origin_lat": origin[0], "origin_lng": origin[1],
        "dest_lat": destination[0], "dest_lng": destination[1],
        "incident_name": body.incident_name, "source": source, **route,
    }))[0]


@router.post("/ambulance/trips", status_code=201)
def dispatch(body: Dispatch, user=Depends(require_doctor)):
    unit_id = str(body.ambulance_id)
    unit = db.one(db.supabase.table("ambulances").select("id").eq("id", unit_id).eq("active", True))
    if not unit:
        raise HTTPException(404, "Unit not found")
    table = db.supabase.table("ambulance_trips")
    current = list(db.pages(table.select("patient_label,ambulance_id").in_("status", OPEN).order("id")))
    if any(row["ambulance_id"] == unit_id for row in current):
        raise HTTPException(409, "Unit already has an open trip")
    suffix = "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(4))
    fields = {**body.model_dump(mode="json", exclude={"origin_lat", "origin_lng", "dest_lat", "dest_lng"}),
              "created_by": user["id"],
              "code": f"AT-{datetime.now(timezone.utc):%Y%m%d}-{suffix}",
              "seed": secrets.randbelow(2**31), "age_years": body.age_years or 16 + secrets.randbelow(85),
              "patient_label": next_label({r["patient_label"] for r in current})}
    row = db.execute(table.insert(fields))[0]
    log_trip_event(row["id"], "trip_created", user["id"])
    try:
        route = plan_route(row["id"], body)
        return {"trip": row, "route": route,
                "warning": None if route else "Route coordinates have not been provided."}
    except Exception:
        return {"trip": row, "route": None, "warning": "Route could not be planned. Retry later."}


@router.get("/ambulance/trips/{trip_id}/route")
def trip_route(trip_id: str):
    db.trip_row(trip_id)
    route = db.one(db.history("routes", trip_id))
    return {"route": route}


@router.get("/ambulance/trips/{trip_id}/eta")
def trip_eta(trip_id: str):
    trip = db.trip_row(trip_id)
    route = db.one(db.history("routes", trip_id))
    if not route:
        return {"status": "no_route", "remaining_m": None, "eta_s": None, "source": None}
    latest = db.one(db.history("latest", trip_id))
    if not latest or latest.get("lat") is None or latest.get("lng") is None:
        return {"status": "no_gps", "remaining_m": None, "eta_s": None, "source": route["source"]}
    return {"status": "arrived" if trip["status"] == "arrived" else "ok",
            "remaining_m": latest["remaining_m"], "eta_s": latest["eta_s"],
            "speed_kmh": latest["speed_kmh"], "updated_at": latest["updated_at"],
            "source": route["source"]}


MEAN_FIELDS = ("hr", "spo2", "sbp", "dbp", "rr", "temp_c")
CONSCIOUSNESS_ORDER = {"A": 0, "C": 1, "V": 2, "P": 3, "U": 4}


def bucket_readings(rows, start, end, max_points):
    width = max((end - start).total_seconds() / max_points, 0.001)
    buckets = {}
    for row in rows:
        when = datetime.fromisoformat(row["ts"].replace("Z", "+00:00"))
        index = min(max_points - 1, max(0, int((when - start).total_seconds() / width)))
        buckets.setdefault(index, []).append(row)
    output = []
    for index, group in sorted(buckets.items()):
        item = {"ts": (start + timedelta(seconds=index * width)).isoformat(), "count": len(group)}
        for field in MEAN_FIELDS:
            values = [row[field] for row in group if row.get(field) is not None]
            item[field] = round(sum(values) / len(values), 2) if values else None
        scores = [row["news2"] for row in group if row.get("news2") is not None]
        item["news2"] = max(scores) if scores else None
        consciousness = [row["consciousness"] for row in group if row.get("consciousness") in CONSCIOUSNESS_ORDER]
        item["consciousness"] = max(consciousness, key=CONSCIOUSNESS_ORDER.get) if consciousness else None
        item["rhythm"] = next((row["rhythm"] for row in reversed(group) if row.get("rhythm") is not None), None)
        output.append(item)
    return output


@router.get("/ambulance/trips/{trip_id}/readings")
def trip_readings(trip_id: str, from_ts: datetime | None = Query(None, alias="from"),
                  to_ts: datetime | None = Query(None, alias="to"),
                  max_points: int = Query(300, ge=10, le=1000)):
    trip = db.trip_row(trip_id)
    end = to_ts or datetime.now(timezone.utc)
    if to_ts is None and trip["status"] in ("completed", "aborted"):
        last = db.one(db.history("readings", trip_id, "ts").order("ts", desc=True))
        if last:
            end = datetime.fromisoformat(last["ts"].replace("Z", "+00:00"))
    start = from_ts or end - timedelta(minutes=15)
    if end.tzinfo is None or start.tzinfo is None or start > end:
        raise HTTPException(422, "Use ordered timestamps with time zones")
    query = db.history("readings", trip_id).gte("ts", start.isoformat()).lte("ts", end.isoformat())
    rows = list(db.pages(query.order("ts").order("id")))
    return {"readings": bucket_readings(rows, start, end, max_points), "raw_count": len(rows),
            "from": start.isoformat(), "to": end.isoformat()}


@router.get("/ambulance/trips/{trip_id}/alerts")
def trip_alerts(trip_id: str):
    db.trip_row(trip_id)
    return {"alerts": list(db.pages(db.history("alerts", trip_id).order("id", desc=True)))}


@router.get("/ambulance/trips/{trip_id}/interventions")
def trip_interventions(trip_id: str):
    db.trip_row(trip_id)
    return {"interventions": list(db.pages(db.history("interventions", trip_id).order("id", desc=True)))}


@router.get("/ambulance/trips/{trip_id}/events")
def trip_events(trip_id: str, limit: int = Query(50, ge=1, le=200), before: int | None = None):
    db.trip_row(trip_id)
    query = db.history("events", trip_id).order("id", desc=True)
    if before is not None:
        query = query.lt("id", before)
    return {"events": db.execute(query.limit(limit), read=True)}


@router.get("/ambulance/trips/{trip_id}/summary")
def trip_summary(trip_id: str):
    trip = db.trip_row(trip_id)
    readings = list(db.pages(db.history("readings", trip_id).order("ts").order("id")))
    alerts = list(db.pages(db.history("alerts", trip_id).order("id")))
    interventions = list(db.pages(db.history("interventions", trip_id).order("id")))
    events = list(db.pages(db.history("events", trip_id).order("id")))
    unit = db.one(db.supabase.table("ambulances").select("call_sign").eq("id", trip["ambulance_id"]))
    route = db.one(db.history("routes", trip_id))
    actors = list({row.get("recorded_by") for row in interventions if row.get("recorded_by")})
    profiles = (list(db.pages(db.supabase.table("profiles").select("id,full_name").in_("id", actors)))
                if actors else [])
    names = {row["id"]: row.get("full_name") for row in profiles}
    return build_summary(trip, unit, route, readings, alerts, interventions, events, names,
                         datetime.now(timezone.utc))


@router.get("/ambulance/trips/{trip_id}/export.csv")
def trip_export(trip_id: str):
    trip = db.trip_row(trip_id)
    query = db.history("readings", trip_id).order("ts").order("id")
    has_data = db.one(db.history("readings", trip_id, "id").order("ts").order("id")) is not None
    filename = f"ambulance_{trip['code']}_{datetime.now(timezone.utc):%Y-%m-%d_%H-%M}.csv"
    return StreamingResponse(csv_lines(db.pages(query)), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"',
                                      "X-CSV-Has-Data": str(has_data).lower()})


@router.put("/ambulance/trips/{trip_id}/link")
def set_link(trip_id: str, body: LinkState, user=Depends(require_doctor)):
    trip = db.trip_row(trip_id)
    if trip["status"] != "active":
        raise HTTPException(409, "Trip must be active")
    row = db.change(trip, {"link_up": body.up})
    log_trip_event(trip_id, "link_toggled", user["id"], {"up": body.up})
    return {"trip": row}


@router.put("/ambulance/trips/{trip_id}/department")
def set_department(trip_id: str, body: Department, user=Depends(require_doctor)):
    trip = db.trip_row(trip_id)
    if trip["status"] in ("completed", "aborted"):
        raise HTTPException(409, "Trip is read-only")
    row = db.change(trip, {"department": body.department})
    log_trip_event(trip_id, "department_set", user["id"], {"department": body.department})
    return {"trip": row}


@router.post("/ambulance/trips/{trip_id}/interventions", status_code=201)
def add_intervention(trip_id: str, body: Intervention, user=Depends(require_doctor)):
    trip = db.trip_row(trip_id)
    if trip["status"] not in ("active", "paused", "arrived"):
        raise HTTPException(409, "Intervention unavailable for this trip")
    now = datetime.now(timezone.utc)
    item = db.execute(db.supabase.table("ambulance_interventions").insert({
        "trip_id": trip_id, "type": body.type, "detail": body.detail,
        "ts": now.isoformat(), "sim_t_s": sim_elapsed(trip, now),
        "recorded_by": user["id"], "on_behalf_of_crew": True,
    }))[0]
    log_trip_event(trip_id, "intervention_recorded", user["id"], {"type": body.type})
    return {"intervention": item}


TRIP_SELECT = "*,unit:ambulances(call_sign),latest:ambulance_latest(*)"


@router.get("/ambulance/trips")
def trips(status: Literal["open", "all"] = "open"):
    query = db.supabase.table("ambulance_trips").select(TRIP_SELECT)
    if status == "open":
        query = query.in_("status", OPEN)
    return {"trips": list(db.pages(query.order("created_at", desc=True).order("id")))}


@router.get("/ambulance/trips/{trip_id}")
def get_trip(trip_id: str):
    return {"trip": db.trip_row(trip_id, TRIP_SELECT)}


@router.patch("/ambulance/trips/{trip_id}/sim")
def simulation(trip_id: str, body: Simulation, user=Depends(require_doctor)):
    trip = db.trip_row(trip_id)
    if trip["status"] not in ("pending", "paused"):
        raise HTTPException(409, "Pause before changing the simulation")
    fields = body.model_dump(exclude_none=True)
    if not fields:
        raise HTTPException(422, "Choose a scenario or speed")
    row = db.change(trip, fields)
    log_trip_event(trip_id, "scenario_changed", user["id"], fields)
    return {"trip": row}


def transition(trip, action, actor, now):
    if action == "abort":
        target = "aborted"
    else:
        expected, target = ACTIONS[action]
        if trip["status"] != expected:
            raise HTTPException(409, "Action unavailable for this trip")
    if not can_transition(trip["status"], target):
        raise HTTPException(409, "Action unavailable for this trip")
    row = db.change(trip, transition_fields(trip, target, now))
    log_trip_event(trip["id"], "resumed" if action == "resume" else target if target != "active" else "started", actor)
    return row


def action_handler(action):
    def apply(trip_id: str, user=Depends(require_doctor)):
        trip = db.trip_row(trip_id)
        return {"trip": transition(trip, action, user["id"], datetime.now(timezone.utc))}
    return apply


for action in (*ACTIONS, "abort"):
    router.add_api_route("/ambulance/trips/{trip_id}/" + action, action_handler(action),
                         methods=["POST"], name="ambulance_" + action)


@router.post("/ambulance/trips/{trip_id}/reset")
def reset(trip_id: str, user=Depends(require_doctor)):
    trip = db.trip_row(trip_id)
    if trip["status"] not in RESETTABLE:
        raise HTTPException(409, "Cannot reset this trip")
    new_id = db.execute(db.supabase.rpc("reset_ambulance_trip", {"p_trip": trip_id, "p_actor": user["id"]}))
    log_trip_event(trip_id, "reset", user["id"], {"new_trip_id": new_id})
    log_trip_event(new_id, "trip_created", user["id"])
    return {"trip": db.trip_row(new_id)}
