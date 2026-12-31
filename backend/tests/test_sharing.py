from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import re

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

import deps
import events
import sharing
from deps import get_current_user


class Query:
    def __init__(self, db, table):
        self.db, self.table = db, table
        self.filters = []
        self.operation = "select"
        self.payload = None
        self.orders = []

    def select(self, _columns): return self
    def eq(self, key, value): self.filters.append((key, value)); return self
    def in_(self, key, values): self.filters.append((key, set(values))); return self
    def order(self, key, desc=False): self.orders.append((key, desc)); return self
    def insert(self, payload): self.operation, self.payload = "insert", payload; return self
    def update(self, payload): self.operation, self.payload = "update", payload; return self
    def delete(self): self.operation = "delete"; return self
    def is_(self, key, value): self.filters.append((key, None if value == "null" else value)); return self

    def execute(self):
        rows = self.db.tables.setdefault(self.table, [])
        matched = [row for row in rows if all(
            (row.get(key) in value if isinstance(value, set) else row.get(key) == value)
            for key, value in self.filters
        )]
        if self.operation == "select":
            for key, desc in reversed(self.orders):
                matched.sort(key=lambda row: row.get(key) or "", reverse=desc)
            return SimpleNamespace(data=[dict(row) for row in matched])
        if self.operation == "insert":
            row = {"id": f"code-{len(rows) + 1}", **self.payload}
            rows.append(row)
            return SimpleNamespace(data=[dict(row)])
        if self.operation == "update":
            for row in matched:
                row.update(self.payload)
            return SimpleNamespace(data=[dict(row) for row in matched])
        if self.operation == "delete":
            self.db.tables[self.table] = [row for row in rows if row not in matched]
            return SimpleNamespace(data=[dict(row) for row in matched])


class DB:
    def __init__(self):
        self.tables = {
            "transports": [{"id": "t1", "doctor_id": "doctor-1", "status": "pending", "created_at": "2026-12-24T00:00:00+00:00", "transport_code": "OT-20261224-A1B2"}],
            "transport_share_codes": [],
            "transport_viewers": [],
            "transport_events": [],
            "profiles": [{"id": "family-1", "full_name": "Family One", "email": "hidden@example.test"}],
        }
        self.rpc_data = "t1"
        self.rpc_error = None
        self.rpc_args = None

    def table(self, name): return Query(self, name)
    def rpc(self, name, args):
        self.rpc_args = (name, args)
        if self.rpc_error:
            if isinstance(self.rpc_error, BaseException):
                raise self.rpc_error
            raise RuntimeError(self.rpc_error)
        if name == "redeem_share_code":
            stored = next((row for row in self.tables["transport_share_codes"]
                           if row.get("code") == args.get("p_code")), None)
            if stored and stored.get("allowed_emails"):
                allowed = {str(email).strip().lower() for email in stored["allowed_emails"]}
                if str(args.get("p_email", "")).strip().lower() not in allowed:
                    raise RuntimeError("invalid code")
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=self.rpc_data))


def client_for(monkeypatch, user=None):
    db = DB()
    monkeypatch.setattr(sharing, "supabase", db)
    monkeypatch.setattr(deps, "supabase", db)
    monkeypatch.setattr(events, "supabase", db)
    app = FastAPI()
    app.include_router(sharing.router)
    if user is not None:
        app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app), db


def doctor(user_id="doctor-1"):
    return {"id": user_id, "role": "doctor", "email_verified": True}


def family(email="one@example.test", verified=True):
    return {"id": "family-1", "role": "patient_family", "email": email, "email_verified": verified}


def test_create_code_uses_two_verified_email_allowlist_and_24_hour_expiry(monkeypatch):
    client, db = client_for(monkeypatch, doctor())
    response = client.post("/transports/t1/share-codes", json={
        "allowed_emails": [" One@Example.Test ", "two@example.test"],
    })

    assert response.status_code == 201
    payload = response.json()
    assert re.fullmatch(r"[ABCDEFGHJKMNPQRSTVWXYZ23456789]{8}", payload["code"])
    assert payload["max_uses"] == 2
    assert db.tables["transport_events"][-1]["type"] == events.SHARE_CODE_CREATED
    stored = db.tables["transport_share_codes"][0]
    assert stored["allowed_emails"] == ["one@example.test", "two@example.test"]
    expires = datetime.fromisoformat(stored["expires_at"])
    assert timedelta(hours=23, minutes=59) < expires - datetime.now(timezone.utc) < timedelta(hours=24, minutes=1)
    assert client.delete("/transports/t1/share-codes/code-1").status_code == 200
    assert db.tables["transport_events"][-1]["type"] == events.SHARE_CODE_REVOKED


def test_create_code_rejects_duplicate_emails_and_non_owner(monkeypatch):
    client, _db = client_for(monkeypatch, doctor())
    duplicate = client.post("/transports/t1/share-codes", json={"allowed_emails": ["same@example.test", "SAME@example.test"]})
    assert duplicate.status_code == 422
    other_doctor, _db = client_for(monkeypatch, doctor("doctor-2"))
    assert other_doctor.post("/transports/t1/share-codes", json={"allowed_emails": ["a@example.test", "b@example.test"]}).status_code == 404


def test_terminal_transport_rejects_share_code_creation(monkeypatch):
    client, db = client_for(monkeypatch, doctor())
    db.tables["transports"][0]["status"] = "completed"
    response = client.post("/transports/t1/share-codes", json={"allowed_emails": ["a@example.test", "b@example.test"]})
    assert response.status_code == 409


