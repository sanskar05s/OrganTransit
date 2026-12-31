import csv
from datetime import datetime, timedelta, timezone
from io import StringIO

from ambulance_report import build_summary
from fleet_fake import fleet, trip


NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def reading(number, seconds, total, hr):
    return {"id": number, "ts": (NOW + timedelta(seconds=seconds)).isoformat(),
            "sim_t_s": seconds, "news2": total, "parts": {}, "hr": hr, "spo2": None,
            "sbp": 120, "dbp": 80, "rr": 16, "temp_c": 37, "consciousness": "A",
            "on_oxygen": False, "rhythm": "sinus"}


def test_hand_computed_summary_with_gap_alert_and_intervention(fleet, trip):
    trip.update(status="active", active_since=NOW.isoformat(), started_at=NOW.isoformat(), time_scale=1)
    rows = [reading(1, 0, 0, None), reading(2, 5, 5, 100), reading(3, 25, 7, 120)]
    alerts = [{"id": 1, "ts": rows[1]["ts"], "alert_key": "news2_level", "severity": "urgent",
               "resolved": True, "resolved_at": rows[2]["ts"]}]
    interventions = [{"ts": rows[1]["ts"], "sim_t_s": 5, "type": "oxygen", "detail": None,
                      "recorded_by": "d1", "on_behalf_of_crew": True}]
    result = build_summary(trip, {"call_sign": "AMB-01"}, None, rows, alerts, interventions, [],
                           {"d1": "Doctor"}, NOW + timedelta(seconds=25))
    assert result["initial"]["hr"] is None and result["latest"]["hr"] == 120
    assert result["ranges"]["hr"]["min"] == 100
    assert result["news2"]["seconds_by_level"] == {"low": 5, "low_medium": 0, "medium": 10, "high": 0}
    assert result["news2"]["transitions"] == [
        {"ts": rows[1]["ts"], "from": "low", "to": "medium"},
        {"ts": rows[2]["ts"], "from": "medium", "to": "high"}]
    assert result["connection"]["gaps"][0]["seconds"] == 10
    assert result["connection"]["online_pct"] == 60
    assert result["interventions"][0]["recorded_by_name"] == "Doctor"
    assert result["alerts"]["total"] == 1


def test_summary_and_csv_page_2500_rows(fleet, trip):
    client, store, user = fleet
    tid = trip["id"]
    store["ambulance_readings"] = [{**reading(i + 1, i, i % 8, 80), "trip_id": tid}
                                    for i in range(2501)]
    data = client.get(f"/ambulance/trips/{tid}/summary").json()
    assert data["initial"]["sim_t_s"] == 0 and data["latest"]["sim_t_s"] == 2500
    response = client.get(f"/ambulance/trips/{tid}/export.csv")
    parsed = list(csv.reader(StringIO(response.text)))
    assert response.status_code == 200 and len(parsed) == 2502
    assert response.headers["x-csv-has-data"] == "true"
    assert response.headers["content-disposition"].startswith('attachment; filename="ambulance_AT-')
    user["role"] = "patient_family"
    assert client.get(f"/ambulance/trips/{tid}/summary").status_code == 403
    assert client.get(f"/ambulance/trips/{tid}/export.csv").status_code == 403


def test_empty_and_formula_safe_csv(fleet, trip):
    client, store, _ = fleet
    tid = trip["id"]
    assert client.get(f"/ambulance/trips/{tid}/summary").json()["initial"] is None
    empty = client.get(f"/ambulance/trips/{tid}/export.csv")
    assert len(list(csv.reader(StringIO(empty.text)))) == 1
    assert empty.headers["x-csv-has-data"] == "false"
    store["ambulance_readings"].append({**reading(1, 0, 0, 80), "trip_id": tid,
                                       "rhythm": '=1+2', "temp_c": -1})
    row = list(csv.reader(StringIO(client.get(f"/ambulance/trips/{tid}/export.csv").text)))[1]
    assert row[10] == "'=1+2" and row[7] == "'-1"


def test_transitions_are_capped_and_nulls_not_zero(fleet, trip):
    rows = [reading(i + 1, i, 0 if i % 2 else 7, None) for i in range(120)]
    result = build_summary(trip, None, None, rows, [], [], [], {}, NOW)
    assert len(result["news2"]["transitions"]) == 50
    assert result["ranges"]["hr"]["min"] is None
    assert result["ranges"]["hr"]["max"] is None
