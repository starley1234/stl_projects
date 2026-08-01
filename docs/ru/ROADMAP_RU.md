# AI-GEL — производственный план и фактический статус

Этот документ разделяет **реализовано и проверено**, **реализовано как интеграционный контракт** и **требует инженерной валидации**. Это необходимо, чтобы не выдавать инфраструктурную за физическую достоверность.

## Предложения по развитию (приоритеты)

Сгруппированы по ценности и сложности. Чекбоксы — для отслеживания.

### A. Надёжность и достоверность (самое важное)
- [ ] **Сквозная валидация CalculiX в CI**: эталонный cantilever + mesh-convergence против аналитики (балка/плита). Без этого статика — «интеграционный контракт», а не инженерный результат.
- [ ] **FRD → VTK/GLB конвертер**: показывать поля напряжений/перемещений прямо в браузере (тепловые карты на сетке) — закроет последнюю «слепую зону» между решателем и UI.
- [ ] **Реальные принтер-профили + обязательная проверка G-code оператором** для CuraEngine; сегодня это контракт.
- [ ] **Защита от галлюцинаций LLM**: формальный whitelist допустимых CAD-операций + sandbox-таймауты на сборку; выброс не-ватертайт модели — авто-ремонт или явный reject.

### B. UX / продукт
- [x] **Мастер «от фото/чертежа»**: `POST /v1/agent/reconstruct` — VLM распознаёт деталь → инженерное описание + CAD-источник → RAG-прецеденты → сборка → визуальная сверка с образом. В UI: Простой режим («📷 Загрузить изображение») и Продвинутый → «📷 Изображение».
- [x] **Анализ 3D-модели**: Продвинутый режим → «🔬 Анализ модели» применяет к загруженной модели геометрию/DFM/стоимость/FEA/3D-обдув/VLM-аудит.
- [x] **API ⇄ MCP паритет**: 57 MCP-инструментов покрывают REST (включая CAD, VLM, реконструкцию, анализ, slicer).
- [ ] **Sign-off workflow**: статус «требует проверки инженером» с ЭЦП/комментарием перед выпуском пакета — обязательно для safety-critical.
- [ ] **Визуальные аннотации поверх mesh** (маркеры) + сравнение двух версий модели бок-о-бок (есть `compare_images` для образ↔рендер).
- [ ] **Асинхронный прогресс в реальном времени**: SSE/WebSocket вместо поллинга событий (сейчас 1.6 c).
- [ ] **Экспорт всего пакета одним архивом** (STL + STEP + FCStd + ТЗ + ПЗ + метрики + лог решений).

### C. Расширение инструментария
- [ ] **ElmerFEM / GetDP сквозные кейсы** (тепло, ЭМ) вместо точечных проверок; общий 3D-CAE через утверждённые templates/mesh/BC/postprocessors.
- [ ] **OpenFOAM turbulence + snappy для произвольных STL** как первоклассный solver-адаптер.
- [ ] **Сборки (assembly)**: несколько деталей + соединения (constraints) → единый FCStd/STEP.
- [ ] **Лицензированный COTS-каталог** с провенансом/ценой/наличием и авто-обновлением.

### D. Платформа / эксплуатация
- [ ] **Multi-tenant**: изоляция проектов и пользователей до запуска в общую эксплуатацию.
- [ ] **Секреты в Vault/Docker secrets**, не только `.env`; RBAC-enforcement по проектам.
- [ ] **Observability**: структурированные логи, tracing (OpenTelemetry), метрики сессий/итераций в Grafana.
- [ ] **Фоновые очереди с приоритетами и лимитами ресурсов** (сейчас SKIP LOCKED без приоритета).
- [ ] **MCP-client**: подключение внешних `MCP_*` серверов из конфига (поиск, генерация изображений, TTS) как реальные инструменты агента.

### E. Технический долг (быстрые победы)
- [ ] Включить auth по умолчанию в production-профиле; руководство по bootstrap-admin.
- [ ] React/Three.js viewer как отдельный фронтенд (сейчас всё в одном `index.html`).
- [ ] Покрыть FreeCAD-адаптер в CI (сейчас skip, если бинарника нет).
- [ ] Документировать расширение онтологии новыми типами узлов.



## Журнал доводки (унификация конфигурации, надёжность LLM/RAG, UI-тема)

