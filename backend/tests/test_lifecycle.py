import os
import asyncio
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ["SUPABASE_URL"] = "http://127.0.0.1"
os.environ["SUPABASE_SERVICE_ROLE_KEY"] = "test-only-placeholder"
os.environ["GEMINI_API_KEY"] = "test-only-placeholder"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import FastAPI
from fastapi import HTTPException
from fastapi.testclient import TestClient

import control
import deps
import events
import poller
import transports
from deps import get_current_user
from lifecycle import can_transition


class Query:
    def __init__(self, db, table):
        self.db, self.name = db, table
        self.operation, self.payload, self.filters = "select", None, []

    def select(self, _columns):
        return self

    def eq(self, key, value):
        self.filters.append((key, value))
        return self

    def order(self, *_args, **_kwargs):
        return self

    def limit(self, *_args, **_kwargs):
        return self

    def insert(self, payload):
        return MutationQuery(self.db, self.name, "insert", payload)

    def update(self, payload):
        return MutationQuery(self.db, self.name, "update", payload)

    def upsert(self, payload):
        return MutationQuery(self.db, self.name, "upsert", payload)

    def delete(self):
        return MutationQuery(self.db, self.name, "delete", None)

    def execute(self):
        rows = self.db.tables.setdefault(self.name, [])
        matched = [row for row in rows if all(row.get(key) == value for key, value in self.filters)]
        if self.operation == "select":
            return SimpleNamespace(data=[dict(row) for row in matched])


class MutationQuery:
    def __init__(self, db, table, operation, payload):
        self.db, self.name, self.operation, self.payload = db, table, operation, payload
        self.filters = []

    def eq(self, key, value):
        self.filters.append((key, value))
        return self

    def execute(self):
        rows = self.db.tables.setdefault(self.name, [])
        if self.operation == "update":
            self.db.update_calls.append((self.name, list(self.filters), dict(self.payload)))
        if self.name == "alerts" and self.operation == "update" and self.db.fail_alert_update:
            raise RuntimeError("simulated alert write failure")
        if self.name == "transports" and self.operation == "update" and self.db.cas_conflict_status:
            if any(key == "status" for key, _ in self.filters):
                transport_id = next((value for key, value in self.filters if key == "id"), None)
                for row in rows:
                    if row.get("id") == transport_id:
                        row["status"] = self.db.cas_conflict_status
                self.db.cas_conflict_status = None
        if self.name == "transports" and self.operation == "update" and self.db.trigger_error:
            raise RuntimeError(self.db.trigger_error)
        matched = [row for row in rows if all(row.get(key) == value for key, value in self.filters)]
        if self.operation == "insert":
            row = dict(self.payload)
            if self.name == "transports" and any(
                existing.get("transport_code") == row.get("transport_code") for existing in rows
            ):
                raise DuplicateKeyError()
            row.setdefault("id", f"transport-{len(rows) + 1}")
            row.setdefault("status", "pending")
            row.setdefault("system_active", False)
            if self.name == "alerts":
                row.setdefault("resolved", False)
            rows.append(row)
            return SimpleNamespace(data=[dict(row)])
        if self.operation == "upsert":
            key = "transport_id"
            current = next((row for row in rows if row.get(key) == self.payload.get(key)), None)
            if current:
                current.update(self.payload)
                row = current
            else:
                row = dict(self.payload)
                rows.append(row)
            return SimpleNamespace(data=[dict(row)])
        if self.operation == "delete":
            removed = [row for row in rows if all(row.get(key) == value for key, value in self.filters)]
            self.db.tables[self.name] = [row for row in rows if row not in removed]
            return SimpleNamespace(data=[dict(row) for row in removed])
        for row in matched:
            row.update(self.payload)
        return SimpleNamespace(data=[dict(row) for row in matched])


class DuplicateKeyError(Exception):
    code = "23505"


class FakeSupabase:
    def __init__(self):
        self.tables = {"transports": [], "transport_secrets": [], "alerts": [], "transport_events": []}
        self.update_calls = []
        self.fail_alert_update = False
        self.cas_conflict_status = None
        self.trigger_error = None
        self.blynk_calls = []

    def table(self, name):
        return Query(self, name)


