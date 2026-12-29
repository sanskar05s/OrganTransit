from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

import deps
import events
from deps import get_current_user


class Query:
    def __init__(self, db, table):
        self.db, self.table = db, table
        self.filters = []
        self.orders = []
        self.operation = "select"
        self.payload = None
        self.start, self.end, self.max_rows = 0, None, None

    def select(self, _columns): return self
    def eq(self, key, value): self.filters.append(("eq", key, value)); return self
    def lt(self, key, value): self.filters.append(("lt", key, value)); return self
    def in_(self, key, values): self.filters.append(("in", key, set(values))); return self
    def order(self, key, desc=False): self.orders.append((key, desc)); return self
    def limit(self, value): self.max_rows = value; return self
    def range(self, start, end): self.start, self.end = start, end; return self
    def insert(self, payload): self.operation, self.payload = "insert", payload; return self

    def execute(self):
        rows = self.db.tables.setdefault(self.table, [])
        if self.operation == "insert":
            row = {"id": len(rows) + 1, "ts": datetime.now(timezone.utc).isoformat(), **self.payload}
            rows.append(row)
            return SimpleNamespace(data=[dict(row)])
        matched = []
        for row in rows:
            okay = True
            for operator, key, value in self.filters:
                actual = row.get(key)
                if operator == "eq" and actual != value: okay = False
                if operator == "lt" and not (actual is not None and actual < value): okay = False
                if operator == "in" and actual not in value: okay = False
            if okay:
                matched.append(dict(row))
        for key, desc in reversed(self.orders):
            matched.sort(key=lambda row: row.get(key) or "", reverse=desc)
        if self.end is not None:
            matched = matched[self.start:self.end + 1]
        if self.max_rows is not None:
            matched = matched[:self.max_rows]
        return SimpleNamespace(data=matched)


class DB:
    def __init__(self, readings=None, events_rows=None, alerts=None):
        self.tables = {
            "transports": [{
                "id": "t1", "doctor_id": "doctor-1", "status": "completed",
                "started_at": "2026-12-29T10:00:00Z", "ended_at": "2026-12-29T10:01:00Z",
                "temp_mode": "perfusion",
            }],
            "transport_viewers": [{"transport_id": "t1", "profile_id": "family-1"}],
            "transport_events": events_rows or [],
            "sensor_readings": readings or [],
            "alerts": alerts or [],
        }

    def table(self, name): return Query(self, name)


def make_client(monkeypatch, db=None, user=None):
    db = db or DB()
    monkeypatch.setattr(events, "supabase", db)
    monkeypatch.setattr(deps, "supabase", db)
    app = FastAPI()
    app.include_router(events.router)
    app.dependency_overrides[get_current_user] = lambda: user or {"id": "doctor-1", "role": "doctor"}
    return TestClient(app), db


def test_log_event_never_raises_and_never_logs_payload(caplog, monkeypatch):
    class BrokenDB:
        def table(self, _table):
            raise RuntimeError("private payload marker")

    monkeypatch.setattr(events, "supabase", BrokenDB())
    events.log_event("transport-1", events.ALERT_OPENED, "doctor-1", {"alert_type": "private payload marker"})
    assert "private payload marker" not in caplog.text
    assert "transport-1" in caplog.text and "alert_opened" in caplog.text


def test_read_with_retry_retries_one_remote_disconnect():
    calls = []

    def flaky_read():
        calls.append(1)
        if len(calls) == 1:
            raise httpx.RemoteProtocolError("Server disconnected")
        return "ok"

    assert events._read_with_retry(flaky_read) == "ok"
    assert len(calls) == 2


def test_read_with_retry_allows_two_disconnects_before_success():
    calls = []

    def flaky_read():
        calls.append(True)
        if len(calls) < 3:
            raise httpx.RemoteProtocolError("Server disconnected")
        return "ok"

    assert events._read_with_retry(flaky_read) == "ok"
    assert len(calls) == 3


def test_profile_lookup_retries_one_remote_disconnect(monkeypatch):
    calls = []

    class ProfileQuery:
        def select(self, _columns): return self
        def eq(self, _key, _value): return self
        def execute(self):
            calls.append(True)
            if len(calls) == 1:
                raise httpx.RemoteProtocolError("Server disconnected")
            return SimpleNamespace(data=[{"role": "doctor"}])

    class Db:
        def table(self, _name): return ProfileQuery()

    monkeypatch.setattr(deps, "supabase", Db())
    assert deps._profile_role("doctor-id") == "doctor"
    assert len(calls) == 2