- **Единый `.env`** вместо YAML/DB: `ai_gel/_env.py` грузит `.env` (монтируется в контейнер `./.env:/app/.env:ro`), парсит собственным парсером с **детерминированным first-wins** для дублей (явная настройка не перекрывается «залипшим» примером), понимает `export`/комментарии/кавычки/BOM. Переменные маппятся на legacy `AI_GEL_*` (`DATABASE_URL` c `+asyncpg` → psycopg, `WORKSPACE_PATH`, `APP_PORT`).
- **Реестр провайдеров в БД удалён**: `ProviderService` берёт провайдеры **только из `.env`** (`LOCAL_LLM_*`/`OPENROUTER_*`); LLM/VLM/embed работают без БД. `agent_loop.start_runner` при недоступной очереди БД падает в in-process поток (агент стартует), `queue/worker` ретраят БД с backoff вместо краш-эксита.
- **Диагностика**: при старте и в `GET /v1/config` (вкладка «Настройки») видны сырые значения из `.env` (first/used), флаги дублей с номерами строк, и **замаскированный DATABASE_URL** (`postgresql://user:***@host/db`) — сразу видно, к какой БД подключается RAG. Ошибка RAG в ленте агента несёт masked URL.
- **compose-надёжность**: `DATABASE_URL` по умолчанию строится из `POSTGRES_PASSWORD`/`POSTGRES_DB` (встроенный postgres всегда отвечает теми же кредами, что и приложение); `WORKSPACE_PATH` защищён от перекрытия `.env`.
- **UI**: день/ночь (🌙/☀️, сохраняется в localStorage).
- Тесты: +8 (`test_env_authoritative.py`, `test_llm_resilience.py`), всего 82 зелёных.

## Журнал доводки (коммит «онтология узлов-деталей, уточняющие вопросы агента, потоки и ЭМ-поля, прод-щиты»)

- **Онтологическая библиотека** (`docs/ru/ONTOLOGY.md`): сильная модель через `POST /v1/ontology/curate` пишет лаконичные узлы-детали (строгая pydantic-схема: name/category/description/engine/source/param-контракты с min/max/options), каждый опционально **build-валидируется боевым движком** и получает честный статус `validated|draft`; хранение `ontology_nodes` (pgvector, гибридный поиск 70% косинус + 30% ts_rank, upsert по name+category, авто-создание схемы + `db/init.sql`). Слабая модель потребляет через `POST /v1/ontology/advise` (семантические кандидаты → LLM выбирает узел и параметры; без LLM — честный `fallback-defaults`) и `POST /v1/ontology/nodes/{id}/instantiate` (строгая валидация параметров: unknown/выход за пределы/enum → 422; openSCAD — `-D`, FreeCAD — инжекция заголовка). Seed-библиотека: 8 узлов (`ai_gel/ontology/library.py`), все собраны и watertight в тестах. MCP: 7 инструментов parity.
- **Уточняющие вопросы агента**: конфиг `agent.clarify: auto|always|off` (+`clarify_max_questions`, по умолч. 2). На intake LLM при неоднозначном ТЗ возвращает 1–2 коротких вопроса → сессия встаёт в `awaiting_input`, событие `clarify`; ответы через `POST /v1/agent/sessions/{id}/answers` (`answers`, `free_text`, `skip_questions`) сливаются в fields/brief и сессия продолжается ровно один раз (флаг `clarified`, зацикливание невозможно). Веб: бейдж awaiting_input + форма вопросов с селектами/свободным текстом. Очередь: `awaiting_input` — чистый park, не failure.
- **Потоки (`POST /v1/sim/flow`)**: internal-солвер развитого течения в плоском канале — точный Пуазейль (laminar), Блазиус + 1/7-профиль (turbulent), Re-режимы, Δp, τ_wall, длина начального участка, предупреждения (сжимаемость, недоразвитый профиль, переходный режим), пресеты жидкостей (вода/воздух/масло ISO32/гликоль/custom), артефакты `field.vtk` + `profile.svg`. **OpenFOAM-проверка** (`solver: auto|openfoam`): генерация полноценного кейса blockMesh→icoFoam→foamToVTK (env из `/usr/share/openfoam/etc/bashrc`, override `AI_GEL_OPENFOAM_BASHRC`) и **самопроверка против теории** — vmax 0.35 %, Δp 10 % в живом прогоне; статус доступности в `GET /v1/sim/cases`. Debian-ловушка с `findBlockMeshDict.H line 61` решается заголовком `FoamFile{class dictionary}` в blockMeshDict.
- **ЭМ-поля (`POST /v1/sim/em`)**: scipy-FDM 5-точечный Пуассон (векторизованная COO-сборка, ≤300×300). Электростатика (проводники rect|disk + εr → V/E, энергия, C/м; пластинчатый конденсатор — E=V/d точно, C выше идеального на краевое поле — физично) и магнитостатика A_z (провода/катушечные окна + μr → B; **самопроверка по Био–Савару** `biot_savart_mean_err_pct`; у пробы: 0.4–0.5 % на r=10–15 мм). Артефакты VTK → ParaView. Фикс `_conductor_mask` (затирала маску — ES возвращала нули; баг подтверждён и убит тестом).
- **Прод-адаптация**: `GET /version` (git sha `AI_GEL_GIT_SHA` из Dockerfile build-arg); HTTP-щиты `ai_gel/core/http_shields.py` (security headers, лимит тела запроса, token-bucket per token/IP на мутирующие запросы; конфиг `security:` + env overrides; оговорка про per-worker bucket); интерполяция `${VAR}`/`${VAR:-default}` в `config/ai_gel.yaml` (12-factor); `config/ai_gel.prod.yaml`, `.env.example`, `deploy/systemd/*`; scipy в requirements; `openfoam` в Docker-образ (можно выкинуть — симуляторы деградируют корректно); `ai_providers`/`ontology`/`embedding` остаются в config как и просили.
- **Тесты**: +30 pytest (`test_ontology.py`, `test_sim.py`, `test_clarify.py`) — физика сверена с аналитикой (Пуазейль, V/d, Био–Савар), контракты схем/параметров, pause/answers/resume цикл агента; mock_llm научился `RETURN_CLARIFY/RETURN_ONTOLOGY_PICK/RETURN_ONTOLOGY_CURATE`. Итого 48 pytest зелёных.

