# Конфигурация AI-GEL (единый `.env`)

AI-GEL настраивается одним файлом **`.env`** в корне проекта. Скопируйте
`.env.example` и заполните нужное:

```bash
cp .env.example .env
```

Все переменные **необязательны** — приложение стартует на безопасных дефолтах.
`.env` **авторитетен**: при дублировании ключа побеждает **первое** определение
(явная настройка не перекрывается «залипшим» примером ниже по файлу).

> YAML-файл `config/ai_gel.yaml` по-прежнему поддерживается как **явный
> переопределитель** (путь через `AI_GEL_CONFIG`). Если в YAML задана секция
> `providers`/`embedding`, она важнее переменных окружения. Для большинства
> развёртываний достаточно `.env`.

---

## Секции

### Приложение
```ini
PROJECT_NAME="AI-GEL"
ENVIRONMENT=development        # development | staging | production
APP_HOST=0.0.0.0
APP_PORT=8117                  # порт приложения; у каждого свой, чтобы не пересекаться
APP_SECRET_KEY=...             # для production (auth/сессии); для localhost можно опустить
```

### LLM-провайдеры
`LLM_DEFAULT_PROVIDER` выбирает приоритетного провайдера. Любой endpoint с
OpenAI-совместимым API подойдёт (LM Studio, Ollama, vLLM, OpenRouter).

```ini
LLM_DEFAULT_PROVIDER=local     # local | openrouter

# Локальный сервер (LM Studio / Ollama / vLLM)
LOCAL_LLM_URL=http://127.0.0.1:1234/v1
LOCAL_LLM_MODEL=qwen2.5-coder-32b-instruct
LOCAL_LLM_API_KEY=sk-local     # LM Studio ключ не проверяет — можно любой

# OpenRouter (облако)
OPENROUTER_LLM_URL=https://openrouter.ai/api/v1
OPENROUTER_MODEL=google/gemini-2.0-flash-lite:preview
OPENROUTER_API_KEY=sk-or-...
```

### Embeddings (семантический поиск / RAG)
Без этой секции всё работает, но поиск идёт по словам, а не по смыслу.

```ini
EMBEDDING_URL=http://127.0.0.1:1234/v1
EMBEDDING_MODEL=text-embedding-qwen3-embedding-0.6b
EMBEDDING_DIMENSIONS=1024      # должно совпадать с моделью; БД адаптируется автоматически
EMBEDDING_KEY=sk-local
```

> При смене размерности AI-GEL на старте автоматически приводит колонки
> `vector(N)` в PostgreSQL к нужному размеру (с потерей старых векторов —
> переингест после смены). Это безопасно и идемпотентно.

### База данных
```ini
DATABASE_URL=postgresql://user:pass@localhost:5432/dbname
```
Принимается также SQLAlchemy-форма `postgresql+asyncpg://...` (приводится к
psycopg автоматически). В Docker — `pgvector/pgvector:pg16`.

> **Где приложение реально подключается — видно в UI**: Продвинутый → ⚙️ Настройки,
> строка `Database :` показывает адрес БД с замаскированным паролем. То же в логе
> старта (`AI-GEL: database — …`). Если там `…@postgres` — используется
> встроенная compose-БД (см. ниже), а не ваш внешний сервер.

**Внешняя БД.** Контейнер должен её «видеть»: `localhost` из контейнера — это сам
контейнер, не хост. На Docker Desktop используйте `host.docker.internal`, в Linux —
адрес БД в сети (или `--network host`).

**Встроенная compose-БД.** Если `DATABASE_URL` не задан, используется встроенный
postgres (`postgresql://ai_gel:<POSTGRES_PASSWORD>@postgres:5432/<POSTGRES_DB>`).
Важно: PostgreSQL читает `POSTGRES_PASSWORD` **только при первой инициализации
тома**. Если вы сменили пароль — сбросьте том:
`docker compose down -v && docker compose up -d --build`.

