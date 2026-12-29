import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sensor_health import evaluate_health


def healthy_reading(**updates):
    result = {
        "temp": 5.0, "hum": 60.0, "ax": 0.0, "ay": 0.0, "az": 1.0,
        "tilt": 4.0, "lat": 19.1, "lng": 72.8, "ldr": 3000,
    }
    result.update(updates)
    return result


def test_health_is_unknown_until_three_readings():
    readings = [healthy_reading(), healthy_reading()]
    assert set(evaluate_health(readings, {"temp_hum": "fault"}).values()) == {"unknown"}


@pytest.mark.parametrize("readings,expected", [
    ([healthy_reading()] * 3, "ok"),
    ([healthy_reading(temp=None, hum=None)] * 3, "stale"),
    ([healthy_reading(temp=81)] * 3, "fault"),
    ([healthy_reading(hum=None)] * 3, "fault"),
])
def test_temperature_health_states(readings, expected):
    health = evaluate_health(readings)
    assert health["temp_hum"] == expected


def test_partial_group_and_gps_zero_are_faults():
    partial = evaluate_health([healthy_reading(lat=None)] * 3)
    zero_gps = evaluate_health([healthy_reading(lat=0, lng=0)] * 3)
    assert partial["gps"] == "fault"
    assert zero_gps["gps"] == "fault"


def test_health_keeps_previous_state_for_inconsistent_recent_samples():
    readings = [healthy_reading(), healthy_reading(temp=81), healthy_reading()]
    assert evaluate_health(readings, {"temp_hum": "ok"})["temp_hum"] == "ok"


def test_lid_and_motion_use_their_group_fields():
    readings = [healthy_reading(tilt=181, ldr=5000)] * 3
    health = evaluate_health(readings)
    assert health["motion"] == "fault"
    assert health["lid"] == "fault"
