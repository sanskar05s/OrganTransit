from datetime import datetime, timedelta, timezone
from time import perf_counter
from uuid import uuid4

from fastapi import HTTPException

import ambulance_worker as worker
from fleet_fake import fleet, trip
from news2 import score
from worker import next_due


NOW = datetime(2026,1,1,tzinfo=timezone.utc)


def test_independent_deadlines():
    # Organ uses the configured 5 s upload/poll cadence; ambulance uses 2 s.
    for period in (2, 5):
        due = count = 0
        for tick in range(60):
            if tick >= due:
                count += 1
                due = next_due(due, tick, period)
        assert count == 60 // period
    assert next_due(2, 7.2, 2) == 8


def test_ten_trip_cycle_under_interval(fleet, trip):
    store = fleet[1]
    trip.update(status="active", active_since=NOW.isoformat())
    store["ambulance_trips"].extend({**trip, "id": str(uuid4())} for _ in range(9))
    began = perf_counter()
    worker.process_trips(NOW, {})
    elapsed = perf_counter() - began
    assert len(store["ambulance_readings"]) == 10
    assert len(store["ambulance_latest"]) == 10
    assert elapsed < 2.0


def test_same_clock_produces_same_vitals(fleet, trip):
    trip.update(status="active", active_since=NOW.isoformat())
    worker.process_trip(trip, NOW, {})
    first = fleet[1]["ambulance_readings"][0]
    worker.process_trip(trip, NOW, {})
    second = fleet[1]["ambulance_readings"][1]
    for field in ("hr", "spo2", "sbp", "dbp", "rr", "temp_c", "rhythm", "news2"):
        assert first[field] == second[field]


def test_ten_trips_for_sixty_simulated_seconds(fleet, trip):
    store = fleet[1]
    trip.update(status="active", active_since=NOW.isoformat(), time_scale=1)
    store["ambulance_trips"].extend({**trip, "id": str(uuid4())} for _ in range(9))
    cache = {}
    timings = []
    for second in range(0, 60, 2):
        began = perf_counter()
        worker.process_trips(NOW + timedelta(seconds=second), cache)
        timings.append(perf_counter() - began)
    assert len(store["ambulance_readings"]) == 300
    print(f"10-trip cycle: mean={sum(timings) / len(timings):.3f}s max={max(timings):.3f}s")
    assert max(timings) < 0.5


def test_link_events_and_freeze(fleet, trip):
    _, store, _ = fleet
    for status in ("pending","paused","arrived","completed","aborted"):
        trip["status"] = status
        worker.process_trip(trip, NOW, {})
    trip.update(status="active", active_since=NOW.isoformat(), link_up=False)
    for _ in range(2):
        worker.process_trip(trip, NOW, {})
    assert not store["ambulance_readings"] and not store["ambulance_latest"]
    trip["link_up"] = True
    worker.process_trip(trip, NOW, {})
    assert len(store["ambulance_readings"]) == 1
    assert [e["type"] for e in store["ambulance_events"]][-2:] == ["comm_lost","comm_restored"]


def test_hysteresis_and_escalation(fleet, trip):
    rows = fleet[1]["ambulance_alerts"]
    def cycle(hr=80, rr=16, spo2=97):
        v = dict(hr=hr, rr=rr, spo2=spo2, sbp=120, temp_c=37, on_oxygen=False, consciousness="A")
        return worker.update_alerts(trip["id"], score(v), v, NOW)
    assert cycle(150,22) == "urgent"
    assert cycle(150,25,90) == "critical"
    assert len(rows) == 4 and rows[0]["severity"] == "critical"
    assert cycle() == "critical"
    cycle(150,25,90)
    assert cycle() == "critical"
    assert cycle() is None
    assert all(r["resolved"] for r in rows)


def test_trip_isolation(fleet, trip, monkeypatch, caplog):
    trip.update(status="active",active_since=NOW.isoformat())
    store = fleet[1]
    store["ambulance_trips"].extend([{**trip,"id":str(uuid4())} for _ in range(2)])
    process = worker.process_trip
    def flaky(row, now, cache):
        if row["id"] == trip["id"]:
            raise HTTPException(409)
        if row["id"] == store["ambulance_trips"][1]["id"]:
            raise RuntimeError()
        process(row, now, cache)
    monkeypatch.setattr(worker,"process_trip",flaky)
    worker.process_trips(NOW, {})
    assert len(store["ambulance_readings"]) == 1
    assert "409" not in caplog.text and "RuntimeError" in caplog.text
