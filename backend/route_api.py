"""Authenticated transport route and ETA endpoints."""
import asyncio
from datetime import datetime, timezone
import math

import httpx
from fastapi import APIRouter, Depends, HTTPException
from postgrest import APIError as PostgrestAPIError
from pydantic import BaseModel, Field, model_validator

from ai import _load_access
from config import settings
from deps import _read_with_retry, get_current_user, require_doctor_for_transport
from events import ROUTE_SET, log_event
from ors import get_route
from routing import calculate_eta, haversine_m
from supabase_client import supabase

router = APIRouter(prefix="/transports", tags=["routes"])


def _database_read(operation):
    try:
        return _read_with_retry(operation)
    except (httpx.TransportError, PostgrestAPIError):
        raise HTTPException(status_code=503, detail="database temporarily unavailable") from None


class RouteBody(BaseModel):
    origin_lat: float | None = Field(default=None, ge=-90, le=90)
    origin_lng: float | None = Field(default=None, ge=-180, le=180)
    dest_lat: float = Field(ge=-90, le=90)
    dest_lng: float = Field(ge=-180, le=180)
    dest_name: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def origin_pair(self):
        if (self.origin_lat is None) != (self.origin_lng is None):
            raise ValueError("origin_lat and origin_lng must be provided together")
        coordinates = (self.dest_lat, self.dest_lng, self.origin_lat, self.origin_lng)
        if any(value is not None and not math.isfinite(value) for value in coordinates):
            raise ValueError("coordinates must be finite numbers")
        return self


def _valid_gps(row: dict) -> bool:
    lat, lng = row.get("lat"), row.get("lng")
    return (isinstance(lat, (int, float)) and isinstance(lng, (int, float))
            and -90 <= lat <= 90 and -180 <= lng <= 180 and (lat != 0 or lng != 0))


def _transport_row(transport_id: str):
    result = _database_read(lambda: (supabase.table("transports").select("id,doctor_id,status,source_type")
                                     .eq("id", transport_id).execute()))
    return result.data[0] if result.data else None


def _read_route(transport_id: str):
    result = _database_read(lambda: (supabase.table("transport_routes").select("*")
                                     .eq("transport_id", transport_id).execute()))
    return result.data[0] if result.data else None


def _read_gps(transport_id: str, limit: int = 100):
    result = _database_read(lambda: (supabase.table("sensor_readings").select("ts,lat,lng")
                                     .eq("transport_id", transport_id).order("ts", desc=True)
                                     .limit(limit).execute()))
    return list(result.data or [])


def _demo_geometry(origin: tuple[float, float], destination: tuple[float, float]) -> list[list[float]]:
    lat_delta, lng_delta = destination[0] - origin[0], destination[1] - origin[1]
    length = (lat_delta * lat_delta + lng_delta * lng_delta) ** 0.5
    if length == 0:
        return [list(origin), list(destination)]
    offset_lat, offset_lng = -lng_delta / length, lat_delta / length
    points = []
    for index in range(9):
        progress = index / 8
        curve = length * 0.02 * math.sin(math.pi * progress)
        points.append([
            origin[0] + lat_delta * progress + offset_lat * curve,
            origin[1] + lng_delta * progress + offset_lng * curve,
        ])
    return points


@router.put("/{transport_id}/route")
async def set_route(transport_id: str, body: RouteBody, user: dict = Depends(get_current_user)):
    await require_doctor_for_transport(transport_id, user)
    transport = await asyncio.to_thread(_transport_row, transport_id)
    if not transport:
        raise HTTPException(status_code=404, detail="transport not found")
    if transport.get("status") not in {"pending", "active"}:
        raise HTTPException(status_code=409, detail="terminal transports are read-only")

    origin_lat, origin_lng = body.origin_lat, body.origin_lng
    gps_rows = await asyncio.to_thread(_read_gps, transport_id)
    valid_rows = [row for row in gps_rows if _valid_gps(row)]
    if origin_lat is None:
        if not valid_rows:
            raise HTTPException(status_code=422, detail="provide an origin or wait for a valid GPS reading")
        origin_lat, origin_lng = valid_rows[0]["lat"], valid_rows[0]["lng"]
    origin = (float(origin_lat), float(origin_lng))
    destination = (float(body.dest_lat), float(body.dest_lng))

    api_key = (settings.ors_api_key or "").strip()
    if api_key:
        route_data = await asyncio.to_thread(get_route, origin, destination, api_key)
        source = "ors"
    elif transport.get("source_type") == "simulated":
        geometry = _demo_geometry(origin, destination)
        distance_m = sum(haversine_m(tuple(a), tuple(b)) for a, b in zip(geometry, geometry[1:]))
        route_data = {"geometry": geometry, "distance_m": distance_m, "duration_s": distance_m / (40_000 / 3600)}
        source = "demo"
    else:
        raise HTTPException(status_code=503, detail="Routing is not configured")

    fetched_at = datetime.now(timezone.utc).isoformat()
    payload = {
        "transport_id": transport_id,
        "origin_lat": origin[0], "origin_lng": origin[1],
        "dest_lat": destination[0], "dest_lng": destination[1],
        "dest_name": body.dest_name.strip() if body.dest_name else None,
        "geometry": route_data["geometry"],
        "distance_m": route_data["distance_m"], "duration_s": route_data["duration_s"],
        "fetched_at": fetched_at, "source": source,
    }
    result = await asyncio.to_thread(
        lambda: supabase.table("transport_routes").upsert(payload, on_conflict="transport_id").execute()
    )
    route = result.data[0] if result.data else payload
    await asyncio.to_thread(log_event, transport_id, ROUTE_SET, user["id"],
                            {"dest_name": payload["dest_name"], "source": source})
    return {"route": route}


@router.get("/{transport_id}/route")
async def get_transport_route(transport_id: str, user: dict = Depends(get_current_user)):
    await asyncio.to_thread(_load_access, transport_id, user["id"])
    route = await asyncio.to_thread(_read_route, transport_id)
    if not route:
        raise HTTPException(status_code=404, detail="route not found")
    return {"route": route}


@router.get("/{transport_id}/eta")
async def get_transport_eta(transport_id: str, user: dict = Depends(get_current_user)):
    await asyncio.to_thread(_load_access, transport_id, user["id"])
    route = await asyncio.to_thread(_read_route, transport_id)
    if not route:
        return calculate_eta(None, [])
    readings = await asyncio.to_thread(_read_gps, transport_id)
    return calculate_eta(route, readings)