def test_events_are_paginated_and_family_gets_only_subset(monkeypatch):
    all_events = [
        {"id": idx, "transport_id": "t1", "type": "details_updated" if idx % 2 else "alert_opened", "payload": {}}
        for idx in range(1, 121)
    ]
    client, _db = make_client(monkeypatch, DB(events_rows=all_events))
    first = client.get("/transports/t1/events?limit=50")
    assert first.status_code == 200
    assert len(first.json()["events"]) == 50
    assert first.json()["events"][0]["id"] == 120
    older = client.get("/transports/t1/events?limit=50&before=71")
    assert older.json()["events"][0]["id"] == 70

    family_client, _db = make_client(monkeypatch, DB(events_rows=all_events), {"id": "family-1", "role": "patient_family"})
    visible = family_client.get("/transports/t1/events?limit=200")
    assert visible.status_code == 200
    assert all(row["type"] == events.ALERT_OPENED for row in visible.json()["events"])


def test_non_owner_and_unlinked_family_get_404(monkeypatch):
    client, _db = make_client(monkeypatch, user={"id": "doctor-2", "role": "doctor"})
    assert client.get("/transports/t1/events").status_code == 404
    family_client, db = make_client(monkeypatch, user={"id": "family-2", "role": "patient_family"})
    db.tables["transport_viewers"] = []
    assert family_client.get("/transports/t1/summary").status_code == 404


def test_summary_uses_mode_changes_nulls_gaps_thresholds_and_rejects_gps_jump(monkeypatch):
    start = datetime(2026, 12, 29, 10, 0, tzinfo=timezone.utc)

    def row(row_id, seconds, **values):
        base = {"id": row_id, "transport_id": "t1", "ts": (start + timedelta(seconds=seconds)).isoformat(),
                "temp": 25.0, "hum": 60.0, "ax": 0.0, "ay": 0.0, "az": 1.0,
                "tilt": 4.0, "lat": 19.0 + seconds / 10000, "lng": 72.0, "ldr": 3000}
        base.update(values)
        return base

    readings = [
        row(1, 0, temp=5.0),
        row(2, 3, temp=10.0),
        row(3, 6, temp=11.0, ldr=800, tilt=55.0, az=1.8),
        row(4, 9, temp=25.0),
        row(5, 30, temp=None, lat=0.0, lng=0.0),
        row(6, 33, temp=25.0, lat=50.0, lng=50.0),
        row(7, 36, temp=26.0),
        row(8, 45, temp=27.0),
        row(9, 60, temp=27.0),
    ]
    event_rows = [{"id": 1, "transport_id": "t1", "ts": (start + timedelta(seconds=9)).isoformat(),
                   "type": events.MODE_CHANGED, "payload": {"from": "cold", "to": "perfusion"}}]
    alerts = [
        {"id": 1, "transport_id": "t1", "type": "temperature", "resolved": True},
        {"id": 2, "transport_id": "t1", "type": "tiltAngle", "resolved": False},
    ]
    db = DB(readings, event_rows, alerts)
    client, _db = make_client(monkeypatch, db)
    summary = client.get("/transports/t1/summary").json()

    assert summary["readings"]["count"] == 9
    assert summary["readings"]["coverage_pct"] == 90.0
    assert summary["readings"]["gaps"] == [{
        "from": (start + timedelta(seconds=24)).isoformat().replace("+00:00", "Z"),
        "to": (start + timedelta(seconds=30)).isoformat().replace("+00:00", "Z"), "seconds": 6.0,
    }]
    assert summary["temperature"]["mode"] == "perfusion"
    assert summary["temperature"]["seconds_out_of_range"] == 6.0
    assert summary["temperature"]["excursions"][0]["peak"] == 11.0
    assert summary["temperature"]["excursions"][0]["seconds"] == 6.0
    assert summary["shock"] == {"max_g": 1.8, "events": 1}
    assert summary["tilt"]["seconds_over"] == 3.0
    assert summary["lid"] == {"seconds_open": 3.0, "events": 1}
    assert summary["distance_km"] is not None and summary["distance_km"] < 1
    assert summary["alerts"] == {"total": 2, "by_type": {"temperature": 1, "tiltAngle": 1}, "open": 1}


def test_summary_reads_more_than_one_thousand_readings(monkeypatch):
    start = datetime(2026, 12, 29, 10, 0, tzinfo=timezone.utc)
    readings = [{
        "id": idx, "transport_id": "t1", "ts": (start + timedelta(seconds=idx)).isoformat(),
        "temp": 5.0, "hum": 50.0, "ax": 0.0, "ay": 0.0, "az": 1.0,
        "tilt": 4.0, "lat": None, "lng": None, "ldr": 3000,
    } for idx in range(1, 2502)]
    db = DB(readings=readings)
    client, _db = make_client(monkeypatch, db)
    summary = client.get("/transports/t1/summary").json()
    assert summary["readings"]["count"] == 2501
