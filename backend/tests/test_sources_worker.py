import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import sources
import events
import worker
import transports
import control
import poller
from test_lifecycle import FakeSupabase, setup_client, seed_transport


def test_rules_thresholds_and_missing_acceleration():
    from rules import evaluate

    assert evaluate({"temp": 8, "ax": None, "ay": 0, "az": 1}, "cold") == []
    checks = evaluate({"temp": 9, "ax": 0, "ay": 0, "az": 1.6, "tilt": 46, "ldr": 1999}, "cold")
    assert [kind for kind, _ in checks] == ["temperature", "acceleration", "tiltAngle", "boxStatus"]
    assert evaluate({"temp": 20, "ax": 0, "ay": 0, "az": 1}, "perfusion") == []


def test_simulated_source_is_deterministic_and_has_scenarios():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    source = sources.SimulatedSource("stable-id", "demo", start)
    first = source.read(start + timedelta(seconds=10))
    second = source.read(start + timedelta(seconds=10))
    assert {**first.values, "upload_seq": second.values["upload_seq"]} == second.values
    assert (first.values["upload_seq"], second.values["upload_seq"]) == (0, 1)
    assert first.values["hum"] in range(55, 71)
    assert source.read(start + timedelta(seconds=62)).values["temp"] > 30
    shock = source.read(start + timedelta(seconds=70)).values
    assert (shock["ax"] ** 2 + shock["ay"] ** 2 + shock["az"] ** 2) ** 0.5 == 1.8
    assert source.read(start + timedelta(seconds=74)).values["ldr"] == 800
    assert source.read(start + timedelta(seconds=80)).values["tilt"] == 55


def test_simulated_source_sensor_fault_phases_are_opt_in():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    normal = sources.SimulatedSource("fault-test", "cold", start)
    faults = sources.SimulatedSource("fault-test", "cold", start, faults=True)
    assert normal.read(start + timedelta(seconds=83)).values["temp"] is not None
    assert faults.read(start + timedelta(seconds=83)).values["temp"] is None
    assert faults.read(start + timedelta(seconds=83)).values["hum"] is None
    assert normal.read(start + timedelta(seconds=103)).values["lat"] != 0
    gps_fault = faults.read(start + timedelta(seconds=103)).values
    assert (gps_fault["lat"], gps_fault["lng"]) == (None, None)


def test_simulated_route_interpolates_at_a_plausible_speed():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    source = sources.SimulatedSource("route-test", "cold", start)
    first = source.read(start).values
    midpoint = source.read(start + timedelta(seconds=60)).values
    next_point = source.read(start + timedelta(seconds=120)).values
    assert first["lat"] < midpoint["lat"] < next_point["lat"]
    assert first["lng"] > midpoint["lng"] > next_point["lng"]


def test_simulated_source_follows_stored_route_from_its_fetch_time():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    route = {
        "geometry": [[19.0, 72.0], [19.0, 72.02]],
        "fetched_at": start.isoformat(),
    }
    source = sources.SimulatedSource("route-test", "cold", start, route=route)
    beginning = source.read(start).values
    midpoint = source.read(start + timedelta(seconds=50)).values
    destination = source.read(start + timedelta(seconds=200)).values
    assert beginning["lng"] == pytest.approx(72.0)
    assert 72.0 < midpoint["lng"] < 72.02
    assert destination["lng"] == pytest.approx(72.02)


def test_blynk_source_ok_and_no_data(monkeypatch):
    async def values(_token, _pins):
        return {"temp": 4.5, "hum": None}

    monkeypatch.setattr(sources, "blynk_get_all", values)
    result = asyncio.run(sources.BlynkSource("test-token").read())
    assert result.ok is True
    assert result.values["temp"] == 4.5

    async def empty(_token, _pins):
        return {"temp": None}

    monkeypatch.setattr(sources, "blynk_get_all", empty)
    result = asyncio.run(sources.BlynkSource("test-token").read())
    assert result.ok is False and result.error == "no data from device"


