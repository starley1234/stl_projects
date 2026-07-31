# AI-GEL — AI-Driven Generative Engineering Lab

> **Файл настроек — коротко и по-русски: [docs/ru/CONFIG.md](docs/ru/CONFIG.md)** (2 шага до работающего LLM и семантического поиска).
> Provider configuration for **LM Studio** (local LLM/VLM/embedding) and **OpenRouter** is in [docs/ru/PROVIDERS.md](docs/ru/PROVIDERS.md). Полная инструкция развёртывания для Windows 11 + WSL2 + Docker Desktop: [docs/ru/DEPLOY_RU.md](docs/ru/DEPLOY_RU.md). Production-инструкция (Caddy/TLS/auth/RBAC): [docs/ru/PRODUCTION_RU.md](docs/ru/PRODUCTION_RU.md). Онтология узлов-деталей (сильная модель пишет, слабая пользуется): [docs/ru/ONTOLOGY.md](docs/ru/ONTOLOGY.md). Встроенные симуляции потоков и ЭМ-полей: [docs/ru/SIMULATIONS.md](docs/ru/SIMULATIONS.md).

Серверная open-source платформа для параметрического CAD, автоматизированной проверки геометрии, подготовки CAE-контуров и выпуска инженерного пакета.

## Реализованный MVP

- **Автономный агент** (`POST /v1/agent/sessions`): принимает ТЗ, уточняет поля, достаёт прецеденты из RAG, проектирует параметрическую модель (LLM или детерминированная эвристика), строит STL/рендеры/PDF, прогоняет ограничения и opt-подбор, выполняет DFM/оценку стоимости, VLM-аудит, пишет `spec.docx`/`summary.pdf` и складывает решения в инженерную память. Сессия живёт часами (`max_hours` до 48), события читаются инкрементально (`GET /v1/agent/sessions/{id}/events?after=N`), поддерживаются `stop`/`resume`; исполнение — очередь `worker` или поток API при отсутствии БД.
- **Веб-лаборатория** (`/`): дружелюбные вкладки «Проектировщик / CAD / Библиотека деталей / Расчёты / Документы / Память» с пошаговыми подсказками, примерами-чипами и встроенной справкой («?»); мастер задания → запуск агента → живая лента событий, галерея рендеров (iso/front/top/right), 3D-просмотр с OrbitControls и FEA-помощником, история jobs, RAG-поиск и RAG-ассистент; статус-чипы API/LLM/embedding в шапке.
- **ГОСТ (ЕСКД) документы**: основная надпись по ГОСТ 2.104-2019 (рамка+штамп «Разработ./Пров./Н.контр.», обозначение, «Лист/Листов») и оформление по ГОСТ 2.105-2019 (Times 14 пт, полуторный интервал, поля 20/10/15/20 мм) для docx и pdf; реестр шаблонов `GOST_TEMPLATES` (ТЗ, пояснительная записка, отчёт об испытаниях, отчёт о расчёте); REST `GET /v1/tools/documents/gost/templates`, `POST /v1/tools/documents/gost`, MCP `documents_gost_templates`/`documents_create_gost`; агент по завершении сессии выпускает `spec.docx` (ТЗ) и `summary.pdf` (ПЗ) уже в ЕСКД-оформлении с обозначением `AGEL-<id>-ТЗ/ПЗ`.
- **OpenSCAD adapter**: параметрическая CSG-модель → Manifold STL + рендер предпросмотра и ортографических проекций;
- **FreeCAD adapter**: Python build script с фичами Part → редактируемый `.FCStd`, STEP и STL (автовыбор: host-python `import FreeCAD` или `freecadcmd`; агент делает FreeCAD-проекты по `fields.engine="freecad"` или по слову «FreeCAD» в ТЗ);
- **конфигурация провайдеров и embedding**: статический `config/ai_gel.yaml` (base_url/ключ/модель по умолчанию + embedding base_url/ключ/модель) с синхронизацией в БД при старте; диагностика RAG в `/health` и `POST /v1/memory/embeddings/test`; ингест документов в память `POST /v1/memory/ingest`;
- **API ⇄ MCP parity**: все инструменты доступны и через REST, и через MCP (`python -m ai_gel.mcp.server`): CAD/CAE, DFM/cost, документы (в т.ч. ГОСТ), память/RAG, сессии агента, LLM/COTS;
- **RAG второго уровня**: после гибридного SQL (косинус + полнотекст + граф) детерминированный реранкер `ai_gel/memory/rerank.py` переоценивает кандидатов по прозрачным признакам (vsm/keyword/coverage/graph/recency + type-priors); веса — в конфиге, разбор — в `rerank_meta` каждой выдачи;
- **Онтология: версии, голосование, серии**: линейная история версий каждого узла (`/history`, `/versions/{v}`, `rollback` — как новая версия), один голос ±1 на голосующего, измеряемая build-статистика instantiate, прозрачная поправка доверия в поиске (±10% голоса + 0.03·success_rate); серийный экспорт STL по таблице параметров → zip+manifest (`/batch`);
- **Новые верифицированные симуляторы**: теплопроводность 2D с энергобалансом и теплокартой в UI; катушка (филамент+Гровер/Максвелл vs Уилер, расхождение ~1.5%); коаксиал (аналитика + GetDP FEM: L′ 0.05%, C′ 0.004%); 3D-поток: канал против точного серийного решения (0.77%) и внешний обдув STL в OpenFOAM — Cd сферы 1.1% к Шиллеру–Науманну (см. [docs/ru/SIMULATIONS.md](docs/ru/SIMULATIONS.md));
- **VLM-ready visual audit**: рендер сохраняется отдельным артефактом; его можно передать VLM-агенту вместе с ТЗ. Платформа не выдаёт визуальную проверку за выполненную без подключённой VLM-модели;
- **геометрическая валидация**: габариты, площадь, объём, замкнутость, направление нормалей и число компонент;
- **инженерный PDF** и машиночитаемый `result.json` на каждый запуск;
- единый REST API, контейнерная сборка, безопасные subprocess-вызовы без shell.

