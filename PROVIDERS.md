# AI providers: LM Studio and OpenRouter

AI-GEL stores only a reference to an environment variable containing a secret. It never puts API keys in PostgreSQL, browser cookies, job files, logs, or API responses.

## Provider model

Any provider implementing the OpenAI-compatible endpoints is supported:

- `GET /v1/models`
- `POST /v1/chat/completions`

Provider configuration lives in PostgreSQL. A provider can be enabled/disabled, marked as the system default, and assigned a default model. The browser may override provider/model for the current work; that selection is stored only in browser cookies (`aigel_provider`, `aigel_model`).

## LM Studio (local)

1. Start LM Studio server with OpenAI-compatible API enabled, normally `http://host.docker.internal:1234/v1` from Docker Desktop.
2. Load an LLM/VLM model. For visual auditing select a VLM that supports OpenAI image-url content.
3. Add the provider after AI-GEL is running:

```bash
curl -X POST http://localhost:8000/v1/providers \
  -H 'content-type: application/json' \
  -d '{
    "name":"LM Studio local",
    "kind":"openai_compatible",
    "base_url":"http://host.docker.internal:1234/v1",
    "is_default":true,
    "default_model":"your-loaded-model-id"
  }'
```

No API key is needed for a typical local LM Studio server. The selected provider/model then appears in the web header and is persisted per browser in cookies.

## OpenRouter

1. Put the secret in `.env` beside `compose.yaml` (never commit this file):

```env
OPENROUTER_API_KEY=sk-or-v1-...
```

2. Add `env_file: .env` to the `ai-gel` service in a production override, or export the variable before `docker compose up`.
3. Register it:

```bash
curl -X POST http://localhost:8000/v1/providers \
  -H 'content-type: application/json' \
  -d '{
    "name":"OpenRouter",
    "kind":"openrouter",
    "base_url":"https://openrouter.ai/api/v1",
    "api_key_env":"OPENROUTER_API_KEY",
    "default_model":"openai/gpt-4o-mini"
  }'
```

Discover models with `GET /v1/providers/{provider_id}/models`. Select a model in the browser for the current work, or omit the selection to use the configured default.

## API

- `GET /v1/providers` — safe provider metadata; no secrets.
- `POST /v1/providers` — create/update provider.
- `GET /v1/providers/{id}/models` — provider model discovery.
- `POST /v1/assistant/chat` — normal LLM/VLM OpenAI-compatible chat.
- `POST /v1/tools/vlm/audit` — passes a CAD preview to the selected VLM provider.

> Production: put the provider-admin endpoints behind authentication, use a secret manager instead of a raw environment variable, and restrict outbound egress as appropriate.

## LM Studio embeddings for engineering memory

After registering the LM Studio provider, set the provider UUID and its loaded embedding model in the `ai-gel` environment:

```yaml
AI_GEL_EMBEDDING_PROVIDER_ID: "<UUID returned by POST /v1/providers>"
AI_GEL_EMBEDDING_MODEL: "your-768-dimensional-embedding-model"
```

AI-GEL calls the standard `POST /v1/embeddings` endpoint. The current PostgreSQL schema uses `vector(768)`, so choose a 768-dimensional embedding model or run a deliberate schema/index migration before switching to a different dimension. This avoids silently mixing incompatible vector spaces.

## Подключение provider через HTTP(S)/SOCKS proxy

Для каждого provider можно указать один из двух вариантов:

- `proxy_url` — прямой адрес не-секретного proxy, например `http://proxy.company.local:8080`;
- `proxy_env` — **имя** переменной окружения, содержащей proxy URL. Этот вариант предпочтителен для URL с логином/паролем.

Пример регистрации OpenRouter через корпоративный proxy:

```json
{
  "name": "OpenRouter via proxy",
  "kind": "openrouter",
  "base_url": "https://openrouter.ai/api/v1",
  "api_key_env": "OPENROUTER_API_KEY",
  "proxy_env": "AI_GEL_OUTBOUND_PROXY",
  "default_model": "openai/gpt-4o-mini"
}
```

В окружении контейнеров:

```env
AI_GEL_OUTBOUND_PROXY=http://login:password@proxy.example:8080
```

`proxy_env` имеет приоритет над `proxy_url`. Адрес proxy с учётными данными не попадает в PostgreSQL, browser cookies или API-ответы. Проверка доступности: `GET /v1/providers/{provider_id}/health`.
