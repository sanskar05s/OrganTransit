import httpx
import pytest
from fastapi import HTTPException

from ors import ORS_ENDPOINT, get_route


def test_ors_success_uses_lon_lat_and_auth_header_without_returning_key():
    captured = {}

    def handler(request):
        captured["url"] = str(request.url)
        captured["auth"] = request.headers["Authorization"]
        captured["body"] = request.read()
        return httpx.Response(200, json={"features": [{
            "geometry": {"coordinates": [[72.0, 19.0], [72.1, 19.1]]},
            "properties": {"summary": {"distance": 1000, "duration": 120}},
        }]})

    result = get_route((19.0, 72.0), (19.1, 72.1), "test-key-value", httpx.MockTransport(handler))
    assert captured["url"] == ORS_ENDPOINT
    assert captured["auth"] == "test-key-value"
    assert b'[[72.0,19.0],[72.1,19.1]]' in captured["body"]
    assert result["geometry"] == [[19.0, 72.0], [19.1, 72.1]]
    assert result["distance_m"] == 1000
    assert "test-key-value" not in repr(result)


def test_ors_provider_error_maps_to_502_without_disclosing_key():
    transport = httpx.MockTransport(lambda _request: httpx.Response(400, text="private provider detail"))
    with pytest.raises(HTTPException) as error:
        get_route((19.01, 72.01), (19.11, 72.11), "private-key", transport)
    assert error.value.status_code == 502
    assert "private-key" not in error.value.detail
    assert "private provider detail" not in error.value.detail


def test_ors_timeout_retries_once_then_maps_to_503():
    calls = []

    def handler(_request):
        calls.append(True)
        raise httpx.ReadTimeout("private-key should not surface")

    with pytest.raises(HTTPException) as error:
        get_route((18.91, 72.21), (19.21, 72.51), "private-key", httpx.MockTransport(handler))
    assert error.value.status_code == 503
    assert len(calls) == 2
    assert "private-key" not in error.value.detail

