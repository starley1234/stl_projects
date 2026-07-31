# Онтологическая библиотека узлов-деталей

Идея воронки компетенций: **сильная модель один раз создаёт компактные
узлы-детали** (имя + 1–2 предложения + параметрический CAD-шаблон), а **слабая
модель (или пользователь) потом просто выбирает узел и меняет 2–5 параметров**,
получая реальный STL/STEP/FCStd без самостоятельного написания CAD-кода.

```
сильная LLM ──/v1/ontology/curate──▶ узлы {schema validation ─▶ build validation ─▶ ontology_nodes}
слабая LLM  ──/v1/ontology/advise──▶ {поиск → выбор узла → параметры} ─▶ instantiate ─▶ STL watertight
```

## Схема узла

Поле | Назначение
---|---
`name`, `category` | уникальная пара; upsert по ней
`description` | 10–400 символов, лаконично (RU)
`engine` | `openscad` (source, параметры через `-D`) или `freecad` (python-скрипт, параметры инжектируются заголовком)
`source` | self-contained шаблон (use/include запрещены), мм, CSG с перекрытиями ≥0.5 мм
`parameters[]` | `{name, label, unit, default, min, max, options, role}` — type/range/enum контракт; всё проверяется при instantiate
`tags[]` | до 12 — участвуют в поиске

Статусы: `validated` (узел собран движком с default-параметрами, сетка
замкнута) / `draft` (не проверен — фейковых «успехов» не бывает, ошибка в
`validation.error`).

## API

Метод/путь | Что делает
---|---
`GET /v1/ontology/categories` | категории и счётчики
`GET /v1/ontology/nodes?query=&category=&with_source=` | поиск (70% косинус + 30% full-text) или листинг
`GET /v1/ontology/nodes/{id}` | полный узел с шаблоном
`POST /v1/ontology/nodes` `{node, build_validate}` | вручную добавить/обновить узел (строгая схема + опц. сборка)
`DELETE /v1/ontology/nodes/{id}` | удалить
`POST /v1/ontology/seed` `{build_validate}` | засеять 8 проверенных узлов из `ai_gel/ontology/library.py`
`POST /v1/ontology/curate` `{topic, count≤12, provider_id?, model?, build_validate}` | сильная модель пишет партию узлов; каждый — schema-валидация + (опц.) реальная сборка
`POST /v1/ontology/nodes/{id}/instantiate` `{parameters, project_id?, name?, render_views?}` | **контракт для слабой модели**: override параметров → job со STL/STEP
`POST /v1/ontology/advise` `{brief, limit, provider_id?, model?, build, project_id?}` | brief → кандидаты → LLM выбирает узел и параметры → сборка. Без LLM: честный `selection=fallback-defaults` (лучший семантический кандидат, default-параметры)

Поиск и instantiate пишут lineage в инженерную память (`ontology_instance` →
`artifact`, при переданном `project_id`).

## MCP-инструменты

`ontology_search`, `ontology_get_node`, `ontology_add_node`,
`ontology_curate`, `ontology_seed`, `ontology_instantiate`,
`ontology_advise` — паритет с REST.

## Базовая библиотека (seed)

8 валидированных build-валидацией узлов: `standoff`, `wall_bracket`,
`round_flange`, `stepped_bushing`, `cable_clip`, `hole_plate`, `nema17_mount`,
`shaft_collar`. Источник — `ai_gel/ontology/library.py` (single source of
truth; тесты собирают каждый узел боевым движком).

## Как наполнять «хорошей моделью»

1. В `config/ai_gel.yaml` настройте сильного провайдера (is_default) —
   достаточно OpenAI-compatible endpoint.
2. `POST /v1/ontology/curate` с темой, напр.: «крепёж для вакуумного захвата»,
   `count: 6`. Куратор получает строгий JSON-контракт и правила (СК self-contained,
   перекрытия, 3–8 параметров, RU-описания). Каждый узел — build-валидация
   (OpenSCAD/FreeCAD); не прошедшие остаются `draft` с текстом ошибки.
3. Слабой модели давайте `advise` (или `search` → `instantiate`): она видит
   только карточки узлов (имя/описание/параметры с min/max), что дёшево по
   токенам и безопасно по контракту.
4. `ontology.seed_on_boot: true` — авто-засев пустой таблицы при старте API.

Безопасность: параметры проходят `resolve_parameters` (unknown → 422, выход за
min/max → 422, enum — только из options). Шаблоны без внешних include. Узлы не
могут выполнить произвольный код через параметры — значения сериализуются как
литералы.

## Версии узлов и голосование (community trust)

Каждый `POST /v1/ontology/nodes` (точнее — каждый `add()` хранилища) фиксирует
**линейную историю версий**: payload узла снэпшотится в `ontology_versions`,
счётчик `version` инкрементируется при любом обновлении по ключу (name, category).
История не переписывается: откат — это публикация старого payload **новой**
версией (`rollback`). Эндпоинты:

- `GET /v1/ontology/nodes/{id}/history` — таймлайн версий (без payload);
- `GET /v1/ontology/nodes/{id}/versions/{v}` — конкретный снэпшот;
- `POST /v1/ontology/nodes/{id}/rollback {"version": 3}` — откат как новая версия;
- `POST /v1/ontology/nodes/{id}/vote {"value": ±1, "voter": "name"}` — один голос
  на голосующего; повторное голосование заменяет предыдущее;
- `GET /v1/ontology/nodes/{id}/votes` — журнал голосов.

**Build-статистика.** Каждый `instantiate` (успешный или нет) инкрементирует
`uses` и `builds_ok`/`builds_fail` — процент успешных сборок измеряется, а не
предполагается. В карточке узла: `version`, `score`, `uses`, `success_rate`.

**Как это влияет на поиск.** Семантический ранжир остаётся первичным
(70% косинус + 30% полнотекст), доверие сообщества — аккуратная поправка:
`similarity = base·(1 + 0.02·clamp(score, ±5)) + 0.03·(success_rate | prior 0.5)`.
То есть голоса дают максимум ±10%, измеренная сборка — до +0.03. Числа открыты
и возвращаются в полях `base_similarity`/`score`/`uses` каждой выдачи — никаких
скрытых весов.

## Серийный экспорт STL (batch)

`POST /v1/ontology/nodes/{id}/batch` принимает таблицу параметров
(`rows: [{...}, ...]`, ≤200 строк) и шаблон имени файла
(`name_template`, плейсхолдеры `{i}`, `{name}`, `{параметр}`). Каждая строка —
настоящая сборка через строгий контракт instantiate (validation → реальный
движок). Ничего не имитируется: неуспешные строки фиксируются с ошибкой
(например, выход параметра за min/max), итоговый объект честно содержит
`succeeded`/`failed`. Артефакты: `batch_<hex>/<имя>.stl`, `manifest.json`
(параметры/статус/job_id каждой строки), `batch_<hex>.zip` для скачивания.
MCP: `ontology_batch`.
