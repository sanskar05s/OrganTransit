import asyncio
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import logging
import re
import secrets
import string
import time

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator

from deps import _read_with_retry, get_current_user, require_doctor_for_transport
from events import SHARE_CODE_CREATED, SHARE_CODE_REVOKED, VIEWER_JOINED, VIEWER_REMOVED, log_event
from supabase_client import supabase

router = APIRouter(prefix="/transports", tags=["sharing"])
logger = logging.getLogger(__name__)
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789"
MAX_FAMILY_VIEWERS = 2
CODE_TTL_HOURS = 24
_join_attempts: dict[str, deque[float]] = defaultdict(deque)
# This in-memory limit is per API process; multiple API instances need a shared store.


class ShareCodeBody(BaseModel):
    allowed_emails: list[str] = Field(min_length=2, max_length=2)

    @field_validator("allowed_emails")
    @classmethod
    def validate_emails(cls, values):
        normalized = [value.strip().lower() for value in values]
        if any(not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value) for value in normalized):
            raise ValueError("enter two valid email addresses")
        if len(set(normalized)) != 2:
            raise ValueError("the two email addresses must be different")
        return normalized


class JoinBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=32)


def _join_rate_limit(user_id: str):
    now = time.monotonic()
    attempts = _join_attempts[user_id]
    while attempts and now - attempts[0] >= 3600:
        attempts.popleft()
    recent = sum(now - attempt < 60 for attempt in attempts)
    if recent >= 5 or len(attempts) >= 20:
        raise HTTPException(status_code=429, detail="too many attempts; try again later")
    attempts.append(now)


async def _owned_transport(transport_id: str, user: dict):
    try:
        await require_doctor_for_transport(transport_id, user)
    except HTTPException as exc:
        if exc.status_code in {403, 404}:
            raise HTTPException(status_code=404, detail="transport not found") from None
        raise
    try:
        result = await asyncio.to_thread(
            _read_with_retry,
            lambda: supabase.table("transports").select("*").eq("id", transport_id).execute(),
        )
    except httpx.TransportError:
        raise HTTPException(status_code=503, detail="database temporarily unavailable") from None
    if not result.data:
        raise HTTPException(status_code=404, detail="transport not found")
    return result.data[0]


def _create_code(transport_id: str, user_id: str, emails: list[str]):
    expires_at = datetime.now(timezone.utc) + timedelta(hours=CODE_TTL_HOURS)
    for _ in range(5):
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
        try:
            result = supabase.table("transport_share_codes").insert({
                "code": code,
                "transport_id": transport_id,
                "created_by": user_id,
                "expires_at": expires_at.isoformat(),
                "max_uses": 2,
                "use_count": 0,
                "allowed_emails": emails,
            }).execute()
            return result.data[0] if result.data else {
                "code": code, "transport_id": transport_id, "created_by": user_id,
                "expires_at": expires_at.isoformat(), "max_uses": 2, "use_count": 0,
            }
        except Exception as exc:
            if getattr(exc, "code", None) != "23505" and "duplicate key" not in str(exc).lower():
                raise
    raise HTTPException(status_code=503, detail="could not generate a share code; retry")


@router.post("/join")
async def join_transport(body: JoinBody, user: dict = Depends(get_current_user)):
    if user.get("role") != "patient_family":
        raise HTTPException(status_code=403, detail="family account required")
    email = user.get("email")
    if not user.get("email_verified") or not email:
        raise HTTPException(status_code=400, detail="Invalid or expired code")
    _join_rate_limit(user["id"])
    code = re.sub(r"\s+", "", body.code).upper()
    try:
        result = await asyncio.to_thread(
            lambda: supabase.rpc("redeem_share_code", {
                "p_code": code,
                "p_profile": user["id"],
                "p_email": email.strip().lower(),
            }).execute()
        )
        transport_id = result.data[0] if isinstance(result.data, list) else result.data
        if not transport_id:
            raise ValueError("invalid redemption")
    except Exception as exc:
        db_message = getattr(exc, "message", None)
        if db_message is None:
            db_message = str(exc)
        if db_message == "invalid code":
            raise HTTPException(status_code=400, detail="Invalid or expired code") from None
        error_code = getattr(exc, "code", None) or "unknown"
        logger.error("Share-code redemption failed (error_code=%s)", error_code)
        raise HTTPException(status_code=500, detail="Could not redeem code") from None
    await asyncio.to_thread(log_event, str(transport_id), VIEWER_JOINED, user["id"])
    return {"transport_id": str(transport_id)}


def _mine(user: dict):
    columns = "id,transport_code,status,source_type,created_at,organ_type,origin_name,destination_name,case_ref,notes,sensor_health"
    if user.get("role") == "doctor":
        result = supabase.table("transports").select(columns).eq("doctor_id", user["id"]).order("created_at", desc=True).execute()
        return result.data or []
    viewers = supabase.table("transport_viewers").select("transport_id").eq("profile_id", user["id"]).execute()
    transport_ids = [row["transport_id"] for row in (viewers.data or [])]
    if not transport_ids:
        return []
    result = supabase.table("transports").select(columns).in_("id", transport_ids).execute()
    return sorted(result.data or [], key=lambda row: row.get("created_at") or "", reverse=True)


