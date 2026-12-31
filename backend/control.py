import re
import asyncio

import httpx
from fastapi import APIRouter, Depends, HTTPException
from postgrest import APIError as PostgrestAPIError
from pydantic import BaseModel, Field, field_validator

from supabase_client import supabase
from deps import _read_with_retry, require_doctor, require_doctor_for_transport
from blynk import blynk_set
from events import MODE_CHANGED, SYSTEM_TOGGLED, log_event
from lifecycle import raise_lifecycle_conflict

router = APIRouter(prefix="/transports/{transport_id}", tags=["control"])

MODE_TO_BLYNK_VALUE = {"cold": 0, "perfusion": 1, "demo": 2}


def _get_secrets(transport_id: str):
    try:
        row = _read_with_retry(lambda: (
            supabase.table("transport_secrets")
            .select("blynk_auth_token, blynk_pin_map")
            .eq("transport_id", transport_id)
            .execute()
        ))
    except (httpx.TransportError, PostgrestAPIError):
        raise HTTPException(status_code=503, detail="database temporarily unavailable") from None
    return row.data[0] if row.data else None


class ModeBody(BaseModel):
    mode: str  # 'cold' | 'perfusion' | 'demo'


@router.post("/mode")
async def set_mode(transport_id: str, body: ModeBody, user: dict = Depends(require_doctor)):
    await require_doctor_for_transport(transport_id, user)
    transport = await asyncio.to_thread(lambda: supabase.table("transports").select("status, source_type, temp_mode").eq("id", transport_id).execute())
    if transport.data and transport.data[0]["status"] in {"completed", "aborted"}:
        raise HTTPException(status_code=409, detail="terminal transports are read-only")
    if body.mode not in MODE_TO_BLYNK_VALUE:
        raise HTTPException(status_code=400, detail="invalid mode")

    try:
        await asyncio.to_thread(lambda: supabase.table("transports").update({"temp_mode": body.mode}).eq("id", transport_id).execute())
    except Exception as exc:
        raise_lifecycle_conflict(exc)
        raise

    old_mode = (transport.data[0].get("temp_mode") or "cold") if transport.data else "cold"
    if old_mode != body.mode:
        await asyncio.to_thread(log_event, transport_id, MODE_CHANGED, user["id"], {"from": old_mode, "to": body.mode})

    if transport.data and transport.data[0].get("source_type", "blynk") == "simulated":
        return {"status": "ok", "temp_mode": body.mode, "device_synced": True}
    secrets = await asyncio.to_thread(_get_secrets, transport_id)
    device_synced = False
    if secrets and secrets.get("blynk_auth_token"):
        pins = secrets.get("blynk_pin_map") or {}
        device_synced = await blynk_set(secrets["blynk_auth_token"], pins.get("mode", "V9"), MODE_TO_BLYNK_VALUE[body.mode])

    return {"status": "ok", "temp_mode": body.mode, "device_synced": device_synced}


class SystemBody(BaseModel):
    active: bool


@router.post("/system")
async def set_system(transport_id: str, body: SystemBody, user: dict = Depends(require_doctor)):
    await require_doctor_for_transport(transport_id, user)

    transport = await asyncio.to_thread(lambda: supabase.table("transports").select("status, source_type, system_active").eq("id", transport_id).execute())
    if not transport.data:
        raise HTTPException(status_code=404, detail="transport not found")
    if transport.data[0]["status"] != "active":
        raise HTTPException(status_code=409, detail="system control requires an active transport")

    try:
        await asyncio.to_thread(lambda: supabase.table("transports").update({"system_active": body.active}).eq("id", transport_id).execute())
    except Exception as exc:
        raise_lifecycle_conflict(exc)
        raise

    if transport.data[0].get("system_active") != body.active:
        await asyncio.to_thread(log_event, transport_id, SYSTEM_TOGGLED, user["id"], {"on": body.active})

    if transport.data[0].get("source_type", "blynk") == "simulated":
        return {"status": "ok", "system_active": body.active, "device_synced": True}
    secrets = await asyncio.to_thread(_get_secrets, transport_id)
    device_synced = False
    if secrets and secrets.get("blynk_auth_token"):
        pins = secrets.get("blynk_pin_map") or {}
        device_synced = await blynk_set(secrets["blynk_auth_token"], pins.get("ctrl", "V8"), 1 if body.active else 0)

    return {"status": "ok", "system_active": body.active, "device_synced": device_synced}


class SecretsBody(BaseModel):
    blynk_auth_token: str = Field(min_length=1, max_length=128)
    blynk_pin_map: dict | None = None
    ors_api_key: str | None = Field(default=None, max_length=256)

    @field_validator("blynk_auth_token", mode="before")
    @classmethod
    def strip_blynk_token(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("blynk_pin_map")
    @classmethod
    def validate_pin_map(cls, value):
        allowed = {"temp", "hum", "ax", "ay", "az", "lat", "lng", "ldr", "ctrl", "mode", "tilt"}
        if value is not None:
            if not isinstance(value, dict):
                raise ValueError("blynk_pin_map must be an object")
            for key, pin in value.items():
                if key not in allowed:
                    raise ValueError(f"unsupported Blynk pin key: {key}")
                if not isinstance(pin, str) or re.fullmatch(r"V[0-9]{1,3}", pin) is None:
                    raise ValueError(f"invalid Blynk pin for {key}")
        return value


@router.post("/secrets")
async def set_secrets(transport_id: str, body: SecretsBody, user: dict = Depends(require_doctor)):
    """Doctor sets the Blynk token here instead of the old Settings modal
    writing it to localStorage. It lands in transport_secrets, which no
    browser-facing client can ever read."""
    await require_doctor_for_transport(transport_id, user)
    transport = await asyncio.to_thread(lambda: supabase.table("transports").select("status, source_type").eq("id", transport_id).execute())
    if not transport.data:
        raise HTTPException(status_code=404, detail="transport not found")
    if transport.data[0]["status"] != "pending":
        raise HTTPException(status_code=409, detail="secrets can only be changed before the transport starts")
    if transport.data[0].get("source_type", "blynk") == "simulated":
        raise HTTPException(status_code=409, detail="secrets are not used by simulated transports")
    fields_set = body.model_fields_set if hasattr(body, "model_fields_set") else body.__fields_set__
    payload = {"transport_id": transport_id, "blynk_auth_token": body.blynk_auth_token}
    if "blynk_pin_map" in fields_set:
        payload["blynk_pin_map"] = body.blynk_pin_map
    if "ors_api_key" in fields_set:
        payload["ors_api_key"] = body.ors_api_key
    existing = await asyncio.to_thread(lambda: supabase.table("transport_secrets").select("transport_id").eq(
        "transport_id", transport_id
    ).execute())
    if existing.data:
        await asyncio.to_thread(lambda: supabase.table("transport_secrets").update(payload).eq("transport_id", transport_id).execute())
    else:
        await asyncio.to_thread(lambda: supabase.table("transport_secrets").insert(payload).execute())
    return {"status": "ok", "has_blynk_token": bool(body.blynk_auth_token)}


@router.get("/secrets/status")
async def secrets_status(transport_id: str, user: dict = Depends(require_doctor)):
    await require_doctor_for_transport(transport_id, user)
    secrets = await asyncio.to_thread(_get_secrets, transport_id)
    return {"has_blynk_token": bool((secrets or {}).get("blynk_auth_token"))}
