.PHONY: install dev test lint typecheck check up down

install:
	uv sync

dev:
	uv run uvicorn labor_ai.main:app --host $${BIND_HOST:-127.0.0.1} --port $${BIND_PORT:-8000} --reload

test:
	uv run pytest

lint:
	uv run ruff check .

typecheck:
	uv run mypy src

check: lint typecheck test

up:
	docker compose up -d db

down:
	docker compose down
