.PHONY: up down backend-test backend-check frontend-check
PY=backend/.venv/Scripts/python

up:
	docker compose up --build
down:
	docker compose down
backend-test:
	cd backend && .venv/Scripts/python -m pytest -q
backend-check:
	cd backend && .venv/Scripts/python -m ruff check . && .venv/Scripts/python -m ruff format --check . && .venv/Scripts/python -m mypy app
frontend-check:
	cd frontend && npm run lint && npm run build