CAE-решатели в контейнерном стеке: Gmsh + CalculiX. Контуры OpenFOAM/ElmerFEM/Ngsolve должны подключаться отдельными адаптерами: у каждой постановки обязаны быть материал, единицы, сетка, нагрузки, закрепления и критерии сходимости. AI-GEL намеренно **не симулирует достоверность**: если solver adapter ещё не настроен, API прямо возвращает его статус как `not run`.

## Запуск

### Docker (полный базовый стек)
```bash
docker compose up --build
curl http://localhost:8000/health
curl -X POST http://localhost:8000/v1/jobs \
  -H 'content-type: application/json' \
  --data @examples/heat_sink_job.json
```

### Текущая локальная среда
`tools/openscad` использует распакованный nightly AppImage, если он есть в `tools/squashfs-root`, иначе — системный OpenSCAD из PATH (`apt install openscad`):
```bash
python3 -m pip install --user -r requirements.txt
AI_GEL_OPENSCAD_BIN="$PWD/tools/openscad" \
  python3 -m uvicorn ai_gel.api.main:app --reload
```

### Тяжёлые модели (планетарные редукторы и т.п.)

Полная сборка плотной параметрической модели (`1.scad`, `2.scad` в корне репозитория) может считаться 3–10 минут: CGAL перемножает все шестерни. Рекомендуемый порядок работы:

- **по деталям** — через `POST /v1/jobs` с параметрами: `{"parameters": {"DEV": "housing"}}` — секунды вместо минут; допустимые значения `DEV` перечислены в шапке .scad-файла (`"print_plate"` выкладывает все детали на стол для печати);
- **сборка целиком** — через асинхронную очередь: `POST /v1/queue` + сервис `worker` из `compose.yaml` выдержит любые минуты, тогда как синхронный HTTP-запрос ограничен терпением клиента/прокси;
- таймаут любого subprocess настраивается переменной `AI_GEL_SUBPROCESS_TIMEOUT` (сек., по умолчанию 900).

Swagger: `http://127.0.0.1:8000/docs`.

## API

`POST /v1/jobs` принимает имя, движок (`openscad`/`freecad`), код модели, параметры, типы расчетов и критерии. Результат содержит метрики и пути артефактов. Артефакт забирается через `/v1/artifacts/{job_id}/{filename}`.

Пример минимального OpenSCAD-запроса:
```json
{"name":"mounting bracket","engine":"openscad","source":"difference(){cube([60,30,5]); translate([10,15,-1]) cylinder(h=7,d=4);}","analyses":["geometry"]}
```

