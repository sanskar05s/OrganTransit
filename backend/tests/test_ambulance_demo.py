from fastapi.testclient import TestClient

from main import app


def test_public_demo_is_stateless_and_bounded():
    client = TestClient(app)
    response = client.post("/ambulance/demo/evaluate", json={"hr": 150, "spo2": 90})
    assert response.status_code == 200
    assert response.json()["simulated"] is True
    assert response.json()["news2"]["total"] >= 6
    assert client.post("/ambulance/demo/evaluate", json={"hr": 221}).status_code == 422
    assert client.post("/ambulance/demo/evaluate", json={"email": "not-used"}).status_code == 422
