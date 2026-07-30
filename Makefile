.PHONY: test up down logs health

test:
	python3 -m compileall -q ai_gel && python3 -m pytest -q
up:
	docker compose up --build -d
down:
	docker compose down
logs:
	docker compose logs -f ai-gel worker
health:
	curl -fsS http://localhost:$${AI_GEL_PORT:-8083}/health
