import asyncio
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from postgrest import APIError as PostgrestAPIError

import route_api
from fastapi.testclient import TestClient
from main import app


class Query:
    def __init__(self, db, table):
        self.db, self.table_name = db, table
        self.filters = []
        self.operation = "select"
        self.payload = None
        self.ordering = None
        self.max_rows = None

    def select(self, _columns): return self
    def eq(self, key, value): self.filters.append((key, value)); return self
    def order(self, key, desc=False): self.ordering = (key, desc); return self
    def limit(self, value): self.max_rows = value; return self
    def upsert(self, payload, on_conflict=None): self.operation, self.payload = "upsert", payload; return self

    def execute(self):
        rows = self.db.tables.setdefault(self.table_name, [])
        matched = [row for row in rows if all(row.get(key) == value for key, value in self.filters)]
        if self.operation == "upsert":
            existing = next((row for row in rows if row.get("transport_id") == self.payload["transport_id"]), None)
            if existing:
                existing.update(self.payload)
                return SimpleNamespace(data=[dict(existing)])
            rows.append(dict(self.payload))
            return SimpleNamespace(data=[dict(self.payload)])
        if self.ordering:
            key, desc = self.ordering
            matched.sort(key=lambda row: row.get(key) or "", reverse=desc)
        if self.max_rows is not None:
            matched = matched[:self.max_rows]
        return SimpleNamespace(data=[dict(row) for row in matched])


class DB:
    def __init__(self, source="simulated", status="pending", readings=None):
        self.tables = {
            "transports": [{"id": "t1", "doctor_id": "d1", "status": status, "source_type": source}],
            "sensor_readings": readings or [],
            "transport_routes": [],
        }

    def table(self, name): return Query(self, name)


def test_route_body_requires_origin_coordinates_as_a_pair():
    with pytest.raises(Exception):
        route_api.RouteBody(origin_lat=19.1, dest_lat=19.2, dest_lng=72.9)


def test_simulated_transport_uses_labelled_demo_route_when_ors_key_is_unset(monkeypatch):
    db = DB()
    monkeypatch.setattr(route_api, "supabase", db)
    monkeypatch.setattr(route_api.settings, "ors_api_key", None)
    monkeypatch.setattr(route_api, "require_doctor_for_transport", lambda *_: asyncio.sleep(0))
    monkeypatch.setattr(route_api, "log_event", lambda *_args, **_kwargs: None)
    body = route_api.RouteBody(origin_lat=19.0, origin_lng=72.0, dest_lat=19.3, dest_lng=72.8, dest_name="Hospital")
    result = asyncio.run(route_api.set_route("t1", body, {"id": "d1", "role": "doctor"}))
    assert result["route"]["source"] == "demo"
    assert result["route"]["dest_name"] == "Hospital"
    assert result["route"]["geometry"][0] == [19.0, 72.0]
    assert result["route"]["geometry"][-1] == [19.3, 72.8]
    assert db.tables["transport_routes"][0]["geometry"]


def test_route_requires_valid_latest_gps_when_origin_is_omitted(monkeypatch):
    db = DB(readings=[{"ts": "2026-12-29T12:00:00Z", "lat": 0, "lng": 0}])
    monkeypatch.setattr(route_api, "supabase", db)
    monkeypatch.setattr(route_api.settings, "ors_api_key", None)
    monkeypatch.setattr(route_api, "require_doctor_for_transport", lambda *_: asyncio.sleep(0))
    body = route_api.RouteBody(dest_lat=19.3, dest_lng=72.8)
    with pytest.raises(HTTPException) as error:
        asyncio.run(route_api.set_route("t1", body, {"id": "d1", "role": "doctor"}))
    assert error.value.status_code == 422


def test_hardware_route_without_key_is_not_misrepresented_as_demo(monkeypatch):
    db = DB(source="blynk")
    monkeypatch.setattr(route_api, "supabase", db)
    monkeypatch.setattr(route_api.settings, "ors_api_key", None)
    monkeypatch.setattr(route_api, "require_doctor_for_transport", lambda *_: asyncio.sleep(0))
    body = route_api.RouteBody(origin_lat=19.0, origin_lng=72.0, dest_lat=19.3, dest_lng=72.8)
    with pytest.raises(HTTPException) as error:
        asyncio.run(route_api.set_route("t1", body, {"id": "d1", "role": "doctor"}))
    assert error.value.status_code == 503
    assert error.value.detail == "Routing is not configured"


def test_terminal_transport_rejects_route_changes(monkeypatch):
    db = DB(status="completed")
    monkeypatch.setattr(route_api, "supabase", db)
    monkeypatch.setattr(route_api, "require_doctor_for_transport", lambda *_: asyncio.sleep(0))
    body = route_api.RouteBody(origin_lat=19.0, origin_lng=72.0, dest_lat=19.3, dest_lng=72.8)
    with pytest.raises(HTTPException) as error:
        asyncio.run(route_api.set_route("t1", body, {"id": "d1", "role": "doctor"}))
    assert error.value.status_code == 409


def test_route_write_requires_owner_doctor(monkeypatch):
    db = DB()
    monkeypatch.setattr(route_api, "supabase", db)

    async def forbidden(*_args):
        raise HTTPException(status_code=403, detail="doctor role required")

    monkeypatch.setattr(route_api, "require_doctor_for_transport", forbidden)
    body = route_api.RouteBody(origin_lat=19.0, origin_lng=72.0, dest_lat=19.3, dest_lng=72.8)
    with pytest.raises(HTTPException) as error:
        asyncio.run(route_api.set_route("t1", body, {"id": "family-1", "role": "patient_family"}))
    assert error.value.status_code == 403
    assert db.tables["transport_routes"] == []


def test_route_put_cors_preflight_is_allowed():
    response = TestClient(app).options(
        "/transports/t1/route",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "PUT" in response.headers["access-control-allow-methods"]


def test_route_database_read_retries_a_dropped_connection():
    calls = 0
    expected = object()

    def read():
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.RemoteProtocolError("Server disconnected")
        return expected

    assert route_api._database_read(read) is expected
    assert calls == 2


def test_route_database_read_returns_503_after_retries_fail():
    calls = 0

    def read():
        nonlocal calls
        calls += 1
        raise httpx.RemoteProtocolError("Server disconnected")

    with pytest.raises(HTTPException) as error:
        route_api._database_read(read)
    assert error.value.status_code == 503
    assert error.value.detail == "database temporarily unavailable"
    assert calls == 3


def test_route_database_read_maps_gateway_api_error_to_503():
    failure = PostgrestAPIError({
        "message": "JSON could not be generated",
        "code": 400,
        "hint": "Refer to full message for details",
        "details": "Cloudflare returned an invalid upstream response",
    })

    with pytest.raises(HTTPException) as error:
        route_api._database_read(lambda: (_ for _ in ()).throw(failure))
    assert error.value.status_code == 503


def test_route_read_failure_has_cors_header_and_service_unavailable(monkeypatch):
    from deps import get_current_user

    monkeypatch.setattr(route_api, "_load_access", lambda *_args: None)
    monkeypatch.setattr(
        route_api,
        "_read_with_retry",
        lambda _operation: (_ for _ in ()).throw(httpx.RemoteProtocolError("Server disconnected")),
    )
    app.dependency_overrides[get_current_user] = lambda: {"id": "doctor-1", "role": "doctor"}
    try:
        response = TestClient(app).get(
            "/transports/t1/route",
            headers={"Origin": "http://localhost:5173"},
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)
    assert response.status_code == 503
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"

