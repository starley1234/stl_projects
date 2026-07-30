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

## Обязательная инженерная валидация

FEA/CFD результат не является допуском к производству без проверки инженером. Для CalculiX до использования нужно выполнить benchmark cantilever, проверить единицы, свойства материала, сеточную сходимость, опоры, нагрузки и сравнить с аналитическим/физическим эталоном.
