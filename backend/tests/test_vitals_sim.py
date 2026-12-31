import pytest

from news2 import score
from vitals_sim import COMPLAINTS, PatientProfile, SCENARIOS, SIMULATION_BOUNDS, vitals_at


def profile(seed=12, complaint="chest pain"):
    return PatientProfile(seed=seed, age_years=40, complaint=complaint)


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_vitals_are_deterministic_and_physically_bounded_for_600_minutes(scenario):
    patient = profile()
    for sim_t in range(0, 36_001, 30):
        first = vitals_at(patient, scenario, sim_t)
        assert first == vitals_at(patient, scenario, sim_t)
        for field, (low, high) in SIMULATION_BOUNDS.items():
            assert low <= first[field] <= high
        assert first["sbp"] > first["dbp"]
        assert first["glucose_mmol"] is None


@pytest.mark.parametrize("complaint", sorted(COMPLAINTS))
def test_stable_scenario_remains_news2_low_for_all_complaints(complaint):
    patient = profile(complaint=complaint)
    for sim_t in range(0, 1_801, 30):
        assert score({**vitals_at(patient, "stable", sim_t), "age_years": patient.age_years}).level == "low"


def test_gradual_deterioration_moves_from_low_to_high():
    patient = profile()
    early = score({**vitals_at(patient, "gradual_deterioration", 0), "age_years": patient.age_years})
    middle = score({**vitals_at(patient, "gradual_deterioration", 360), "age_years": patient.age_years})
    late = score({**vitals_at(patient, "gradual_deterioration", 600), "age_years": patient.age_years})
    assert early.level == "low"
    assert middle.total > early.total
    assert late.level == "high"
    assert vitals_at(patient, "gradual_deterioration", 540)["consciousness"] == "C"


def test_sudden_emergency_escalates_and_uses_vtach_only_for_peak():
    patient = profile()
    assert score({**vitals_at(patient, "sudden_emergency", 119), "age_years": patient.age_years}).level == "low"
    assert vitals_at(patient, "sudden_emergency", 140)["rhythm"] == "vtach"
    assert score({**vitals_at(patient, "sudden_emergency", 240), "age_years": patient.age_years}).level == "high"
    assert vitals_at(patient, "stable", 140)["rhythm"] != "vtach"


def test_recovery_waits_for_real_intervention_not_observation():
    patient = profile()
    no_intervention = vitals_at(patient, "recovery_after_intervention", 300, [(0, "observation")])
    assert no_intervention["hr"] > patient.baseline["hr"] + 15
    after_oxygen = vitals_at(patient, "recovery_after_intervention", 300, [(0, "oxygen")])
    assert score({**after_oxygen, "age_years": patient.age_years}).level == "low"
    assert after_oxygen["on_oxygen"] is True


def test_interventions_have_monotonic_effects_and_caps():
    patient = profile()
    base_early = vitals_at(patient, "gradual_deterioration", 180)
    base_later = vitals_at(patient, "gradual_deterioration", 240)
    early = vitals_at(patient, "gradual_deterioration", 180, [(120, "oxygen")])
    later = vitals_at(patient, "gradual_deterioration", 240, [(120, "oxygen")])
    assert early["spo2"] - base_early["spo2"] < later["spo2"] - base_later["spo2"]
    assert later["spo2"] <= 98
    assert base_early["rr"] - early["rr"] < base_later["rr"] - later["rr"]
    assert later["rr"] >= patient.baseline["rr"]

    fluids_early = vitals_at(patient, "gradual_deterioration", 180, [(120, "iv_fluids")])
    fluids_later = vitals_at(patient, "gradual_deterioration", 240, [(120, "iv_fluids")])
    assert fluids_early["sbp"] - base_early["sbp"] < fluids_later["sbp"] - base_later["sbp"]
    assert base_early["hr"] - fluids_early["hr"] < base_later["hr"] - fluids_later["hr"]
    assert fluids_later["hr"] >= patient.baseline["hr"]
    capped_fluids = vitals_at(patient, "stable", 600, [(0, "iv_fluids")])
    assert capped_fluids["sbp"] <= patient.baseline["sbp"] + 10


def test_same_simulation_time_does_not_depend_on_call_count():
    patient = profile()
    expected = vitals_at(patient, "gradual_deterioration", 321.25)
    for _ in range(20):
        vitals_at(patient, "sudden_emergency", 555)
    assert vitals_at(patient, "gradual_deterioration", 321.25) == expected


def test_invalid_scenario_time_intervention_and_age_are_rejected():
    with pytest.raises(ValueError, match="scenario"):
        vitals_at(profile(), "unknown", 0)
    with pytest.raises(ValueError, match="sim_t_s"):
        vitals_at(profile(), "stable", -1)
    with pytest.raises(ValueError, match="intervention"):
        vitals_at(profile(), "stable", 3, [(1, "unknown")])
    with pytest.raises(ValueError, match="age_years"):
        PatientProfile(seed=1, age_years=15, complaint="chest pain")
