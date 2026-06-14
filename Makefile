DB_URL=postgresql+psycopg://ticketmajor:ticketmajor@localhost:5433/ticketmajor_test
DEV_HOST=0.0.0.0
BACKEND_PORT=8000
FRONTEND_PORT=5173
API_BASE_URL=http://127.0.0.1:$(BACKEND_PORT)
LAN_HOST ?= $(shell hostname -I 2>/dev/null | awk '{print $$1}')
BROWSER_HOST ?= $(if $(LAN_HOST),$(LAN_HOST),localhost)
DOCKER_API_BASE_URL ?= http://$(BROWSER_HOST):$(BACKEND_PORT)

.PHONY: help db-up db-down db-init setup setup-backend setup-frontend backend frontend dev dev-stop docker-dev docker-dev-mobile docker-dev-detached docker-dev-stop docker-dev-logs test test-backend test-frontend test-e2e test-e2e-fullstack test-e2e-mobile test-e2e-concurrency

help:
	@echo "make db-up              Start PostgreSQL"
	@echo "make db-down            Stop PostgreSQL"
	@echo "make db-init            Create database tables if missing"
	@echo "make setup              Install backend and frontend dependencies"
	@echo "make setup-backend      Create .venv and install backend test dependencies"
	@echo "make setup-frontend     Install frontend dependencies and create frontend/.env if missing"
	@echo "make backend            Run FastAPI backend"
	@echo "make frontend           Run Vite frontend"
	@echo "make dev                Show two-terminal dev commands"
	@echo "make dev-stop           Stop stuck local Uvicorn/Vite dev servers"
	@echo "make docker-dev         Run Docker dev stack for desktop and phone testing"
	@echo "make docker-dev-mobile  Alias for docker-dev"
	@echo "make docker-dev-detached Run Docker dev stack in the background"
	@echo "make docker-dev-stop    Stop Docker dev stack"
	@echo "make docker-dev-logs    Follow Docker dev stack logs"
	@echo "make test               Run backend and frontend checks"
	@echo "make test-backend       Run backend pytest suite"
	@echo "make test-frontend      Run frontend lint, tests, and build"
	@echo "make test-e2e           Run real frontend/backend/PostgreSQL Playwright smoke"
	@echo "make test-e2e-concurrency Run HTTP concurrency e2e against FastAPI/PostgreSQL"
	@echo "make test-e2e-mobile    Run mocked Playwright browser/mobile smoke"

db-up:
	docker compose up -d --wait postgres

db-down:
	docker compose down

db-init:
	DATABASE_URL=$(DB_URL) .venv/bin/python -m ticketmajor.db.init_schema

setup: setup-backend setup-frontend

setup-backend:
	python -m venv .venv
	.venv/bin/pip install -e ".[test]"

setup-frontend:
	cd frontend && npm install && (test -f .env || cp .env.example .env)

backend: db-init
	DATABASE_URL=$(DB_URL) .venv/bin/uvicorn ticketmajor.main:app --reload --host $(DEV_HOST) --port $(BACKEND_PORT)

frontend:
	cd frontend && npm run dev -- --host $(DEV_HOST) --port $(FRONTEND_PORT) --strictPort

dev:
	@echo "Run these in separate terminals:"
	@echo "  make backend"
	@echo "  make frontend"

dev-stop:
	@echo "Stopping known local dev servers on ports $(BACKEND_PORT) and $(FRONTEND_PORT) if found..."
	@if ! command -v lsof >/dev/null 2>&1; then \
		echo "lsof is not installed; cannot inspect dev server ports."; \
		exit 0; \
	fi
	@for port in $(BACKEND_PORT) $(FRONTEND_PORT); do \
		pids=$$(lsof -ti tcp:$$port 2>/dev/null || true); \
		for pid in $$pids; do \
			args=$$(ps -p $$pid -o args= 2>/dev/null || true); \
			case "$$args" in \
				*uvicorn*|*vite*|*"npm run dev"*) \
					echo "Stopping pid $$pid on port $$port: $$args"; \
					kill $$pid 2>/dev/null || true; \
					;; \
				*) \
					echo "Skipping pid $$pid on port $$port; not recognized as Uvicorn/Vite."; \
					;; \
			esac; \
		done; \
	done

docker-dev:
	@echo "Frontend: http://localhost:$(FRONTEND_PORT) or http://$(BROWSER_HOST):$(FRONTEND_PORT)"
	@echo "Backend health: $(DOCKER_API_BASE_URL)/health"
	VITE_API_BASE_URL=$(DOCKER_API_BASE_URL) docker compose up --build

docker-dev-mobile: docker-dev

docker-dev-detached:
	@echo "Frontend: http://localhost:$(FRONTEND_PORT) or http://$(BROWSER_HOST):$(FRONTEND_PORT)"
	@echo "Backend health: $(DOCKER_API_BASE_URL)/health"
	VITE_API_BASE_URL=$(DOCKER_API_BASE_URL) docker compose up --build -d --wait

docker-dev-stop:
	docker compose down

docker-dev-logs:
	docker compose logs -f

test: test-backend test-frontend

test-backend:
	TEST_DATABASE_URL=$(DB_URL) .venv/bin/python -m pytest -q -m "not e2e"

test-frontend:
	cd frontend && npm run lint && npm run test && npm run build

test-e2e-mobile:
	cd frontend && npm run e2e

test-e2e: db-up db-init
	cd frontend && DATABASE_URL=$(DB_URL) VITE_API_BASE_URL=$(API_BASE_URL) npm run e2e:fullstack

test-e2e-fullstack: test-e2e

test-e2e-concurrency: db-up db-init
	RUN_HTTP_CONCURRENCY_E2E=1 DATABASE_URL=$(DB_URL) .venv/bin/python -m pytest -q tests/e2e/test_http_concurrency.py