## Архитектура дальнейших CAE-модулей

1. Agent формирует **версионируемую постановку**, а не произвольные команды solver: CAD revision, материал, единицы, нагрузки/BC, mesh recipe и acceptance criteria.
2. Gmsh создаёт сетку и маркирует physical groups.
3. Adapter запускает CalculiX / ElmerFEM / OpenFOAM в изолированном job-directory.
4. Parser сохраняет maxima, коэффициенты безопасности, residual history и поля (`.vtk`).
5. Optimizer изменяет только разрешённые параметры, ведёт журнал итераций и останавливается при соблюдении ограничений либо лимита итераций.
6. PDF включает входные допущения, версии solver, сетку, сходимость и результаты — это необходимо для инженерной трассируемости.

> Результаты CAE требуют независимой инженерной верификации перед производством, особенно при нагрузках, температуре, давлении, электрической и иной safety-critical эксплуатации.

## Static FEA: Gmsh → CalculiX

`POST /v1/cae/static` запускает реальный последовательный процесс: замкнутый STL → объёмная tetra-сетка Gmsh → Abaqus/CalculiX `.inp` → `ccx` → `.frd/.dat` и JSON с результатом. Все единицы явные: **мм, Н, МПа**. Boundary conditions выбираются по координате плоскости с допуском, поэтому API отклоняет постановку, если на опоре или нагрузке не выбрано ни одного узла.

```json
{
  "stl_path":"/workspace/data/jobs/JOB/model.stl",
  "material":{"name":"PETG","young_modulus_mpa":2100,"poisson_ratio":0.38,"yield_strength_mpa":45},
  "fixed_supports":[{"name":"base","axis":"z","value_mm":0}],
  "forces":[{"name":"load","axis":"z","value_mm":20,"force_n":-100}],
  "mesh_size_mm":2.0,"safety_factor_target":1.5
}
```

В docker-образе требуются `gmsh` и `calculix-ccx`; `.frd` открыт для ParaView. Автоматическая оптимизация не подменяет физическую постановку: агент может запускать следующую итерацию только после записи критериев и разрешённых параметров.

## Память, RAG и агент

`postgres` в `compose.yaml` — `pgvector/pgvector:pg16`. Схема `db/init.sql` хранит проекты, инженерные узлы (детали, материалы, расчёты, решения, артефакты) и ориентированные отношения между ними. `POST /v1/memory/search` делает vector similarity retrieval и возвращает онтологические связи узла; связи создаются через `POST /v1/memory/edges` (`source_id`, `target_id`, `relation`) или автоматически агентом при построении. Для настоящего локального semantic RAG подключите Ollama `nomic-embed-text` через `AI_GEL_OLLAMA_URL`; без него используется лишь детерминированный fallback, пригодный для разработки, но не для семантического поиска.

`POST /v1/memory/search` ранжирует гибридно (75 % косинусной близости + 25 % полнотекстового ранга Postgres) и разворачивает граф в обе стороны; фильтр по проекту — `project_id`. Если embedding-модель не настроена, используется модельно-независимый hashed bag-of-n-grams fallback: терминологически близкие тексты остаются ближе в косинусной метрике, чем случайные.

Проверить LLM-контур без внешних ключей можно встроенным mock-провайдером (models/chat/embeddings, OpenAI-compatible):

```bash
python3 tools/mock_llm.py --port 8321 &
curl -X POST http://localhost:8083/v1/providers -H 'content-type: application/json' \
  -d '{"name":"mock","kind":"openai_compatible","base_url":"http://127.0.0.1:8321/v1","is_default":true,"default_model":"mock-engineer"}'
```

MCP server (stdio, полный паритет с REST API):
```bash
AI_GEL_OPENSCAD_BIN="$PWD/tools/openscad" python -m ai_gel.mcp.server
```
Инструменты: `build_openscad`, `list_jobs`, `inspect_stl`, `run_static_fea`, `dfm_check`, `cost_estimate`, `create_spec_document`, `read_document`, `memory_*` (projects/nodes/edges/search/ingest/decisions/embeddings-diagnostics), `agent_session_*` (start/status/events/stop/resume), `list_providers`, `llm_chat`, `consult_engineering_rag`, `cots_search`, `make_bom`.

## Документы