## Журнал доводки (коммит «конфиг-провайдеры, FreeCAD-проекты, MCP parity»)

- **Статическая конфигурация** `config/ai_gel.yaml` (`AI_GEL_CONFIG` для переопределения): провайдеры (протокол/kind, base_url, ключ через env или напрямую, модель по умолчанию, прокси) синхронизируются в реестр БД при старте API; секция `embedding` (base_url + ключ + модель + dimensions) работает НАПРЯМУЮ — устранена главная конфигурационная ловушка «RAG не подключается» (раньше требовались `AI_GEL_EMBEDDING_PROVIDER_ID`+`_MODEL` в env).
- **Диагностика RAG**: `/health.embedding` (backend + detail), `GET /v1/memory/embeddings/status`, `POST /v1/memory/embeddings/test` (живой probe + измеренная размерность); цепочка разрешения backend: config → env-pointers → default-провайдер реестра (probe с кешем) → Ollama → hashed-ngram fallback.
- **FreeCAD проекты**: адаптер с двумя режимами (host-python `import FreeCAD` с автопоиском `/usr/lib/freecad-python3/lib` — обход сломанных distro `freecadcmd`; и classic `freecadcmd`); футер экспортирует FCStd + STEP + STL через MeshPart с заданным deflection; проверка артефактов (больше нет тихого успеха без файлов). Агент выбирает движок (`fields.engine` или «FreeCAD» в ТЗ), LLM-контракт расширен полем `engine`; проверено end-to-end: FCStd 5 КБ + STEP 26 КБ + watertight STL 480 граней, 7 артефактов в сессии.
- **Ингест документов в RAG**: `POST /v1/memory/ingest` (текст или workspace docx/pdf) → дерево чанков с рёбрами `contains`/`next_chunk`; в MCP тоже.
- **MCP ⇄ API parity**: сервер покрывает весь tool surface (CAD/CAE/DFM/cost/документы/память/сессии агента/LLM/COTS).
- Мелочи: VLM-шаг агента корректно пропускается, если движок не выдал превью; `run()` научился передавать env; новые тесты — всего 22 pytest.

## Журнал доводки (коммит «агент + RAG + веб-лаборатория»)