def setup_client(monkeypatch, user=None, sync_result=True):
    db = FakeSupabase()
    monkeypatch.setattr(transports, "supabase", db)
    monkeypatch.setattr(control, "supabase", db)
    monkeypatch.setattr(events, "supabase", db)
    monkeypatch.setattr(deps, "supabase", db)

    async def blynk_set(_token, _pin, _value):
        db.blynk_calls.append((_pin, _value))
        return sync_result

    monkeypatch.setattr(transports, "blynk_set", blynk_set)
    monkeypatch.setattr(control, "blynk_set", blynk_set)
    app = FastAPI()
    app.include_router(transports.router)
    app.include_router(control.router)
    app.dependency_overrides[get_current_user] = lambda: user or {"id": "doctor-1", "role": "doctor"}
    return TestClient(app), db


def seed_transport(db, status="pending", owner="doctor-1", token="token-A"):
    db.tables["transports"].append({
        "id": "transport-1", "doctor_id": owner, "status": status,
        "system_active": status == "active", "temp_mode": "cold",
    })
    if token is not None:
        db.tables["transport_secrets"].append({"transport_id": "transport-1", "blynk_auth_token": token})


def test_transition_matrix():
    expected = {
        "pending": {"active", "aborted"},
        "active": {"completed", "aborted"},
        "completed": set(),
        "aborted": set(),
    }
    for old, allowed in expected.items():
        for new in expected:
            assert can_transition(old, new) is (new in allowed)
    assert not can_transition("unknown", "pending")


def test_owner_can_start(monkeypatch):
    client, db = setup_client(monkeypatch)
    seed_transport(db)
    response = client.post("/transports/transport-1/start")
    assert response.status_code == 200
    assert response.json()["transport"]["status"] == "active"
    assert response.json()["device_synced"] is True


def test_family_user_gets_403(monkeypatch):
    client, db = setup_client(monkeypatch, {"id": "family-1", "role": "patient_family"})
    seed_transport(db)
    assert client.post("/transports/transport-1/start").status_code == 403


def test_other_doctor_cannot_touch_transport(monkeypatch):
    client, db = setup_client(monkeypatch, {"id": "doctor-2", "role": "doctor"})
    seed_transport(db)
    assert client.post("/transports/transport-1/start").status_code == 403


def test_illegal_transition_gives_409(monkeypatch):
    client, db = setup_client(monkeypatch)
    seed_transport(db, status="completed")
    assert client.post("/transports/transport-1/start").status_code == 409


def test_start_without_token_gives_422(monkeypatch):
    client, db = setup_client(monkeypatch)
    seed_transport(db, token=None)
    assert client.post("/transports/transport-1/start").status_code == 422


def test_duplicate_active_token_gives_409(monkeypatch):
    client, db = setup_client(monkeypatch)
    seed_transport(db)
    db.tables["transports"].append({"id": "transport-2", "doctor_id": "doctor-2", "status": "active"})
    db.tables["transport_secrets"].append({"transport_id": "transport-2", "blynk_auth_token": "token-A"})
    assert client.post("/transports/transport-1/start").status_code == 409


def test_complete_resolves_open_alerts(monkeypatch):
    client, db = setup_client(monkeypatch)
    seed_transport(db, status="active")
    db.tables["alerts"] = [
        {"id": 1, "transport_id": "transport-1", "resolved": False},
        {"id": 2, "transport_id": "transport-1", "resolved": True},
    ]
    response = client.post("/transports/transport-1/complete")
    assert response.status_code == 200
    assert all(alert["resolved"] for alert in db.tables["alerts"])
    assert db.tables["alerts"][0]["resolved_at"]


def test_device_sync_failure_is_returned(monkeypatch):
    client, db = setup_client(monkeypatch, sync_result=False)
    seed_transport(db)
    response = client.post("/transports/transport-1/start")
    assert response.status_code == 200
    assert response.json()["device_synced"] is False


