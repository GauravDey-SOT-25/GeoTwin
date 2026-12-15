import time
from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings, get_settings
from app.core.security import (
    create_access_token,
    create_scoped_asset_token,
    decode_access_token,
    hash_password,
    verify_password,
    verify_scoped_asset_token,
)
from app.main import create_app
from app.models.spatial import User
from app.services.storage import AssetStorageService


def test_password_hashing_and_jwt_tamper_detection():
    hashed = hash_password("StrongPass!2026")
    assert hashed.startswith("pbkdf2_sha256$")
    assert verify_password("StrongPass!2026", hashed) is True
    assert verify_password("WrongPass", hashed) is False
    assert verify_password("x", None) is False

    dummy_user = User(id="u-1", email="sec@geotwin.local", full_name="Sec User", role="analyst")
    token = create_access_token(dummy_user)
    claims = decode_access_token(token)
    assert claims["sub"] == "u-1"
    assert claims["role"] == "analyst"

    # Tampered signature must fail
    parts = token.split(".")
    tampered = f"{parts[0]}.{parts[1]}.deadbeef"
    with pytest.raises(ValueError, match="Invalid token signature"):
        decode_access_token(tampered)


def test_storage_path_traversal_and_extension_allowlist():
    svc = AssetStorageService()
    assert svc.resolve_safe_path("../../etc/passwd") is None
    assert svc.resolve_safe_path("/etc/passwd") is None
    assert svc.resolve_safe_path("app/core/config.py") is None

    with TestClient(create_app()) as client:
        settings = get_settings()
        login = client.post(
            "/api/auth/login",
            json={"email": "analyst@geotwin.local", "password": settings.DEV_DEMO_PASSWORD},
        )
        assert login.status_code == 200
        token = login.json()["access_token"]

        bad = client.get("/api/files/artifact?path=../../.env", headers={"Authorization": f"Bearer {token}"})
        assert bad.status_code == 404


def test_security_headers_and_request_size_limit(monkeypatch):
    monkeypatch.setenv("MAX_REQUEST_BODY_BYTES", "70000")
    get_settings.cache_clear()
    try:
        test_app = create_app()
        with TestClient(test_app) as client:
            res = client.get("/api/health")
            assert res.status_code == 200
            assert res.headers.get("X-Content-Type-Options") == "nosniff"
            assert res.headers.get("X-Frame-Options") == "DENY"
            assert res.headers.get("X-Request-ID")

            oversized = "x" * 75000
            too_big = client.post(
                "/api/auth/login",
                content=oversized,
                headers={"Content-Type": "application/json"},
            )
            assert too_big.status_code == 413
    finally:
        monkeypatch.delenv("MAX_REQUEST_BODY_BYTES", raising=False)
        get_settings.cache_clear()


def test_sliding_window_rate_limit_enforced(monkeypatch):
    monkeypatch.setenv("AUTH_RATE_LIMIT_PER_MINUTE", "5")
    get_settings.cache_clear()
    try:
        test_app = create_app()
        with TestClient(test_app) as client:
            statuses = []
            for _ in range(7):
                r = client.post("/api/auth/login", json={"email": "nope@geotwin.local", "password": "bad"})
                statuses.append(r.status_code)
                time.sleep(0.01)
            assert 429 in statuses
    finally:
        monkeypatch.delenv("AUTH_RATE_LIMIT_PER_MINUTE", raising=False)
        get_settings.cache_clear()


def test_scoped_asset_tokens_isolated_from_session_jwt():
    dummy_user = User(id="u-2", email="asset@geotwin.local", full_name="Asset User", role="analyst")
    asset_sig = create_scoped_asset_token(user_id=dummy_user.id, scope="mesh", resource="run-123", ttl_seconds=60)
    claims = verify_scoped_asset_token(asset_sig, expected_scope="mesh", expected_resource="run-123")
    assert claims["uid"] == "u-2"

    # Cross-scope and cross-resource rejected
    with pytest.raises(ValueError):
        verify_scoped_asset_token(asset_sig, expected_scope="report", expected_resource="run-123")
    with pytest.raises(ValueError):
        verify_scoped_asset_token(asset_sig, expected_scope="mesh", expected_resource="run-999")

    # Asset sig cannot be presented as session JWT, nor session JWT as asset sig
    session_jwt = create_access_token(dummy_user)
    with pytest.raises(ValueError):
        verify_scoped_asset_token(session_jwt, expected_scope="mesh", expected_resource="run-123")