def test_process_transport_inserts_and_no_data_skips(monkeypatch):
    db = FakeSupabase()
    seed_transport(db, status="active", token="test-token")
    monkeypatch.setattr(worker, "supabase", db)
    monkeypatch.setattr(poller, "supabase", db)
    monkeypatch.setattr(events, "supabase", db)

    class Source:
        def __init__(self, result): self.result = result
        def read(self): return self.result

    monkeypatch.setattr(worker, "make_source", lambda *_: Source(sources.ReadingResult({"temp": 4, "ax": 0, "ay": 0, "az": 1}, True)))
    assert asyncio.run(worker.process_transport(db.tables["transports"][0])) is True
    assert len(db.tables["sensor_readings"]) == 1
    monkeypatch.setattr(worker, "make_source", lambda *_: Source(sources.ReadingResult({}, False, "no data from device")))
    assert asyncio.run(worker.process_transport(db.tables["transports"][0])) is False
    assert len(db.tables["sensor_readings"]) == 1


def test_process_transport_marks_offline_after_three_failures(monkeypatch):
    db = FakeSupabase()
    seed_transport(db, status="active", token="test-token")
    monkeypatch.setattr(worker, "supabase", db)
    monkeypatch.setattr(poller, "supabase", db)
    monkeypatch.setattr(events, "supabase", db)
    class Source:
        def read(self): return sources.ReadingResult({}, False, "no data from device")
    monkeypatch.setattr(worker, "make_source", lambda *_: Source())
    failures = {}
    transport = db.tables["transports"][0]
    for _ in range(3):
        asyncio.run(worker.process_transport(transport, failures))
    assert transport["device_online"] is False
    assert transport["last_error"] == "no data from device"

    class OnlineSource:
        def read(self): return sources.ReadingResult({"temp": 4, "ax": 0, "ay": 0, "az": 1}, True)
    monkeypatch.setattr(worker, "make_source", lambda *_: OnlineSource())
    assert asyncio.run(worker.process_transport(transport, failures)) is True
    assert transport["device_online"] is True and transport["last_error"] is None
    assert [row["type"] for row in db.tables["transport_events"]] == [
        events.DEVICE_OFFLINE, events.DEVICE_ONLINE,
    ]


def test_worker_logs_alert_opened_and_resolved(monkeypatch):
    db = FakeSupabase()
    monkeypatch.setattr(poller, "supabase", db)
    monkeypatch.setattr(events, "supabase", db)
    asyncio.run(poller.evaluate_alerts("transport-1", "cold", {"temp": 9.0}))
    asyncio.run(poller.evaluate_alerts("transport-1", "cold", {"temp": 5.0}))
    assert [row["type"] for row in db.tables["transport_events"]] == [
        events.ALERT_OPENED, events.ALERT_RESOLVED,
    ]
    assert db.tables["transport_events"][0]["payload"] == {"alert_type": "temperature"}


def test_sensor_health_persists_only_changes_and_logs_fault_recovery(monkeypatch):
    db = FakeSupabase()
    seed_transport(db, status="active", token="test-token")
    monkeypatch.setattr(worker, "supabase", db)
    monkeypatch.setattr(poller, "supabase", db)
    monkeypatch.setattr(events, "supabase", db)

    class Source:
        def __init__(self, values): self.values = values
        def read(self): return sources.ReadingResult(self.values, True)

    values = {"temp": 5, "hum": 60, "ax": 0, "ay": 0, "az": 1,
              "tilt": 4, "lat": 19.1, "lng": 72.8, "ldr": 3000}
    monkeypatch.setattr(worker, "make_source", lambda *_: Source(values))
    transport = db.tables["transports"][0]
    windows = {}
    for _ in range(4):
        assert asyncio.run(worker.process_transport(transport, {}, windows)) is True
    health_updates = [call for call in db.update_calls if "sensor_health" in call[2]]
    assert len(health_updates) == 1
    assert transport["sensor_health"]["temp_hum"]["state"] == "ok"

    empty_values = {}
    monkeypatch.setattr(worker, "make_source", lambda *_: Source(empty_values))
    for _ in range(4):
        assert asyncio.run(worker.process_transport(transport, {}, windows)) is True
    health_updates = [call for call in db.update_calls if "sensor_health" in call[2]]
    assert len(health_updates) == 2
    fault_events = [row for row in db.tables["transport_events"] if row["type"] == events.SENSOR_FAULT]
    assert {row["payload"]["sensor"] for row in fault_events} == {"temp_hum", "motion", "gps", "lid"}
    assert db.tables["alerts"] == []

    monkeypatch.setattr(worker, "make_source", lambda *_: Source(values))
    for _ in range(4):
        assert asyncio.run(worker.process_transport(transport, {}, windows)) is True
    health_updates = [call for call in db.update_calls if "sensor_health" in call[2]]
    assert len(health_updates) == 3
    recovered = [row for row in db.tables["transport_events"] if row["type"] == events.SENSOR_RECOVERED]
    assert {row["payload"]["sensor"] for row in recovered} == {"temp_hum", "motion", "gps", "lid"}


