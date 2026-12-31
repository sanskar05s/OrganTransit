"""Synchronous queries for doctor routes and the leased worker."""
from uuid import UUID

import httpx
from fastapi import HTTPException
from postgrest import APIError

from deps import _read_with_retry
from supabase_client import supabase


def execute(query, *, read=False):
    try:
        return (_read_with_retry(query.execute) if read else query.execute()).data
    except APIError as exc:
        if exc.code in {"23505", "23503", "P0001"}:
            raise HTTPException(409, "Trip conflict. Refresh and retry.") from None
        if exc.code == "22P02":
            raise HTTPException(404, "Unknown resource") from None
    except httpx.TransportError:
        pass
    raise HTTPException(503, "Database temporarily unavailable")


def pages(query):
    offset = 0
    while True:
        rows = execute(query.range(offset, offset + 999), read=True)
        yield from rows
        if len(rows) < 1000:
            return
        offset += len(rows)


def history(name, trip_id, columns="*"):
    return supabase.table("ambulance_" + name).select(columns).eq("trip_id", trip_id)


def one(query):
    rows = execute(query.limit(1), read=True)
    return rows[0] if rows else None


def trip_row(trip_id, columns="*"):
    try:
        UUID(str(trip_id))
    except ValueError:
        raise HTTPException(404, "Trip not found") from None
    row = one(supabase.table("ambulance_trips").select(columns).eq("id", trip_id))
    if not row:
        raise HTTPException(404, "Trip not found")
    return row


def change(trip, fields):
    rows = execute(supabase.table("ambulance_trips").update(fields).eq("id", trip["id"])
                   .eq("status", trip["status"]).eq("revision", trip["revision"]))
    if not rows:
        raise HTTPException(409, "Trip changed. Refresh and retry.")
    return rows[0]
