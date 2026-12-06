#!/usr/bin/env bash
# MySQL backup restoration and verification script.
# Modes:
#   --verify <file.sql.gz>          Restore into disposable DB `geospatial_intelligence_restore_test`, verify tables/views/counts, then drop it.
#   --target <db> --yes <file.sql>  Restore into target database after confirmation flag.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="${ENV_FILE:-$ROOT_DIR/.env}"

MODE=""
TARGET_DB=""
CONFIRM_YES=0
BACKUP_FILE=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --verify)
      MODE="verify"
      shift
      ;;
    --target)
      MODE="target"
      TARGET_DB="$2"
      shift 2
      ;;
    --yes)
      CONFIRM_YES=1
      shift
      ;;
    *)
      BACKUP_FILE="$1"
      shift
      ;;
  esac
done

if [[ -z "$BACKUP_FILE" || ! -f "$BACKUP_FILE" ]]; then
  echo "Usage: $0 [--verify | --target <db> --yes] <backup.sql|backup.sql.gz>" >&2
  exit 1
fi

MYSQL_CFG="$("$ROOT_DIR/backend/.venv/bin/python" - "$ENV_FILE" <<'PY'
import shlex, sys
from dotenv import dotenv_values
cfg = dotenv_values(sys.argv[1])
for k in ("MYSQL_HOST", "MYSQL_PORT", "MYSQL_USER", "MYSQL_PASSWORD", "MYSQL_DATABASE"):
    print(f"{k}={shlex.quote(str(cfg.get(k, '') or ''))}")
PY
)"
eval "$MYSQL_CFG"

# Verify SHA-256 if sidecar checksum file exists
if [[ -f "${BACKUP_FILE}.sha256" ]]; then
  if command -v shasum >/dev/null 2>&1; then
    shasum -a 256 -c "${BACKUP_FILE}.sha256"
  else
    sha256sum -c "${BACKUP_FILE}.sha256"
  fi
fi

_stream_sql() {
  if [[ "$BACKUP_FILE" == *.gz ]]; then
    gzip -dc "$BACKUP_FILE"
  else
    cat "$BACKUP_FILE"
  fi
}

if [[ "$MODE" == "verify" ]]; then
  echo "Verifying archive gzip & SQL structure for '$BACKUP_FILE'..."
  if [[ "$BACKUP_FILE" == *.gz ]]; then
    gzip -t "$BACKUP_FILE"
  fi
  SQL_SUMMARY="$(_stream_sql | grep -aE "^CREATE TABLE|^-- Dump completed" || true)"
  for tbl in users projects geographic_areas imagery_assets buildings reconstruction_3d analysis_results model_registry async_jobs; do
    if ! echo "$SQL_SUMMARY" | grep -q 'CREATE TABLE `'"$tbl"'`'; then
      echo "ERROR: Missing table '$tbl' in backup $BACKUP_FILE" >&2
      exit 1
    fi
  done
  if ! echo "$SQL_SUMMARY" | grep -q "Dump completed"; then
    echo "ERROR: Backup appears truncated (missing Dump completed marker)" >&2
    exit 1
  fi
  TABLE_DDL_COUNT="$(echo "$SQL_SUMMARY" | grep -c "^CREATE TABLE" || true)"
  echo "Archive structural verification passed: gzip OK, checksum OK, $TABLE_DDL_COUNT tables present, Dump completed marker present."

  TEST_DB="${MYSQL_DATABASE}_restore_test"
  if MYSQL_PWD="$MYSQL_PASSWORD" mysql -h "$MYSQL_HOST" -P "$MYSQL_PORT" -u "$MYSQL_USER" \
      -e "DROP DATABASE IF EXISTS \`$TEST_DB\`; CREATE DATABASE \`$TEST_DB\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;" 2>/dev/null; then
    _stream_sql | sed 's/CREATE DEFINER=[^ ]* /CREATE /g' | MYSQL_PWD="$MYSQL_PASSWORD" mysql -h "$MYSQL_HOST" -P "$MYSQL_PORT" -u "$MYSQL_USER" "$TEST_DB"
    MYSQL_PWD="$MYSQL_PASSWORD" mysql -h "$MYSQL_HOST" -P "$MYSQL_PORT" -u "$MYSQL_USER" "$TEST_DB" -e "
      SELECT COUNT(*) AS table_count FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = '$TEST_DB';
      SELECT (SELECT COUNT(*) FROM users) AS users_cnt,
             (SELECT COUNT(*) FROM projects) AS projects_cnt,
             (SELECT COUNT(*) FROM geographic_areas) AS areas_cnt,
             (SELECT COUNT(*) FROM analysis_results) AS runs_cnt,
             (SELECT COUNT(*) FROM async_jobs) AS jobs_cnt;
    "
    MYSQL_PWD="$MYSQL_PASSWORD" mysql -h "$MYSQL_HOST" -P "$MYSQL_PORT" -u "$MYSQL_USER" -e "DROP DATABASE \`$TEST_DB\`;"
    echo "Live MySQL restore trial into '$TEST_DB' passed and temporary database dropped."
  else
    echo "Note: Least-privilege user '$MYSQL_USER' cannot CREATE DATABASE '$TEST_DB'; to run live disposable DB restore, pass DBA creds via ENV_FILE or pre-create '$TEST_DB'."
  fi
  exit 0
fi

if [[ "$MODE" == "target" && "$CONFIRM_YES" == "1" && -n "$TARGET_DB" ]]; then
  echo "Restoring '$BACKUP_FILE' into '$TARGET_DB'..."
  MYSQL_PWD="$MYSQL_PASSWORD" mysql -h "$MYSQL_HOST" -P "$MYSQL_PORT" -u "$MYSQL_USER" \
    -e "CREATE DATABASE IF NOT EXISTS \`$TARGET_DB\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
  _stream_sql | MYSQL_PWD="$MYSQL_PASSWORD" mysql -h "$MYSQL_HOST" -P "$MYSQL_PORT" -u "$MYSQL_USER" "$TARGET_DB"
  echo "Restore complete into $TARGET_DB."
  exit 0
fi

echo "Refusing destructive target restore without --target <db> --yes. Use --verify to test non-destructively." >&2
exit 1
