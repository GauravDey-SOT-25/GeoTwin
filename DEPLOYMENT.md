# GeoTwin 3D Deployment & Operations Guide

## 1. Separated Cloud Production Architecture

```
┌─────────────────────────────────────┐
│   Vercel Static CDN (HTTPS)         │  frontend/ (React + Vite + CesiumJS + Three.js)
│   - vercel.json security headers    │
└──────────────────┬──────────────────┘
                   │ HTTPS + CORS Allowlist + Authorization: Bearer JWT
                   ▼
┌─────────────────────────────────────┐
│   FastAPI API Server (HTTPS Proxy)  │  backend/app/main.py (Uvicorn workers)
│   - FORCE_HTTPS=true, TRUSTED_HOSTS │  - /api/health/live, /api/health/ready, /api/metrics
│   - Short-lived scoped ?sig= (120s) │  - Enqueues async_jobs (JOB_EXECUTION_MODE=external_worker)
└─────────┬──────────────────┬────────┘
          │                  │
          ▼                  ▼
┌───────────────────┐  ┌──────────────────────────────────────┐
│ Managed MySQL 8+  │  │ Persistent Async ML Worker           │
│ (InnoDB SRID 4326)│◄─┤ backend/worker.py (`python -m worker`)│
│ - TLS via         │  │ - Atomic claim (FOR UPDATE SKIP LOCKED)│
│   MYSQL_SSL_CA    │  │ - DINOv3-S ONNX / PyTorch MPS/CPU     │
│ - Least-privilege │  │ - Terrarium DEM + Overpass + GLB mesh │
└───────────────────┘  └──────────────────┬───────────────────┘
                                          ▼
                       ┌──────────────────────────────────────┐
                       │ Scalable Object Storage / Shared Vol │
                       │ - S3 / R2 / MinIO / GCS (`s3://...`) │
                       │ - Local FS (`/app/data`) w/ pruning   │
                       └──────────────────────────────────────┘
```

---

## 2. Environment Separation & Startup Fail-Fast Guards

Three environment templates are tracked in Git:
- `.env.development.example` — local workstation dev (`APP_ENV=development`, `JOB_EXECUTION_MODE=in_process`).
- `.env.staging.example` — staging cloud or multi-process validation (`APP_ENV=staging`, `JOB_EXECUTION_MODE=external_worker`, `FORCE_HTTPS=true`, `LOG_FORMAT=json`).
- `.env.production.example` — production (`APP_ENV=production`, `DEV_DEMO_PASSWORD=`, `ASSET_STORAGE_BACKEND=s3`).

Startup (`Settings.validate_runtime_security()`) **refuses to boot** in `staging`/`production` if:
- `APP_SECRET_KEY` is still the dev placeholder, contains `CHANGE_ME`, or is `< 32` characters.
- `CORS_ORIGINS` is empty or contains `*`.
- `MYSQL_PASSWORD` equals `"password"`.
- `DEV_DEMO_PASSWORD` is non-empty when `APP_ENV=production`.

In `staging` and `production`, default demo accounts (`analyst@geotwin.local`, `admin@geotwin.local`) are **never seeded**. Provision explicit operators via:
```bash
cd backend && source .venv/bin/activate
ADMIN_PASSWORD='StrongUniqueAdminPassword!' python scripts/create_admin.py \
  --email ops@your-org.com --name "GeoTwin Ops Admin" --role admin
