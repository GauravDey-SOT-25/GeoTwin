# GeoTwin 3D — AI-Powered Geospatial Intelligence & Building Digital Twin Platform

Interactive geospatial intelligence and 3D building digital twin platform built with **React 18 + TypeScript + MapLibre GL JS + CesiumJS + Three.js**, **FastAPI**, **MySQL 8.0+ / 8.4 (InnoDB Spatial `SRID 4326`)**, **Hugging Face `hotosm/dinov3s-buildings`** (`ONNX Runtime` CoreML/CPU/CUDA + `PyTorch` MPS/CUDA/CPU fine-tuning), and a dedicated persistent background ML worker.

---

## Service Ports & Environment Separation

| Stack | Service | Port | Notes |
|---|---|---|---|
| **Docker Compose Stack** | React + Nginx Frontend (non-root) | `http://127.0.0.1:8080` | Calls FastAPI on `:8000` |
| **Docker Compose Stack** | FastAPI API (`alembic upgrade head` + Uvicorn) | `http://127.0.0.1:8000` | Health: `/api/health/ready` |
| **Docker Compose Stack** | Persistent ML Worker (`python -m worker`) | *(internal)* | Claims MySQL `async_jobs` atomically (`CPUExecutionProvider`) |
| **Docker Compose Stack** | Docker MySQL 8.4 (`geotwin-mysql`) | `127.0.0.1:3307` | Mapped to `3307` so host MySQL on `3306` never conflicts; connect MySQL Workbench here |
| **Native Apple Silicon Dev** | Host MySQL | `127.0.0.1:3306` | Native launchd MySQL server |
| **Native Apple Silicon Dev** | Vite Dev Server | `http://127.0.0.1:5173` | CoreML / PyTorch MPS accelerated when running backend on host |

---

## Quick Start (Docker Desktop on macOS Apple Silicon M2 or Linux)

1. **Create isolated Docker environment file (excluded from Git):**
   ```bash
   cp .env.docker.example .env.docker
   # Set strong MYSQL_PASSWORD, MYSQL_ROOT_PASSWORD, APP_SECRET_KEY, and DEV_DEMO_PASSWORD inside .env.docker
   ```
2. **Validate, build multi-stage ARM64 images, and start all 4 services:**
   ```bash
   make compose-config
   make compose-build
   make up
   make ps
   ```
3. **Access the platform:**
   - Web Application: `http://127.0.0.1:8080`
   - FastAPI Docs / Readiness: `http://127.0.0.1:8000/api/health/ready`
   - MySQL Workbench (Docker MySQL): Host `127.0.0.1`, Port `3307`, Database `geospatial_intelligence`, Username `geotwin`, Password from `.env.docker`.

---

## Developer Commands (`Makefile`)

- `make compose-config` — validate `docker-compose.yml` syntax and variable interpolation
- `make compose-build` — build multi-stage ARM64/x86 images (`backend`, `worker`, `frontend`)
- `make up` / `make down` / `make ps` / `make logs` — manage full Compose lifecycle (preserves named volumes `mysql_data`, `geotwin_data`, `geotwin_models`)
- `make migrate` — run `alembic upgrade head && alembic current`
- `make test` — run host `pytest -v` suite
- `make test-container` — run deterministic backend test suite inside `geotwin-backend`
- `make frontend-build` — run `tsc --noEmit && npm run build`
- `make backup` / `make restore-verify` — create compressed MySQL backup + SHA-256 checksum and verify archive structure
- `make prune` — dry-run cache & asset retention audit

---

## Native Apple Silicon M2 Development (PyTorch MPS + ONNX CoreML)

Containerized Linux workloads use `ONNX_EXECUTION_PROVIDER=cpu` (`CPUExecutionProvider`) safely across ARM64/x86_64. For hardware-accelerated macOS CoreML inference (`176.71 ms/chip`) and PyTorch MPS fine-tuning:
```bash
cd backend && source .venv/bin/activate
uvicorn app.main:app --host 127.0.0.1 --port 8000

cd frontend && npm run dev -- --host 127.0.0.1 --port 5173
```

---

## Troubleshooting

- **`docker` not found in macOS shell:** Add Docker Desktop CLI to PATH:
  `export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"` (already handled automatically inside `Makefile`).
- **Port `3306` already in use:** Host MySQL occupies `3306`. Compose intentionally publishes container MySQL on **`127.0.0.1:3307`** so both can run side-by-side without conflict.
- **Database migrations:** Schema initialization runs once via `alembic upgrade head` (`0001`–`0004`); `./database` is NOT double-mounted into `/docker-entrypoint-initdb.d`.
- **Attribution & Policy:** Preserves Esri World Imagery metadata, `© OpenStreetMap contributors (ODbL 1.0)`, `hotosm/dinov3s-buildings` (`CC-BY-4.0`), and rejects covert/security vulnerability queries.

For cloud staging architecture (Vercel + Railway/Fly + Managed MySQL TLS + S3/R2), see [DEPLOYMENT.md](DEPLOYMENT.md).
