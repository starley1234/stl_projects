# AI-GEL — быстрый старт

> 🔧 **Настройка в одном файле `.env`: [CONFIG.md](CONFIG.md)** — LLM, embedding, БД, MCP. Это самодостаточный Docker-проект. Для первого запуска нужны Windows 11 + WSL2 + Docker Desktop или Linux + Docker Compose.

## Запуск за 5 минут

```bash
cd AI-GEL
cp .env.example .env
# Откройте .env: минимум — LOCAL_LLM_URL/MODEL (любой OpenAI-совместимый сервер).
# Поменяйте POSTGRES_PASSWORD перед production-запуском.
docker compose up --build -d
./scripts/doctor.sh
./scripts/acceptance_test.sh
```

После успешного теста:

- Web Lab: `http://localhost:8117/`
- API/Swagger: `http://localhost:8117/docs`
- Health: `http://localhost:8117/health`

Порт меняется в `.env`:

```env
APP_PORT=8117
```

## Первые действия в интерфейсе

1. Откройте Web Lab.
2. Вставьте OpenSCAD-код или используйте демо-модель.
3. Нажмите **Построить и проверить**.
4. Получите STL, PNG, PDF и метрики сетки.
5. Для LLM/VLM добавьте LM Studio или OpenRouter через Swagger (`POST /v1/providers`), затем выберите provider/model в верхней панели Web Lab.

## Проверки

```bash
# Unit tests внутри контейнера
docker compose exec ai-gel python3 -m pytest -q

# Полный HTTP acceptance test
./scripts/acceptance_test.sh

# Логи
docker compose logs -f ai-gel worker
```

## Перед production

Прочитайте последовательно:

1. [DEPLOY_RU.md](DEPLOY_RU.md) — WSL2/Docker/LM Studio;
2. [PROVIDERS.md](PROVIDERS.md) — LM Studio, OpenRouter, proxy, embeddings;
3. [PRODUCTION_RU.md](PRODUCTION_RU.md) — TLS, Caddy, bearer tokens;
4. [ROADMAP_RU.md](ROADMAP_RU.md) — фактический уровень готовности и ограничения.

> CAD и расчёты — инженерные инструменты. Результаты FEA/CFD требуют проверки квалифицированным инженером до производства или safety-critical применения.
