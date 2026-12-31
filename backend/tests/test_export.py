import csv
from io import StringIO
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

import deps
import export
from deps import get_current_user


class ExportQuery:
    def __init__(self, db, table):
        self.db = db
        self.table = table
        self.filters = []
        self.start = 0
        self.end = 999

    def select(self, _columns):
        return self

    def eq(self, column, value):
        self.filters.append((column, value))
        return self

    def order(self, _column):
        return self

    def range(self, start, end):
        self.start, self.end = start, end
        self.db.ranges.append((start, end))
        return self

    def execute(self):
        rows = self.db.tables[self.table]
        rows = [row for row in rows if all(row.get(key) == value for key, value in self.filters)]
        if self.table == "sensor_readings":
            rows.sort(key=lambda row: (row["ts"], row["id"]))
            rows = rows[self.start:self.end + 1]
        return SimpleNamespace(data=[dict(row) for row in rows])


class ExportDB:
    def __init__(self, readings=None):
        self.tables = {
            "transports": [{
                "id": "t1", "doctor_id": "doctor-1", "transport_code": "OT-20261224-A1B2",
                "temp_mode": "cold",
            }],
            "sensor_readings": readings or [],
        }
        self.ranges = []

    def table(self, name):
        return ExportQuery(self, name)


def make_client(monkeypatch, readings=None, user=None):
    db = ExportDB(readings)
    monkeypatch.setattr(export, "supabase", db)
    monkeypatch.setattr(deps, "supabase", db)
    app = FastAPI()
    app.include_router(export.router)
    if user is not None:
        app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app), db


def reading(reading_id, ts=None, **values):
    return {
        "id": reading_id,
        "transport_id": "t1",
        "ts": ts or f"2026-12-24T18:{reading_id // 60:02d}:{reading_id % 60:02d}+00:00",
        "temp": 5.0, "hum": 60.0, "ax": 0.0, "ay": 0.0, "az": 1.0,
        "tilt": 4.0, "lat": 19.0, "lng": 72.0, "ldr": 3000,
        **values,
    }


def test_exports_all_rows_over_multiple_pages(monkeypatch):
    rows = [reading(index) for index in range(2500)]
    client, db = make_client(monkeypatch, rows, {"id": "doctor-1", "role": "doctor"})
    response = client.get("/transports/t1/export.csv")

    assert response.status_code == 200
    parsed = list(csv.reader(StringIO(response.text)))
    assert len(parsed) == 2501
    assert db.ranges == [(0, 999), (1000, 1999), (2000, 2999)]
    assert response.headers["x-csv-has-data"] == "true"


def test_empty_export_has_headers_only_and_safe_filename(monkeypatch):
    client, _db = make_client(monkeypatch, user={"id": "doctor-1", "role": "doctor"})
    response = client.get("/transports/t1/export.csv")

    assert response.status_code == 200
    assert list(csv.reader(StringIO(response.text))) == [[
        "Timestamp", "Temperature(C)", "Humidity(%)", "AccX(g)", "AccY(g)", "AccZ(g)",
        "Angle(deg)", "Latitude", "Longitude", "LDR", "Alert", "PeakG(g)", "Speed(km/h)",
    ]]
    assert response.headers["x-csv-has-data"] == "false"
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    assert response.headers["content-disposition"].startswith('attachment; filename="organ_data_OT-20261224-A1B2_')
    assert response.headers["content-disposition"].endswith('.csv"')


def test_export_rejects_non_owner_and_missing_auth(monkeypatch):
    client, _db = make_client(monkeypatch, user={"id": "doctor-2", "role": "doctor"})
    assert client.get("/transports/t1/export.csv").status_code == 404

    unauthenticated, _db = make_client(monkeypatch)
    assert unauthenticated.get("/transports/t1/export.csv").status_code == 401


def test_export_escapes_fields_keeps_null_empty_and_uses_alert_rules(monkeypatch):
    row = reading(1, ts="2026-12-24T18:00:00+00:00", temp=9.0, hum="=SUM(1,2)", ax=None, ay=None, az=None, tilt=None, lat=None, lng=None, ldr=None)
    client, _db = make_client(monkeypatch, [row], {"id": "doctor-1", "role": "doctor"})
    response = client.get("/transports/t1/export.csv")
    parsed = list(csv.reader(StringIO(response.text)))

    assert response.status_code == 200
    assert parsed[1][2] == "'=SUM(1,2)"
    assert parsed[1][3:10] == ["", "", "", "", "", "", ""]
    assert parsed[1][10] == "temperature"
