#!/usr/bin/env bash
# Automated MySQL 8.0+ (InnoDB) compressed backup with SHA-256 verification and retention pruning.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BACKUP_DIR="${BACKUP_DIR:-$ROOT_DIR/backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
ENV_FILE="${ENV_FILE:-$ROOT_DIR/.env}"

mkdir -p "$BACKUP_DIR"

# Load database coordinates safely without executing shell expansions on spaces
MYSQL_CFG="$("$ROOT_DIR/backend/.venv/bin/python" - "$ENV_FILE" <<'PY'
import shlex, sys
from dotenv import dotenv_values
cfg = dotenv_values(sys.argv[1])
for k in ("MYSQL_HOST", "MYSQL_PORT", "MYSQL_USER", "MYSQL_PASSWORD", "MYSQL_DATABASE"):
    print(f"{k}={shlex.quote(str(cfg.get(k, '') or ''))}")
PY
)"
eval "$MYSQL_CFG"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_SQL="$BACKUP_DIR/${MYSQL_DATABASE}_${STAMP}.sql.gz"
OUT_SHA="${OUT_SQL}.sha256"

MYSQL_PWD="$MYSQL_PASSWORD" mysqldump \
  -h "$MYSQL_HOST" \
  -P "$MYSQL_PORT" \
  -u "$MYSQL_USER" \
  --no-tablespaces \
  --skip-lock-tables \
  --set-gtid-purged=OFF \
  --skip-masking-policies \
  "$MYSQL_DATABASE" | gzip -c > "$OUT_SQL"

if command -v shasum >/dev/null 2>&1; then
  shasum -a 256 "$OUT_SQL" > "$OUT_SHA"
else
  sha256sum "$OUT_SQL" > "$OUT_SHA"
fi

# Prune older rotated snapshots
find "$BACKUP_DIR" -name "${MYSQL_DATABASE}_*.sql.gz*" -type f -mtime +"$RETENTION_DAYS" -delete

echo "Backup created: $OUT_SQL ($(du -h "$OUT_SQL" | awk '{print $1}'))"
echo "Checksum saved: $OUT_SHA"
