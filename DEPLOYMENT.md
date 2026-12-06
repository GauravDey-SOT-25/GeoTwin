# GeoTwin 3D Deployment & Operations Guide

## 1. Architecture & Components
- **Frontend**: React 18 + TypeScript + Vite + MapLibre GL JS + CesiumJS + Three.js (`frontend/`)
- **Backend API**: FastAPI + SQLAlchemy 2 + PyMySQL + GDAL/Rasterio/GeoPandas + ONNX Runtime / PyTorch (`backend/`)
- **Database**: MySQL 8.0+ with InnoDB spatial columns (`SRID 4326`, `SPATIAL INDEX`) in `geospatial_intelligence` (`database/`, `backend/alembic/`)

## 2. Environment Separation & Secrets Management
Three environment templates are provided in Git:
- `.env.development.example`
- `.env.staging.example`
- `.env.production.example`

Never commit `.env`, `backend/.env`, `backups/`, `.pt`/`.onnx`/`.glb` binaries, or `HF_TOKEN`.
Before external deployment:
1. Generate a strong signing secret:
   ```bash
   openssl rand -hex 64
   ```
   Assign it to `APP_SECRET_KEY`.
2. Leave `DEV_DEMO_PASSWORD` empty in staging and production (`APP_ENV=staging` / `APP_ENV=production` skips dev demo password seeding automatically).
3. Restrict `CORS_ORIGINS` strictly to exact deployed frontend origins (comma-separated, no wildcard `*`).

## 3. MySQL 8.0+ Setup & Alembic Migrations
For bare-metal / MySQL Workbench deployments:
1. Provision a dedicated least-privilege MySQL application account scoped solely to `geospatial_intelligence.*`:
   ```sql
   CREATE USER 'geotwin'@'127.0.0.1' IDENTIFIED BY 'STRONG_PASSWORD_HERE';
   GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, REFERENCES, CREATE VIEW, SHOW VIEW, TRIGGER, LOCK TABLES
     ON geospatial_intelligence.* TO 'geotwin'@'127.0.0.1';
   FLUSH PRIVILEGES;
   ```
2. Apply SQL scripts cleanly through MySQL Workbench or run Alembic migrations from `backend/`:
   - `database/01_create_schema.sql`
   - `database/02_spatial_queries_and_views.sql`
   - `database/03_phase3_auth_jobs.sql`
   - `database/04_phase3_indexes.sql`
   Or via Alembic:
   ```bash
   cd backend && source .venv/bin/activate
   alembic upgrade head
   ```

## 4. Local Bare-Metal Run (Apple Silicon Optimized)
```bash
# Terminal 1: FastAPI Backend (uses CoreML / MPS on Apple Silicon)
cd backend && source .venv/bin/activate
uvicorn app.main:app --host 127.0.0.1 --port 8000

# Terminal 2: Frontend Dev Server or Production Preview
cd frontend && npm install && npm run build && npm run preview -- --host 127.0.0.1 --port 5173
```

## 5. Containerized Deployment (`docker-compose.yml`)
On any host with Docker Engine & Compose v2 installed:
```bash
cp .env.production.example .env
# Populate MYSQL_PASSWORD, MYSQL_ROOT_PASSWORD, APP_SECRET_KEY, CORS_ORIGINS, VITE_API_BASE_URL
docker compose up -d --build
```
- MySQL initializes from `database/*.sql` on first volume creation and exposes a healthcheck.
- Backend runs `alembic upgrade head` prior to `uvicorn` startup and recovers any interrupted `async_jobs`.
- Frontend serves the Vite production bundle via hardened Nginx (`frontend/nginx.conf`).

> **Apple Silicon Note**: Linux containers do not expose macOS CoreML/MPS hardware acceleration; containerized backend runs ONNX Runtime on CPU unless deployed on GPU-enabled hosts.

## 6. Frontend Static Hosting on Vercel + GPU/Docker Backend
The `frontend/` directory includes `vercel.json` with SPA rewrites and HTTP security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`). Set `VITE_API_BASE_URL` in Vercel Project Settings to your public HTTPS FastAPI endpoint and add that Vercel URL to `CORS_ORIGINS` on the backend.

## 7. Data Provider Licensing, Attribution & Quotas
- **Esri World Imagery**: Tile caching respects `TILE_CACHE_TTL_SECONDS` (12–24h bounded disk TTL) and surfaces provider attribution (`Esri World Imagery` / sensor metadata) in UI and reports.
- **OpenStreetMap / Overpass & Nominatim**: Enforces `GEOCODER_USER_AGENT`, bounded padding (~35 m), disk TTL caching, retry + multi-mirror fallback, and `© OpenStreetMap contributors (ODbL 1.0)` attribution.
- **Hugging Face (`hotosm/dinov3s-buildings` & `hotosm/vhr-building-segmentation`)**: Preserves upstream license (`MIT` / ODbL-compliant dataset attribution) in `model_registry` and downloadable reports.
