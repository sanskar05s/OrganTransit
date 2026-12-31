import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone

import httpx
import pytest

import blynk
import events
import poller
import sources
import worker
from blynk_profiles import load_registry, report_backend_profile, validate_profiles
from rules import evaluate
from sensor_health import evaluate_health
from upload_sequence import classify_upload
from test_lifecycle import FakeSupabase, seed_transport


def test_default_pin_map_keeps_v1_and_adds_optional_v2_pins():
    resolved = poller.resolve_pins(None)
    assert resolved["temp"] == "V0" and resolved["tilt"] == "V10"
    assert {key: resolved[key] for key in ("peak_g", "gps_valid", "speed_kmh", "dev_status", "fw_version", "upload_seq")} == {
        "peak_g": "V11", "gps_valid": "V12", "speed_kmh": "V13",
        "dev_status": "V14", "fw_version": "V15", "upload_seq": "V16",
    }


def test_custom_pin_map_overrides_only_known_sensor_keys():
    resolved = poller.resolve_pins({"temp": "V21", "peak_g": "V22", "ignored": "V23"})
    assert resolved["temp"] == "V21" and resolved["peak_g"] == "V22"
    assert "ignored" not in resolved


def test_getall_uses_one_request_and_normalizes_missing_values(monkeypatch):
    calls = []

    class Response:
        text = ""
        def raise_for_status(self): pass
        def json(self): return {"v0": "5.5", "v1": None, "v11": "bad", "v12": True, "v13": "nan"}

    class Client:
        def __init__(self, **_kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *_args): pass
        async def get(self, url, params):
            calls.append((url, params))
            return Response()

    monkeypatch.setattr(blynk.httpx, "AsyncClient", Client)
    pins = {"temp": "V0", "hum": "V1", "peak_g": "V11", "gps_valid": "V12", "speed_kmh": "V13"}
    result = asyncio.run(blynk.blynk_get_all("fake-canary", pins))
    assert len(calls) == 1
    assert result == {"temp": 5.5, "hum": None, "peak_g": None, "gps_valid": None, "speed_kmh": None}


def test_getall_client_failure_returns_none_without_propagating_token(monkeypatch, caplog):
    class Client:
        def __init__(self, **_kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *_args): pass
        async def get(self, *_args, **_kwargs): raise httpx.ConnectError("fake-canary")

    monkeypatch.setattr(blynk.httpx, "AsyncClient", Client)
    with caplog.at_level(logging.WARNING):
        result = asyncio.run(blynk.blynk_get_all("fake-canary", {"temp": "V0"}))
    assert result == {"temp": None}
    assert "fake-canary" not in caplog.text


@pytest.mark.parametrize("old,new,expected", [
    (None, 0, "baseline"), (4, 4, "duplicate"), (4, 7, "accept"), (4, 1, "reboot"),
])
def test_upload_sequence_decisions(old, new, expected):
    previous = None if old is None else {"sequence": old, "last_seen": 10.0}
    decision, missed, _state, _stale = classify_upload(previous, new, 11.0, 12.5)
    assert decision == expected
    assert missed == (2 if old == 4 and new == 7 else 0)


def test_duplicate_upload_becomes_stale_after_two_and_a_half_intervals():
    previous = {"sequence": 12, "last_seen": 4.0}
    assert classify_upload(previous, 12, 16.4, 12.5)[3] is False
    assert classify_upload(previous, 12, 16.6, 12.5)[3] is True


def test_worker_skips_duplicates_records_gaps_and_reboot(monkeypatch):
    db = FakeSupabase()
    seed_transport(db, status="active")
    db.tables["sensor_readings"] = []
    monkeypatch.setattr(worker, "supabase", db)
    monkeypatch.setattr(poller, "supabase", db)
    monkeypatch.setattr(events, "supabase", db)

    class Source:
        def __init__(self, sequence): self.sequence = sequence
        def read(self):
            return sources.ReadingResult({
                "temp": 5, "hum": 60, "ax": 0, "ay": 0, "az": 1, "tilt": 4,
                "lat": 19.1, "lng": 72.8, "ldr": 3000, "peak_g": 1,
                "gps_valid": True, "speed_kmh": 20, "dev_status": 15,
                "upload_seq": self.sequence, "fw_version": 200,
            }, True)

    sequence_states = {}
    windows = {"transport-1": []}
    values = iter([500, 500, 501, 1])
    monkeypatch.setattr(worker, "make_source", lambda *_: Source(next(values)))
    transport = db.tables["transports"][0]
    assert asyncio.run(worker.process_transport(transport, {}, windows, sequence_states=sequence_states)) is False
    assert asyncio.run(worker.process_transport(transport, {}, windows, sequence_states=sequence_states)) is False
    assert asyncio.run(worker.process_transport(transport, {}, windows, sequence_states=sequence_states)) is True
    assert db.tables["sensor_readings"][0]["upload_seq"] == 501
    assert db.tables["sensor_readings"][0]["missed_uploads"] == 0
    assert asyncio.run(worker.process_transport(transport, {}, windows, sequence_states=sequence_states)) is True
    assert [row["type"] for row in db.tables["transport_events"]] == [events.DEVICE_ONLINE, events.DEVICE_REBOOTED]