@router.get("/mine")
async def my_transports(user: dict = Depends(get_current_user)):
    rows = await asyncio.to_thread(_mine, user)
    return {"transports": rows}


@router.post("/{transport_id}/share-codes", status_code=status.HTTP_201_CREATED)
async def create_share_code(transport_id: str, body: ShareCodeBody, user: dict = Depends(get_current_user)):
    transport = await _owned_transport(transport_id, user)
    if transport.get("status") in {"completed", "aborted"}:
        raise HTTPException(status_code=409, detail="sharing is closed for ended transports")
    try:
        created = await asyncio.to_thread(_create_code, transport_id, user["id"], body.allowed_emails)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="could not create share code") from None
    await asyncio.to_thread(log_event, transport_id, SHARE_CODE_CREATED, user["id"])
    return {
        "id": created.get("id"),
        "code": created["code"],
        "expires_at": created["expires_at"],
        "max_uses": 2,
    }


def _code_status(row: dict, now: datetime):
    if row.get("revoked_at"):
        return "revoked"
    try:
        expires = datetime.fromisoformat(row["expires_at"].replace("Z", "+00:00"))
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if expires <= now:
            return "expired"
    except (KeyError, TypeError, ValueError):
        return "expired"
    if row.get("use_count", 0) >= row.get("max_uses", 2):
        return "used_up"
    return "active"


@router.get("/{transport_id}/share-codes")
async def list_share_codes(transport_id: str, user: dict = Depends(get_current_user)):
    await _owned_transport(transport_id, user)
    try:
        result = await asyncio.to_thread(
            _read_with_retry,
            lambda: supabase.table("transport_share_codes")
            .select("id,code,expires_at,max_uses,use_count,revoked_at,created_at")
            .eq("transport_id", transport_id).order("created_at", desc=True).execute(),
        )
    except httpx.TransportError:
        raise HTTPException(status_code=503, detail="database temporarily unavailable") from None
    now = datetime.now(timezone.utc)
    codes = [{**row, "status": _code_status(row, now)} for row in (result.data or [])]
    return {"codes": codes}


@router.delete("/{transport_id}/share-codes/{share_code_id}")
async def revoke_share_code(transport_id: str, share_code_id: str, user: dict = Depends(get_current_user)):
    await _owned_transport(transport_id, user)
    result = await asyncio.to_thread(
        lambda: supabase.table("transport_share_codes").update({
            "revoked_at": datetime.now(timezone.utc).isoformat(),
        }).eq("transport_id", transport_id).eq("id", share_code_id).execute()
    )
    if not result.data:
        raise HTTPException(status_code=404, detail="share code not found")
    await asyncio.to_thread(log_event, transport_id, SHARE_CODE_REVOKED, user["id"])
    return {"revoked": True}


def _viewers(transport_id: str):
    try:
        viewers = _read_with_retry(lambda: supabase.table("transport_viewers")
                                   .select("profile_id,joined_at").eq("transport_id", transport_id).execute())
    except httpx.TransportError:
        raise HTTPException(status_code=503, detail="database temporarily unavailable") from None
    result = []
    for viewer in viewers.data or []:
        try:
            profile = _read_with_retry(lambda: supabase.table("profiles").select("full_name")
                                       .eq("id", viewer["profile_id"]).execute())
        except httpx.TransportError:
            raise HTTPException(status_code=503, detail="database temporarily unavailable") from None
        result.append({
            "profile_id": viewer["profile_id"],
            "full_name": profile.data[0].get("full_name") if profile.data else None,
            "joined_at": viewer.get("joined_at"),
        })
    return result


@router.get("/{transport_id}/viewers")
async def list_viewers(transport_id: str, user: dict = Depends(get_current_user)):
    await _owned_transport(transport_id, user)
    return {"viewers": await asyncio.to_thread(_viewers, transport_id)}


def _remove_viewer(transport_id: str, profile_id: str):
    result = supabase.table("transport_viewers").delete().eq("transport_id", transport_id).eq("profile_id", profile_id).execute()
    if not result.data:
        return False
    supabase.table("transport_share_codes").update({
        "revoked_at": datetime.now(timezone.utc).isoformat(),
    }).eq("transport_id", transport_id).is_("revoked_at", "null").execute()
    return True


@router.delete("/{transport_id}/viewers/{profile_id}")
async def remove_viewer(transport_id: str, profile_id: str, user: dict = Depends(get_current_user)):
    await _owned_transport(transport_id, user)
    removed = await asyncio.to_thread(_remove_viewer, transport_id, profile_id)
    if not removed:
        raise HTTPException(status_code=404, detail="viewer not found")
    await asyncio.to_thread(log_event, transport_id, VIEWER_REMOVED, user["id"])
    return {"removed": True}
