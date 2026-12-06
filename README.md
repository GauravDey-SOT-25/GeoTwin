# GeoTwin 3D — AI-Powered Geospatial Intelligence & 3D Building Digital Twin Platform

A production-ready geospatial intelligence and 3D building digital twin platform built for Apple Silicon (M2/ARM64), combining **MapLibre GL JS**, **CesiumJS**, **FastAPI**, **MySQL 8.0+ (InnoDB spatial engine)**, **SQLAlchemy + PyMySQL + Alembic**, **GDAL/Rasterio/GeoPandas/Shapely/PyProj**, **Hugging Face `hotosm/dinov3s-buildings`**, **`hotosm/vhr-building-segmentation`**, and a grounded **Hugging Face LLM** orchestration layer.

## Architecture Overview

- **Interactive Map (`frontend/src/components/MapCanvas.tsx`)**: MapLibre GL JS with smooth pan, zoom, pitch (3D tilt), rotation, Esri World Imagery / Hybrid / OSM basemaps, AWS Terrarium 3D DEM terrain, 3D building footprint extrusions, Nominatim geographic search, WGS84 decimal/DMS coordinate validation, and **Terra Draw** polygon/box drawing, vertex editing, and OSM building picking.
- **Database (`database/01_create_schema.sql`, `backend/app/models/spatial.py`)**: MySQL 8.0+ (`InnoDB`) relational + spatial database named `geospatial_intelligence`, managed via **MySQL Workbench** and **Alembic**, containing `users`, `projects`, `geographic_areas`, `buildings`, `imagery_assets`, `reconstruction_3d`, `analysis_results`, and `model_registry` with `POINT`, `POLYGON`, `MULTIPOLYGON`, and `LINESTRING` (`SRID 4326`) and `SPATIAL INDEX` indexes. Large GeoTIFF mosaics, chips, masks, and `.glb` 3D meshes are stored in external file/object storage (`backend/app/services/storage.py`) with URIs and SHA-256 checksums tracked in MySQL.
- **Satellite Imagery & Geospatial Ingestion (`backend/app/services/imagery.py`, `osm_ingestor.py`)**: Downloads and caches satellite tiles, builds georeferenced `EPSG:3857` GeoTIFF mosaics via Rasterio/GDAL, slices 256×256 overlapping sliding-window chips (stride 192 px), queries OpenStreetMap Overpass API for documented buildings/entrances/exits/stairs/roads/vegetation/utilities, and measures ground elevation from Terrarium DEM tiles.
- **Computer Vision & Fine-Tuning (`backend/ml/`, `backend/app/services/cv_pipeline.py`)**:
  - Primary model: [`hotosm/dinov3s-buildings`](https://huggingface.co/hotosm/dinov3s-buildings) (**CC-BY-4.0**) via ONNX Runtime (`CoreMLExecutionProvider` / CPU fallback).
  - Training dataset: [`hotosm/vhr-building-segmentation`](https://huggingface.co/datasets/hotosm/vhr-building-segmentation) (**CC-BY-4.0 / ODbL**) + user-labelled region-specific AOI chips with PyTorch **MPS** acceleration, spatial/photometric augmentations, and ONNX export.
- **3D Reconstruction & CesiumJS Twin (`backend/app/services/reconstruction.py`, `frontend/src/components/DigitalTwinViewer.tsx`)**: Extrudes LOD1/LOD2 exterior building geometry, exports downloadable `.glb` (glTF) 3D meshes via `trimesh`, and renders an interactive CesiumJS digital twin with explicit provenance tags (**MEASURED**, **DOCUMENTED**, **INFERRED**, **UNAVAILABLE**).
- **Safety Analysis & Grounded AI Reporting (`backend/app/services/safety_analyzer.py`, `llm_orchestrator.py`, `reports.py`)**: Evaluates emergency egress road proximity, inter-building separation, documented accessibility, and aerial roof visual maintenance indicators—strictly refusing covert-route or security-vulnerability queries—and generates downloadable Markdown, HTML, and JSON reports.

## Local Setup (Apple MacBook M2 / macOS ARM64)

1. **MySQL 8.0+ & MySQL Workbench Setup**:
   - Open **MySQL Workbench** and connect to your local MySQL 8.0+ server (`127.0.0.1:3306`).
   - Run [`database/01_create_schema.sql`](database/01_create_schema.sql) and [`database/02_spatial_queries_and_views.sql`](database/02_spatial_queries_and_views.sql) directly in MySQL Workbench (or run `./scripts/setup_db.sh`).
2. **Environment Variables**:
   ```bash
   cp .env.example .env
   # Set MYSQL_USER, MYSQL_PASSWORD, MYSQL_DATABASE=geospatial_intelligence in .env
   # Optional: set HF_TOKEN in .env for Hugging Face Inference API LLM reasoning
   ```
3. **System GDAL & Backend Virtual Environment**:
   ```bash
   brew install gdal
   cd backend
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   pip install "GDAL==$(gdal-config --version)"
   alembic upgrade head
   ```
4. **Frontend Dependencies**:
   ```bash
   cd frontend
   npm install
   ```
5. **Run Both Servers**:
   ```bash
   ./scripts/dev.sh
   ```
   - Frontend: `http://127.0.0.1:5173`
   - Backend API Docs: `http://127.0.0.1:8000/docs`

## Running Tests

```bash
cd backend
source .venv/bin/activate
pytest -v
```

## Licensing & Attribution

See [LICENSE_ATTRIBUTION.md](LICENSE_ATTRIBUTION.md) for full attribution details for `hotosm/dinov3s-buildings` (CC-BY-4.0), `hotosm/vhr-building-segmentation` (CC-BY-4.0 / ODbL), OpenStreetMap (ODbL 1.0), and Esri World Imagery.
