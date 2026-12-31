from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

import ambulance
import ambulance_worker
from fleet_fake import fleet, trip
from route_follower import position_at, progress, telemetry


NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
ROUTE = {"trip_id": "test", "geometry": [[0, 0], [0, 0.005], [0, 0.01]],
         "distance_m": 1000, "duration_s": 100, "source": "demo"}


def test_route_follower_is_deterministic_and_parks():
    assert progress(ROUTE, 25) == (250, 750)
    assert position_at(ROUTE, 0) == (0, 0)
    assert position_at(ROUTE, 100) == (0, 0.01)
    assert position_at(ROUTE, 999) == (0, 0.01)
    assert position_at(ROUTE, 50) == position_at(ROUTE, 50)
    a, b = telemetry(ROUTE, 20, 1), telemetry(ROUTE, 20, 5)
    assert (a["lat"], a["lng"]) == (b["lat"], b["lng"])
    assert b["eta_s"] == a["eta_s"] / 5
    assert telemetry(ROUTE, 30, 5)["eta_s"] < b["eta_s"]


def test_dispatch_demo_route_and_ors_failure(fleet, monkeypatch):
    client, store, _ = fleet
    monkeypatch.setattr(ambulance.settings, "ors_api_key", None)
    unit = client.post("/ambulance/units", json={"call_sign": "AMB-02"}).json()["unit"]
    body = {"ambulance_id": unit["id"], "complaint": "chest pain", "scenario": "stable",
            "origin_lat": 0, "origin_lng": 0, "dest_lat": 0, "dest_lng": 0.01}
    response = client.post("/ambulance/trips", json=body)
    assert response.status_code == 201
    assert response.json()["route"]["source"] == "demo"
    assert len(store["ambulance_routes"]) == 1
    trip_id = response.json()["trip"]["id"]
    assert client.get(f"/ambulance/trips/{trip_id}/route").status_code == 200
    assert client.get(f"/ambulance/trips/{trip_id}/eta").json()["status"] == "no_gps"

    monkeypatch.setattr(ambulance.settings, "ors_api_key", "test-key")
    def unavailable(*_args):
        raise HTTPException(503, "unavailable")
    monkeypatch.setattr(ambulance, "get_route", unavailable)
    response = client.post("/ambulance/units", json={"call_sign": "AMB-03"})
    body["ambulance_id"] = response.json()["unit"]["id"]
    failed = client.post("/ambulance/trips", json=body)
    assert failed.status_code == 201
    assert failed.json()["route"] is None and failed.json()["warning"]
    assert "test-key" not in str(failed.json())


def test_worker_moves_then_arrives_once(fleet, trip):
    store = fleet[1]
    trip.update(status="active", active_since=NOW.isoformat(), time_scale=1)
    store["ambulance_routes"].append({**ROUTE, "trip_id": trip["id"]})
    ambulance_worker.process_trip(trip, NOW + timedelta(seconds=50), {})
    assert store["ambulance_readings"][0]["remaining_m"] == 500
    assert store["ambulance_readings"][0]["eta_s"] == 50
    ambulance_worker.process_trip(trip, NOW + timedelta(seconds=98), {})
    assert trip["status"] == "arrived"
    assert store["ambulance_latest"][0]["remaining_m"] == 0
    ambulance_worker.process_trip(trip, NOW + timedelta(seconds=100), {})
    assert len(store["ambulance_readings"]) == 2
    assert [row["type"] for row in store["ambulance_events"]].count("arrived") == 1
