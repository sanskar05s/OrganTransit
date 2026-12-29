import asyncio
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

import deps


def test_auth_transport_failure_is_not_reported_as_bad_token(monkeypatch):
    def fail_lookup(_token):
        raise httpx.RemoteProtocolError("test connection reset")

    monkeypatch.setattr(deps.supabase.auth, "get_user", fail_lookup)
    with pytest.raises(HTTPException) as error:
        asyncio.run(deps.get_current_user("Bearer test-token"))
    assert error.value.status_code == 503
    assert error.value.detail == "authentication service temporarily unavailable"


def test_auth_lookup_retries_a_transient_connection_failure(monkeypatch):
    calls = 0

    def flaky_lookup(_token):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.RemoteProtocolError("test connection reset")
        return SimpleNamespace(user=SimpleNamespace(
            id="doctor-1", email="doctor@example.test", email_confirmed_at="verified", confirmed_at=None,
        ))

    monkeypatch.setattr(deps.supabase.auth, "get_user", flaky_lookup)
    monkeypatch.setattr(deps, "_profile_role", lambda _user_id: "doctor")
    result = asyncio.run(deps.get_current_user("Bearer test-token"))
    assert result["id"] == "doctor-1"
    assert result["role"] == "doctor"
    assert calls == 2
