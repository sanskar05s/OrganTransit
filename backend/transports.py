from datetime import datetime, timezone
import asyncio
import logging
import secrets
import string
import unicodedata

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator

from blynk import blynk_set
from deps import get_current_user, require_doctor, require_doctor_for_transport
from events import ABORTED, COMPLETED, CREATED, DETAILS_UPDATED, STARTED, log_event
from lifecycle import can_transition, raise_lifecycle_conflict
from supabase_client import supabase

router = APIRouter(tags=["transports"])
logger = logging.getLogger(__name__)


ORGAN_TYPES = ("kidney", "liver", "heart", "lung", "pancreas", "intestine", "cornea", "other")


def _clean_detail(value, field_name: str):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be text")
    if any(unicodedata.category(char) == "Cc" for char in value):
        raise ValueError(f"{field_name} cannot contain control characters")
    cleaned = " ".join(value.split())
    if field_name == "organ_type":
        cleaned = cleaned.lower()
        if cleaned not in ORGAN_TYPES:
            raise ValueError("organ_type must be a supported organ type")
    elif field_name == "origin_name" and len(cleaned) > 120:
        raise ValueError("origin_name must be at most 120 characters")
    elif field_name == "destination_name" and len(cleaned) > 120:
        raise ValueError("destination_name must be at most 120 characters")
    elif field_name == "case_ref" and len(cleaned) > 60:
        raise ValueError("case_ref must be at most 60 characters")
    elif field_name == "notes" and len(cleaned) > 500:
        raise ValueError("notes must be at most 500 characters")
    if field_name in {"organ_type", "destination_name"} and not cleaned:
        raise ValueError(f"{field_name} is required")
    return cleaned or None


class TransportDetails(BaseModel):
    organ_type: str | None = None
    origin_name: str | None = Field(default=None, max_length=120)
    destination_name: str | None = Field(default=None, max_length=120)
    case_ref: str | None = Field(default=None, max_length=60)
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("organ_type", "origin_name", "destination_name", "case_ref", "notes", mode="before")
    @classmethod
    def normalize_fields(cls, value, info):
        return _clean_detail(value, info.field_name)


class CreateTransportBody(TransportDetails):
    source: str = "blynk"
    organ_type: str
    destination_name: str


def _transport(transport_id: str):
    result = supabase.table("transports").select("*").eq("id", transport_id).execute()
    return result.data[0] if result.data else None


def _secrets(transport_id: str):
    result = supabase.table("transport_secrets").select("blynk_auth_token, blynk_pin_map").eq(
        "transport_id", transport_id
    ).execute()
    return result.data[0] if result.data else None


async def _sync_system(secret_row, value: int) -> bool:
    if not secret_row or not secret_row.get("blynk_auth_token"):
        return False
    pins = secret_row.get("blynk_pin_map") or {}
    return await blynk_set(secret_row["blynk_auth_token"], pins.get("ctrl", "V8"), value)


def _resolve_alerts(transport_id: str):
    supabase.table("alerts").update(
        {"resolved": True, "resolved_at": datetime.now(timezone.utc).isoformat()}
    ).eq("transport_id", transport_id).eq("resolved", False).execute()


def _set_status(transport_id: str, fields: dict, expected_status: str):
    try:
        result = (
            supabase.table("transports")
            .update(fields)
            .eq("id", transport_id)
            .eq("status", expected_status)
            .execute()
        )
    except Exception as exc:
        raise_lifecycle_conflict(exc)
        raise
    if not result.data:
        raise HTTPException(status_code=409, detail="transport changed state; refresh and retry")
    return result.data[0]


@router.post("/transports", status_code=status.HTTP_201_CREATED)
async def create_transport(body: CreateTransportBody, user: dict = Depends(require_doctor)):
    if body.source not in {"blynk", "simulated"}:
        raise HTTPException(status_code=422, detail="source must be blynk or simulated")
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    alphabet = string.ascii_uppercase + string.digits
    for _ in range(8):
        code = f"OT-{today}-" + "".join(secrets.choice(alphabet) for _ in range(4))
        duplicate = await asyncio.to_thread(lambda: supabase.table("transports").select("id").eq("transport_code", code).execute())
        if not duplicate.data:
            try:
                created = await asyncio.to_thread(lambda: supabase.table("transports").insert(
                    {"doctor_id": user["id"], "status": "pending", "transport_code": code,
                     "source_type": body.source, **body.model_dump(exclude={"source"})}
                ).execute())
            except Exception as exc:
                if getattr(exc, "code", None) == "23505":
                    continue
                raise
            if created.data:
                await asyncio.to_thread(log_event, created.data[0]["id"], CREATED, user["id"])
                return {"transport": created.data[0], "source_type": body.source}
    raise HTTPException(status_code=409, detail="could not allocate a transport code")