def test_offline_read_does_not_write_sensor_health(monkeypatch):
    db = FakeSupabase()
    seed_transport(db, status="active", token="test-token")
    monkeypatch.setattr(worker, "supabase", db)

    class Offline:
        def read(self): return sources.ReadingResult({}, False, "no data from device")

    monkeypatch.setattr(worker, "make_source", lambda *_: Offline())
    assert asyncio.run(worker.process_transport(db.tables["transports"][0], {}, {})) is False
    assert not [call for call in db.update_calls if "sensor_health" in call[2]]


def test_worker_passes_sensor_fault_flag_from_environment(monkeypatch):
    db = FakeSupabase()
    seed_transport(db, status="active", token="test-token")
    monkeypatch.setattr(worker, "supabase", db)
    monkeypatch.setenv("SIMULATE_SENSOR_FAULTS", "true")
    received = []

    class Offline:
        def read(self): return sources.ReadingResult({}, False, "no data from device")

    def make_source(_transport, _secrets, faults):
        received.append(faults)
        return Offline()

    monkeypatch.setattr(worker, "make_source", make_source)
    assert asyncio.run(worker.process_transport(db.tables["transports"][0], {}, {})) is False
    assert received == [True]


def test_worker_continues_after_transport_error(monkeypatch):
    seen = []
    async def process(transport, _failures):
        seen.append(transport["id"])
        if transport["id"] == "bad":
            raise RuntimeError("no details logged")
    monkeypatch.setattr(worker, "process_transport", process)
    asyncio.run(worker.process_transports([{"id": "bad"}, {"id": "good"}], {}))
    assert seen == ["bad", "good"]


def test_simulated_transport_api_skips_blynk(monkeypatch):
    client, db = setup_client(monkeypatch)
    response = client.post("/transports", json={
        "source": "simulated", "organ_type": "kidney", "destination_name": "Hospital",
    })
    assert response.status_code == 201
    transport = response.json()["transport"]
    assert transport["source_type"] == "simulated"
    transport_id = transport["id"]
    assert client.post(f"/transports/{transport_id}/start").json()["device_synced"] is True
    assert db.blynk_calls == []
    assert client.post(f"/transports/{transport_id}/mode", json={"mode": "demo"}).json()["device_synced"] is True
    assert client.post(f"/transports/{transport_id}/system", json={"active": False}).json()["device_synced"] is True
    assert client.post(f"/transports/{transport_id}/secrets", json={"blynk_auth_token": "test-token"}).status_code == 409


def test_create_rejects_invalid_source(monkeypatch):
    client, _db = setup_client(monkeypatch)
    assert client.post("/transports", json={
        "source": "unknown", "organ_type": "kidney", "destination_name": "Hospital",
    }).status_code == 422


def test_worker_lease_fake_rpc(monkeypatch):
    class RpcDb:
        def rpc(self, name, payload):
            assert name == "acquire_worker_lease"
            assert payload["p_name"] == "poller" and payload["p_ttl_seconds"] == 15
            return SimpleNamespace(execute=lambda: SimpleNamespace(data=True))

    monkeypatch.setattr(worker, "supabase", RpcDb())
    assert worker.acquire_lease("test-holder") is True