def test_staging_production_runtime_security_validators_and_https(monkeypatch):
    # Weak secret rejected in staging
    with pytest.raises(ValueError, match="APP_SECRET_KEY"):
        Settings(
            APP_ENV="staging",
            APP_SECRET_KEY="short",
            CORS_ORIGINS="https://staging.geotwin.example.com",
        ).validate_runtime_security()

    # Wildcard CORS rejected in production
    with pytest.raises(ValueError, match="CORS_ORIGINS"):
        Settings(
            APP_ENV="production",
            APP_SECRET_KEY="a" * 48,
            CORS_ORIGINS="*",
            DEV_DEMO_PASSWORD="",
        ).validate_runtime_security()

    # Non-empty DEV_DEMO_PASSWORD rejected in production
    with pytest.raises(ValueError, match="DEV_DEMO_PASSWORD"):
        Settings(
            APP_ENV="production",
            APP_SECRET_KEY="a" * 48,
            CORS_ORIGINS="https://app.geotwin.example.com",
            DEV_DEMO_PASSWORD="should-be-empty",
        ).validate_runtime_security()

    # Valid staging app with FORCE_HTTPS redirects http X-Forwarded-Proto (exempting /api/health*)
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("APP_SECRET_KEY", "x" * 48)
    monkeypatch.setenv("CORS_ORIGINS", "https://staging.geotwin.example.com")
    monkeypatch.setenv("FORCE_HTTPS", "true")
    monkeypatch.setenv("DEV_DEMO_PASSWORD", "")
    get_settings.cache_clear()
    try:
        test_app = create_app()
        with TestClient(test_app, follow_redirects=False) as client:
            health = client.get("/api/health/live", headers={"X-Forwarded-Proto": "http"})
            assert health.status_code == 200

            plain = client.get("/api/projects", headers={"X-Forwarded-Proto": "http"})
            assert plain.status_code == 308
            assert plain.headers["location"].startswith("https://")

            secure = client.get("/api/projects", headers={"X-Forwarded-Proto": "https"})
            assert secure.status_code == 401
            assert "max-age=" in secure.headers.get("Strict-Transport-Security", "")
    finally:
        for k in ("APP_ENV", "APP_SECRET_KEY", "CORS_ORIGINS", "FORCE_HTTPS", "DEV_DEMO_PASSWORD"):
            monkeypatch.delenv(k, raising=False)
        get_settings.cache_clear()


def test_mysql_tls_health_diagnostics(monkeypatch):
    from app.core.database import check_db_health

    monkeypatch.setenv("MYSQL_SSL_REQUIRE", "true")
    monkeypatch.delenv("MYSQL_SSL_CA", raising=False)
    get_settings.cache_clear()
    try:
        info = check_db_health()
        assert info["status"] == "connected"
        assert info["tls_configured"] is True
        assert info["tls_ca_verified"] is False
        assert "tls_active" in info
        assert "ssl_cipher" in info
    finally:
        monkeypatch.delenv("MYSQL_SSL_REQUIRE", raising=False)
        get_settings.cache_clear()


def test_master_admin_activation_and_config_panel(monkeypatch):
    with TestClient(create_app()) as client:
        # Activate single-user Master Admin directly without login/signup
        act = client.post("/api/auth/master-session")
        assert act.status_code == 200, act.text
        body = act.json()
        assert body["user"]["role"] == "admin"
        headers = {"Authorization": f"Bearer {body['access_token']}"}

        cfg = client.get("/api/admin/config", headers=headers)
        assert cfg.status_code == 200, cfg.text
        data = cfg.json()
        assert data["system"]["single_user_mode"] is True
        assert "ml_and_llm" in data and "geospatial" in data

        # Update threshold via Master Admin config endpoint and restore original
        orig_thresh = data["ml_and_llm"]["cv_probability_threshold"]
        upd = client.patch("/api/admin/config", headers=headers, json={"cv_probability_threshold": 0.55})
        assert upd.status_code == 200
        assert upd.json()["ml_and_llm"]["cv_probability_threshold"] == 0.55
        client.patch("/api/admin/config", headers=headers, json={"cv_probability_threshold": orig_thresh})

    # Verify disabling SINGLE_USER_MODE blocks /master-session
    monkeypatch.setenv("SINGLE_USER_MODE", "false")
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as client:
            dis = client.post("/api/auth/master-session")
            assert dis.status_code == 403
    finally:
        monkeypatch.delenv("SINGLE_USER_MODE", raising=False)
        get_settings.cache_clear()
