import re
from datetime import datetime, timedelta, timezone
from itertools import product

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import ambulance
from ambulance_lifecycle import can_transition
from fleet_fake import app, fleet, trip
from sim_clock import sim_elapsed, transition_fields


def test_matrix():
    allowed = dict(pending=["active","aborted"], active=["paused","arrived","aborted"],
                   paused=["active","aborted"], arrived=["completed"], completed=[], aborted=[])
    for old, new in product(allowed, repeat=2):
        assert can_transition(old, new) == (new in allowed[old])


def test_clock(trip):
    now = datetime.now(timezone.utc)
    for status, elapsed, total in [("active",0,0), ("paused",4,20), ("active",10,20),
                                   ("arrived",15,30), ("completed",20,30)]:
        instant = now + timedelta(seconds=elapsed)
        trip.update(transition_fields(trip, status, instant))
        assert sim_elapsed(trip, instant) == total
        if status == "paused":
            trip["time_scale"] = 2
    assert sim_elapsed(trip, now+timedelta(days=1)) == 30


def test_dispatch_lifecycle(fleet, trip):
    client, store, user = fleet
    assert re.fullmatch(r"AT-\d{8}-[A-Z0-9]{4}", trip["code"])
    assert ambulance.next_label({"Patient A"}) == "Patient B"
    assert client.post("/ambulance/trips", json={k:trip[k] for k in ("ambulance_id","scenario","complaint")}).status_code == 409
    path = "/ambulance/trips/" + trip["id"]
    user["id"] = "d2"
    stale = trip.copy()
    for action in ("start","pause","resume","arrive","complete"):
        assert client.post(path + "/" + action).status_code == 200
        if action == "start":
            assert client.patch(path+"/sim", json={"time_scale":2}).status_code == 409
        if action == "pause":
            assert client.post(path+"/arrive").status_code == 409
            assert client.patch(path+"/sim", json={"time_scale":2}).status_code == 200
    with pytest.raises(HTTPException) as error:
        ambulance.db.change(stale, {"status":"active"})
    assert error.value.status_code == 409
    assert [e["type"] for e in store["ambulance_events"]] == [
        "trip_created","started","paused","scenario_changed","resumed","arrived","completed"]


def test_reset(fleet, trip):
    store = fleet[1]
    store["ambulance_routes"].append({"trip_id": trip["id"], "source": "demo", "geometry": [[0, 0], [0, 1]]})
    new = fleet[0].post("/ambulance/trips/"+trip["id"]+"/reset").json()["trip"]
    assert trip["status"] == "aborted" and new["seed"] == trip["seed"]
    assert new["id"] != trip["id"] and new["status"] == "pending"
    assert fleet[0].get(f"/ambulance/trips/{new['id']}/route").json()["route"]["geometry"] == [[0, 0], [0, 1]]
    assert len(store["ambulance_readings"]) == 0


def test_access_and_pages(fleet):
    client, store, user = fleet
    for path, table in (("units","ambulances"), ("trips","ambulance_trips")):
        store[table] = [dict(id=i, status="active", call_sign=str(i), created_at=i) for i in range(2501)]
        assert len(client.get("/ambulance/"+path).json()[path]) == 2501
    user["role"] = "patient_family"
    assert client.get("/ambulance/trips").status_code == 403


def test_token_required():
    assert TestClient(app).get("/ambulance/trips").status_code == 401
