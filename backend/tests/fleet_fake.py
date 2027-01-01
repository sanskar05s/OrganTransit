"""Offline PostgREST subset including page caps, CAS and event recording."""
from collections import defaultdict
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import ambulance_db as db
import events
from deps import get_current_user
from main import app


class Query:
    def __init__(self, store, name):
        self.store, self.name = store, name
        self.filters, self.sorts = [], []
        self.bounds = slice(1000)
        self.op = "select"

    def select(self, columns):
        return Query(self.store, self.name)

    def eq(self, key, value):
        self.filters.append(lambda r: r.get(key) == value)
        return self

    def in_(self, key, values):
        self.filters.append(lambda r: r.get(key) in values)
        return self

    def gt(self, key, value):
        self.filters.append(lambda r: r[key] > value)
        return self

    def lt(self, key, value):
        self.filters.append(lambda r: r[key] < value)
        return self

    def is_(self, key, value):
        self.filters.append(lambda r: r.get(key) is None if value == "null" else r.get(key) == value)
        return self

    def gte(self, key, value):
        self.filters.append(lambda r: r[key] >= value)
        return self

    def lte(self, key, value):
        self.filters.append(lambda r: r[key] <= value)
        return self

    def order(self, key, desc=False):
        self.sorts.append((key, desc))
        return self

    def limit(self, count):
        self.bounds = slice(count)
        return self

    def range(self, start, end):
        self.bounds = slice(start, end+1)
        return self

    def insert(self, values):
        self.op, self.values = "insert", dict(values)
        return self

    def update(self, values):
        self.op, self.values = "update", values
        return self

    def delete(self):
        self.op = "delete"
        return self

    def upsert(self, values, on_conflict):
        self.op, self.values = "upsert", values
        return self.eq(on_conflict, values[on_conflict])

    def execute(self):
        table = self.store[self.name]
        rows = [r for r in table if all(f(r) for f in self.filters)] if self.op != "insert" else []
        if self.op == "insert" or (self.op == "upsert" and not rows):
            row = {"id": len(table)+1, "ts": "2026-01-01T00:00:00+00:00", **self.values}
            if self.name == "ambulances":
                row.update(id=str(uuid4()), active=True)
            if self.name == "ambulance_trips":
                row.update(id=str(uuid4()), status="pending", revision=0, link_up=True, sim_before_s=0)
            if self.name == "ambulance_alerts":
                row.update(resolved=False)
            table.append(row)
            rows = [row]
        elif self.op == "delete":
            for row in rows:
                table.remove(row)
        elif self.op != "select":
            for row in rows:
                row.update(self.values)
                if self.name == "ambulance_trips":
                    row["revision"] += 1
        for key, desc in reversed(self.sorts):
            rows.sort(key=lambda r: r.get(key), reverse=desc)
        return SimpleNamespace(data=deepcopy(rows[self.bounds]))


class Store(defaultdict):
    def table(self, name):
        return Query(self, name)

    def rpc(self, name, args):
        assert name == "reset_ambulance_trip"
        old = next(t for t in self["ambulance_trips"] if t["id"] == args["p_trip"])
        old.update(status="aborted", ended_reason="reset")
        row = self.table("ambulance_trips").insert(old).execute().data[0]
        for route in self["ambulance_routes"]:
            if route["trip_id"] == old["id"]:
                self["ambulance_routes"].append({**deepcopy(route), "trip_id": row["id"]})
                break
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=row["id"]))


@pytest.fixture
def fleet(monkeypatch):
    store = Store(list)
    monkeypatch.setattr(db, "supabase", store)
    monkeypatch.setattr(events, "supabase", store)
    user = {"id": "d1", "role": "doctor"}
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: user)
    return TestClient(app), store, user


@pytest.fixture
def trip(fleet):
    client, store, _ = fleet
    unit = client.post("/ambulance/units", json={"call_sign": "AMB-01"}).json()["unit"]
    response = client.post("/ambulance/trips", json={"ambulance_id": unit["id"], "complaint": "chest pain",
                                                    "scenario": "stable", "time_scale": 5})
    assert response.status_code == 201
    return store["ambulance_trips"][0]
