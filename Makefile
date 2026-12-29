.PHONY: sync lint fmt type test test-all cov run

sync:
	uv sync

lint:
	uv run ruff check .
	uv run ruff format --check .

fmt:
	uv run ruff format .
	uv run ruff check --fix .

type:
	uv run python -m mypy src

test:
	uv run python -m pytest -m "not integration and not e2e"

test-all:
	uv run python -m pytest

cov:
	uv run python -m pytest --cov=gogo_travel --cov-report=term-missing -m "not integration and not e2e"

run:
	uv run uvicorn gogo_travel.main:app --host 0.0.0.0 --port 8605 --reload

eval:/n/tuv run python scripts/eval_intent.py
