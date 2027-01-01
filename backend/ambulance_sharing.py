"""Doctor-managed links and a limited read-only family view of synthetic trips."""
from datetime import datetime, timedelta, timezone
from uuid import UUID
import logging
import re
import secrets

import httpx
from fastapi import APIRouter, Depends, HTTPException
from postgrest import APIError
from pydantic import BaseModel, ConfigDict, Field

import ambulance_db as db
from ambulance import bucket_readings
from deps import get_current_user, require_doctor
from sharing import CODE_ALPHABET, ShareCodeBody, _join_rate_limit

router = APIRouter(tags=["ambulance sharing"])
logger = logging.getLogger(__name__)
FAMILY_EVENTS = {"trip_created", "started", "paused", "resumed", "arrived", "completed",
                 "alert_opened", "alert_escalated", "alert_resolved", "comm_lost", "comm_restored"}


class JoinBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=32)


def _doctor_trip(trip_id, user):
    if user["role"] != "doctor":
        raise HTTPException(403, "doctor role required")
    return db.trip_row(trip_id)


def _family_trip(trip_id, user):
    if user["role"] != "patient_family" or not user.get("email_verified"):
        raise HTTPException(403, "family account required")
    viewer = db.one(db.supabase.table("ambulance_viewers").select("trip_id")
                    .eq("trip_id", trip_id).eq("profile_id", user["id"]))
    if not viewer:
        raise HTTPException(404, "Trip not found")
    trip = db.trip_row(trip_id)
    if trip["status"] == "aborted":
        raise HTTPException(404, "Trip not found")
    if trip["status"] == "completed":
        ended = trip.get("ended_at")
        if not ended or datetime.fromisoformat(ended.replace("Z", "+00:00")) + timedelta(hours=4) <= datetime.now(timezone.utc):
            raise HTTPException(404, "Trip not found")
    return trip


def _public_trip(trip):
    return {key: trip.get(key) for key in ("id", "code", "status", "patient_label", "age_years",
            "complaint", "department", "created_at", "started_at", "ended_at")}


@router.post("/ambulance/family/join")
def join(body: JoinBody, user=Depends(get_current_user)):
    if user["role"] != "patient_family" or not user.get("email_verified") or not user.get("email"):
        raise HTTPException(403, "verified family account required")
    _join_rate_limit(user["id"])
    code = re.sub(r"\s+", "", body.code).upper()
    try:
        result = db.supabase.rpc("redeem_ambulance_share_code", {
            "p_code": code, "p_profile": user["id"], "p_email": user["email"].strip().lower(),
        }).execute()
    except APIError as exc:
        if exc.message == "invalid code":
            raise HTTPException(400, "Invalid or expired code") from None
        logger.error("Ambulance code redemption failed (%s)", exc.code)
        raise HTTPException(503, "Could not redeem code") from None
    except httpx.TransportError:
        raise HTTPException(503, "Database temporarily unavailable") from None
    trip_id = result.data[0] if isinstance(result.data, list) else result.data
    return {"trip_id": str(trip_id)}


@router.get("/ambulance/family/trips")
def family_trips(user=Depends(get_current_user)):
    if user["role"] != "patient_family" or not user.get("email_verified"):
        raise HTTPException(403, "family account required")
    viewers = list(db.pages(db.supabase.table("ambulance_viewers").select("trip_id")
                            .eq("profile_id", user["id"])))
    result = []
    for viewer in viewers:
        try:
            result.append(_public_trip(_family_trip(viewer["trip_id"], user)))
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
    return {"trips": sorted(result, key=lambda trip: trip.get("created_at") or "", reverse=True)}