Инструменты API создают/читают Word (`POST /v1/tools/documents/docx`) и PDF (`POST /v1/tools/documents/pdf`, `GET /v1/tools/documents/read`). PDF отчёт CAD-job создаётся автоматически.

# Deployment: Windows 11 + WSL2 + Docker

## Prerequisites

1. In an elevated PowerShell: `wsl --install -d Ubuntu` (if WSL2 is not already installed), then reboot when requested.
2. Install Docker Desktop for Windows and enable **Settings → Resources → WSL Integration → Ubuntu**. Verify inside Ubuntu:
   ```bash
   docker version
   docker compose version
   ```
3. Clone the repository **inside the Linux filesystem**, not `C:\`/`/mnt/c`, for materially faster bind mounts:
   ```bash
   cd ~
   git clone https://github.com/starley1234/stl_projects.git
   cd stl_projects
   ```

## Start

```bash
docker compose up --build -d
docker compose ps
curl http://localhost:8000/health
```

Open `http://localhost:8000` for the lightweight Engineering Lab page and `http://localhost:8000/docs` for the complete API. Logs: `docker compose logs -f ai-gel`.

The bundled Windows FreeCAD installation is useful for opening `.FCStd` manually. The container has its own headless FreeCAD for reproducible server jobs; no Windows GUI forwarding is required.

## Optional local AI (recommended)

Install Ollama on Windows or Ubuntu and pull models:
```bash
ollama pull nomic-embed-text
ollama pull llava
```
Set `AI_GEL_OLLAMA_URL` in `compose.yaml` to the reachable Ollama URL (Docker Desktop commonly uses `http://host.docker.internal:11434`; on some WSL setups use the host gateway IP). Restart `ai-gel`. This activates real semantic RAG and VLM visual audit.

## Operational notes

- Data persists in Docker volume `ai_gel_pg`; generated job files are in `./data`.
- Backup: `docker compose exec postgres pg_dump -U ai_gel ai_gel > ai_gel.sql`.
- Stop without deleting data: `docker compose down`.
- Update: `git pull && docker compose up --build -d`.
- Do **not** expose this unauthenticated development API directly to the Internet. Put it behind an authenticated reverse proxy before multi-user use.

# Delivery checklist

## Done

- [x] OpenSCAD headless CAD, STL export, visual render and geometry validation
- [x] FreeCAD headless adapter contract: FCStd, STEP and STL artifacts
- [x] Gmsh tetrahedral meshing and CalculiX static-FEA input/result pipeline
- [x] von Mises and safety-factor result extraction
- [x] PostgreSQL project store, pgvector semantic search and graph/ontology traversal
- [x] Design-rationale decision log: problem → evidence → decision → parameter change → outcome
- [x] Bounded autonomous parameter optimization with full iteration trace
- [x] Clarification loop, readiness score and browser question widgets
- [x] Local Ollama VLM audit interface
- [x] COTS starter catalog (NEMA 17, M3, 608), BOM endpoint
- [x] DFM heuristics for FDM plus CNC/molding prerequisite warnings; cost estimator
- [x] Word/PDF create/read APIs and automatic PDF reporting
- [x] MCP tools for CAD, mesh inspection, precedent retrieval and static FEA
- [x] Docker Compose deployment and WSL2/Windows 11 runbook
- [x] Workspace path isolation for artifact/document APIs

## Next production milestones

- [ ] Build React/Three.js viewer: binary STL/GLB loading, face raycast, persistent annotations and visual side-by-side mesh/field comparison
- [ ] Convert CalculiX `.frd` fields to VTK/GLB and show stress/displacement contours in browser
- [ ] Validate CalculiX end-to-end in the target Docker host with benchmark cantilever and mesh-convergence tests
- [ ] Add solver adapters for thermal (ElmerFEM), CFD (OpenFOAM) and EM (GetDP/NGSolve)
- [ ] Add authentication, roles, audit trail, job queue/workers and resource limits before multi-user deployment
- [ ] Expand COTS catalog with licensed supplier data and provenance/availability/price refresh
- [ ] Add CuraEngine/PrusaSlicer adapter, G-code preview and printer-specific manufacturing profiles
- [ ] Add FreeCAD canonical JSON/XML export and structured hardware diff workflow
- [ ] Require qualified engineer sign-off for safety-critical designs and release packages
