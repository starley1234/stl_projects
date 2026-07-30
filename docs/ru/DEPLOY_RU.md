# Развёртывание AI-GEL: Windows 11, WSL2, Docker Desktop

## 1. Предварительные требования

1. Откройте PowerShell **от имени администратора** и установите WSL2, если он ещё не установлен:
   ```powershell
   wsl --install -d Ubuntu
   ```
   Перезагрузите Windows, завершите первичную настройку Ubuntu и задайте Linux-пользователя.
2. Установите Docker Desktop. В настройках включите:
   `Settings → General → Use the WSL 2 based engine` и `Settings → Resources → WSL Integration → Ubuntu`.
3. В терминале Ubuntu проверьте:
   ```bash
   docker version
   docker compose version
   ```

## 2. Получение и первый запуск

Храните проект в домашней папке Linux, а не в `/mnt/c`: монтирование и сборка будут быстрее.

```bash
cd ~
git clone https://github.com/starley1234/stl_projects.git
cd stl_projects
cp .env.example .env
# В .env уже установлен AI_GEL_PORT=8083.
docker compose up --build -d
docker compose ps
curl http://localhost:8083/health
```

Откройте в браузере Windows:

- `http://localhost:8083/` — инженерная лаборатория;
- `http://localhost:8083/docs` — Swagger/API;
- `http://localhost:8083/health` — состояние инструментов.

Если порт 8083 занят, измените только `AI_GEL_PORT` в `.env`, например на `8090`, и перезапустите `docker compose up -d`.

Логи: `docker compose logs -f ai-gel`. Остановка без удаления данных: `docker compose down`.

## 3. LM Studio: локальная LLM, VLM и embedding

Запустите LM Studio Server с OpenAI-compatible API. Для Docker Desktop используйте URL:

```text
http://host.docker.internal:1234/v1
```

После запуска AI-GEL зарегистрируйте provider через Swagger или командой из [PROVIDERS.md](PROVIDERS.md). В веб-интерфейсе выберите provider и модель — выбор сохраняется в cookies именно этого браузера.

Для RAG задайте в `compose.yaml` в service `ai-gel` и `worker`:

```yaml
AI_GEL_EMBEDDING_PROVIDER_ID: "UUID_провайдера_LM_Studio"
AI_GEL_EMBEDDING_MODEL: "ID_вашей_embedding_модели_768d"
```

Пересоздайте сервисы:

```bash
docker compose up -d --build
```

## 4. OpenRouter (необязательно)

Создайте файл `.env` рядом с `compose.yaml`:

```env
OPENROUTER_API_KEY=sk-or-v1-ваш_секрет
```

Не добавляйте `.env` в Git. Передайте его контейнеру через production override или `env_file`, затем добавьте provider, указав `api_key_env: OPENROUTER_API_KEY`.

## 5. Данные, резервная копия и обновление

- PostgreSQL хранится в docker volume `ai_gel_pg`.
- Артефакты CAD/CAE находятся в `./data`.
- Резервная копия БД:
  ```bash
  docker compose exec postgres pg_dump -U ai_gel ai_gel > ai_gel_backup.sql
  ```
- Обновление:
  ```bash
  git pull
  docker compose up --build -d
  ```

## 6. Worker, очередь и безопасность

`docker compose up -d` запускает отдельный `worker`; API кладёт тяжёлые CAD задания в PostgreSQL-очередь через `POST /v1/queue`. Состояние можно получить через `GET /v1/queue/{id}`.

Для закрытого стенда включите bearer-token middleware:

```yaml
AI_GEL_AUTH_REQUIRED: "true"
```

Перед включением добавьте хотя бы один хешированный token в `api_tokens` через защищённый административный bootstrap/миграцию. Не передавайте tokens и ключи через браузерные cookies.

Текущая конфигурация предназначена для локального стенда. Не публикуйте порт 8000 в Интернет без reverse proxy, TLS, аутентификации, ограничения доступа, rate limits, резервного копирования и секрет-хранилища. Сводный статус готовности: [ROADMAP_RU.md](ROADMAP_RU.md).