@router.get("/ambulance/family/trips/{trip_id}")
def family_detail(trip_id: UUID, user=Depends(get_current_user)):
    tid = str(trip_id)
    trip = _family_trip(tid, user)
    latest = db.one(db.history("latest", tid))
    route = db.one(db.history("routes", tid))
    end = datetime.now(timezone.utc)
    if trip["status"] == "completed":
        last = db.one(db.history("readings", tid, "ts").order("ts", desc=True))
        if last:
            end = datetime.fromisoformat(last["ts"].replace("Z", "+00:00"))
    start = end - timedelta(minutes=15)
    readings = list(db.pages(db.history("readings", tid).gte("ts", start.isoformat())
                            .lte("ts", end.isoformat()).order("ts").order("id")))
    alerts = list(db.pages(db.history("alerts", tid).order("id", desc=True)))
    events = list(db.pages(db.history("events", tid).order("id", desc=True).limit(50)))
    return {
        "trip": _public_trip(trip),
        "latest": {key: latest.get(key) for key in ("updated_at", "hr", "spo2", "sbp", "dbp", "rr",
                   "temp_c", "consciousness", "on_oxygen", "news2", "level", "lat", "lng",
                   "speed_kmh", "remaining_m", "eta_s")} if latest else None,
        "route": {key: route.get(key) for key in ("geometry", "distance_m", "duration_s", "source",
                  "origin_lat", "origin_lng", "dest_lat", "dest_lng")} if route else None,
        "readings": bucket_readings(readings, start, end, 300),
        "alerts": [{key: row.get(key) for key in ("id", "ts", "message", "severity", "resolved")}
                   for row in alerts],
        "events": [{"id": row["id"], "ts": row["ts"], "type": row["type"]}
                   for row in events if row["type"] in FAMILY_EVENTS],
    }


@router.post("/ambulance/trips/{trip_id}/share-codes", status_code=201)
def create_code(trip_id: UUID, body: ShareCodeBody, user=Depends(require_doctor)):
    trip = _doctor_trip(str(trip_id), user)
    if trip["status"] in ("completed", "aborted"):
        raise HTTPException(409, "Sharing is closed for ended trips")
    for _ in range(5):
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
        try:
            row = db.execute(db.supabase.table("ambulance_share_codes").insert({
                "code": code, "trip_id": str(trip_id), "created_by": user["id"],
                "expires_at": (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat(),
                "allowed_emails": body.allowed_emails, "max_uses": 2,
            }))[0]
            return {key: row.get(key) for key in ("id", "code", "expires_at", "max_uses")}
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
    raise HTTPException(503, "Could not create share code")


@router.get("/ambulance/trips/{trip_id}/share-codes")
def codes(trip_id: UUID, user=Depends(require_doctor)):
    _doctor_trip(str(trip_id), user)
    rows = list(db.pages(db.supabase.table("ambulance_share_codes")
                         .select("id,code,expires_at,max_uses,use_count,revoked_at")
                         .eq("trip_id", str(trip_id)).order("created_at", desc=True)))
    return {"codes": rows}


@router.delete("/ambulance/trips/{trip_id}/share-codes/{code_id}")
def revoke_code(trip_id: UUID, code_id: UUID, user=Depends(require_doctor)):
    _doctor_trip(str(trip_id), user)
    rows = db.execute(db.supabase.table("ambulance_share_codes")
                      .update({"revoked_at": datetime.now(timezone.utc).isoformat()})
                      .eq("trip_id", str(trip_id)).eq("id", str(code_id)))
    if not rows:
        raise HTTPException(404, "Share code not found")
    return {"revoked": True}


@router.get("/ambulance/trips/{trip_id}/viewers")
def viewers(trip_id: UUID, user=Depends(require_doctor)):
    _doctor_trip(str(trip_id), user)
    rows = list(db.pages(db.supabase.table("ambulance_viewers").select("profile_id,joined_at")
                         .eq("trip_id", str(trip_id))))
    return {"viewers": rows}


@router.delete("/ambulance/trips/{trip_id}/viewers/{profile_id}")
def remove_viewer(trip_id: UUID, profile_id: UUID, user=Depends(require_doctor)):
    _doctor_trip(str(trip_id), user)
    rows = db.execute(db.supabase.table("ambulance_viewers").delete()
                      .eq("trip_id", str(trip_id)).eq("profile_id", str(profile_id)))
    if not rows:
        raise HTTPException(404, "Viewer not found")
    db.execute(db.supabase.table("ambulance_share_codes")
               .update({"revoked_at": datetime.now(timezone.utc).isoformat()})
               .eq("trip_id", str(trip_id)).is_("revoked_at", "null"))
    return {"removed": True}