```

---

## 3. Scoped Signed Asset URLs vs. Session JWTs

- Long-lived session JWTs are accepted **exclusively** in the `Authorization: Bearer <token>` header and are explicitly rejected in URL query parameters (`?token=...`).
- Binary artifacts (`/api/files/artifact`), `.glb` meshes (`/api/analysis/runs/{id}/mesh`), and assessment reports (`/api/analysis/runs/{id}/report`) accept either `Authorization: Bearer` or short-lived, domain-separated, single-resource HMAC-SHA256 `?sig=` tokens (default TTL `120s`, refreshable via `POST /api/files/sign`).

---

## 4. Managed MySQL 8.0+ Setup, Migrations & Least Privilege

1. Create a dedicated application user scoped only to `geospatial_intelligence.*`:
   ```sql
   CREATE USER 'geotwin'@'%' IDENTIFIED BY 'STRONG_RANDOM_PASSWORD';
   GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, REFERENCES, CREATE VIEW, SHOW VIEW, TRIGGER, LOCK TABLES
     ON geospatial_intelligence.* TO 'geotwin'@'%';
   FLUSH PRIVILEGES;
   ```
2. Set `MYSQL_SSL_CA=/path/to/ca-certificate.pem` to enforce TLS to managed MySQL.
3. Run Alembic migrations before launching API/worker replicas:
   ```bash
   cd backend && source .venv/bin/activate
   alembic upgrade head
   ```

---

## 5. Cloud Provider Evaluation & Selected Staging Architecture

| Tier | Selected Provider | Alternatives Evaluated | Selection Rationale & Baseline Resource Sizing |
|---|---|---|---|
| **Frontend Static CDN** | **Vercel** (`Hobby` / `Pro`, authenticated as `gauravdey`) | Cloudflare Pages, Netlify | Native Vite build support, edge TLS, SPA rewrites & security headers via `frontend/vercel.json`. (`$0/mo` on Hobby for non-commercial staging). |
| **FastAPI API & Persistent Worker** | **Railway** (`backend/railway.api.toml` & `backend/railway.worker.toml`) or **Fly.io** | Render, AWS ECS Fargate, Cloud Run | GeoTwin requires `gdal-bin`/`libgdal-dev`, ONNX Runtime (~900 MB RSS), and a long-running background `python -m worker` polling MySQL `async_jobs` (which serverless Vercel Functions cannot run cleanly). Both Railway & Fly.io support `x86_64`/`ARM64` Dockerfiles, private networking, `2 GB` API + `4 GB` Worker memory, and persistent processes. |
| **Managed MySQL 8.0+ (InnoDB)** | **Railway MySQL 8.4**, **Aiven MySQL**, or **AWS RDS MySQL 8.0+** | PlanetScale / Vitess (excluded) | GeoTwin uses native MySQL `SRID 4326` `POINT`/`POLYGON`/`MULTIPOLYGON`/`LINESTRING` columns, `SPATIAL INDEX`, `ST_Contains`, and `ST_Distance_Sphere`; real InnoDB MySQL 8.0+ with TLS (`MYSQL_SSL_CA`) is required. |
| **Scalable Object Storage** | **Cloudflare R2** or **AWS S3** (`ASSET_STORAGE_BACKEND=s3`) | GCS HMAC, MinIO | Ephemeral containers lose local files on redeploy; storing mosaics, segmentation PNGs, `.glb` meshes, and fine-tuned `.onnx`/`.pt` checkpoints in S3/R2 ensures zero data loss (`$0` egress on Cloudflare R2; presigned short-lived downloads). |

### Frontend (Vercel)
1. Push repository to GitHub (`@GauravDey-SOT-25`) and import `frontend/` into Vercel (team `gauravdey`).
2. `frontend/vercel.json` configures Vite SPA rewrites and security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`).
3. Set Vercel Environment Variable:
   - `VITE_API_BASE_URL=https://api-staging.your-domain.com`

### Backend API & Persistent ML Worker (`ONNX_EXECUTION_PROVIDER=cpu` / `cuda`)
> **Why Backend Must NOT Deploy to Vercel:** FastAPI + GDAL + PyTorch + ONNX Runtime + model dependencies exceed Vercel's 500 MB Serverless Function limit (`LAMBDA_SIZE_EXCEEDED: 6,348.32 MB` when CUDA wheels are included). Vercel is dedicated exclusively to `frontend/` (`dist/`), while `backend/Dockerfile` uses CPU-only PyTorch wheels (`https://download.pytorch.org/whl/cpu`) and deploys as independent Docker containers on Railway.

1. Create a Railway project with **3 services** inside private networking:
   - **MySQL 8.4 (`mysql` template):** InnoDB with `SRID 4326` spatial support; connect API/Worker via `DATABASE_URL` / private host `${{MySQL.MYSQLHOST}}` + TLS where supported.
   - **API service (`backend/railway.api.toml`):** `sh -c 'alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 2'` with readiness probe `/api/health/ready`.
   - **Worker service (`backend/railway.worker.toml`):** `python -m worker` with `JOB_EXECUTION_MODE=external_worker` and `ONNX_EXECUTION_PROVIDER=cpu` (or `cuda` on GPU instances).
2. Configure identical shared environment variables on both API & Worker services:
   - `APP_ENV=staging`, `FORCE_HTTPS=true`, `LOG_FORMAT=json`
   - `CORS_ORIGINS=https://your-vercel-staging-url.vercel.app`
   - `APP_SECRET_KEY=$(openssl rand -hex 64)`
   - `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_DATABASE` (and `MYSQL_SSL_CA` for external managed MySQL TLS)
   - `ASSET_STORAGE_BACKEND=s3`, `S3_BUCKET=geotwin-assets-staging`, `S3_REGION=auto`, `S3_ENDPOINT_URL=https://<CLOUDFLARE_ACCOUNT_ID>.r2.cloudflarestorage.com`, `S3_ACCESS_KEY_ID=...`, `S3_SECRET_ACCESS_KEY=...`
   - Configure an R2 CORS policy on the bucket allowing `GET, HEAD` from `https://your-vercel-staging-url.vercel.app` so CesiumJS / Three.js `.glb` and PNG artifacts follow `307` presigned URLs cleanly.
   - `HF_TOKEN` (optional; deterministic local reporting remains active when unset).

