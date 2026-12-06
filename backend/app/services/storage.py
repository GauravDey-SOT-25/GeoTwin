import hashlib
from pathlib import Path
from typing import Any

from app.core.config import get_settings

ALLOWED_ARTIFACT_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".glb", ".gltf"}


class AssetStorageService:
    """
    External file/object storage abstraction for heavy satellite imagery mosaics,
    CV segmentation masks, and generated 3D glTF meshes, keeping only URIs and
    checksum/size metadata inside MySQL.
    """

    def __init__(self) -> None:
        self.settings = get_settings()
        self.base_dir = self.settings.DATA_DIR.resolve()

    def register_local_asset(self, file_path: str | Path) -> dict[str, Any]:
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
        return {
            "storage_backend": self.settings.ASSET_STORAGE_BACKEND,
            "uri": str(p),
            "size_bytes": size,
            "sha256": sha.hexdigest(),
        }

    def resolve_safe_path(self, uri_or_path: str) -> Path | None:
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
