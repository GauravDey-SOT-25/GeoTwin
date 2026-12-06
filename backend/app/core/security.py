import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import secrets
from typing import Any
from urllib.parse import urlencode

from fastapi import Depends, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.models.spatial import Project, User

bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    """Hash a password using PBKDF2-HMAC-SHA256 with a 16-byte cryptographic salt."""
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 310_000)
    return f"pbkdf2_sha256$310000${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    if not stored_hash or "$" not in stored_hash:
        return False
    try:
        algo, iter_s, salt, hex_dk = stored_hash.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iters = int(iter_s)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iters)
        return hmac.compare_digest(dk.hex(), hex_dk)
    except Exception:
        return False


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def _asset_signing_key() -> bytes:
    settings = get_settings()
    return hashlib.sha256(f"{settings.APP_SECRET_KEY}:asset-sig-v1".encode("utf-8")).digest()


def create_access_token(user: User) -> str:
    """Create a signed HMAC-SHA256 session JWT for Authorization Bearer headers."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    exp = now + timedelta(minutes=settings.JWT_EXPIRY_MINUTES)
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode("utf-8"))
    payload = _b64url_encode(
        json.dumps(
            {
                "sub": user.id,
                "email": user.email,
                "role": user.role,
                "iat": int(now.timestamp()),
                "exp": int(exp.timestamp()),
            }
        ).encode("utf-8")
    )
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = hmac.new(settings.APP_SECRET_KEY.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64url_encode(sig)}"


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Malformed token")
    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(settings.APP_SECRET_KEY.encode("utf-8"), signing_input, hashlib.sha256).digest()
    actual_sig = _b64url_decode(sig_b64)
    if not hmac.compare_digest(expected_sig, actual_sig):
        raise ValueError("Invalid token signature")
    payload = json.loads(_b64url_decode(payload_b64))
    if payload.get("typ") == "asset_sig":
        raise ValueError("Scoped asset signature cannot be used as a session token")
    if int(payload.get("exp", 0)) < int(datetime.now(timezone.utc).timestamp()):
        raise ValueError("Token expired")
    return payload


def create_scoped_asset_token(
    user_id: str,
    scope: str,
    resource: str,
    ttl_seconds: int | None = None,
) -> str:
    """
    Create a short-lived, single-resource HMAC-SHA256 asset token for <img>, GLB, and download URLs.
    Domain-separated from session JWTs so URL query exposure cannot grant API session access.
    """
    settings = get_settings()
    ttl = ttl_seconds or settings.ASSET_SIGNING_TTL_SECONDS
    now = datetime.now(timezone.utc)
    exp = now + timedelta(seconds=ttl)
    body = _b64url_encode(
        json.dumps(
            {
                "typ": "asset_sig",
                "uid": user_id,
                "scope": scope,
                "res": resource,
                "iat": int(now.timestamp()),
                "exp": int(exp.timestamp()),
            },
            separators=(",", ":"),
        ).encode("utf-8")
    )
    sig = hmac.new(_asset_signing_key(), body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{_b64url_encode(sig)}"


def verify_scoped_asset_token(
    sig_token: str,
    expected_scope: str,
    expected_resource: str | None = None,
) -> dict[str, Any]:
    parts = sig_token.split(".")
    if len(parts) != 2:
        raise ValueError("Malformed asset signature")
    body_b64, sig_b64 = parts
    expected_sig = hmac.new(_asset_signing_key(), body_b64.encode("ascii"), hashlib.sha256).digest()
    if not hmac.compare_digest(expected_sig, _b64url_decode(sig_b64)):
        raise ValueError("Invalid asset signature")
    payload = json.loads(_b64url_decode(body_b64))
    if payload.get("typ") != "asset_sig":
        raise ValueError("Invalid asset token type")
    if int(payload.get("exp", 0)) < int(datetime.now(timezone.utc).timestamp()):
        raise ValueError("Signed asset URL expired")
    if payload.get("scope") != expected_scope:
        raise ValueError("Asset token scope mismatch")
    if expected_resource is not None and payload.get("res") != expected_resource:
        raise ValueError("Asset token resource mismatch")
    return payload


def sign_asset_url(
    base_path: str,
    user_id: str,
    scope: str,
    resource: str,
    extra_params: dict[str, str] | None = None,
) -> str:
    sig = create_scoped_asset_token(user_id=user_id, scope=scope, resource=resource)
    params = dict(extra_params or {})
    params["sig"] = sig
    sep = "&" if "?" in base_path else "?"
    return f"{base_path}{sep}{urlencode(params)}"


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if not creds or not creds.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Sign in with a Bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = decode_access_token(creds.credentials)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired session token: {exc}",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = db.get(User, payload.get("sub"))
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account inactive or not found")
    return user


def resolve_scoped_asset_user(
    *,
    scope: str,
    resource: str,
    sig: str | None,
    legacy_token: str | None,
    creds: HTTPAuthorizationCredentials | None,
    db: Session,
) -> User:
    """
    Authenticate asset download via Authorization Bearer header OR short-lived scoped `?sig=`.
    Explicitly rejects long-lived session JWTs passed via `?token=` query parameters.
    """
    if legacy_token and not sig and not (creds and creds.credentials):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Long-lived session tokens are not accepted in URL query parameters. Use Authorization Bearer or a short-lived scoped ?sig=.",
        )

    if creds and creds.credentials:
        try:
            payload = decode_access_token(creds.credentials)
            uid = payload.get("sub")
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"Invalid session token: {exc}") from exc
    elif sig:
        try:
            payload = verify_scoped_asset_token(sig, expected_scope=scope, expected_resource=resource)
            uid = payload.get("uid")
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"Invalid or expired signed URL: {exc}") from exc
    else:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Asset authentication required (Bearer token or short-lived scoped ?sig=).",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.get(User, uid)
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account inactive or not found")
    return user


def require_roles(*allowed_roles: str):
    def _dep(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role}' does not have permission for this action. Required: {list(allowed_roles)}.",
            )
        return user

    return _dep


def ensure_project_access(db: Session, project_id: str, user: User, write: bool = False) -> Project:
    proj = db.get(Project, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    if user.role != "admin" and proj.user_id != user.id:
        raise HTTPException(status_code=403, detail="Access denied: you do not own this project")
    if write and user.role == "viewer":
        raise HTTPException(status_code=403, detail="Viewer role cannot modify projects or trigger analysis")
    return proj