def test_create_transport_code_and_family_forbidden(monkeypatch):
    client, db = setup_client(monkeypatch)
    response = client.post("/transports", json={
        "organ_type": "kidney", "destination_name": "City Hospital",
    })
    assert response.status_code == 201
    created = response.json()["transport"]
    assert re.fullmatch(r"OT-\d{8}-[A-Z0-9]{4}", created["transport_code"])
    assert created["status"] == "pending"
    assert created["organ_type"] == "kidney"
    assert created["destination_name"] == "City Hospital"

    family_client, _ = setup_client(monkeypatch, {"id": "family-1", "role": "patient_family"})
    assert family_client.post("/transports").status_code == 403


def test_create_retries_transport_code_collision(monkeypatch):
    client, db = setup_client(monkeypatch)
    from datetime import datetime, timezone
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    db.tables["transports"].append({
        "id": "existing", "doctor_id": "doctor-2", "status": "pending",
        "transport_code": f"OT-{today}-AAAA",
    })
    chars = iter("AAAABBBB")
    monkeypatch.setattr(transports.secrets, "choice", lambda _alphabet: next(chars))
    response = client.post("/transports", json={
        "organ_type": "kidney", "destination_name": "City Hospital",
    })
    assert response.status_code == 201
    assert response.json()["transport"]["transport_code"] == f"OT-{today}-BBBB"


def test_create_transport_details_are_normalized_and_required(monkeypatch):
    client, db = setup_client(monkeypatch)
    response = client.post("/transports", json={
        "organ_type": " Kidney ", "origin_name": "  North   Hospital ",
        "destination_name": " South   Hospital ", "case_ref": " CASE-42 ", "notes": "  Keep   upright  ",
    })
    assert response.status_code == 201
    row = response.json()["transport"]
    assert row["organ_type"] == "kidney"
    assert row["origin_name"] == "North Hospital"
    assert row["destination_name"] == "South Hospital"
    assert row["case_ref"] == "CASE-42"
    assert row["notes"] == "Keep upright"

    assert client.post("/transports", json={"organ_type": "liver"}).status_code == 422
    assert client.post("/transports", json={"destination_name": "Hospital"}).status_code == 422
    assert client.post("/transports", json={"organ_type": "brain", "destination_name": "Hospital"}).status_code == 422


def test_routes_append_lifecycle_mode_system_and_details_events(monkeypatch):
    client, db = setup_client(monkeypatch)
    created = client.post("/transports", json={
        "source": "simulated", "organ_type": "kidney", "destination_name": "Hospital",
    })
    transport_id = created.json()["transport"]["id"]
    assert client.patch(f"/transports/{transport_id}/details", json={"notes": "Use side door"}).status_code == 200
    assert client.post(f"/transports/{transport_id}/mode", json={"mode": "perfusion"}).status_code == 200
    assert client.post(f"/transports/{transport_id}/start").status_code == 200
    assert client.post(f"/transports/{transport_id}/system", json={"active": False}).status_code == 200
    assert client.post(f"/transports/{transport_id}/complete").status_code == 200
    rows = db.tables["transport_events"]
    assert [row["type"] for row in rows] == [
        events.CREATED, events.DETAILS_UPDATED, events.MODE_CHANGED,
        events.STARTED, events.SYSTEM_TOGGLED, events.COMPLETED,
    ]
    assert rows[1]["payload"] == {"fields": ["notes"]}
    assert rows[2]["payload"] == {"from": "cold", "to": "perfusion"}
    assert rows[4]["payload"] == {"on": False}


@pytest.mark.parametrize("field,value", [
    ("origin_name", "x" * 121),
    ("destination_name", "x" * 121),
    ("case_ref", "x" * 61),
    ("notes", "x" * 501),
    ("notes", "bad\nvalue"),
])
def test_create_transport_rejects_long_or_control_character_details(monkeypatch, field, value):
    client, _db = setup_client(monkeypatch)
    response = client.post("/transports", json={
        "organ_type": "heart", "destination_name": "Hospital", field: value,
    })
    assert response.status_code == 422