def test_worker_masks_failed_temperature_and_gps_before_alerts_and_storage(monkeypatch):
    db = FakeSupabase()
    seed_transport(db, status="active")
    monkeypatch.setattr(worker, "supabase", db)
    monkeypatch.setattr(poller, "supabase", db)
    monkeypatch.setattr(events, "supabase", db)
    readings = iter([
        {"temp": 5, "hum": 60, "ax": 0, "ay": 0, "az": 1, "tilt": 4,
         "lat": 19.1, "lng": 72.8, "speed_kmh": 20, "ldr": 3000,
         "gps_valid": True, "dev_status": 15, "upload_seq": 500},
        {"temp": 99, "hum": 70, "ax": 0, "ay": 0, "az": 1, "tilt": 4,
         "lat": 19.2, "lng": 72.9, "speed_kmh": 22, "ldr": 3000,
         "gps_valid": False, "dev_status": 10, "upload_seq": 501},
    ])
    class Source:
        def read(self): return sources.ReadingResult(next(readings), True)
    monkeypatch.setattr(worker, "make_source", lambda *_: Source())
    states = {}
    transport = db.tables["transports"][0]
    assert asyncio.run(worker.process_transport(transport, sequence_states=states)) is False
    assert asyncio.run(worker.process_transport(transport, sequence_states=states)) is True
    stored = db.tables["sensor_readings"][0]
    assert stored["temp"] is None and stored["hum"] is None
    assert stored["lat"] is None and stored["lng"] is None and stored["speed_kmh"] is None
    assert not any(alert["type"] == "temperature" for alert in db.tables["alerts"])


def test_worker_masks_failed_motion_fields_before_shock_and_tilt_alerts(monkeypatch):
    db = FakeSupabase()
    seed_transport(db, status="active")
    monkeypatch.setattr(worker, "supabase", db)
    monkeypatch.setattr(poller, "supabase", db)
    monkeypatch.setattr(events, "supabase", db)
    readings = iter([
        {"temp": 5, "hum": 60, "ax": 0, "ay": 0, "az": 1, "tilt": 4,
         "lat": 19.1, "lng": 72.8, "speed_kmh": 20, "ldr": 3000,
         "gps_valid": True, "dev_status": 15, "upload_seq": 500},
        {"temp": 5, "hum": 60, "ax": 1.8, "ay": 0, "az": 0, "tilt": 70,
         "lat": 19.2, "lng": 72.9, "speed_kmh": 22, "ldr": 3000,
         "peak_g": 2.4, "gps_valid": True, "dev_status": 13, "upload_seq": 501},
    ])
    class Source:
        def read(self): return sources.ReadingResult(next(readings), True)
    monkeypatch.setattr(worker, "make_source", lambda *_: Source())
    states = {}
    transport = db.tables["transports"][0]
    assert asyncio.run(worker.process_transport(transport, sequence_states=states)) is False
    assert asyncio.run(worker.process_transport(transport, sequence_states=states)) is True
    stored = db.tables["sensor_readings"][0]
    assert [stored[key] for key in ("ax", "ay", "az", "tilt", "peak_g")] == [None] * 5
    assert not any(alert["type"] in {"acceleration", "tiltAngle"} for alert in db.tables["alerts"])


def test_worker_opens_motion_alerts_when_device_status_is_healthy(monkeypatch):
    db = FakeSupabase()
    seed_transport(db, status="active")
    monkeypatch.setattr(worker, "supabase", db)
    monkeypatch.setattr(poller, "supabase", db)
    monkeypatch.setattr(events, "supabase", db)
    readings = iter([
        {"temp": 5, "hum": 60, "ax": 0, "ay": 0, "az": 1, "tilt": 4,
         "lat": 19.1, "lng": 72.8, "speed_kmh": 20, "ldr": 3000,
         "gps_valid": True, "dev_status": 15, "upload_seq": 500},
        {"temp": 5, "hum": 60, "ax": 1.8, "ay": 0, "az": 0, "tilt": 70,
         "lat": 19.2, "lng": 72.9, "speed_kmh": 22, "ldr": 3000,
         "peak_g": 2.4, "gps_valid": True, "dev_status": 15, "upload_seq": 501},
    ])
    class Source:
        def read(self): return sources.ReadingResult(next(readings), True)
    monkeypatch.setattr(worker, "make_source", lambda *_: Source())
    states = {}
    transport = db.tables["transports"][0]
    assert asyncio.run(worker.process_transport(transport, sequence_states=states)) is False
    assert asyncio.run(worker.process_transport(transport, sequence_states=states)) is True
    assert {alert["type"] for alert in db.tables["alerts"]} == {"acceleration", "tiltAngle"}