def test_family_redeems_normalized_code_using_verified_account_email(monkeypatch):
    client, db = client_for(monkeypatch, family(" One@Example.Test "))
    response = client.post("/transports/join", json={"code": " ab cd1234 "})
    assert response.status_code == 200
    assert response.json() == {"transport_id": "t1"}
    assert db.rpc_args == ("redeem_share_code", {"p_code": "ABCD1234", "p_profile": "family-1", "p_email": "one@example.test"})
    assert db.tables["transport_events"][-1]["type"] == events.VIEWER_JOINED


def test_mixed_case_saved_allowlist_redeems_for_case_variant_account(monkeypatch):
    client, db = client_for(monkeypatch, family("one@example.test"))
    db.tables["transport_share_codes"].append({
        "code": "ABCD1234", "allowed_emails": [" One@Example.Test ", "two@example.test"],
    })
    response = client.post("/transports/join", json={"code": "ABCD1234"})
    assert response.status_code == 200
    assert db.rpc_args[1]["p_email"] == "one@example.test"


def test_join_rejects_email_in_request_body_and_uses_verified_identity(monkeypatch):
    client, db = client_for(monkeypatch, family("verified@example.test"))
    response = client.post("/transports/join", json={"code": "ABCD1234", "email": "other@example.test"})
    assert response.status_code == 422
    assert db.rpc_args is None
    allowed = client.post("/transports/join", json={"code": "ABCD1234"})
    assert allowed.status_code == 200
    assert db.rpc_args[1]["p_email"] == "verified@example.test"


@pytest.mark.parametrize("emails", [
    ["one@example.test", "ONE@example.test"],
    ["one@example.test"],
    ["one@example.test", "two@example.test", "three@example.test"],
])
def test_share_code_requires_two_distinct_addresses(monkeypatch, emails):
    client, _db = client_for(monkeypatch, doctor())
    assert client.post("/transports/t1/share-codes", json={"allowed_emails": emails}).status_code == 422


def test_unexpected_redemption_database_error_returns_generic_500_and_logs_code(monkeypatch, caplog):
    client, db = client_for(monkeypatch, family())
    class DatabaseError(RuntimeError):
        code = "XX000"
        message = "internal error with sensitive request details"
    db.rpc_error = DatabaseError("internal error with sensitive request details")
    with caplog.at_level("ERROR", logger="sharing"):
        response = client.post("/transports/join", json={"code": "ABCD1234"})
    assert response.status_code == 500
    assert response.json() == {"detail": "Could not redeem code"}
    assert "XX000" in caplog.text
    assert "sensitive request details" not in caplog.text


def test_redeem_migration_and_schema_are_safe_and_keep_signature():
    from pathlib import Path
    migration = Path(__file__).parents[2] / "supabase/migrations/0005_share_links.sql"
    schema = Path(__file__).parents[2] / "supabase/schema.sql"
    for path in (migration, schema):
        sql = path.read_text(encoding="utf-8").lower()
        assert "enable row level security" in sql
        assert "revoke insert, update, delete, truncate, references, trigger, maintain" in sql
        assert "to_regprocedure('public.join_transport(text)')" in sql
        assert "set search_path = public, pg_temp" in sql
        assert "exception when others" not in sql
        assert "where id = v_code.id" in sql
        assert "returns uuid" in sql
        assert "p_code text" in sql and "p_profile uuid" in sql and "p_email text" in sql
        assert not re.search(r"\bdrop\s+(table|column)\b", sql)
    migration_sql = migration.read_text(encoding="utf-8").lower()
    assert migration_sql.lstrip().startswith("begin;")
    assert migration_sql.rstrip().endswith("commit;")


def test_join_is_family_only_and_invalid_redemptions_are_generic(monkeypatch):
    doctor_client, _db = client_for(monkeypatch, doctor())
    assert doctor_client.post("/transports/join", json={"code": "bad"}).status_code == 403

    unverified, _db = client_for(monkeypatch, family(verified=False))
    response = unverified.post("/transports/join", json={"code": "bad"})
    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid or expired code"

    invalid, db = client_for(monkeypatch, family())
    db.rpc_error = "invalid code"
    response = invalid.post("/transports/join", json={"code": "bad"})
    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid or expired code"


def test_join_rate_limit_is_five_per_minute(monkeypatch):
    sharing._join_attempts.clear()
    client, db = client_for(monkeypatch, family())
    db.rpc_error = "invalid code"
    for _ in range(5):
        assert client.post("/transports/join", json={"code": "bad"}).status_code == 400
    assert client.post("/transports/join", json={"code": "bad"}).status_code == 429


def test_viewer_list_does_not_return_email(monkeypatch):
    db = DB()
    db.tables["transport_viewers"].append({"transport_id": "t1", "profile_id": "family-1", "joined_at": "2026-12-24T00:00:00+00:00"})
    monkeypatch.setattr(sharing, "supabase", db)
    monkeypatch.setattr(deps, "supabase", db)
    monkeypatch.setattr(events, "supabase", db)
    app = FastAPI()
    app.include_router(sharing.router)
    app.dependency_overrides[get_current_user] = lambda: doctor()
    response = TestClient(app).get("/transports/t1/viewers")
    assert response.status_code == 200
    assert response.json()["viewers"] == [{"profile_id": "family-1", "full_name": "Family One", "joined_at": "2026-12-24T00:00:00+00:00"}]
    assert "email" not in response.text
    removed = TestClient(app).delete("/transports/t1/viewers/family-1")
    assert removed.status_code == 200
    assert db.tables["transport_events"][-1]["type"] == events.VIEWER_REMOVED


def test_family_transport_list_is_link_scoped_and_manual_selector_data(monkeypatch):
    client, db = client_for(monkeypatch, family())
    db.tables["transport_viewers"].append({"transport_id": "t1", "profile_id": "family-1"})
    response = client.get("/transports/mine")
    assert response.status_code == 200
    assert [row["id"] for row in response.json()["transports"]] == ["t1"]