- **Автономные сессии агента** `POST /v1/agent/sessions`: ТЗ → уточнение → RAG → дизайн (LLM/эвристика) → сборка → ограничения → оптимизация параметров → DFM/cost → VLM-аудит → документация (`spec.docx`, `summary.pdf`) → запись решений в память. Сессии персистентны (файлы session.json/events.jsonl/control.json), события инкрементальны (`events?after=N`), поддержаны stop/resume, резюме после рестарта по cursor; исполнение — queue worker (kind `agent`) либо поток API без БД. Проверено end-to-end: LLM-режим через mock-провайдер (16 артефактов, 17 узлов памяти, VLM pass), эвристика без БД/LLM, stop→resume→done, скачивание документов, защита файлового эндпоинта.
- **RAG усилен**: hashed bag-of-n-grams fallback эмбеддинг (семантическая близость без модели, косинус 0.30 против 0.00 у нерелевантных пар), гибридный ранг 75 % vector + 25 % `ts_rank`, двунаправленный обход графа, фильтр `project_id`, `POST /v1/memory/edges`.
- **Рендеры**: помимо основного iso-предпросмотра сохраняются проекции front/top/right с дистанцией от габарита сетки (артефакты kind `view`); `result.json` теперь персистит имя/артефакты, добавлен `GET /v1/jobs` (история переживает рестарт).
- **Веб-лаборатория переписана**: мастер ТЗ с кликабельными вопросами, запуск агента, живая лента событий с превью/пэйлоадами, галерея рендеров, 3D с OrbitControls и выбором точки/нормали для FEA-селектора, история jobs, RAG-поиск с барами сходства и чипами графа, добавление узлов, RAG-ассистент, Bearer-token для production-режима.
- **Тесты**: 16 pytest (embedding, события сессий, документы, рендер-контракты), node --check для JS; `tools/mock_llm.py` — детерминированный OpenAI-compatible провайдер для E2E (models/chat/embeddings/VLM).

## Журнал доводки (коммит «доведено до ума»)

Исправлено и проверено в живом прогоне (API + PostgreSQL/pgvector + OpenSCAD/Gmsh):

- Memory search падал с SQL-ошибками: рекурсивный CTE без `WITH RECURSIVE` и недопустимый `GROUP BY` по CTE — запрос переписан, семантика и онтологические связи возвращаются (`related`).
- Gmsh 3D: `Mesh.Algorithm3D = 4` требует Netgen, которого нет в Debian/Ubuntu-сборках gmsh → заменено на Delaunay (1); STL→tetra пайплайн проверен.
- Path traversal в `POST /v1/tools/documents/{docx,pdf}` и `output_name` слайсера — валидация имени файла pattern'ом; `POST /v1/cae/static` теперь читает STL только внутри workspace (`job_file`, относительные пути — от корня workspace).
- CalculiX deck: nset/elset больше не превышают лимит длины строки ccx (~256 символов) — списки id разбиваются на строки по 16.
- PDF-отчёты/документы теряли кириллицу (шрифт Helvetica = latin-1): регистрация DejaVuSans (`fonts-dejavu-core` в Docker-образе), fallback — замена неподдерживаемых символов; добавлена разбивка отчёта на страницы.
- Таймаут subprocess вынесен в `AI_GEL_SUBPROCESS_TIMEOUT` (по умолч. 900 с): полные сборки `1.scad`/`2.scad` считаются 3.5–5 мин и раньше упирались в 300 с; для сборок рекомендована очередь `worker`.
- Queue worker без `AI_GEL_DATABASE_URL` падал неочевидно — теперь явная ошибка; URL читается при вызове (тестируемо).
- Включение auth с пустой таблицей токенов блокировало доступ навсегда — добавлен break-glass `AI_GEL_BOOTSTRAP_ADMIN_TOKEN`; RBAC (viewer/engineer/admin) проверен end-to-end.
- Добавлен `POST /v1/memory/edges` — раньше связи графа создавались только внутри агента.
- `tools/openscad` без распакованного AppImage теперь использует системный OpenSCAD; `Makefile health` бьёт в актуальный порт `AI_GEL_PORT`; healthcheck postgres берёт user/db из переменных.
- Регрессионные тесты: `tests/test_regressions.py` (traversal, длина строк .inp, guard воркера, bootstrap-auth).

## Реализовано и проверено

