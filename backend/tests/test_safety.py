import os
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from config import Settings
from scripts.check_no_secrets import forbidden_paths


def make_settings(**overrides):
    values = {
        "supabase_url": "https://project.supabase.co",
        "supabase_service_role_key": "test-only",
        "gemini_api_key": "test-only",
        "allowed_origins": "https://frontend.example",
        "_env_file": None,
    }
    values.update(overrides)
    return Settings(**values)


def test_settings_valid_and_origins_parsed():
    cfg = make_settings(allowed_origins="https://a.example, https://b.example")
    assert cfg.allowed_origins == ["https://a.example", "https://b.example"]
    assert cfg.gemini_model == "gemini-3.8-flash"
    assert cfg.run_poller_in_api is False


def test_settings_reject_bad_url_prod_http_and_wildcard():
    with pytest.raises(ValidationError):
        make_settings(supabase_url="project.supabase.co")
    with pytest.raises(ValidationError):
        make_settings(env="prod", allowed_origins="http://localhost:5173")
    with pytest.raises(ValidationError):
        make_settings(env="prod", allowed_origins="*")


def test_security_headers_and_body_limit():
    os.environ.setdefault("SUPABASE_URL", "https://test.supabase.co")
    os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "test-only")
    os.environ.setdefault("GEMINI_API_KEY", "test-only")
    import main
    from fastapi.testclient import TestClient
    with TestClient(main.app) as client:
        response = client.get("/health")
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["Referrer-Policy"] == "no-referrer"
        assert response.headers["X-Frame-Options"] == "DENY"
        large = client.post("/transports", content=b" " * 65537, headers={"content-type": "application/json"})
        assert large.status_code == 413


def test_production_docs_urls_are_disabled():
    import main
    assert main.documentation_urls("prod") == (None, None, None)
    assert main.documentation_urls("dev") == ("/docs", "/redoc", "/openapi.json")


def test_secret_guard_rejects_tracked_secret_patterns(tmp_path):
    (tmp_path / "leak.txt").write_text("-----BEGIN " + "PRIVATE KEY-----")
    assert forbidden_paths(tmp_path, ["backend/.env", "firmware/v1/secrets.h", "leak.txt"]) == [
        "backend/.env", "firmware/v1/secrets.h", "leak.txt",
    ]
    assert forbidden_paths(tmp_path, ["backend/.env.example"]) == []