def test_cached_simulated_source_tracks_mode_changes_between_ticks(monkeypatch):
    from datetime import datetime, timezone
    db = FakeSupabase()
    seed_transport(db, status="active")
    monkeypatch.setattr(worker, "supabase", db)
    monkeypatch.setattr(poller, "supabase", db)
    monkeypatch.setattr(events, "supabase", db)
    transport = db.tables["transports"][0]
    transport.update(source_type="simulated", temp_mode="cold", started_at=datetime.now(timezone.utc).isoformat())
    states, cache = {}, {}
    assert asyncio.run(worker.process_transport(transport, sequence_states=states, source_cache=cache)) is False
    cached = cache[transport["id"]]
    transport["temp_mode"] = "perfusion"
    assert asyncio.run(worker.process_transport(transport, sequence_states=states, source_cache=cache)) is True
    assert cache[transport["id"]] is cached
    assert cached.mode == "perfusion"
    assert db.tables["sensor_readings"][0]["temp"] >= 20


def test_worker_does_not_reuse_simulated_cache_for_hardware_source(monkeypatch):
    db = FakeSupabase()
    seed_transport(db, status="active")
    monkeypatch.setattr(worker, "supabase", db)
    monkeypatch.setattr(poller, "supabase", db)
    monkeypatch.setattr(events, "supabase", db)
    transport = db.tables["transports"][0]
    calls = []
    class CachedSentinel:
        def read(self): raise AssertionError("non-simulated transport reused simulation source")
    class HardwareSource:
        def read(self): return sources.ReadingResult({"temp": 5}, True)
    def make_source(*_args):
        calls.append(True)
        return HardwareSource()
    monkeypatch.setattr(worker, "make_source", make_source)
    cache = {transport["id"]: CachedSentinel()}
    assert asyncio.run(worker.process_transport(transport, source_cache=cache)) is True
    assert calls == [True]


def test_worker_keeps_v1_readings_without_v2_status_fields(monkeypatch):
    db = FakeSupabase()
    seed_transport(db, status="active")
    monkeypatch.setattr(worker, "supabase", db)
    monkeypatch.setattr(poller, "supabase", db)
    monkeypatch.setattr(events, "supabase", db)
    class Source:
        def read(self): return sources.ReadingResult({"temp": 9, "hum": 60}, True)
    monkeypatch.setattr(worker, "make_source", lambda *_: Source())
    assert asyncio.run(worker.process_transport(db.tables["transports"][0])) is True
    assert db.tables["sensor_readings"][0]["temp"] == 9
    assert [row["type"] for row in db.tables["alerts"]] == ["temperature"]


def test_peak_g_triggers_shock_when_snapshot_magnitude_does_not():
    alerts = evaluate({"ax": 0.02, "ay": 0.0, "az": 1.0, "peak_g": 1.8}, "cold")
    assert alerts == [("acceleration", "High acceleration detected: 1.80g")]
    assert evaluate({"ax": 0.02, "ay": 0.0, "az": 1.0, "peak_g": None}, "cold") == []


def test_sensor_health_uses_device_flags_and_falls_back_when_absent():
    good = {"temp": 5, "hum": 60, "ax": 0, "ay": 0, "az": 1, "tilt": 4,
            "lat": 19.1, "lng": 72.8, "ldr": 3000, "gps_valid": True, "dev_status": 15}
    assert set(evaluate_health([good] * 3).values()) == {"ok"}
    for bit, sensor in ((0, "temp_hum"), (1, "motion"), (2, "gps"), (3, "lid")):
        assert evaluate_health([good, {**good, "dev_status": 15 & ~(1 << bit)}, good])[sensor] == "fault"
    assert evaluate_health([{**good, "gps_valid": False, "dev_status": 11}] * 3)["gps"] == "fault"
    old = {key: value for key, value in good.items() if key not in {"gps_valid", "dev_status"}}
    assert set(evaluate_health([old] * 3).values()) == {"ok"}


