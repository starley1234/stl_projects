# AI-GEL: провайдеры LLM/VLM и embedding (RAG)

> **Способ по умолчанию — единый `.env`** (см. [CONFIG.md](CONFIG.md)):
> `LOCAL_LLM_URL`/`LOCAL_LLM_MODEL`/`LOCAL_LLM_API_KEY`, `OPENROUTER_*`,
> `EMBEDDING_URL`/`EMBEDDING_MODEL`/`EMBEDDING_DIMENSIONS`/`EMBEDDING_KEY`.
> YAML ниже — **явное переопределение** для per-host тонкой настройки.

## Способ 1 (рекомендуемый): единый `.env`

Минимум для запуска агента (любой OpenAI-совместимый endpoint — LM Studio, Ollama, vLLM):

```ini
LLM_DEFAULT_PROVIDER=local
LOCAL_LLM_URL=http://127.0.0.1:1234/v1
LOCAL_LLM_MODEL=qwen2.5-coder-32b-instruct
LOCAL_LLM_API_KEY=sk-local

EMBEDDING_URL=http://127.0.0.1:1234/v1
EMBEDDING_MODEL=text-embedding-qwen3-embedding-0.6b
EMBEDDING_DIMENSIONS=1024
EMBEDDING_KEY=sk-local
```

Embedding-секция работает **напрямую, без регистрации провайдера** — это устраняет
главную причину «RAG не подключается». **Реестра провайдеров в БД больше нет:**
LLM/VLM/embedding берутся напрямую из `.env`, поэтому работают даже без базы.

## Способ 2: статический YAML (явное переопределение)

Все параметры подключения описываются в **`config/ai_gel.yaml`** (путь переопределяется `AI_GEL_CONFIG`). Если YAML задаёт секцию `providers`/`embedding`, она важнее переменных окружения.

```yaml
providers:
  - name: lmstudio
    kind: openai_compatible          # openai_compatible | openrouter
    base_url: http://127.0.0.1:1234/v1
    api_key_env: LMSTUDIO_API_KEY    # ключ из переменной окружения (рекомендуется)
    # api_key: "..."                 # либо прямо (только локальный стенд)
    default_model: qwen2.5-coder
    is_default: true
    # proxy_env: CORP_PROXY          # прокси из окружения (приоритет)
    # proxy_url: http://proxy.local:8080

embedding:                           # ← RAG embedding подключается здесь
  base_url: http://127.0.0.1:1234/v1
  model: text-embedding-nomic-embed-text-v1.5
  api_key_env: LMSTUDIO_API_KEY
  dimensions: 768                    # до миграции vector(768) оставлять 768

rag: { top_k: 8, hop_depth: 2 }
```

Полный шаблон: `config/ai_gel.example.yaml`.

## Способ 3: registry через API (не используется)

Раньше провайдеров можно было регистрировать через `POST /v1/providers`. Теперь
это **no-op**: провайдеры читаются только из `.env`. Настройте
`LOCAL_LLM_*/OPENROUTER_LLM_*` и перезапустите сервис. Эндпоинт оставлен для
обратной совместимости и возвращает информационное сообщение.

## Способ 4: локальная Ollama

```bash
ollama pull nomic-embed-text
export AI_GEL_OLLAMA_URL=http://127.0.0.1:11434
# необязательно: AI_GEL_OLLAMA_EMBED_MODEL=nomic-embed-text
```

## Диагностика «RAG не подключается»

```bash
curl http://localhost:8117/health                       # секция embedding: backend + detail
curl http://localhost:8117/v1/memory/embeddings/status  # то же отдельно
curl -X POST http://localhost:8117/v1/memory/embeddings/test   # живой пробный вызов + размерность
```

`probe: ok` и `measured_dimension: 768` → память работает семантически. Типичные ошибки:

- модель возвращает другую размерность → ошибка явно скажет `Embedding dimension is N, schema requires 768` — возьмите модель на 768 (nomic-embed-text) или мигрируйте колонку `embedding vector(768)`;
- провайдер без `/embeddings` → статус покажет `fallback` и текст причины из последней пробы;
- ключ не в env → detail покажет `key=none`.

## LM Studio

- URL из Docker Desktop обычно `http://host.docker.internal:1234/v1`, c хоста — `http://127.0.0.1:1234/v1`.
- Включите модели chat/VLM и embedding; `default_model` провайдера используется chat/VLM, `embedding.model` — эмбеддинг.

## OpenRouter

`base_url: https://openrouter.ai/api/v1`, `api_key_env: OPENROUTER_API_KEY`. Embedding-модели OpenAI доступны через тот же endpoint.

## Mock-провайдер для тестов

```bash
python3 tools/mock_llm.py --port 8321 &
```
и секция из `config/ai_gel.example.yaml` — полный контур chat/VLM/embeddings без внешних ключей.
