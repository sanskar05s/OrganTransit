from datetime import datetime, timedelta, timezone
from uuid import uuid4
from types import SimpleNamespace

from fleet_fake import fleet, trip


def test_family_link_is_scoped_read_only_and_removable(fleet, trip):
    client, store, user = fleet
    tid = trip["id"]
    family_id = str(uuid4())
    store["ambulance_viewers"].append({"trip_id": tid, "profile_id": family_id,
                                        "joined_at": datetime.now(timezone.utc).isoformat()})
    user.update(id=family_id, role="patient_family", email_verified=True)
    listed = client.get("/ambulance/family/trips")
    assert listed.status_code == 200 and [row["id"] for row in listed.json()["trips"]] == [tid]
    detail = client.get(f"/ambulance/family/trips/{tid}")
    assert detail.status_code == 200
    assert "interventions" not in detail.json() and "summary" not in detail.json()
    assert "seed" not in detail.json()["trip"]
    assert client.get(f"/ambulance/trips/{tid}").status_code == 403
    assert client.post(f"/ambulance/trips/{tid}/start").status_code == 403
    store["ambulance_viewers"].clear()
    assert client.get(f"/ambulance/family/trips/{tid}").status_code == 404


def test_family_completed_access_expires_after_four_hours(fleet, trip):
    client, store, user = fleet
    tid = trip["id"]
    user.update(id=str(uuid4()), role="patient_family", email_verified=True)
    store["ambulance_viewers"].append({"trip_id": tid, "profile_id": user["id"]})
    trip.update(status="completed", ended_at=(datetime.now(timezone.utc) - timedelta(hours=3)).isoformat())
    assert client.get(f"/ambulance/family/trips/{tid}").status_code == 200
    trip["ended_at"] = (datetime.now(timezone.utc) - timedelta(hours=4, minutes=1)).isoformat()
    assert client.get(f"/ambulance/family/trips/{tid}").status_code == 404
    assert client.get("/ambulance/family/trips").json()["trips"] == []


def test_doctor_sharing_validation_and_removal(fleet, trip):
    client, store, user = fleet
    tid = trip["id"]
    path = f"/ambulance/trips/{tid}"
    assert client.post(path + "/share-codes", json={"allowed_emails": ["a@example.test"]}).status_code == 422
    assert client.post(path + "/share-codes", json={"allowed_emails": ["a@example.test", "A@example.test"]}).status_code == 422
    created = client.post(path + "/share-codes", json={"allowed_emails": [" A@example.test ", "b@example.test"]})
    assert created.status_code == 201
    assert store["ambulance_share_codes"][0]["allowed_emails"] == ["a@example.test", "b@example.test"]
    family_id = str(uuid4())
    store["ambulance_viewers"].append({"trip_id": tid, "profile_id": family_id})
    assert client.delete(path + f"/viewers/{family_id}").status_code == 200
    assert not store["ambulance_viewers"]
    assert store["ambulance_share_codes"][0]["revoked_at"]
    user["role"] = "patient_family"
    assert client.post(path + "/share-codes", json={"allowed_emails": ["a@example.test", "b@example.test"]}).status_code == 403


def test_join_uses_verified_identity_email_not_request_body(fleet, trip, monkeypatch):
    client, store, user = fleet
    user.update(id=str(uuid4()), role="patient_family", email_verified=True, email="Family@Example.test")
    captured = {}
    def redeem(name, fields):
        captured.update(fields)
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=trip["id"]))
    monkeypatch.setattr(store, "rpc", redeem)
    assert client.post("/ambulance/family/join", json={"code": "abcd1234", "email": "other@example.test"}).status_code == 422
    joined = client.post("/ambulance/family/join", json={"code": "abcd1234"})
    assert joined.status_code == 200 and joined.json()["trip_id"] == trip["id"]
    assert captured["p_email"] == "family@example.test"
    user["email_verified"] = False
    assert client.post("/ambulance/family/join", json={"code": "abcd1234"}).status_code == 403
