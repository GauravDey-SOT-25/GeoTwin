#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${ROOT_DIR}/.env"

if [[ -f "${ENV_FILE}" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
fi

MYSQL_HOST="${MYSQL_HOST:-127.0.0.1}"
MYSQL_PORT="${MYSQL_PORT:-3306}"
MYSQL_USER="${MYSQL_USER:-root}"

echo "Executing MySQL 8.0+ InnoDB spatial schema on ${MYSQL_HOST}:${MYSQL_PORT}..."
if [[ -n "${MYSQL_PASSWORD:-}" ]]; then
  MYSQL_PWD="${MYSQL_PASSWORD}" mysql -h "${MYSQL_HOST}" -P "${MYSQL_PORT}" -u "${MYSQL_USER}" < "${ROOT_DIR}/database/01_create_schema.sql"
  MYSQL_PWD="${MYSQL_PASSWORD}" mysql -h "${MYSQL_HOST}" -P "${MYSQL_PORT}" -u "${MYSQL_USER}" < "${ROOT_DIR}/database/02_spatial_queries_and_views.sql"
else
  mysql -h "${MYSQL_HOST}" -P "${MYSQL_PORT}" -u "${MYSQL_USER}" -p < "${ROOT_DIR}/database/01_create_schema.sql"
  mysql -h "${MYSQL_HOST}" -P "${MYSQL_PORT}" -u "${MYSQL_USER}" -p < "${ROOT_DIR}/database/02_spatial_queries_and_views.sql"
fi

echo "MySQL database 'geospatial_intelligence' is ready."
