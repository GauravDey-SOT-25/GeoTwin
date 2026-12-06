import hashlib
import os
from pathlib import Path
from typing import Any

from app.core.config import get_settings

ALLOWED_ARTIFACT_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".glb", ".gltf"}


class AssetStorageService:
    """
    Object & filesystem storage abstraction for heavy satellite imagery mosaics,
    CV segmentation masks, model checkpoints, and generated 3D glTF meshes.
    Supports durable S3-compatible storage (S3, Cloudflare R2, MinIO, GCS HMAC)
    and local disk storage while storing URIs and SHA-256 checksums in MySQL.
    """

    def __init__(self) -> None:
        self.settings = get_settings()
        self.base_dir = self.settings.DATA_DIR.resolve()

    def register_local_asset(self, file_path: str | Path, object_key: str | None = None) -> dict[str, Any]:
        p = Path(file_path).resolve()
        if not p.exists():
            return {
                "storage_backend": self.settings.ASSET_STORAGE_BACKEND,
                "uri": str(p),
                "size_bytes": None,
                "sha256": None,
            }
        sha = hashlib.sha256()
        size = 0
        with p.open("rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                sha.update(chunk)
                size += len(chunk)

        uri = str(p)
        if self.settings.ASSET_STORAGE_BACKEND in ("s3", "gcs", "minio") and self.settings.S3_BUCKET:
            key = object_key or f"{self.settings.S3_PREFIX.rstrip('/')}/{p.parent.name}/{p.name}"
            self._upload_s3_compatible(p, key)
            uri = f"s3://{self.settings.S3_BUCKET}/{key}"

        return {
            "storage_backend": self.settings.ASSET_STORAGE_BACKEND,
            "uri": uri,
            "size_bytes": size,
            "sha256": sha.hexdigest(),
        }

    def _s3_client(self):
        try:
            import boto3  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "boto3 is required when ASSET_STORAGE_BACKEND is s3/gcs/minio. Install boto3 in backend environment."
            ) from exc
        kwargs: dict[str, Any] = {
            "service_name": "s3",
            "region_name": self.settings.S3_REGION or "auto",
        }
        if self.settings.S3_ENDPOINT_URL:
            kwargs["endpoint_url"] = self.settings.S3_ENDPOINT_URL
        if self.settings.S3_ACCESS_KEY_ID and self.settings.S3_SECRET_ACCESS_KEY:
            kwargs["aws_access_key_id"] = self.settings.S3_ACCESS_KEY_ID
            kwargs["aws_secret_access_key"] = self.settings.S3_SECRET_ACCESS_KEY
        return boto3.client(**kwargs)

    @staticmethod
    def _parse_s3_uri(s3_uri: str) -> tuple[str, str] | None:
        if not s3_uri.startswith("s3://"):
            return None
        bucket, _, key = s3_uri[5:].partition("/")
        if not bucket or not key:
            return None
        return bucket, key

    def _upload_s3_compatible(self, local_path: Path, key: str) -> None:
        client = self._s3_client()
        client.upload_file(str(local_path), self.settings.S3_BUCKET, key)

    def generate_s3_presigned_url(self, s3_uri: str, expires_in: int | None = None) -> str | None:
        parsed = self._parse_s3_uri(s3_uri)
        if not parsed:
            return None
        bucket, key = parsed
        ttl = expires_in or self.settings.ASSET_SIGNING_TTL_SECONDS
        client = self._s3_client()
        return client.generate_presigned_url(
            "get_object",
            Params={"Bucket": bucket, "Key": key},
            ExpiresIn=ttl,
        )

    def ensure_local_copy(self, uri_or_path: str, cache_subdir: str = "s3_cache") -> Path | None:
        parsed = self._parse_s3_uri(uri_or_path)
        if not parsed:
            p = Path(uri_or_path)
            return p if p.is_file() else None
        bucket, key = parsed
        safe_name = hashlib.sha256(uri_or_path.encode("utf-8")).hexdigest()[:16] + "_" + Path(key).name
        dest_dir = (self.base_dir / cache_subdir).resolve()
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / safe_name
        if dest.is_file():
            return dest
        client = self._s3_client()
        client.download_file(bucket, key, str(dest))
        return dest if dest.is_file() else None

    def resolve_download_target(self, uri_or_path: str) -> tuple[Path | None, str | None]:
        """
        Return either (local_path, None) for local artifacts or (None, presigned_s3_url)
        for durable S3-compatible object storage artifacts.
        """
        if uri_or_path.startswith("s3://"):
            ext = Path(uri_or_path).suffix.lower()
            if ext not in ALLOWED_ARTIFACT_EXTENSIONS:
                return None, None
            return None, self.generate_s3_presigned_url(uri_or_path)
        return self.resolve_safe_path(uri_or_path), None

    def resolve_safe_path(self, uri_or_path: str) -> Path | None:
        if uri_or_path.startswith("s3://"):
            return None
        raw = uri_or_path.replace("file://", "").strip()
        if not raw or ".." in Path(raw).parts:
            return None
        candidate = Path(raw)
        target = candidate.resolve() if candidate.is_absolute() else (self.base_dir.parent / candidate).resolve()
        try:
            target.relative_to(self.base_dir)
        except ValueError:
            return None
        if target.suffix.lower() not in ALLOWED_ARTIFACT_EXTENSIONS:
            return None
        if not target.is_file():
            return None
        return target

    def is_writable(self) -> bool:
        try:
            self.base_dir.mkdir(parents=True, exist_ok=True)
            probe = self.base_dir / ".health_write_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return True
        except Exception:
            return False

    def get_disk_usage_summary(self) -> dict[str, Any]:
        total_bytes = 0
        file_count = 0
        if self.base_dir.exists():
            for root, _dirs, files in os.walk(self.base_dir):
                for name in files:
                    fp = Path(root) / name
                    try:
                        total_bytes += fp.stat().st_size
                        file_count += 1
                    except OSError:
                        pass
        return {
            "storage_backend": self.settings.ASSET_STORAGE_BACKEND,
            "data_dir": str(self.base_dir),
            "file_count": file_count,
            "total_mb": round(total_bytes / (1024 * 1024), 2),
            "cache_limit_mb": self.settings.CACHE_MAX_SIZE_MB,
            "retention_days": self.settings.ASSET_RETENTION_DAYS,
        }