### GitHub Actions CI/CD Secrets & Variables Setup (via `gh` CLI)
Once configured, CI deploys **only** `frontend/` to Vercel and `backend/` API + Worker to Railway:
```bash
# Repository Variables (non-secret URLs & switches)
gh variable set STAGING_DEPLOY_ENABLED --body "true"
gh variable set STAGING_API_URL --body "https://api-staging.your-domain.com"
gh variable set STAGING_FRONTEND_URL --body "https://your-vercel-staging-url.vercel.app"
gh variable set RAILWAY_API_SERVICE --body "geotwin-api"
gh variable set RAILWAY_WORKER_SERVICE --body "geotwin-worker"

# Repository Secrets (never echoed or committed)
gh secret set VERCEL_TOKEN
gh secret set VERCEL_ORG_ID --body "team_DwiGWpW7E3pR6v6gvWfy0Z4W"
gh secret set VERCEL_PROJECT_ID
gh secret set RAILWAY_TOKEN
gh secret set STAGING_DATABASE_URL
gh secret set STAGING_APP_SECRET_KEY
```

---

## 6. Local Docker Desktop on Apple Silicon (ARM64)

Docker Desktop on Apple Silicon uses `/Applications/Docker.app/Contents/Resources/bin/docker` and runs `linux/arm64` natively. Launch the isolated 4-service stack (`geotwin-mysql` on `127.0.0.1:3307`, `geotwin-backend` on `127.0.0.1:8000`, `geotwin-worker`, and non-root `geotwin-frontend` on `127.0.0.1:8080`):
```bash
cp .env.docker.example .env.docker
# Populate MYSQL_PASSWORD, MYSQL_ROOT_PASSWORD, APP_SECRET_KEY, DEV_DEMO_PASSWORD in .env.docker
make compose-config
make compose-build
make up
make ps
```
- **No Port Collision with Host MySQL:** Docker MySQL publishes `127.0.0.1:3307->3306` so native host MySQL (`127.0.0.1:3306`) stays undisturbed. Connect **MySQL Workbench** to `127.0.0.1:3307` (`user: geotwin`, `schema: geospatial_intelligence`).
- **Single Migration Authority:** `./database/*.sql` is NOT double-mounted into `/docker-entrypoint-initdb.d`; `geotwin-backend` executes `alembic upgrade head` (`0001`–`0004`) once prior to startup, and `geotwin-worker` starts after `geotwin-backend` reports healthy.
- **CPU Inference in Linux Containers:** Dockerized services run ONNX Runtime on `CPUExecutionProvider` (`ONNX_EXECUTION_PROVIDER=cpu`). Native macOS host execution continues to use Apple CoreML / PyTorch MPS (`uvicorn` + Vite).

---

## 7. Operational Monitoring, Asset Retention & Backup/Restore Runbook

- **Probes & Telemetry:**
  - `GET /api/health/live` (process alive)
  - `GET /api/health/ready` (MySQL connectivity + writable storage + pool metrics; returns `503` if degraded)
  - `GET /api/metrics` (admin-only HTTP request counters, p50/p95 latencies, DB pool checkout stats, `async_jobs` queue state, disk storage usage)
- **Cache & Asset Pruning:**
  ```bash
  cd backend && source .venv/bin/activate
  python scripts/prune_assets.py              # Dry-run report
  python scripts/prune_assets.py --apply      # Delete files older than ASSET_RETENTION_DAYS / CACHE_MAX_SIZE_MB
  ```
- **Automated MySQL Backups & Verified Restoration:**
  ```bash
  # Create compressed backup + .sha256 sidecar (14-day rotation)
  ./backend/scripts/backup_db.sh

  # Non-destructive restore verification into disposable temp DB
  ./backend/scripts/restore_db.sh --verify backups/geospatial_intelligence_<STAMP>.sql.gz

  # Full target database restore (explicit confirmation required)
  ./backend/scripts/restore_db.sh --target geospatial_intelligence --yes backups/geospatial_intelligence_<STAMP>.sql.gz
  ```

---

## 8. Licensing, Privacy & Compliance
- **Esri World Imagery:** Attribution and native acquisition metadata preserved in MySQL and UI; disk cache bounded by `TILE_CACHE_TTL_SECONDS` and `CACHE_MAX_SIZE_MB`.
- **OpenStreetMap / Overpass & Nominatim:** `GEOCODER_USER_AGENT`, mirror fallback, and `© OpenStreetMap contributors (ODbL 1.0)` preserved.
- **Hugging Face (`hotosm/dinov3s-buildings` & `hotosm/vhr-building-segmentation`):** Attribution & license retained in `model_registry` and downloadable reports.
- **Safety Policy:** Covert access / physical vulnerability inference remains blocked by `llm_orchestrator._check_policy_guardrail`.