@router.patch("/transports/{transport_id}/details")
async def update_transport_details(
    transport_id: str,
    body: TransportDetails,
    user: dict = Depends(require_doctor),
):
    try:
        await require_doctor_for_transport(transport_id, user)
    except HTTPException as exc:
        if exc.status_code == 403:
            raise HTTPException(status_code=404, detail="transport not found") from None
        raise
    row = await asyncio.to_thread(_transport, transport_id)
    if not row:
        raise HTTPException(status_code=404, detail="transport not found")
    if row.get("status") in {"completed", "aborted"}:
        raise HTTPException(status_code=409, detail="terminal transports are read-only")
    fields = body.model_dump(exclude_unset=True)
    if not fields:
        raise HTTPException(status_code=422, detail="at least one transport detail is required")
    if "organ_type" in fields and fields["organ_type"] is None:
        raise HTTPException(status_code=422, detail="organ_type is required")
    if "destination_name" in fields and fields["destination_name"] is None:
        raise HTTPException(status_code=422, detail="destination_name is required")
    try:
        result = await asyncio.to_thread(
            lambda: supabase.table("transports").update(fields).eq("id", transport_id).execute()
        )
    except Exception as exc:
        raise_lifecycle_conflict(exc)
        raise
    if not result.data:
        raise HTTPException(status_code=409, detail="transport changed state; refresh and retry")
    await asyncio.to_thread(log_event, transport_id, DETAILS_UPDATED, user["id"], {"fields": sorted(fields)})
    return {"transport": result.data[0]}


@router.post("/transports/{transport_id}/start")
async def start_transport(transport_id: str, user: dict = Depends(require_doctor)):
    await require_doctor_for_transport(transport_id, user)
    row = await asyncio.to_thread(_transport, transport_id)
    if not row:
        raise HTTPException(status_code=404, detail="transport not found")
    if not can_transition(row["status"], "active"):
        raise HTTPException(status_code=409, detail="illegal transport transition")
    if row.get("source_type", "blynk") == "simulated":
        updated = await asyncio.to_thread(_set_status, transport_id, {"status": "active", "system_active": True}, "pending")
        await asyncio.to_thread(log_event, transport_id, STARTED, user["id"])
        return {"transport": updated, "device_synced": True, "source_type": "simulated"}
    secret_row = await asyncio.to_thread(_secrets, transport_id)
    token = (secret_row or {}).get("blynk_auth_token")
    if not token:
        raise HTTPException(status_code=422, detail="Blynk token is required")

    active_rows = (await asyncio.to_thread(lambda: supabase.table("transports").select("id").eq("status", "active").execute())).data or []
    for active in active_rows:
        if active["id"] == transport_id:
            continue
        active_secret = await asyncio.to_thread(_secrets, active["id"])
        if (active_secret or {}).get("blynk_auth_token") == token:
            raise HTTPException(status_code=409, detail="another active transport uses this Blynk token")

    updated = await asyncio.to_thread(_set_status, transport_id, {"status": "active", "system_active": True}, "pending")
    await asyncio.to_thread(log_event, transport_id, STARTED, user["id"])
    synced = await _sync_system(secret_row, 1)
    return {"transport": updated, "device_synced": synced}


async def _end_transport(transport_id: str, target: str, allowed_old: set[str], actor_id: str | None = None):
    row = await asyncio.to_thread(_transport, transport_id)
    if not row:
        raise HTTPException(status_code=404, detail="transport not found")
    if row["status"] not in allowed_old or not can_transition(row["status"], target):
        raise HTTPException(status_code=409, detail="illegal transport transition")
    secret_row = await asyncio.to_thread(_secrets, transport_id) if row.get("source_type", "blynk") == "blynk" else None
    updated = await asyncio.to_thread(_set_status, transport_id, {
        "status": target,
        "system_active": False,
        "ended_reason": target,
    }, row["status"])
    await asyncio.to_thread(log_event, transport_id, COMPLETED if target == "completed" else ABORTED,
                            actor_id, {"reason": target})
    synced = True if row.get("source_type", "blynk") == "simulated" else await _sync_system(secret_row, 0)
    try:
        await asyncio.to_thread(_resolve_alerts, transport_id)
        alerts_resolved = True
    except Exception:
        logger.warning("Failed to resolve alerts for transport %s", transport_id)
        alerts_resolved = False
    return {"transport": updated, "device_synced": synced, "alerts_resolved": alerts_resolved}


@router.post("/transports/{transport_id}/complete")
async def complete_transport(transport_id: str, user: dict = Depends(require_doctor)):
    await require_doctor_for_transport(transport_id, user)
    return await _end_transport(transport_id, "completed", {"active"}, user["id"])


@router.post("/transports/{transport_id}/abort")
async def abort_transport(transport_id: str, user: dict = Depends(require_doctor)):
    await require_doctor_for_transport(transport_id, user)
    return await _end_transport(transport_id, "aborted", {"pending", "active"}, user["id"])