@pytest.mark.parametrize("current_status", ["pending", "active"])
def test_patch_transport_details_updates_only_sent_fields(monkeypatch, current_status):
    client, db = setup_client(monkeypatch)
    seed_transport(db, status=current_status)
    db.tables["transports"][0].update({
        "organ_type": "kidney", "origin_name": "North", "destination_name": "South",
        "case_ref": "CASE-1", "notes": "Fragile",
    })
    response = client.patch("/transports/transport-1/details", json={"destination_name": "  Central  Hospital "})
    assert response.status_code == 200
    row = response.json()["transport"]
    assert row["destination_name"] == "Central Hospital"
    assert row["organ_type"] == "kidney"
    assert row["origin_name"] == "North"
    assert row["case_ref"] == "CASE-1"
    assert row["notes"] == "Fragile"


def test_patch_transport_details_rejects_terminal_and_non_owner(monkeypatch):
    client, db = setup_client(monkeypatch)
    seed_transport(db, status="completed")
    assert client.patch("/transports/transport-1/details", json={"notes": "updated"}).status_code == 409

    other_doctor, db = setup_client(monkeypatch, {"id": "doctor-2", "role": "doctor"})
    seed_transport(db, owner="doctor-1")
    assert other_doctor.patch("/transports/transport-1/details", json={"notes": "updated"}).status_code == 404


@pytest.mark.parametrize("field,value", [
    ("organ_type", "brain"),
    ("destination_name", ""),
    ("case_ref", "x" * 61),
    ("notes", "bad\tvalue"),
])
def test_patch_transport_details_validates_fields(monkeypatch, field, value):
    client, db = setup_client(monkeypatch)
    seed_transport(db)
    response = client.patch("/transports/transport-1/details", json={field: value})
    assert response.status_code == 422


def test_abort_from_pending_and_active(monkeypatch):
    client, db = setup_client(monkeypatch)
    seed_transport(db, status="pending", token=None)
    pending = client.post("/transports/transport-1/abort")
    assert pending.status_code == 200
    assert pending.json()["transport"]["status"] == "aborted"
    assert pending.json()["alerts_resolved"] is True
    assert db.tables["transport_events"][-1]["type"] == events.ABORTED

    client, db = setup_client(monkeypatch)
    seed_transport(db, status="active")
    active = client.post("/transports/transport-1/abort")
    assert active.status_code == 200
    assert active.json()["transport"]["status"] == "aborted"
    assert db.tables["transport_events"][-1]["type"] == events.ABORTED


def test_complete_from_pending_and_double_complete_give_409(monkeypatch):
    client, db = setup_client(monkeypatch)
    seed_transport(db, status="pending")
    assert client.post("/transports/transport-1/complete").status_code == 409
    db.tables["transports"][0]["status"] = "active"
    assert client.post("/transports/transport-1/complete").status_code == 200
    assert client.post("/transports/transport-1/complete").status_code == 409


def test_compare_and_set_conflict_gives_409(monkeypatch):
    client, db = setup_client(monkeypatch)
    seed_transport(db)
    db.cas_conflict_status = "aborted"
    response = client.post("/transports/transport-1/start")
    assert response.status_code == 409
    assert response.json()["detail"] == "transport changed state; refresh and retry"


def test_database_lifecycle_trigger_error_maps_to_409(monkeypatch):
    client, db = setup_client(monkeypatch)
    seed_transport(db)
    db.trigger_error = "illegal transport status transition: pending -> completed"
    assert client.post("/transports/transport-1/start").status_code == 409


def test_system_toggle_requires_active_transport(monkeypatch):
    client, db = setup_client(monkeypatch)
    seed_transport(db, status="pending")
    response = client.post("/transports/transport-1/system", json={"active": True})
    assert response.status_code == 409


def test_mode_and_secrets_rejected_on_terminal_transport(monkeypatch):
    for terminal_status in ("completed", "aborted"):
        client, db = setup_client(monkeypatch)
        seed_transport(db, status=terminal_status)
        assert client.post("/transports/transport-1/mode", json={"mode": "cold"}).status_code == 409
        response = client.post("/transports/transport-1/secrets", json={"blynk_auth_token": "token"})
        assert response.status_code == 409


