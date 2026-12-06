import hashlib
import json
import time
from pathlib import Path
from typing import Any


class DiskTTLCache:
    """Simple, corruption-safe JSON/bytes TTL cache on local disk for geospatial API responses."""

    def __init__(self, cache_dir: Path, default_ttl_seconds: int = 86400) -> None:
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.default_ttl = default_ttl_seconds

    def _key_path(self, namespace: str, key: str, ext: str = "json") -> Path:
        digest = hashlib.sha256(f"{namespace}:{key}".encode("utf-8")).hexdigest()
        ns_dir = self.cache_dir / namespace
        ns_dir.mkdir(parents=True, exist_ok=True)
        return ns_dir / f"{digest}.{ext}"

    def get_json(self, namespace: str, key: str, ttl: int | None = None) -> Any | None:
        path = self._key_path(namespace, key, "json")
        if not path.exists():
            return None
        max_age = self.default_ttl if ttl is None else ttl
        if time.time() - path.stat().st_mtime > max_age:
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None

    def set_json(self, namespace: str, key: str, value: Any) -> None:
        path = self._key_path(namespace, key, "json")
        tmp_path = path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(value), encoding="utf-8")
        tmp_path.replace(path)

    def get_bytes(self, namespace: str, key: str, ttl: int | None = None) -> bytes | None:
        path = self._key_path(namespace, key, "bin")
        if not path.exists():
            return None
        max_age = self.default_ttl if ttl is None else ttl
        if time.time() - path.stat().st_mtime > max_age:
            return None
        return path.read_bytes()

    def set_bytes(self, namespace: str, key: str, data: bytes) -> Path:
        path = self._key_path(namespace, key, "bin")
        tmp_path = path.with_suffix(".tmp")
        tmp_path.write_bytes(data)
        tmp_path.replace(path)
        return path
