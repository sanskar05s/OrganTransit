import pytest

from news2 import score


BASE = {"hr": 70, "spo2": 97, "sbp": 120, "rr": 16, "temp_c": 37, "consciousness": "A", "on_oxygen": False}


@pytest.mark.parametrize("field,values,points", [
    ("rr", [8, 9, 11, 12, 20, 21, 24, 25], [3, 1, 1, 0, 0, 2, 2, 3]),
    ("spo2", [91, 92, 93, 94, 95, 96], [3, 2, 2, 1, 1, 0]),
    ("sbp", [90, 91, 100, 101, 110, 111, 219, 220], [3, 2, 2, 1, 1, 0, 0, 3]),
    ("hr", [40, 41, 50, 51, 90, 91, 110, 111, 130, 131], [3, 1, 1, 0, 0, 1, 1, 2, 2, 3]),
    ("temp_c", [35.0, 35.1, 36.0, 36.1, 38.0, 38.1, 39.0, 39.1], [3, 1, 1, 0, 0, 1, 1, 2]),
])
def test_official_news2_parameter_thresholds(field, values, points):
    for value, expected in zip(values, points):
        result = score({**BASE, field: value})
        part = "pulse" if field == "hr" else "temp" if field == "temp_c" else field
        assert result.parts[part] == expected


@pytest.mark.parametrize("consciousness,points", [("A", 0), ("C", 3), ("V", 3), ("P", 3), ("U", 3)])
def test_consciousness_uses_acvpu_mapping(consciousness, points):
    assert score({**BASE, "consciousness": consciousness}).parts["consciousness"] == points


def test_supplemental_oxygen_adds_two_and_air_zero():
    assert score({**BASE, "on_oxygen": True}).parts["air_or_o2"] == 2
    assert score({**BASE, "on_oxygen": False}).parts["air_or_o2"] == 0


@pytest.mark.parametrize("field", ["rr", "spo2", "sbp", "hr", "temp_c", "consciousness", "on_oxygen"])
def test_missing_parameter_is_not_scored_and_marks_result_incomplete(field):
    result = score({**BASE, field: None})
    part = "pulse" if field == "hr" else "temp" if field == "temp_c" else "air_or_o2" if field == "on_oxygen" else field
    assert result.parts[part] is None
    assert part in result.missing
    assert result.complete is False


def test_total_levels_and_red_parameter_precedence():
    assert score(BASE).complete
    assert score({**BASE, "rr": 21, "on_oxygen": True}).level == "low"
    assert score({**BASE, "rr": 25, "on_oxygen": True}).level == "medium"
    assert score({**BASE, "rr": 25, "on_oxygen": True, "spo2": 92}).level == "high"
    assert score(BASE).level == "low"
    assert score({**BASE, "hr": 40}).level == "low_medium"
    assert score({**BASE, "hr": 40, "rr": 25}).level == "medium"
    assert score({**BASE, "hr": 40, "rr": 25, "spo2": 91}).level == "high"
    assert score({**BASE, "hr": 40}).red_params == ["pulse"]


def test_temperature_is_rounded_to_one_decimal_before_scoring():
    assert score({**BASE, "temp_c": 35.04}).parts["temp"] == 3
    assert score({**BASE, "temp_c": 35.05}).parts["temp"] == 1


def test_news2_rejects_under_sixteen_and_invalid_values():
    with pytest.raises(ValueError, match="adult-only"):
        score({**BASE, "age_years": 15})
    with pytest.raises(ValueError, match="consciousness"):
        score({**BASE, "consciousness": "X"})
    with pytest.raises(ValueError, match="boolean"):
        score({**BASE, "on_oxygen": 1})