def test_secrets_rejected_when_active_and_validated(monkeypatch):
    client, db = setup_client(monkeypatch)
    seed_transport(db, status="active")
    response = client.post("/transports/transport-1/secrets", json={"blynk_auth_token": "token"})
    assert response.status_code == 409

    client, db = setup_client(monkeypatch)
    seed_transport(db, status="pending")
    empty_token = client.post("/transports/transport-1/secrets", json={"blynk_auth_token": "   "})
    bad_pin = client.post("/transports/transport-1/secrets", json={
        "blynk_auth_token": "token", "blynk_pin_map": {"ctrl": "not-a-pin"},
    })
    assert empty_token.status_code == 422
    assert bad_pin.status_code == 422


def test_alert_resolution_failure_is_reported(monkeypatch):
    client, db = setup_client(monkeypatch)
    seed_transport(db, status="active")
    db.fail_alert_update = True
    response = client.post("/transports/transport-1/complete")
    assert response.status_code == 200
    assert response.json()["transport"]["status"] == "completed"
    assert response.json()["alerts_resolved"] is False


def test_omitted_ors_key_is_not_overwritten(monkeypatch):
    client, db = setup_client(monkeypatch)
    seed_transport(db, status="pending")
    db.tables["transport_secrets"][0]["ors_api_key"] = "existing-test-value"
    db.tables["transport_secrets"][0]["blynk_pin_map"] = {"ctrl": "V8"}
    response = client.post("/transports/transport-1/secrets", json={"blynk_auth_token": " token "})
    assert response.status_code == 200
    assert db.tables["transport_secrets"][0]["blynk_auth_token"] == "token"
    assert db.tables["transport_secrets"][0]["ors_api_key"] == "existing-test-value"
    assert db.tables["transport_secrets"][0]["blynk_pin_map"] == {"ctrl": "V8"}


def test_provided_pin_map_replaces_and_explicit_null_clears(monkeypatch):
    client, db = setup_client(monkeypatch)
    seed_transport(db, status="pending")
    db.tables["transport_secrets"][0]["blynk_pin_map"] = {"ctrl": "V8", "temp": "V0"}
    replaced = client.post("/transports/transport-1/secrets", json={
        "blynk_auth_token": "token", "blynk_pin_map": {"ctrl": "V42"},
    })
    assert replaced.status_code == 200
    assert db.tables["transport_secrets"][0]["blynk_pin_map"] == {"ctrl": "V42"}

    cleared = client.post("/transports/transport-1/secrets", json={
        "blynk_auth_token": "token", "blynk_pin_map": None,
    })
    assert cleared.status_code == 200
    assert db.tables["transport_secrets"][0]["blynk_pin_map"] is None


@pytest.mark.parametrize("path,payload", [
    ("/transports/transport-1/mode", {"mode": "cold"}),
    ("/transports/transport-1/system", {"active": True}),
])
def test_control_routes_map_lifecycle_trigger_errors(monkeypatch, path, payload):
    client, db = setup_client(monkeypatch)
    seed_transport(db, status="active")
    db.trigger_error = "terminal transports are read-only"
    assert client.post(path, json=payload).status_code == 409


def test_resolve_pins_merges_only_sensor_keys():
    custom = {"temp": "V20", "tilt": "V21", "ctrl": "V22", "mode": "V23", "unknown": "V24"}
    pins = poller.resolve_pins(custom)
    assert pins["temp"] == "V20"
    assert pins["tilt"] == "V21"
    assert pins["hum"] == poller.DEFAULT_PINS["hum"]
    assert "ctrl" not in pins
    assert "mode" not in pins
    assert "unknown" not in pins


def test_start_and_complete_use_custom_control_pin(monkeypatch):
    client, db = setup_client(monkeypatch)
    seed_transport(db)
    db.tables["transport_secrets"][0]["blynk_pin_map"] = {"ctrl": "V42"}
    assert client.post("/transports/transport-1/start").status_code == 200
    assert client.post("/transports/transport-1/complete").status_code == 200
    assert db.blynk_calls == [("V42", 1), ("V42", 0)]


def test_missing_authorization_returns_401_without_dependency_override():
    with pytest.raises(HTTPException) as error:
        asyncio.run(get_current_user(None))
    assert error.value.status_code == 401
