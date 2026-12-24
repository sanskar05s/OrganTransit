from datetime import datetime, timezone
import asyncio
import logging
import secrets
import string

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from blynk import blynk_set
from deps import get_current_user, require_doctor, require_doctor_for_transport
from lifecycle import can_transition, raise_lifecycle_conflict
from supabase_client import supabase

router = APIRouter(tags=["transports"])
logger = logging.getLogger(__name__)


class CreateTransportBody(BaseModel):
    source: str = "blynk"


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
async def create_transport(body: CreateTransportBody = CreateTransportBody(), user: dict = Depends(require_doctor)):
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
                     "source_type": body.source}
                ).execute())
            except Exception as exc:
                if getattr(exc, "code", None) == "23505":
                    continue
                raise
            if created.data:
                return {"transport": created.data[0], "source_type": body.source}
    raise HTTPException(status_code=409, detail="could not allocate a transport code")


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
    synced = await _sync_system(secret_row, 1)
    return {"transport": updated, "device_synced": synced}


async def _end_transport(transport_id: str, target: str, allowed_old: set[str]):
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
    return await _end_transport(transport_id, "completed", {"active"})


@router.post("/transports/{transport_id}/abort")
async def abort_transport(transport_id: str, user: dict = Depends(require_doctor)):
    await require_doctor_for_transport(transport_id, user)
    return await _end_transport(transport_id, "aborted", {"pending", "active"})
