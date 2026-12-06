import time
from fastapi.testclient import TestClient
import pytest

from app.core.config import get_settings
from app.core.security import create_access_token, decode_access_token, hash_password, verify_password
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
