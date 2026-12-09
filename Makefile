.DEFAULT_GOAL := help
PG_TEST ?= postgresql://riesgo:riesgo@localhost:5433/riesgo_test

help: ## lista los comandos
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-15s %s\n", $$1, $$2}'

run: ## levanta base + API + interfaz con Docker → http://localhost:8000
	docker compose up --build

down: ## detiene los contenedores (conserva la base)
	docker compose down

reset-db: ## detiene y BORRA la base (volumen)
	docker compose down -v

setup: ## instala dependencias locales (Python con uv, web con npm)
	uv sync
	cd web && npm ci

api: ## API local con recarga (usa .env; sin DATABASE_URL todo queda en memoria)
	uv run uvicorn app.api:app --reload --port 8000

web: ## interfaz en modo desarrollo → http://localhost:5173 (redirige /api a :8000)
	cd web && npm run dev

ingest: ## indexa data/ (solo lo que cambió)
	uv run python -m app.cli ingestar

chat: ## conversación en la terminal, con memoria
	uv run python -m app.cli chat

test: ## pruebas sin red ni llaves (LLM simulado)
	uv run pytest -q

test-pg: ## pruebas + integración con PostgreSQL/pgvector (requiere `make run` o una base)
	TEST_DATABASE_URL=$(PG_TEST) uv run pytest -q

eval: ## evaluación sobre golden.json + casos extra (requiere GEMINI_API_KEY; ~US$0.04)
	uv run python -m evals.run_golden

eval-no-vistos: ## casos no vistos: documentos nuevos, versiones y ataques (requiere GEMINI_API_KEY; ~US$0.19)
	uv run python -m evals.run_no_vistos

lint: ## ruff
	uv run ruff check app evals tests

tunel: ## enlace público temporal (Cloudflare) a la app en :8000; se niega si no pide contraseña
	@test "$$(curl -s -o /dev/null -w '%{http_code}' http://localhost:8000/api/documentos)" = 401 || { \
	  echo "La app en :8000 no está arriba o no pide contraseña: define ACCESO_CLAVE en .env y reiníciala."; exit 1; }
	cloudflared tunnel --url http://localhost:8000 --no-autoupdate

.PHONY: help run down reset-db setup api web ingest chat test test-pg eval eval-no-vistos lint tunel
