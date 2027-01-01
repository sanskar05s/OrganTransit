from datetime import datetime, timedelta, timezone

from fleet_fake import fleet, trip
from ambulance import bucket_readings


NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def test_all_null_bucket_stays_null():
    result = bucket_readings([{"ts": NOW.isoformat(), "hr": None, "news2": None}],
                             NOW, NOW + timedelta(seconds=10), 10)
    assert result[0]["hr"] is None and result[0]["news2"] is None
    assert result[0]["consciousness"] is None and result[0]["rhythm"] is None


def test_readings_page_and_bucket_2500_rows(fleet, trip):
    client, store, _ = fleet
    tid = trip["id"]
    store["ambulance_readings"] = [
        {"id": index + 1, "trip_id": tid, "ts": (NOW + timedelta(seconds=index)).isoformat(),
         "hr": 60 + index % 2, "spo2": 98, "sbp": 120, "dbp": 80, "rr": 16,
         "temp_c": 37.0, "news2": index % 4, "consciousness": "A", "rhythm": "sinus"}
        for index in range(2500)]
    response = client.get(f"/ambulance/trips/{tid}/readings", params={
        "from": NOW.isoformat(), "to": (NOW + timedelta(seconds=2500)).isoformat(), "max_points": 10})
    assert response.status_code == 200
    data = response.json()
    assert data["raw_count"] == 2500 and len(data["readings"]) == 10
    assert data["readings"][0]["hr"] == 60.5
    assert data["readings"][0]["news2"] == 3


def test_bucket_skips_nulls_and_limits(fleet, trip):
    client, store, _ = fleet
    tid = trip["id"]
    store["ambulance_readings"] = [
        {"id": 1, "trip_id": tid, "ts": NOW.isoformat(), "hr": None, "news2": None},
        {"id": 2, "trip_id": tid, "ts": (NOW + timedelta(seconds=1)).isoformat(),
         "hr": 80, "news2": 3, "consciousness": "U", "rhythm": "vtach"},
    ]
    params = {"from": NOW.isoformat(), "to": (NOW + timedelta(seconds=20)).isoformat(), "max_points": 10}
    data = client.get(f"/ambulance/trips/{tid}/readings", params=params).json()["readings"]
    assert data[0]["hr"] == 80 and data[0]["news2"] == 3
    assert data[0]["consciousness"] == "U" and data[0]["rhythm"] == "vtach"
    assert client.get(f"/ambulance/trips/{tid}/readings", params={**params, "max_points": 9}).status_code == 422
    assert client.get(f"/ambulance/trips/{tid}/readings", params={**params, "from": params["to"], "to": params["from"]}).status_code == 422


def test_monitor_routes_doctor_only_and_event_cursor(fleet, trip):
    client, store, user = fleet
    tid = trip["id"]
    store["ambulance_events"] = [{"id": n, "trip_id": tid, "type": "started"} for n in range(1, 251)]
    assert len(client.get(f"/ambulance/trips/{tid}/events?limit=200").json()["events"]) == 200
    assert client.get(f"/ambulance/trips/{tid}/events?limit=2&before=100").json()["events"][0]["id"] == 99
    assert client.get("/ambulance/trips/not-a-uuid/alerts").status_code == 404
    user["role"] = "patient_family"
    assert client.get(f"/ambulance/trips/{tid}/readings").status_code == 403


def test_completed_trip_readings_use_end_time_and_missing_route_is_empty(fleet, trip):
    client, store, _ = fleet
    tid = trip["id"]
    assert client.get(f"/ambulance/trips/{tid}/route").json() == {"route": None}
    trip.update(status="completed", ended_at=(NOW + timedelta(hours=1)).isoformat())
    store["ambulance_readings"].append({
        "id": 1, "trip_id": tid, "ts": (NOW + timedelta(seconds=30)).isoformat(),
        "hr": 80, "spo2": 98, "sbp": 120, "dbp": 80, "rr": 16, "temp_c": 37,
        "news2": 0, "consciousness": "A", "rhythm": "sinus",
    })
    data = client.get(f"/ambulance/trips/{tid}/readings").json()
    assert data["raw_count"] == 1 and data["readings"][0]["hr"] == 80
