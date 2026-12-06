"""
Asset retention and bounded cache pruner for satellite tile caches and old generated artifacts.
Defaults to --dry-run unless --apply is explicitly passed.
"""
import argparse
import json
from pathlib import Path
import sys
import time

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings


def prune_directory(
    root: Path,
    max_age_days: int,
    max_total_bytes: int | None,
    apply_delete: bool,
) -> dict:
    now = time.time()
    cutoff = now - (max_age_days * 86400)
    entries: list[tuple[float, int, Path]] = []

    if not root.exists():
        return {"root": str(root), "scanned": 0, "deleted": 0, "freed_bytes": 0}

    for p in root.rglob("*"):
        if p.is_file():
            try:
                st = p.stat()
                entries.append((st.st_mtime, st.st_size, p))
            except OSError:
                pass

    to_delete: set[Path] = set()
    for mtime, _size, p in entries:
        if mtime < cutoff:
            to_delete.add(p)

    # Also enforce cache byte budget (oldest first)
    if max_total_bytes is not None:
        remaining = [(m, s, p) for m, s, p in entries if p not in to_delete]
        remaining.sort(key=lambda t: t[0])  # oldest first
        total = sum(s for _m, s, _p in remaining)
        for _m, s, p in remaining:
            if total <= max_total_bytes:
                break
            to_delete.add(p)
            total -= s

    freed = 0
    deleted = 0
    for _m, s, p in entries:
        if p in to_delete:
            freed += s
            deleted += 1
            if apply_delete:
                p.unlink(missing_ok=True)

    return {
        "root": str(root),
        "scanned": len(entries),
        "candidates_or_deleted": deleted,
        "freed_mb": round(freed / (1024 * 1024), 3),
        "applied": apply_delete,
    }


def main() -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Prune aged cache & asset files")
    parser.add_argument("--retention-days", type=int, default=settings.ASSET_RETENTION_DAYS)
    parser.add_argument("--cache-max-mb", type=int, default=settings.CACHE_MAX_SIZE_MB)
    parser.add_argument("--apply", action="store_true", help="Actually delete files (default is dry-run)")
    args = parser.parse_args()

    summary = {
        "cache": prune_directory(
            settings.DATA_DIR / "cache",
            max_age_days=min(args.retention_days, 7),
            max_total_bytes=args.cache_max_mb * 1024 * 1024,
            apply_delete=args.apply,
        ),
        "mosaics": prune_directory(
            settings.DATA_DIR / "mosaics",
            max_age_days=args.retention_days,
            max_total_bytes=None,
            apply_delete=args.apply,
        ),
        "outputs": prune_directory(
            settings.DATA_DIR / "outputs",
            max_age_days=args.retention_days,
            max_total_bytes=None,
            apply_delete=args.apply,
        ),
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
