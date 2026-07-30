# AI-GEL — производственный план и фактический статус

Этот документ разделяет **реализовано и проверено**, **реализовано как интеграционный контракт** и **требует инженерной валидации**. Это необходимо, чтобы не выдавать инфраструктурную за физическую достоверность.

## Реализовано и проверено

- [x] OpenSCAD headless: STL, PNG, PDF, геометрические метрики.
- [x] FreeCAD headless build contract: FCStd, STEP, STL.
- [x] Gmsh: закрытый STL → тетраэдральная объёмная сетка; тест построения выполнен.
- [x] CalculiX input deck, статические закрепления/силы, von Mises parser и safety factor.
- [x] PostgreSQL/pgvector: проекты, граф инженерных узлов, rationale log, annotations.
- [x] Provider registry: LM Studio, OpenRouter и любой OpenAI-compatible API.
- [x] Внешняя embedding-модель LM Studio через `/v1/embeddings`.
- [x] Browser provider/model selector с cookies без хранения секретов.
- [x] Clarification interview и readiness score.
- [x] Three.js STL viewer, face raycast и преобразование клика в FEA boundary selector.
- [x] DFM FDM heuristics, cost estimator, COTS starter catalog, BOM, Word/PDF.
- [x] PostgreSQL SKIP LOCKED worker queue.
- [x] Optional bearer-token middleware, включаемый `AI_GEL_AUTH_REQUIRED=true`.
- [x] CuraEngine integration contract и canonical FreeCAD manifest utility.

## Реализовано как интеграционный контракт

- [~] FreeCAD canonical diff: `ai_gel.tools.freecad_diff` создаёт стабильный манифест, но следует добавить отдельный API/CI workflow, выполняемый в FreeCADCmd container.
- [~] CuraEngine: API вызывает CLI с проверенным профилем; нужен реальный профиль принтера и обязательная проверка G-code оператором.
- [~] OpenFOAM, ElmerFEM, GetDP: external solver adapters проверяют бинарник и запускают case; для каждой физики ещё нужны утверждённые templates/mesh/BC/postprocessors.
- [~] Browser annotations сохраняются в PostgreSQL; для полной UX-связки нужно отображение сохранённых маркеров и выбор типа/нагрузки прямо поверх mesh.
- [~] Job compare API сопоставляет сохранённые метрики двух CAD jobs; FEA contour comparison ждёт FRD→VTK/GLB converter.

## Обязательные шаги перед production-использованием

- [ ] Настроить CI: unit tests, Docker build, SAST, dependency scan.
- [ ] Включить auth, создать bootstrap admin token в защищённом механизме, добавить RBAC enforcement по проектам.
- [ ] Вынести секреты в Docker secrets/Vault, не ограничиваться `.env`.
- [ ] Настроить reverse proxy, HTTPS, CORS, rate limits, backups и monitoring.
- [ ] Провести benchmark CalculiX: cantilever, tensile, mesh convergence, сравнение с аналитическим решением.
- [ ] Ввести утверждённые материалы, коэффициенты запаса, printer profiles и review/sign-off workflow.
- [ ] Реализовать и проверить FRD→VTK/GLB с дискретными полями S/U для browser heatmaps.
- [ ] Добавить изоляцию проектов и пользователей до multi-user deployment.
