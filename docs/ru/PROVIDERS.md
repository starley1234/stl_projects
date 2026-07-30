# AI-GEL: провайдеры LLM/VLM и embedding (RAG)

## Способ 1 (рекомендуемый): статическая конфигурация

Все параметры подключения описываются в **`config/ai_gel.yaml`** (путь переопределяется `AI_GEL_CONFIG`). Провайдеры из конфига автоматически синхронизируются в БД при старте API; секция `embedding` работает **напрямую, без регистрации провайдера** — наиболее частая причина «RAG не подключается» заключалась именно в том, что embedding зависел от отдельно прописываемого `AI_GEL_EMBEDDING_PROVIDER_ID`.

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

## Способ 2: registry через API

`POST /v1/providers` (те же поля). Для embedding укажите переменные `AI_GEL_EMBEDDING_PROVIDER_ID` и `AI_GEL_EMBEDDING_MODEL`, либо сделайте провайдера default — если его `default_model` умеет `/embeddings`, память сама попробует его (проба кешируется).

## Способ 3: локальная Ollama

```bash
ollama pull nomic-embed-text
export AI_GEL_OLLAMA_URL=http://127.0.0.1:11434
# необязательно: AI_GEL_OLLAMA_EMBED_MODEL=nomic-embed-text
```

## Диагностика «RAG не подключается»

```bash
curl http://localhost:8083/health                       # секция embedding: backend + detail
curl http://localhost:8083/v1/memory/embeddings/status  # то же отдельно
curl -X POST http://localhost:8083/v1/memory/embeddings/test   # живой пробный вызов + размерность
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
