.PHONY: help check-toolchain setup-venv db-create db-migrate dev-sim dev-backend dev-frontend dev-all test lint

PYTHON := $(shell if [ -x .venv/bin/python ]; then echo .venv/bin/python; else echo python3; fi)
ALEMBIC := $(shell if [ -x .venv/bin/alembic ]; then echo .venv/bin/alembic; else echo alembic; fi)
PYTEST := $(shell if [ -x .venv/bin/pytest ]; then echo .venv/bin/pytest; else echo pytest; fi)
RUFF := $(shell if [ -x .venv/bin/ruff ]; then echo .venv/bin/ruff; else echo ruff; fi)

help:
	@echo "4WD AI Vision Rover — Monorepo Runner"
	@echo "  make check-toolchain  Verify Python 3.11+, Node.js, npm, and PostgreSQL"
	@echo "  make setup-venv       Create .venv and install backend/simulator packages"
	@echo "  make db-create        Create native PostgreSQL database 'mars_rover' if missing"
	@echo "  make db-migrate       Run Alembic migrations (upgrade head)"
	@echo "  make dev-sim          Start Virtual Rover Digital Twin (:8080 / :8081)"
	@echo "  make dev-backend      Start FastAPI Control Station Backend (:8000)"
	@echo "  make dev-frontend     Start Next.js Mission Control UI (:3000)"
	@echo "  make dev-all          Start Simulator, Backend, and Frontend concurrently"
	@echo "  make test             Run backend and simulator test suites"
	@echo "  make lint             Run ruff linter on Python code"

check-toolchain:
	@$(PYTHON) --version
	@node --version
	@npm --version
	@psql --version
	@pg_isready

setup-venv:
	@python3 -m venv .venv
	@.venv/bin/pip install --upgrade pip
	@.venv/bin/pip install -e "./backend[dev]" -e "./simulator[dev]"

db-create:
	@psql -lqt | cut -d \| -f 1 | grep -qw mars_rover || createdb mars_rover

db-migrate:
	@cd backend && ../$(ALEMBIC) upgrade head

dev-sim:
	@cd simulator && ../$(PYTHON) run_simulator.py

dev-backend:
	@cd backend && ../$(PYTHON) -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

dev-frontend:
	@cd frontend && npm run dev

dev-all:
	@trap 'kill 0' EXIT; \
	(cd simulator && ../$(PYTHON) run_simulator.py) & \
	(cd backend && ../$(PYTHON) -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload) & \
	(cd frontend && npm run dev) & \
	wait

test:
	@cd backend && ../$(PYTEST) -v

lint:
	@$(RUFF) check backend simulator
