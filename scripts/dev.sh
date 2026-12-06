#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "Starting GeoTwin 3D Backend (FastAPI + MySQL InnoDB) & Frontend (Vite)..."
(
  cd "${ROOT_DIR}/backend"
  source .venv/bin/activate
  uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
) &
BACK_PID=$!

(
  cd "${ROOT_DIR}/frontend"
  npm run dev -- --host 127.0.0.1 --port 5173
) &
FRONT_PID=$!

trap "kill ${BACK_PID} ${FRONT_PID} 2>/dev/null || true" EXIT
wait