### Почта, мессенджеры, MCP
```ini
MAIL_SERVER=smtp.test.com
MAIL_PORT=465
MAIL_USERNAME=your-email@test.com
MAIL_PASSWORD=your-app-password
MAIL_FROM_ADDRESS=noreply@example.com
SMTP_USE_SSL=true

TELEGRAM_BOT_TOKEN=123456789:ABCDefGhI...

# Любой MCP_<NAME>_URL подхватывается автоматически (SSE/stdio расширения LLM)
MCP_SEARCH_URL=http://your-mcp-server:8001/sse
#MCP_IMAGE_GEN_URL=http://your-mcp-images:8002/sse
```

### Рабочая папка
```ini
WORKSPACE_PATH=./workspace     # куда складываются артефакты сессий и CAD-задач
```

### Продвинутые переопределения (опционально)
```ini
AI_GEL_SUBPROCESS_TIMEOUT=900          # таймаут subprocess (тяжёлые сборки)
AI_GEL_FREECAD_BIN=/usr/bin/FreeCADCmd # явный путь к FreeCAD (иначе авто-детект)
AI_GEL_AUTH_REQUIRED=false             # true → все /v1/* требуют Bearer-токен
AI_GEL_RATE_LIMIT_RPM=120              # 0 = без лимита
AI_GEL_MAX_BODY_MB=25
AGENT_CLARIFY=auto                     # auto | always | off (уточняющие вопросы агента)
```

---

## Проверка

```bash
curl -s http://localhost:8117/health | python3 -m json.tool
curl -s http://localhost:8117/v1/config | python3 -m json.tool
```

`/health` показывает статус инструментов (openscad/freecad/gmsh/calculix/openfoam),
БД и embedding-бэкенд. `/v1/config` — публичная сводка конфигурации (без секретов),
её же показывает вкладка **Настройки** в продвинутом режиме UI.

### Типичные проблемы

| Симптом | Причина | Решение |
|---|---|---|
| Агент «не думает», эвристика | LLM недоступен | проверьте `LOCAL_LLM_URL`/ключ, что сервер запущен |
| LLM показывает старый URL | дубль `LOCAL_LLM_URL` в `.env` | удалите дублирующие строки (побеждает первая); см. блок «.env raw values» в Настройках |
| RAG: `password authentication failed` | приложение идёт во встроенную compose-БД, а не вашу | задайте `DATABASE_URL` явно; в Настройках видно `Database : …@postgres` |
| RAG: `failed to resolve host`/таймаут | контейнер не видит вашу БД | `localhost`≠хост; используйте `host.docker.internal` (Desktop) или сетевой адрес |
| RAG после смены `POSTGRES_PASSWORD` | postgres не меняет пароль на существующем томе | `docker compose down -v && docker compose up -d --build` |
| `Embedding dimension is N` | размерность не совпала с моделью | узнайте размерность модели, поправьте `EMBEDDING_DIMENSIONS` |
| поиск `fallback` | embedding не подхватился | `EMBEDDING_URL`+`EMBEDDING_MODEL` заданы? |
| RAG: `did not return OpenAI-style embeddings` | embedding-модель не загружена/не та, или URL не OpenAI-совместимый | загрузите embedding-модель в LLM-сервере; проверьте имя модели и что `EMBEDDING_URL` оканчивается на `/v1`; проверьте кнопкой «поиск» в шапке (живой probe) |
| FreeCAD-сборка падает | нет FreeCAD в окружении | установите FreeCAD или `AI_GEL_FREECAD_BIN` |

## Демо без GPU

```bash
python3 tools/mock_llm.py --port 8321 &
# в .env: LOCAL_LLM_URL=http://127.0.0.1:8321/v1, LOCAL_LLM_MODEL=mock-engineer
```
Агент пройдёт весь цикл с заготовленными ответами — удобно посмотреть UI и протоколы.
