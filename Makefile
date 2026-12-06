# GeoTwin 3D — Developer & Docker Compose Operations

export PATH := /Applications/Docker.app/Contents/Resources/bin:$(PATH)
DOCKER_BIN ?= $(shell if [ -x /Applications/Docker.app/Contents/Resources/bin/docker ]; then echo /Applications/Docker.app/Contents/Resources/bin/docker; else command -v docker; fi)
ENV_DOCKER ?= .env.docker
COMPOSE := $(DOCKER_BIN) compose --env-file $(ENV_DOCKER)

.PHONY: help compose-config compose-build up down restart logs ps migrate test test-container frontend-build backup restore-verify prune

help:
	@echo "GeoTwin 3D Developer Commands:"
	@echo "  make compose-config   Validate docker-compose.yml with .env.docker"
	@echo "  make compose-build    Build multi-stage ARM64/x86 container images"
	@echo "  make up               Start MySQL (3307), FastAPI (8000), Worker, and Frontend (8080)"
	@echo "  make down             Stop containers (preserves named volumes)"
	@echo "  make ps               Show container health & port mappings"
	@echo "  make logs             Tail logs across all Compose services"
	@echo "  make migrate          Run Alembic migrations inside backend container"
	@echo "  make test             Run host backend pytest suite"
	@echo "  make test-container   Run deterministic pytest suite inside backend container"
	@echo "  make frontend-build   Type-check and build frontend dist/"
	@echo "  make backup           Create timestamped host MySQL backup + SHA-256"
	@echo "  make restore-verify   Verify latest MySQL backup archive integrity"
	@echo "  make prune            Dry-run cache & asset retention pruner"

compose-config:
	$(COMPOSE) config -q && echo "Compose configuration valid."

compose-build:
	$(COMPOSE) build

up:
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

restart:
	$(COMPOSE) restart

ps:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs -f --tail=100

migrate:
	$(COMPOSE) exec backend alembic upgrade head && $(COMPOSE) exec backend alembic current

test:
	cd backend && . .venv/bin/activate && pytest -v

test-container:
	$(COMPOSE) exec -T backend pytest -v -k "not test_full_live_pipeline_overpass_dinov3s_3d_mysql_persistence"

frontend-build:
	cd frontend && npx tsc --noEmit && npm run build

backup:
	./backend/scripts/backup_db.sh

restore-verify:
	@LATEST=$$(ls -t backups/geospatial_intelligence_*.sql.gz | head -n 1); \
	./backend/scripts/restore_db.sh --verify "$$LATEST"

prune:
	cd backend && . .venv/bin/activate && python scripts/prune_assets.py
