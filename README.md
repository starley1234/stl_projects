# AI-GEL — генеративная инженерная лаборатория

Open-source платформа для автономного инженерного проектирования: опишите деталь
текстом — агент уточнит ТЗ, спроектирует параметрическую модель (OpenSCAD или
**FreeCAD**), построит STL/рендеры, проверит геометрию, оценит DFM и стоимость,
прогонит визуальный аудит и оформит документы по ГОСТ (ЕСКД).

- **Простой режим** — одно окно «опиши → получи результат»: модели, рендеры, ТЗ и
  пояснительная записка собираются автоматически.
- **Продвинутый режим** — ручной доступ ко всем инструментам: FreeCAD, OpenSCAD,
  библиотека деталей, расчёты (поток/тепло/ЭМ/катушка/коаксиал), документы ГОСТ,
  память (RAG) и настройки.
- Единая конфигурация через **`.env`** (см. [`.env.example`](.env.example)).

> Документация: [docs/ru/CONFIG.md](docs/ru/CONFIG.md) ·
> [docs/ru/DEPLOY_RU.md](docs/ru/DEPLOY_RU.md) ·
> [docs/ru/ROADMAP_RU.md](docs/ru/ROADMAP_RU.md) ·
> [docs/ru/SIMULATIONS.md](docs/ru/SIMULATIONS.md).

---

## Быстрый старт (Docker — полный стек)

```bash
cp .env.example .env              # впишите ключи LLM/embedding (минимум — LOCAL_LLM_*)
docker compose up --build -d
curl -s http://localhost:8117/health | python3 -m json.tool
```

Откройте `http://localhost:8117` (UI) и `http://localhost:8117/docs` (REST API).
Порт берётся из `APP_PORT` (по умолчанию 8117). В образе уже есть OpenSCAD,
FreeCAD, Gmsh, CalculiX, OpenFOAM.

## Локально (без Docker)

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m ai_gel.server        # читает APP_HOST/APP_PORT из .env
```

Нужны системные бинарники для CAD/CAE: `apt install openscad freecad gmsh calculix-ccx`.
FreeCAD обнаруживается автоматически (`FreeCADCmd` или Python-модуль), либо
укажите `AI_GEL_FREECAD_BIN`.

## Минимальный запрос (CAD)

```bash
curl -X POST http://localhost:8117/v1/jobs -H 'content-type: application/json' \
  --data '{"name":"bracket","engine":"openscad","source":"difference(){cube([60,30,8]);translate([10,15,-1])cylinder(h=10,d=4);}"}'
```

Артефакты (STL/STEP/FCStd/PDF/рендеры) — через `GET /v1/artifacts/{job_id}/{filename}`.

### Реконструкция по изображению

```bash
curl -X POST http://localhost:8117/v1/agent/reconstruct \
  -F "image=@detail_photo.jpg" -F "notes=сталь, нагрузка 200 Н" -F "auto_build=true"
```
VLM распознаёт деталь, предлагает CAD-источник, ищет прецеденты в RAG, строит
модель и сверяет рендер с исходным образом. То же доступно в UI (Простой режим →
«📷 Загрузить изображение» и Продвинутый → «📷 Изображение»).

---

## Возможности

| Блок | Что делает |
|---|---|
| **Агент** (`POST /v1/agent/sessions`) | ТЗ → уточнение → RAG → дизайн → сборка → оптимизация → DFM/стоимость → VLM-аудит → документы ГОСТ → запись в память |
| **📷 Изображение → деталь** (`POST /v1/agent/reconstruct`) | Фото/чертёж → VLM распознаёт форму и предлагает CAD-модель → RAG-прецеденты → сборка → визуальная сверка результата с образом |
| **🔬 Анализ модели** | К 3D-модели из просмотрщика/job: геометрия, DFM, стоимость, прочность FEA, 3D-обдув потоком, VLM-аудит |
| **CAD** | OpenSCAD (CSG → Manifold STL + рендеры), FreeCAD (Part B-Rep → `.FCStd` + STEP + STL) |
| **CAE** | Статика Gmsh→CalculiX, поток/3D-обдув OpenFOAM, тепло 2D, ЭМ-поля, катушка, коаксиал — с проверкой против аналитики |
| **ГОСТ (ЕСКД)** | Оформление по 2.104-2019 + 2.105-2019, шаблоны ТЗ/ПЗ/отчётов, docx + pdf |
| **Память (RAG)** | PostgreSQL + pgvector: гибридный поиск (косинус + полнотекст + граф), детерминированный реранк |
| **Онтология** | Библиотека параметрических узлов: версии, голосование, серии по таблице параметров |
| **MCP** | `python -m ai_gel.mcp.server` — 57 инструментов, паритет с REST API (включая CAD/VLM/реконструкцию/анализ) |

AI-GEL намеренно **не симулирует достоверность**: если solver-адаптер не настроен,
API прямо вернёт `not run`. Результаты CAE требуют независимой инженерной проверки
перед производством.

---

## Конфигурация (кратко)

Всё в одном файле `.env`. Подробно — [docs/ru/CONFIG.md](docs/ru/CONFIG.md).

```ini
PROJECT_NAME="AI-GEL"
ENVIRONMENT=development
APP_HOST=0.0.0.0
APP_PORT=8117

LLM_DEFAULT_PROVIDER=local          # local | openrouter
LOCAL_LLM_URL=http://127.0.0.1:1234/v1
LOCAL_LLM_MODEL=qwen2.5-coder-32b-instruct
LOCAL_LLM_API_KEY=sk-local
OPENROUTER_LLM_URL=https://openrouter.ai/api/v1
OPENROUTER_MODEL=google/gemini-2.0-flash-lite:preview
OPENROUTER_API_KEY=sk-or-...

EMBEDDING_URL=http://127.0.0.1:1234/v1
EMBEDDING_MODEL=text-embedding-qwen3-embedding-0.6b
EMBEDDING_DIMENSIONS=1024
EMBEDDING_KEY=sk-local

DATABASE_URL=postgresql://ai_gel:ai_gel@postgres:5432/ai_gel
WORKSPACE_PATH=./workspace
MCP_SEARCH_URL=http://your-mcp:8001/sse
```

Без LLM/embedding всё запускается на эвристиках и детерминированном fallback —
удобно для разработки, но агент не «думает», а поиск идёт по словам, а не по смыслу.

---

## Архитектура

```
ТЗ → агент (цикл: уточнить → RAG → дизайн → сборка → оценка → оптимизация)
        │   ├── adapters: OpenSCAD, FreeCAD
        │   ├── cae: CalculiX / OpenFOAM / GetDP + встроенные решатели
        │   ├── dfm/cots: технологичность и стоимость, BOM
        │   ├── tools: ГОСТ-документы (docx/pdf), VLM-аудит
        │   └── memory: pgvector RAG + граф + онтология
        ↓
   артефакты (STL/STEP/FCStd, рендеры, spec.docx, summary.pdf) + инженерная память
```

REST API и MCP-сервер делят один набор инструментов; веб-интерфейс — тонкий клиент
над ними. Сессии агента персистентны (часы), события читаются инкрементально.

План развития и идеи — в [docs/ru/ROADMAP_RU.md](docs/ru/ROADMAP_RU.md).