def test_simulator_emits_v2_fields_and_sensor_fault_bits():
    from datetime import datetime, timezone
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    normal = sources.SimulatedSource("seed", "cold", start).read(start)
    assert normal.values["gps_valid"] is True
    assert normal.values["dev_status"] == 15
    assert normal.values["fw_version"] == 200
    assert normal.values["upload_seq"] == 0
    faulty = sources.SimulatedSource("seed", "cold", start, faults=True).read(start + timedelta(seconds=83))
    assert faulty.values["temp"] is None
    assert faulty.values["dev_status"] & 1 == 0


def _valid_profile(slug="bench", token_env="BLYNK_TOKEN_BENCH"):
    return {
        "slug": slug, "label": "Bench", "purpose": "bench", "enabled": True,
        "server": "blynk.cloud", "template_id": "TMPL_TEST", "template_name": "OrganTransit",
        "device_name": "Bench Device", "pin_map_version": 1,
        "console_message_limit": 100000, "token_env": token_env,
    }


def test_profile_loader_validates_and_reports_presence_without_value(tmp_path, caplog):
    path = tmp_path / "blynk_profiles.json"
    path.write_text(json.dumps({"schema_version": 1, "profiles": [_valid_profile()]}), encoding="utf-8")
    (tmp_path / ".env").write_text("BLYNK_TOKEN_BENCH=token-canary-value\n", encoding="utf-8")
    registry = load_registry(path, {"BLYNK_TOKEN_BENCH": "token-canary-value"})
    assert registry.token_present == {"bench": True}
    assert "token-canary-value" not in repr(registry)
    with caplog.at_level(logging.INFO):
        assert report_backend_profile("bench", tmp_path) is True
    assert "token-canary-value" not in caplog.text


@pytest.mark.parametrize("document", [
    {"schema_version": 1, "profiles": [{"slug": "bench"}]},
    {"schema_version": 1, "profiles": [_valid_profile(), _valid_profile()]},
    {"schema_version": 1, "profiles": [_valid_profile(token_env="bad-name") ]},
])
def test_profile_validation_rejects_missing_duplicate_or_invalid_fields(document):
    with pytest.raises(ValueError):
        validate_profiles(document)


def test_profile_validation_rejects_bad_token_env_name():
    with pytest.raises(ValueError, match="token_env"):
        validate_profiles({"schema_version": 1, "profiles": [_valid_profile(token_env="x")]})


def test_profile_with_missing_token_is_reported_unconfigured(tmp_path, caplog):
    path = tmp_path / "blynk_profiles.json"
    path.write_text(json.dumps({"schema_version": 1, "profiles": [_valid_profile()]}), encoding="utf-8")
    registry = load_registry(path, {})
    assert registry.token_present == {"bench": False}


def test_settings_reject_poll_interval_faster_than_upload():
    from config import Settings
    with pytest.raises(ValueError, match="BLYNK_POLL_INTERVAL_S"):
        Settings(
            supabase_url="https://example.invalid", supabase_service_role_key="placeholder",
            gemini_api_key="placeholder", blynk_upload_interval_s=5, blynk_poll_interval_s=4,
        )


def test_settings_ignores_unknown_blynk_profile_token_in_env_file(tmp_path):
    from config import Settings
    env_file = tmp_path / ".env"
    env_file.write_text("BLYNK_TOKEN_BENCH=x\n", encoding="utf-8")
    settings = Settings(
        _env_file=env_file,
        supabase_url="https://example.invalid",
        supabase_service_role_key="placeholder",
        gemini_api_key="placeholder",
    )
    assert settings.blynk_backend_profile == "bench"


def test_device_reboot_event_is_not_visible_to_family():
    assert events.DEVICE_REBOOTED in events.EVENT_TYPES
    assert events.DEVICE_REBOOTED not in events.FAMILY_EVENT_TYPES


def test_worker_loop_runs_iteration_then_cancels(monkeypatch):
    class Builder:
        def select(self, *_args): return self
        def eq(self, *_args): return self
        def execute(self): return type("Result", (), {"data": []})()
    class Db:
        calls = 0
        def table(self, _name):
            self.calls += 1
            return Builder()
    db = Db()
    monkeypatch.setattr(worker, "supabase", db)
    monkeypatch.setattr(worker, "acquire_lease", lambda _holder: True)
    monkeypatch.setattr(worker, "report_backend_profile", lambda *_args: True)
    async def cancel_sleep(_delay):
        raise asyncio.CancelledError()
    monkeypatch.setattr(worker.asyncio, "sleep", cancel_sleep)
    assert hasattr(worker.time, "monotonic")
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(worker.worker_loop())
    assert db.calls == 1
