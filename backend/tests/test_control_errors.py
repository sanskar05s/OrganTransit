import asyncio

import pytest
from fastapi import HTTPException
from postgrest import APIError as PostgrestAPIError

import control


def test_secrets_status_maps_postgrest_gateway_error_to_503(monkeypatch):
    async def owner_check(*_args):
        return None

    monkeypatch.setattr(control, "require_doctor_for_transport", owner_check)
    monkeypatch.setattr(
        control,
        "_read_with_retry",
        lambda _operation: (_ for _ in ()).throw(PostgrestAPIError({
            "message": "JSON could not be generated",
            "code": 400,
            "details": "Cloudflare returned an invalid upstream response",
        })),
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(control.secrets_status("transport-1", {"id": "doctor-1", "role": "doctor"}))
    assert error.value.status_code == 503
    assert error.value.detail == "database temporarily unavailable"


def test_supabase_shared_http_client_disables_http2():
    from supabase_client import supabase_http_client

    assert supabase_http_client._transport._pool._http2 is False
