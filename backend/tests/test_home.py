from fleet_fake import fleet
from deps import get_current_user
from main import app


def test_doctor_home_counts(fleet):
    client, store, _ = fleet
    store["transports"].extend([{"status": "active"}, {"status": "pending"}])
    store["ambulance_trips"].extend([{"id": "a", "status": "active"},
                                      {"id": "b", "status": "paused"}])
    store["ambulance_latest"].extend([{"trip_id": "a", "level": "medium"},
                                       {"trip_id": "b", "level": "high"}])
    store["ambulance_alerts"].extend([{"trip_id": "a", "resolved": False},
                                      {"trip_id": "a", "resolved": True},
                                      {"trip_id": "closed", "resolved": False}])
    response = client.get("/home/summary")
    assert response.status_code == 200
    assert response.json() == {"organ": {"pending": 1, "active": 1},
                               "ambulance": {"pending": 0, "active": 1, "paused": 1,
                                             "arrived": 0, "open_alerts": 1, "highest_level": "high"}}


def test_home_requires_doctor_and_token(fleet):
    client, _, user = fleet
    user["role"] = "patient_family"
    assert client.get("/home/summary").status_code == 403
    app.dependency_overrides.pop(get_current_user)
    assert client.get("/home/summary").status_code == 401
