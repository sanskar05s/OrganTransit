import asyncio
import logging
import time
from threading import Lock
import httpx
from fastapi import Depends, Header, HTTPException, status
from postgrest import APIError as PostgrestAPIError

from supabase_client import supabase

logger = logging.getLogger(__name__)
_auth_lookup_lock = Lock()


def _read_with_retry(operation):
    """Retry an idempotent Supabase read after a dropped connection."""
    for attempt in range(3):
        try:
            return operation()
        except httpx.TransportError:
            if attempt == 2:
                raise
            time.sleep(0.1 * (attempt + 1))


def _profile_role(user_id: str) -> str:
    profile = _read_with_retry(lambda: supabase.table("profiles").select("role")
                               .eq("id", user_id).execute())
    return profile.data[0]["role"] if profile.data else "patient_family"


def _get_auth_user(token: str):
    # The shared synchronous Supabase auth client uses one HTTP/2 pool. Keep
    # concurrent dashboard requests from corrupting its shared stream state.
    with _auth_lookup_lock:
        return _read_with_retry(lambda: supabase.auth.get_user(token))


async def get_current_user(authorization: str | None = Header(default=None)) -> dict:
    """
    Verifies the Supabase JWT the frontend sends (as `Authorization:
    Bearer <token>`) and returns {"id": ..., "role": ...} for the
    calling user. Raises 401 if the token is missing or invalid.
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing bearer token")
    token = authorization.removeprefix("Bearer ").strip()

    try:
        user_resp = await asyncio.to_thread(_get_auth_user, token)
    except Exception as exc:
        if getattr(exc, "status_code", None) in {400, 401, 403}:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid or expired token") from None
        logger.warning("Supabase auth lookup failed (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="authentication service temporarily unavailable",
        ) from None

    user = getattr(user_resp, "user", None)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid or expired token")

    try:
        role = await asyncio.to_thread(_profile_role, user.id)
    except (httpx.TransportError, PostgrestAPIError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="profile service temporarily unavailable",
        ) from None

    email_confirmed = getattr(user, "email_confirmed_at", None) or getattr(user, "confirmed_at", None)
    return {
        "id": user.id,
        "role": role,
        "email": getattr(user, "email", None),
        "email_verified": bool(email_confirmed),
    }


async def require_doctor(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != "doctor":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="doctor role required")
    return user


async def require_doctor_for_transport(transport_id: str, user: dict) -> None:
    """
    Confirms `user` is the doctor who owns `transport_id`. Call this
    explicitly in any route that lets a doctor control a transport —
    the service-role client does NOT enforce this for you the way
    RLS would for a normal user-scoped client.
    """
    if user.get("role") != "doctor":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="doctor role required")
    try:
        row = await asyncio.to_thread(
            _read_with_retry,
            lambda: supabase.table("transports").select("doctor_id").eq("id", transport_id).execute(),
        )
    except (httpx.TransportError, PostgrestAPIError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database temporarily unavailable",
        ) from None
    if not row.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="transport not found")
    if row.data[0]["doctor_id"] != user["id"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="not your transport")
