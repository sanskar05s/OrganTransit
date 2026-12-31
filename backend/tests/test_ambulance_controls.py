from fleet_fake import fleet, trip


def test_link_only_active_and_department_states(fleet, trip):
    client, store, _ = fleet
    tid = trip["id"]
    assert client.put(f"/ambulance/trips/{tid}/link", json={"up": False}).status_code == 409
    assert client.put(f"/ambulance/trips/{tid}/department", json={"department": "icu"}).status_code == 200
    assert trip["department"] == "icu"
    assert client.put(f"/ambulance/trips/{tid}/department", json={"department": "ward"}).status_code == 422
    trip["status"] = "active"
    assert client.put(f"/ambulance/trips/{tid}/link", json={"up": False}).json()["trip"]["link_up"] is False
    trip["status"] = "paused"
    assert client.put(f"/ambulance/trips/{tid}/link", json={"up": True}).status_code == 409
    trip["status"] = "completed"
    assert client.put(f"/ambulance/trips/{tid}/department", json={"department": None}).status_code == 409
    assert [row["type"] for row in store["ambulance_events"]][-2:] == ["department_set", "link_toggled"]


def test_crew_console_uses_server_sim_clock_and_validates_detail(fleet, trip):
    client, store, user = fleet
    tid = trip["id"]
    url = f"/ambulance/trips/{tid}/interventions"
    assert client.post(url, json={"type": "oxygen"}).status_code == 409
    trip.update(status="paused", sim_before_s=123.5)
    response = client.post(url, json={"type": "oxygen", "detail": "  mask applied  "})
    assert response.status_code == 201
    item = response.json()["intervention"]
    assert item["sim_t_s"] == 123.5 and item["detail"] == "mask applied"
    assert item["recorded_by"] == user["id"] and item["on_behalf_of_crew"] is True
    assert client.post(url, json={"type": "medication", "detail": "bad\nline"}).status_code == 422
    assert client.post(url, json={"type": "medication", "detail": "x" * 201}).status_code == 422
    assert client.post(url, json={"type": "medication", "sim_t_s": 0}).status_code == 422
    trip["status"] = "arrived"
    assert client.post(url, json={"type": "observation"}).status_code == 201
    trip["status"] = "aborted"
    assert client.post(url, json={"type": "observation"}).status_code == 409
    assert [row["type"] for row in store["ambulance_events"]].count("intervention_recorded") == 2


def test_crew_console_requires_doctor(fleet, trip):
    client, _, user = fleet
    user["role"] = "patient_family"
    assert client.post(f"/ambulance/trips/{trip['id']}/interventions", json={"type": "oxygen"}).status_code == 403
