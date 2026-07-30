# AI-GEL: production deployment, безопасность и эксплуатация

## Production запуск

Не запускайте production только с `compose.yaml`. Он рассчитан на локальный стенд. Для DNS-имени и HTTPS:

```bash
export AI_GEL_DOMAIN=gel.example.com
docker compose -f compose.yaml -f compose.production.yaml up --build -d
```

`compose.production.yaml` включает Caddy, TLS, security headers и `AI_GEL_AUTH_REQUIRED=true`. Порт приложения не публикуется напрямую: наружу выходят только 80/443 reverse proxy.

## Создание первого администратора

После запуска PostgreSQL создайте токен в Docker:

```bash
docker compose exec ai-gel python3 -m ai_gel.auth_admin --name platform-admin --role admin
```

Альтернатива без shell-доступа к контейнеру: задайте до первого старта переменную `AI_GEL_BOOTSTRAP_ADMIN_TOKEN=agel_<случайная_строка>` — этот break-glass токен принимается как временный `admin`, им выпускается постоянный токен через `POST /v1/admin/tokens`, после чего переменную следует убрать из окружения.

Секрет выводится один раз. Сохраните его в password manager. В Swagger нажмите **Authorize** и задайте:

```text
Bearer agel_...
```

Администратор может выпускать токены через `POST /v1/admin/tokens`. Роли:

- `viewer` — чтение;
- `engineer` — создание/запуск инженерных задач;
- `admin` — provider configuration и управление токенами.

## LM Studio и OpenRouter

Подробно: [PROVIDERS.md](PROVIDERS.md). Для LM Studio URL из Docker Desktop обычно:

```text
http://host.docker.internal:1234/v1
```

Сначала добавьте provider, затем используйте его UUID для `AI_GEL_EMBEDDING_PROVIDER_ID`. Cookies веб-интерфейса хранят только ID провайдера и название модели, не API keys.

## Наблюдаемость и данные

Перед эксплуатацией настройте:

1. Бэкап PostgreSQL и `./data` по расписанию.
2. Уведомление о неуспешных job/worker.
3. Ограничение CPU/RAM для `ai-gel` и `worker`.
4. Политику хранения STL, расчётных сеток и PDF.
5. Отдельные sandbox/container workers для недоверенного CAD-кода.

## HTTP-щиты, версия, конфиг (раунд 4)

- **Security-заголовки** включены по умолчанию (`security.headers`), тело запроса
  ограничено `security.max_body_mb` (по умолч. 25 МБ), token-bucket
  `security.rate_limit_rpm` (0 = выкл) — per-token или per-IP (X-Forwarded-For
  учитывается). Ограничитель in-memory и **per-worker**: при `--workers N` фактический
  лимит ×N; для строгого лимита держите 1 worker либо ставьте внешний лимитер
  (Caddy `rate_limit` / Redis). Переопределяется env: `AI_GEL_RATE_LIMIT_RPM`,
  `AI_GEL_MAX_BODY_MB`.
- **`GET /version`** — версия API, git sha сборки (`AI_GEL_GIT_SHA` прописывается
  в образ через `docker build --build-arg GIT_SHA=$(git rev-parse --short HEAD)`),
  версии python/fastapi. Используйте в deploy-checks.
- **Конфиг**: в `config/ai_gel.yaml` поддержана интерполяция `${VAR}` и
  `${VAR:-default}` — см. `config/ai_gel.prod.yaml`; секреты по-прежнему только
  через `*_env` ссылки. Секции: `providers`, `embedding`, `rag`, `agent`
  (уточняющие вопросы), `ontology`, `sim`, `security`.
- **systemd-юниты** (bare metal без Docker): `deploy/systemd/ai-gel-api.service`,
  `ai-gel-worker.service` + EnvironmentFile `/etc/ai-gel/ai-gel.env` (шаблон —
  `.env.example`). Hardening-директивы включены; пользователя `ai-gel` и
  каталоги создайте по README развёртывания.
- **OpenFOAM в образе**: Dockerfile включает deb-пакет `openfoam` (+~500 МБ) для
  self-verified канальных кейсов `/v1/sim/flow`. Без него internal-солверы и
  ЭМ-FDM работают точно так же — пакет можно выкинуть из списка apt для slim-образа.

## Обязательная инженерная валидация

FEA/CFD результат не является допуском к производству без проверки инженером. Для CalculiX до использования нужно выполнить benchmark cantilever, проверить единицы, свойства материала, сеточную сходимость, опоры, нагрузки и сравнить с аналитическим/физическим эталоном.