- [x] OpenSCAD headless: STL, PNG, PDF, геометрические метрики.
- [x] FreeCAD headless build contract: FCStd, STEP, STL.
- [x] Gmsh: закрытый STL → тетраэдральная объёмная сетка; тест построения выполнен.
- [x] CalculiX input deck, статические закрепления/силы, von Mises parser и safety factor.
- [x] PostgreSQL/pgvector: проекты, граф инженерных узлов, rationale log, annotations.
- [x] LLM/VLM провайдеры из `.env` (LOCAL_LLM_*/OPENROUTER_*); реестр БД удалён, провайдер резолвится напрямую.
- [x] Внешняя embedding-модель LM Studio через `/v1/embeddings`.
- [x] Browser provider/model selector с cookies без хранения секретов.
- [x] Clarification interview и readiness score.
- [x] Three.js STL viewer, face raycast и преобразование клика в FEA boundary selector.
- [x] DFM FDM heuristics, cost estimator, COTS starter catalog, BOM, Word/PDF.
- [x] RAG stage-2: детерминированный прозрачный реранкер кандидатов (vsm/keyword/coverage/graph/recency, веса из конфига, разбор в выдаче) + общий ingest документов (REST/MCP/агент, версии spec_rev).
- [x] Онтология: линейные версии узлов (history/version N/rollback), голосование ±1 на голосующего, измеряемая build-статистика instantiate, честная поправка доверия в поиске, серийный экспорт STL (batch → zip+manifest).
- [x] Новые верифицированные симуляторы: тепло 2D (энергобаланс, аналитика), катушка (Гровер+Максвелл vs Уилер, 1.5%), коаксиал (аналитика + GetDP FEM: L′ 0.05%, C′ 0.004%), duct3d против точного серийного решения (0.77%), обдув STL в OpenFOAM (Cd сферы 1.1%, собственная интеграция полей в обход сломанного в Debian-сборке forceCoeffs).
- [x] ГОСТ (ЕСКД) документы: основная надпись ГОСТ 2.104-2019 + оформление ГОСТ 2.105-2019 для docx/pdf; 4 шаблона (ТЗ, ПЗ, отчёт об испытаниях, отчёт о расчёте); REST/MCP/UI; агент выпускает spec.docx/summary.pdf в ЕСКД.
- [x] Дружелюбная веб-морда: пошаговые вкладки, примеры-чипы, встроенная справка, статус-чипы (API/LLM/embedding), теплокарты, вкладка документов ЕСКД, подробная инструкция по настройке (docs/ru/CONFIG.md).
- [x] PostgreSQL SKIP LOCKED worker queue (kind=sim для всех симуляторов).
- [x] Optional bearer-token middleware, включаемый `AI_GEL_AUTH_REQUIRED=true`.
- [x] CuraEngine integration contract и canonical FreeCAD manifest utility.

## Реализовано как интеграционный контракт

- [~] FreeCAD canonical diff: `ai_gel.tools.freecad_diff` создаёт стабильный манифест, но следует добавить отдельный API/CI workflow, выполняемый в FreeCADCmd container.
- [~] CuraEngine: API вызывает CLI с проверенным профилем; нужен реальный профиль принтера и обязательная проверка G-code оператором.
- [~] OpenFOAM: канальный кейс полностью автоматизирован с самопроверкой (`/v1/sim/flow`, см. выше); общие 3D-кейсы, turbulence models и snappyHexMesh-меши — через external adapter, нужны утверждённые templates/mesh/BC/postprocessors. ElmerFEM/GetDP — сквозных кейсов пока нет (2D ЭМ покрывает встроенный FDM-решатель).
- [~] Browser annotations сохраняются в PostgreSQL; для полной UX-связки нужно отображение сохранённых маркеров и выбор типа/нагрузки прямо поверх mesh.
- [~] Job compare API сопоставляет сохранённые метрики двух CAD jobs; FEA contour comparison ждёт FRD→VTK/GLB converter.

## Обязательные шаги перед production-использованием

- [x] Настроить CI (GitHub Actions: pgvector service, openscad+xvfb, полный pytest, API smoke с mock-LLM и живым ГОСТ-эндпоинтом). SAST/dependency scan — далее.
- [ ] Включить auth, создать bootstrap admin token в защищённом механизме, добавить RBAC enforcement по проектам.
- [ ] Вынести секреты в Docker secrets/Vault, не ограничиваться `.env`.
- [ ] Настроить reverse proxy, HTTPS, CORS, rate limits, backups и monitoring.
- [ ] Провести benchmark CalculiX: cantilever, tensile, mesh convergence, сравнение с аналитическим решением.
- [ ] Ввести утверждённые материалы, коэффициенты запаса, printer profiles и review/sign-off workflow.
- [ ] Реализовать и проверить FRD→VTK/GLB с дискретными полями S/U для browser heatmaps.
- [ ] Добавить изоляцию проектов и пользователей до multi-user deployment.
