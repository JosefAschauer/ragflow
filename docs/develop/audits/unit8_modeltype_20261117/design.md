# Unit 8 design v3: `ModelTypeDecision` renumbering in `--migrate` (2026-11-17)

v2 folded in review round 1 (`design_review_r1_astra.md`, `ba8072d57`). v3 applies the operator's ruling of
2026-11-17, option (b) (`../seam_audit_20261114/all_dataset_decisions.md:50-51`, `19bdbea48`): two more read-only
checks narrow cell E, the rest stays as recorded gaps (§9). The trace of the fork's writers that the ruling's second
check depends on is in §2.4; it produced a third check of the same kind (E3), marked as outside the ruling's wording.

Design only, no code. Source of the task: `../handover_20261116_lab_next.md` unit 8 and operator decision 2
(lines 109-110, 126-133); `../seam_audit_20261114/all_dataset_decisions.md:37-43`; open point
`../seam_audit_20261114/enum_E5a.md:186-188`. Branch `spike/go-qdrant-rc1` at `6e85fada2`.

Decision text (binding): `--migrate` renumbers stored decision models from bit 128 (upstream's value) to 512 (the
lab's). The design must settle first how the migration tells an upstream-written 128 (decision) from a fork-written
128 (vision retrieval). No wordlists or name heuristics. If no reliable discriminator exists, back to the operator
before any code.

## 0. Hard facts (verified this session)

- `entity.ModelType` is a bitmask stored in the integer column `tenant_model.model_type`
  (`internal/entity/types.go:28-57`, `internal/entity/tenant_model.go:25`). Lab bits: 128 `vision_retrieval`,
  256 `vision_rerank`, 512 `decision`. Upstream (`origin/main:internal/entity/types.go`): 128 `decision`, nothing above.
- Upstream introduced the decision type in `5a6b09406` (2026-10-21, tags `dev-20261022` onward) together with
  `dialog.decision_id` / `dialog.tenant_decision_id` and `tenant.decision_id` (later moved to `user_tenant`).
- No lab commit ever had decision at 128: lab parent `cf43e46ec` has the two vision bits and no decision; the D15
  merge commit `0aef34f67` (2026-11-03) already carries decision at `1 << 9`.
- The fork (Python, `/home/jo/rf/ragflow_p1/common/constants.py:102-111`, vendored copy
  `vision_sidecar/vendor/common/constants.py:102-111`) has `VISION_RETRIEVAL = 128`, `VISION_RERANK = 256`, no
  decision type, no bit 512, no `decision_id` column in `db_models.py`.
- `--migrate` runs with the app stopped; server modes do not migrate and refuse a database without the lab's
  `fork_settings.backfill` row (`internal/dao/database.go:398`, `internal/dao/migration.go:1438`).
- Lab database (`ragflow_go`, MySQL 8.4.5, read-only SELECTs, 2026-11-17):

  | Fact | Value |
  |---|---|
  | `tenant_model.model_type` histogram | 1 x2, 9 x1, 130 x2, 272 x1 |
  | Rows with bit 128 | 2, both `jinaai/jina-embeddings-v4` (HuggingFace), value 130 = embedding + 128 |
  | Rows with bit 512 (`model_type >= 512`) | 0 |
  | `user_tenant` rows with `decision_id` or `tenant_decision_id` set | 0 of 3 |
  | `dialog` rows with `decision_id` or `tenant_decision_id` set | 0 of 4 |
  | `dialog.decision_id` column | present (added by the D15 `--migrate`) |
  | `system_settings` `fork_settings.backfill` | `gate-f-d`, created 2026-10-10 |
  | `system_settings` `mysql_migration.database.version` | `v1.0.0.1` |

  The lab database holds no decision model at either bit. On it the migration has nothing to renumber.

## 1. Impact checked

CodeGraph CLI (`codegraph impact` / `callers`), then grep for literals; two `explorer` sweeps (Go; sidecar, fork,
frontend).

- `codegraph callers migrateSchema`: `InitDB` (`internal/dao/database.go:379`) and
  `TestConcurrentMigratesRunOneAfterTheOtherOnMySQL` (`internal/dao/migrate_lock_mysql_integration_test.go:98,123`).
  `codegraph impact migrateSchema`: 6 symbols (`InitDB`, `cmd/ragflow_server.go main:513`, the MySQL lock test, two
  manual/live tests that reach `InitDB`).
- `codegraph callers RunMigrations`: `migrateSchema` (`database.go:449`) and
  `TestVastbaseMetaManualMigrationsConverge` (`internal/dao/vastbase_meta_integration_test.go:255,258`). The new step
  is placed in `migrateSchema`, not in `RunMigrations`, so the Vastbase test is not reached.
- `codegraph impact ModelTypeDecision`: 19 symbols (listed in §3). The constant does not change; no reader or writer
  of it changes. The unit adds one migration step and its marker.
- No numeric literal 128/256/512 or `1<<7`/`1<<9` assigns a model type in non-test Go; only comments in
  `types.go:24-25,45,48,49`.
- Callback or method-value sites: none among the touched symbols (the step is called directly from `migrateSchema`);
  Serena not needed.

## 2. The discriminator

### 2.1 What cannot discriminate (evidence)

| Candidate | Why it fails |
|---|---|
| The bit pattern of the row | A bare 128 is legal on both sides: upstream `AddModel` with `["decision"]`, and the fork's `ensure_vision_retrieval_from_env` (`api/db/joint_services/tenant_model_service.py:406`) writes `ModelTypeBinary.VISION_RETRIEVAL.value` alone. 130 in the lab is embedding + vision retrieval, but upstream may combine decision with any other type too. |
| Recomputing from the model catalog ("the model's own type data") | The catalog declares neither type. `conf/llm_factories.json` has zero `decision`, `vision_retrieval` or `vision_rerank` entries; `modelTypeStringToBit` (`internal/dao/model_migration.go:52-62`) has nine names, none of the three, so `factoryModelTypeBits` returns 0 and `seedTenantModels` skips (`:708-709`). The only declared decision model is the SystemOne driver's runtime `ListModels` (`internal/entity/models/systemone.go:86,102`). Every other decision or vision row gets its bits from a request body: `AddModel` (`internal/service/model_service.go:3044-3051`), `addModelToInstance` (`:975-982`), `AlterProviderInstance` (`:2470`), `AlterModel` via `resolveModelType` (`:2898-2915`, whose `float64` arm stores the client's integer as sent). The row keeps no record of the names it was created from (`extra` holds `max_tokens`, `is_tools` and similar only). |
| Matching on provider or model name | A name heuristic; excluded by the core contracts. |
| `mysql_migration.database.version` | Shared by upstream Go, the Python migration and the lab (`internal/dao/migration_version.go:36-39`); same values on all lineages. |
| References (`tenant_decision_id`, `vision_retrieval_id`) | Cover referenced rows only. An unreferenced model stays undecided. Usable as a tripwire, not as the rule. |

So no per-row discriminator exists. The meaning of bit 128 is a property of which software wrote the database, not of
the row.

### 2.2 Answer: the database's recorded origin, read before the run changes it

A database gets its 128 rows from exactly one vocabulary until a lab `--migrate` first touches it:

- upstream Go never writes vision retrieval (`ModelTypeFromString("vision_retrieval")` is 0 there);
- the fork and the lab never write decision at 128 (the fork has no decision type; no lab build had it at 128, §0);
- a lab server mode cannot write into a database that no lab `--migrate` has prepared
  (`requireForkSettingsBackfill`, `database.go:398`). The one lab writer outside that guard is the lab data import
  tool (`labdata.Import`, `internal/forkquery/labdata/importer.go:364`, no marker check): see H3.

Two recorded facts identify the origin. Both are read at the very start of `migrateSchema`, before any step of the
same run alters them:

- **S1, lab marker:** a `system_settings` row named `fork_settings.backfill` exists (written only by the lab's
  `migrateForkSettingsBackfill`, `migration.go:1264,1282,1526`; "the lab's own row", `migration.go:1261-1263`).
  Presence by name, any value.
- **S2, decision schema:** column `dialog.decision_id` exists. Only a Go build with the decision type creates it
  (upstream since `5a6b09406`; the lab since D15). The fork's Python models do not have it.

Plus the unit's own marker **S3** (§4.2). `R128` is the set of `tenant_model` rows with bit 128; it is empty when the
table is missing. On a text `model_type` column (`tenantModelModelTypeIsInteger`, `model_migration.go:1099`) each
value is parsed as `mergeTenantModelTypeBits` does (`model_migration.go:1085-1094`: type name, else `Atoi`), because
the later merge step turns numeric text "128" into integer 128. A text column with any value carrying bit 128 is
refused (`text_layout_with_bit_128`, §4.3): the step writes integers only, and no known database has that shape.
A text column without such a value is cell C.

| # | S3 | R128 | S1 lab marker | S2 decision schema | Origin | Action |
|---|---|---|---|---|---|---|
| A | present, known value | any | any | any | already decided | no-op |
| B | present, unknown value | any | any | any | written by something else | refuse `layout_marker_unknown` |
| C | absent | empty | any | any | any (fresh, upstream without decision models, lab) | write S3 |
| D | absent | non-empty | present | any | lab lineage: 128 is vision retrieval | tripwire (§4.3), no row change, write S3 |
| E | absent | non-empty | absent | present | upstream Go with decision models, never lab-migrated: 128 is decision | checks E0-E3 (§4.3), then renumber every R128 row, write S3 |
| F | absent | non-empty | absent | absent | not established (a fork Python database adopted directly, or an upstream database never migrated by its own build) | refuse `origin_undetermined`, list the rows |

Why this is reliable, per origin:

- **Lab database (the only lab deployment):** S1 since 2026-10-10, before upstream had a decision type (10-21) and
  before D15 (11-03). Cell D or, with no 128 rows, cell C. Today: D, 2 rows of 130, 0 decision references.
- **Upstream database adopted from unit 8 on:** S1 is absent on the first lab `--migrate`, because the step reads it
  before `migrateForkSettingsBackfill` (the last step of `migrateSchema`, `database.go:518`) writes it. Cell E (or C).
  The step commits the rows and S3 in one transaction, so a crash later in the run leaves S3 set and the re-run is a
  no-op; a crash before the commit leaves S1 still absent and the re-run decides the same.
- **Fork Python database adopted directly:** cell F refuses. That path was dropped (2026-11-07, no production data
  migration), so it gets no automatic rule. Ruled: it stays a refusal (§9).

### 2.3 Residual holes (stated, not covered by the rule)

- **H1.** An upstream database with decision models that a lab build between D15 and unit 8 had already migrated
  carries S1 and reads as cell D. No such database exists: the lab build has one deployment, and its database has
  0 rows with bit 512, 0 decision references and only 130-valued 128 rows. The tripwire in §4.3 refuses the
  referenced case. From unit 8 on the hole is closed, since every lab `--migrate` runs the step before S1 is written.
- **H2.** A fork Python database that an upstream Go build with the decision type had migrated (S2 present, S1
  absent) reads as cell E and its vision-retrieval rows would be renumbered. The precondition in §4.3 refuses when
  any row carries bit 256 or 512; a fork database with vision retrieval but no vision rerank passes it. The lineage
  does not exist (production never runs upstream Go on its database). The dry run prints every row before the apply
  (§5), which is the human check for it.

- **H3.** S2 is not upstream-only: the lab's AutoMigrate creates `dialog.decision_id` too, and S1 is written last. A
  lab-built database whose first `--migrate` (by a build between D15 and unit 8) stopped between AutoMigrate and the
  backfill, and into which `labdata.Import` then copied fork rows with 128, shows S1 absent and S2 present and reads
  as cell E. No such database exists (the lab database has S1). A unit 8 build cannot produce one: its first
  `--migrate` writes S3 in cell C before any row exists, so later imports land in a decided database. The 256/512
  precondition refuses the case whenever a vision-rerank row was imported as well. Check E1 (v3) closes it: such a
  database has the `fork_dataset_profile` table.

### 2.4 Trace: the fork's vision-retrieval references (basis of checks E2 and E3)

Every site in `/home/jo/rf/ragflow_p1` (`api`, `rag`, `common`, `tools`) that names `tenant_vision_retrieval_id`:

| Site | Role |
|---|---|
| `api/apps/services/dataset_api_service.py:277,280` (`_verify_vision_retrieval_selection`) | **the one writer of the dataset key**: `parser_config["tenant_vision_retrieval_id"] = model_config.get("id")`, the `tenant_model` id, on every dataset save with `enable_vision_rag` |
| `api/utils/validation_utils.py:594,786-787` | request field, `str \| int \| None`: a client value passes through when vision is off; it may be a legacy `tenant_llm` integer id (`rag/nlp/search.py:551`) |
| `api/utils/api_utils.py:452` | default `None` |
| `rag/nlp/search.py:510,562`, `rag/svr/task_executor.py:478`, `rag/svr/task_executor_refactor/task_handler.py:664`, `dataset_api_service.py:243`, `rag/utils/vision_rag.py:290` | readers; the name key `vision_retrieval_id` wins, the id is the fallback |
| `api/db/db_models.py:1152-1153,2015,2679` | **columns `tenant.vision_retrieval_id` and `tenant.tenant_vision_retrieval_id`** ("id in tenant_model"), added by the fork's own column migration |
| `tools/scripts/mysql_migration.py:1784` | fills `tenant.tenant_vision_retrieval_id` from the name column |
| `api/db/services/user_service.py:185,218,262`, `api/apps/services/models_api_service.py:46`, `api/db/joint_services/tenant_model_service.py:713` | readers of the tenant column |

Where the dataset key is stored: `knowledgebase.parser_config` (JSON), copied into `document.parser_config`.

What the trace shows:

- E2 as ruled is sound but partial. It sees a vision-retrieval model that a vision-enabled dataset was saved with. It
  does not see a model no dataset uses, a legacy integer id, or a dataset that carries only the name key.
- The fork's schema itself carries a fact upstream never has: the column `tenant.tenant_vision_retrieval_id`.
  Upstream Go has no `vision_retrieval` anywhere under `internal/` (`git grep` on `origin/main`: none), and its
  default-model move drops a fixed column list without it (`tenant_default_models_migration.go:36-40`), so the column
  survives an upstream `--migrate`. The lab database, built by Go, has no such column on any table (read-only
  check). That is check E3. It does not depend on which rows or datasets exist, so it covers what E2 misses. It goes
  beyond the two checks named in the ruling; it only adds a refusal, and the operator can strike it.

## 3. Readers and writers of the renumbered value

The migration changes stored values only. No reader or writer below changes; the list is the reach of a stored 128
versus 512 and the evidence that nothing else stores the bit.

### 3.1 Go writers of `tenant_model.model_type`

| Site | Value source | Runs in |
|---|---|---|
| `internal/service/model_service.go:1001-1016` `createModelRecord` (from `addModelToInstance` `:969`, `CreateProviderInstance` `:833`) | request or driver `ModelTypes` names through `ModelTypeFromString` (`:975-982`) | server |
| `model_service.go:2302-2311` `ensureOCRProviderFromEnv` | constant `ModelTypeOCR` | server |
| `model_service.go:2469-2490` `AlterProviderInstance` | request names | server |
| `model_service.go:2844-2889` `AlterModel` via `resolveModelType` (`:2898-2915`) | request: name, names, or a raw number (`float64` arm) | server |
| `model_service.go:3042-3099` `AddModel` | request names | server |
| `internal/dao/model_migration.go:517` `migrateTenantModels` | `modelTypeStringToBit` over legacy `tenant_llm` strings | `--migrate`, gate `v0.26.0` |
| `model_migration.go:718,737` `seedTenantModels` | `factoryModelTypeBits`; never 128/256/512 | `--migrate`, gate `v0.27.2` |
| `model_migration.go:1061-1066` `mergeTenantModelTypes` | legacy text or `Atoi`; text column only | `--migrate`, gate `v0.27.2` |
| `internal/forkquery/labdata/importer.go:609-614`, `columns.go:374-376` | integer verbatim from the source (fork) row | lab data import tool |
| `internal/forkquery/retrieval/retrievaltest/world.go:95-98` | constants (embedding, rerank) | test world |
| **new:** the unit 8 step | `(model_type &^ 128) \| 512` in cell E | `--migrate`, marker S3 |

Raw SQL on `tenant_model` exists only in `model_migration.go` (lines above). `migrateTenantModelMaxTokens` writes
`extra` only. All runtime writers go through names and the lab constant, so they write 512 for decision already; the
`float64` arm of `resolveModelType` stores whatever integer a client sends (pre-existing, upstream code, out of
scope; noted in §8).

### 3.2 Go readers of the bits

| Bit | Sites |
|---|---|
| decision (512) | `internal/agentic_rag/decision_config.go:208`; `internal/agent/component/llm_credentials.go:256,307`; `internal/agent/component/categorize.go:72` (mask chat\|decision); `internal/service/chat.go:981`; `internal/service/user_tenant.go:136,320-321,358`; `internal/service/model_factory.go:573-574,887-905`; integration test query `internal/agent/component/categorize_decision_integration_test.go:54` |
| vision retrieval (128) | `internal/ingestion/forkrun/visionmodel.go:89`; `internal/forkquery/route/store.go:217`, `models.go:205,338` |
| vision rerank (256) | `internal/service/chat.go:1257,1335` |
| any (rendering, filters) | `internal/entity/types.go:59-170` (`Has`, `String`, `HumanReadable`, `ModelTypeFromString`); `internal/dao/tenant_model.go:85,113`; `model_service.go:1937,1971,2010,2742`; `model_factory.go:383-384,675,706-707`; `internal/ingestion/component/dispatch_model.go:148,272,357`, `pdf_parser_model.go:100,121`; `internal/ingestion/forkrun/chatmodel.go:155,217,221`; `internal/forkquery/route/embedding.go:79`; `internal/modelcontext/context_length.go:115` |
| the constant, not a stored value (impact list; unaffected) | `internal/entity/models/google.go:79` `finalizeGoogleModelList`; `internal/service/chat.go:481` `llmSettingModelType`; `internal/forkquery/route/models.go:194` `byID`, `:319` `providerInstance`; `internal/ingestion/component/dispatch_model.go:238` `resolveModelConfigByID` |
| migration-only | `model_migration.go:504,820-828,1083-1094,1468-1470`; `tenant_model_max_tokens_migration.go:41-47,112-156` (all through the nine-name map; blind to 128/256/512) |

Effect of an un-renumbered upstream decision row today: it lists and resolves as `vision_retrieval`
(`types.go:93-94,132-133`), is selectable by `visionmodel.go:89`, and fails every decision check.

### 3.3 Other stores

`llm.model_type`, `tenant_llm.model_type` (varchar names), chat `llm_setting.model_type` (names), `llm_factories.json`
(names), `conf/models/*.json` (no types). None holds the integer. `decision_id` columns hold model references, not
type bits.

### 3.4 Sidecar (`vision_sidecar/`)

- `vendor/common/constants.py:102-111` `ModelTypeBinary`: 128 vision retrieval, 256 vision rerank, no 512.
- `vendor/api/db/db_models.py:1894-1904` Peewee `TenantModel.model_type` integer. No schema change in this unit, so
  nothing to add on the Peewee side (AGENTS.md shared-schema rules: no column or index is touched).
- Integer readers/writers in the vendor tree: `vendor/api/utils/model_utils.py:18-22,46-52`;
  `vendor/api/db/services/tenant_model_service.py:31-41,65-70`;
  `vendor/api/db/joint_services/tenant_model_service.py:321,406`. None is referenced by a `canonical_*.py` entry
  point: the canonical paths take Go-resolved configs with name strings (`canonical_index.py:46,136-137,468-473`;
  `canonical_bootstrap.py:457-475` and `canonical_vg.py:391-392` replace the `TenantModelService` lookups). Reach
  status: by grep, not by a runtime trace.
- A 512 bit is invisible to `model_utils` (it iterates the enum). The sidecar has no decision model type.
- Harness fixtures with the integers: `vision_sidecar/test_q1e_window.py:44,91`,
  `harness/gen_chat_resolution.py:37`. They encode 128 as vision retrieval and stay valid.

### 3.5 Frontend (`web/src`)

Names only on the wire: `interfaces/request/llm.ts:15,55,62,87,113,117,130`, `interfaces/database/llm.ts:9,46`,
`utils/llm-util.ts:90`. No numeric bitmask anywhere. No change.

### 3.6 Production fork (`/home/jo/rf/ragflow_p1`)

`common/constants.py:102-111`, `api/db/db_models.py:1894-1904`, `api/db/services/tenant_model_service.py:31-70`,
`api/db/joint_services/tenant_model_service.py:321,406`, `tools/scripts/mysql_migration.py:1590-1602,1814-1828`
(name-to-integer maps, 128 vision retrieval, 256 vision rerank, no decision). No `ModelTypeDecision` in any Go file
there. The fork never stores a decision bit.

## 4. The migration

### 4.1 Mapping

In cell E only, for every row of R128: `model_type := (model_type &^ 128) | 512`, with `update_time` and
`update_date` set. Other bits are kept (129 becomes 513). The arithmetic is done in Go per row, not in SQL, so MySQL
and PostgreSQL behave alike and each change is logged (`id`, `provider_id`, `instance_id`, `model_name`, old, new).
No other table changes: `decision_id` columns reference models and stay valid.

### 4.2 Idempotence marker

A second run cannot infer "done" from the data: after the renumbering, 128 is a legitimate vision-retrieval value.
So the step owns a `system_settings` row, the lab's own like `fork_settings.backfill`, never the shared version
marker (upstream's ordering of `mysql_migration.database.version` would skip or repeat the step on an adopted
database):

- name `model_type.layout`, source `migration`, data type `string`, value `vision128-decision512`.
- Written in the same transaction as the row updates, and on the no-change paths (cells C, D).
- Present with that value: the step returns at once (cell A). Present with another value: refuse (cell B).

### 4.3 Checks that refuse

All are read-only and run before any write; a refusal leaves the database unchanged and fails `--migrate` with the
step's name, the reason code and the affected rows.

| Code | Cell | Condition |
|---|---|---|
| `layout_marker_unknown` | B | S3 holds a value this build does not know |
| `text_layout_with_bit_128` | before the cells | `model_type` is a text column and a value parses to a number with bit 128 |
| `origin_undetermined` | F | 128 rows, no lab marker, no decision schema |
| `decision_reference_on_vision_row` | D | a row of R128 without bit 512 is the target of a non-empty `user_tenant.tenant_decision_id` or `dialog.tenant_decision_id` (the resolved row id: `internal/service/chat.go:985` stores `target.ID`; `internal/entity/chat.go:32-35`), or of the legacy `tenant.tenant_decision_id` where that column still exists: a decision model stored at 128 inside a lab-lineage database (H1) |
| `lab_bits_in_upstream_database` (E0) | E | any `tenant_model` row carries bit 256 or 512: the database is not purely upstream-written |
| `lab_tables_in_upstream_database` (E1) | E | table `fork_dataset_profile` exists. Every lab build creates it on first contact: `--migrate` (`database.go:306`) and a server start, even one that is then refused (`autoMigrateRuntimeModels`, `database.go:612`, before `requireForkSettingsBackfill`, `:398`). Upstream and the fork's Python never create it. Closes H3 |
| `vision_reference_on_decision_row` (E2) | E | a row of R128 has an id equal to the `tenant_vision_retrieval_id` of some `knowledgebase.parser_config` (§2.4). The value is compared as text (the fork accepts a string or a number). A `parser_config` that is not a JSON object carries no reference |
| `fork_schema_in_upstream_database` (E3, outside the ruling's wording, §2.4) | E | column `tenant.tenant_vision_retrieval_id` exists |

Writers reached by these refusals: only the `--migrate` invocation (`cmd/ragflow_server.go:658-667` to
`InitDB` `database.go:379`) and `TestConcurrentMigratesRunOneAfterTheOtherOnMySQL`, which migrates a fresh test
database holding only two `tenant_model_group*` tables (`migrate_lock_mysql_integration_test.go:26-58`; cell C). The
two other tests in the impact list call `InitDB(ctx, false)` (`vision_replay_manual_test.go:311`,
`decision_live_test.go:50`) and do not reach it. No server mode runs the step; no start-time guard is added, because
`requireForkSettingsBackfill` already forces a lab `--migrate`, and from unit 8 on that run writes S3 before S1.

### 4.4 Ordering

First statement of `migrateSchema` (`database.go:442`), before `RunMigrations`:

- S1 must be read before `migrateForkSettingsBackfill` (`database.go:518`) writes it.
- S2 must be read before the AutoMigrate loop (`database.go:459-462`) adds `dialog.decision_id` on a database that
  lacks it.
- Running before `migrateModelData` keeps the model steps reading one layout. They cannot interfere either way: their
  nine-name map cannot add or remove 128, 256 or 512 (§3.1), and they are gated off on any database new enough to
  hold a decision row.
- It runs inside `withMigrateLock`, like every other step (on MySQL the lock is held by its own session and the
  steps use the pool, `migration.go:1357`; other dialects run unlocked, pre-existing).
- `system_settings` may not exist yet on a fresh database: the step calls `ensureMigrationVersionTable`
  (`model_migration.go:92-98`, a plain `CreateTable`), as `migrateModelData` and `markForkSettingsBackfilled` do. It
  is called **before** the U3 transaction opens: DDL commits implicitly on MySQL, so inside the transaction it would
  commit earlier row updates without the marker.
- A missing `tenant_model` or `dialog` table reads as R128 empty or S2 absent. The decision reference columns are
  younger than the tables: at upstream's `5a6b09406` the defaults live on `tenant` (`tenant.tenant_decision_id`),
  `user_tenant` gets them only from `migrateTenantDefaultModels` (`tenant_default_models_migration.go:81`), which
  runs after the step; a lab database from before D15 has S1 and no decision column at all. So U1 tests `HasColumn`
  before each of the three reference reads (`user_tenant`, `dialog`, `tenant`); a missing column is "no references",
  never an error.

### 4.5 Failure states and rollback

| Failure | State left | Recovery |
|---|---|---|
| Refusal (§4.3) | unchanged, no marker | operator decides from the listed rows; nothing to restore |
| Error or crash inside the transaction | rolled back, no marker | re-run `--migrate` |
| Crash after the commit, later step fails | rows and S3 committed | re-run `--migrate`; the step is a no-op |
| Wrong outcome found after apply | renumbered rows | restore the pre-apply backup (the only rollback; no reverse migration is written) |

## 5. Dry run and apply

Method as in `../vision_critical_path_20261018/d15_migrate_dry_run.md`: `mysqldump --single-transaction` of the lab
`ragflow_go`, loaded into a throwaway MySQL at the lab image digest on an internal network without ports;
`ragflow_server --migrate` of the unit 8 binary in the lab app image with a config copy pointing at the throwaway
server. The lab database is only read. Snapshots before and after: row counts, `SHOW CREATE TABLE` per table, ordered
dumps of `tenant_model*`, `user_tenant`, `dialog` (decision columns), `system_settings` and the fork tables.

The lab copy has no decision row, so it proves the no-change arm only. Two arms, both required:

- **Arm 1, lab copy as is.** Expect cell D: exit 0; `tenant_model` byte for byte identical (130, 130, 272, 9, 1, 1);
  the only delta of the step is the new `system_settings` row `model_type.layout`. Second `--migrate`: nothing
  changes.
- **Arm 2, upstream-built database.** A second throwaway database created by an upstream binary's own `--migrate`
  on an empty MySQL (a build at or after `5a6b09406`, tags `dev-20261022` onward; the brief names the tag and records
  the binary's hash). An edited lab copy is ruled out: it carries `fork_dataset_profile` (27 rows today) and check E1
  refuses it. The upstream-built database is seeded with rows 128, 129 and 1, a
  `user_tenant.tenant_decision_id` and a `dialog.tenant_decision_id` pointing at the 128 row. Expect cell E: 128
  becomes 512, 129 becomes 513, 1 unchanged, both references still resolve to a row with bit 512, the log lists two
  rows, S3 written, and S1 written by the end of the run. Second `--migrate`: nothing changes. Then the refusal
  variants on fresh copies of the seed: add a 272 row (expect `lab_bits_in_upstream_database`, nothing written);
  drop `dialog.decision_id` (expect `origin_undetermined`); create an empty `fork_dataset_profile` table (expect
  `lab_tables_in_upstream_database`); add a `knowledgebase` row whose `parser_config` names the 128 row as
  `tenant_vision_retrieval_id` (expect `vision_reference_on_decision_row`); add the column
  `tenant.tenant_vision_retrieval_id` (expect `fork_schema_in_upstream_database`); on the lab copy point a `tenant_decision_id` at a 130 row
  (expect `decision_reference_on_vision_row`).

Apply on the lab: no ingestion task RUNNING and no running `artifact_enrichment` task rows; app stopped; backup
`db-backups/ragflow_go-pre-u8-<timestamp>.sql`; one `--migrate`; verify the Arm 1 expectations against the live
database; start the app; smoke one retrieval per test dataset and scan the API and ingestor logs for
`byte drift|traceback|panic`.

## 6. Units

| Unit | Job | Input | Output | Failure state |
|---|---|---|---|---|
| U1 origin read | read S1, S2, S3, every `tenant_model` `(id, model_type)` (text values parsed, §2.2) and the non-empty `tenant_decision_id` values of `user_tenant`, `dialog` and legacy `tenant`, each behind `HasColumn`; `HasTable(fork_dataset_profile)`; `HasColumn(tenant, tenant_vision_retrieval_id)`; the `tenant_vision_retrieval_id` values found in `knowledgebase.parser_config` (behind `HasTable`/`HasColumn`, as text); all at the start of `migrateSchema` | the lock's connection | a value: marker state, four booleans, all rows, the decision-referenced ids, the vision-referenced ids | a read error fails `--migrate` before any write; a missing table is a defined value, not an error |
| U2 decision | map U1's value to one cell of §2.2 and run the checks of §4.3; pure function, no database access | U1's value | `noop`, `mark`, `renumber(rows)` or `refuse(code, rows)` | an unmapped combination is a refusal, never a default |
| U3 apply | `ensureMigrationVersionTable` first, outside the transaction; then one transaction: update the rows (cell E), upsert S3; log each row | U2's output | committed rows and marker, or nothing | error rolls back; nothing partial |
| U4 wiring | call the step first in `migrateSchema`; `--migrate` help text unchanged | U1-U3 | step in the run order | pinned by an order test (P13) |
| U5 dry run and deploy | §5, both arms, then the lab apply | built binary, lab dump | evidence directory, ledger checkpoint | a failed arm stops the deploy; the lab database is untouched until the apply |
| U6 records | rebase prompt L38 (the step, its marker, cells), ledger, this directory | U5's results | docs | none |

U2 reads U1; U3 reads U2; U4 depends on U1-U3; U5 on U4; U6 on U5. U1-U3 are one implementer brief (one file, e.g.
`internal/dao/model_type_layout_migration.go` and its test), U5 a second.

## 7. Pin table

Unit tier (in-memory SQLite) unless marked; one pin per shape x path cell. Each pin names the mutant that must kill
it.

| Pin | Shape | Path | Expectation | Mutant |
|---|---|---|---|---|
| P1 | S3 known value, rows 128 present, no S1, S2 present | A | no row changes | drop the early return on S3 |
| P2 | S3 unknown value | B | `layout_marker_unknown`, nothing written | accept any S3 value |
| P3 | no `tenant_model` table; and empty table | C | S3 written, exit nil | error on a missing table |
| P4 | rows without bit 128 only (1, 9, 272), no S1, S2 present | C | rows unchanged, S3 written | select candidates with `>= 128` instead of the bit test (272 becomes a candidate; the run refuses or renumbers it instead of marking) |
| P5 | text `model_type` column holding names and "2" | C | rows unchanged, S3 written | skip the integer-column check |
| P5b | text `model_type` column holding "128", no S1, S2 present | refusal | `text_layout_with_bit_128`, nothing written | treat a text column as R128 empty |
| P6 | S1 present, rows 130 and 128, no decision references | D | rows unchanged, S3 written | swap the S1 branch (treat S1 as upstream) |
| P7 | S1 present, `user_tenant.tenant_decision_id` points at a 128 row | D | `decision_reference_on_vision_row`, nothing written | remove the reference check |
| P8 | as P7 with the reference in `dialog.tenant_decision_id` | D | same refusal | check `user_tenant` only |
| P9 | S1 present, referenced row is 640 (128 and 512) | D | no refusal | drop the "without bit 512" condition |
| P10 | no S1, S2 present, rows 128, 129, 1 | E | 512, 513, 1; S3 written; `update_time` advanced on the two rows only | set 512 without clearing 128; and overwrite instead of keeping other bits |
| P11 | no S1, S2 present, rows 128 and 272 | E | `lab_bits_in_upstream_database`, nothing written | remove the precondition |
| P11b | no S1, S2 present, rows 128 and 640 | E | same refusal | check bit 256 only |
| P22 | no S1, S2 present, row 128, empty `fork_dataset_profile` table | E1 | `lab_tables_in_upstream_database`, nothing written | drop the table check; and test for rows in the table instead of the table |
| P23 | no S1, S2 present, rows 128 and 129, a `knowledgebase.parser_config` with `tenant_vision_retrieval_id` = id of the 128 row | E2 | `vision_reference_on_decision_row`, nothing written (129 unchanged too) | drop the reference check; and renumber the unreferenced rows only |
| P24 | as P23 but the key names a row without bit 128, an unknown id, a number, or sits in a non-object `parser_config` | E2 negative | 128 becomes 512, S3 written | refuse on the mere presence of the key; and error on a malformed `parser_config` |
| P25 | no S1, S2 present, row 128, column `tenant.tenant_vision_retrieval_id` present and empty | E3 | `fork_schema_in_upstream_database`, nothing written | drop the column check |
| P26 | S1 present, rows 130, `fork_dataset_profile` present | D with lab tables | S3 written, no refusal | apply E1 outside cell E |
| P12 | no S1, no S2, row 128 | F | `origin_undetermined`, nothing written | default cell F to renumber; and default it to keep |
| P13a (integration, MySQL) | full `migrateSchema` on an upstream-shaped database (no S1, S2 present, rows 128) | order vs the backfill | 128 renumbered although the same run writes `fork_settings.backfill` | move the step after `migrateForkSettingsBackfill` |
| P13b (integration, MySQL) | full `migrateSchema`, no S1, no `dialog.decision_id`, row 128 | order vs AutoMigrate | `origin_undetermined`, nothing written, although the same run's AutoMigrate would add the column | move the step after the AutoMigrate loop (it would renumber) |
| P14 | cell E, update of the second row fails | atomicity | first row unchanged, no S3 | write S3 outside the transaction |
| P15 | cell E run twice | idempotence | second run changes nothing (512 row stays 512, a later-added 128 vision row stays 128) | key idempotence on the data instead of S3 |
| P16 | S1 row present with a value other than `gate-f-d` | D | treated as lab lineage | use `forkSettingsBackfilled` (value-equal) for S1 |
| P18 | S1 present, rows 130, no `tenant_decision_id` column on `user_tenant`, `dialog` or `tenant` | D, pre-D15 schema | S3 written, no error | read a reference column without `HasColumn` |
| P19 | no S1, S2 present, `tenant.tenant_decision_id` present, no `user_tenant.tenant_decision_id`, rows 128 and 129 | E, schema of `5a6b09406` | 512 and 513, S3 written, no error | read `user_tenant.tenant_decision_id` unconditionally |
| P20 | S1 present, legacy `tenant.tenant_decision_id` points at a 128 row | D | `decision_reference_on_vision_row` | drop the legacy `tenant` read |
| P21 (integration, MySQL) | cell E on a database without `system_settings`, second row update fails | atomicity with DDL | first row unchanged, no S3 | call `ensureMigrationVersionTable` inside the transaction |
| P17 (integration, MySQL) | cell E and cell D on real MySQL under `withMigrateLock`; two concurrent migrators | lock, dialect | one renumbering, second migrator no-op | take the step outside the lock |

`TestConcurrentMigratesRunOneAfterTheOtherOnMySQL` must stay green unchanged (cell C on its empty database).

## 8. Production (fork) steps and register

- None for the renumbering. The fork stores no decision bit and its database never passes through the lab's
  `--migrate`; nothing in `/home/jo/rf/ragflow_p1` changes.
- Not a production bug, so no register entry from the design itself. Two observations for the lab session to route
  (not fixed here): `resolveModelType`'s `float64` arm stores a client-sent integer unchecked
  (`model_service.go:2912`, upstream code); `modelTypesFromBitmask` omits the two vision bits
  (`model_factory.go:887-905`).
- Upstream PR note: upstream's comment already says a move "would have to drop or re-map" the decision bit; the step
  is lab-only (fork predicate: it exists because the lab keeps the fork's bits) and is not offered upstream.

## 9. Ruling and recorded limits

### 9.1 Operator ruling (2026-11-17)

Option (b): cell E is narrowed by the checks E1 and E2; what remains is accepted as recorded gaps
(`../seam_audit_20261114/all_dataset_decisions.md:50-51`). Cell F stays a refusal. E3 is this design's addition from
the trace (§2.4), awaiting the same acceptance; striking it removes one row of §4.3, one U1 read and pin P25.

### 9.2 Limits to record in rebase entry L38 (binding on later work)

The renumbering is automatic and correct for the lab database and for a database written only by upstream Go. Outside
that, `--migrate` of this build is unsupported and the following holds:

- **L38-a (H1).** An upstream database with decision models that a lab build older than unit 8 had already migrated
  is read as lab-written: its decision models stay at 128 and act as vision-retrieval models. The step refuses only
  when a `tenant_decision_id` (on `user_tenant`, `dialog` or legacy `tenant`) points at such a row. No stored fact
  separates the rest. No such database exists; a unit 8 build cannot create one.
- **L38-b (H2).** A fork Python database that an upstream Go build with the decision type had migrated is refused by
  E0 (a 256 or 512 row), E2 (a dataset references the model) or E3 (the fork's tenant column). Without E3, a fork
  database whose vision-retrieval model no dataset references by id would be renumbered, and the marker would freeze
  that; only the pre-apply backup undoes it.
- **L38-c (cell F).** A database with 128 rows, no lab marker and no decision schema is refused. Adopting a fork
  Python database directly needs an operator ruling that it is fork-written; the migration does not assume it.
- **L38-d (H3 remainder).** A lab `--migrate` of a build older than unit 8 that died inside the AutoMigrate loop
  after `dialog` and before the fork tables leaves a database E1 cannot see. Not known to exist.
- **L38-e.** The marker `model_type.layout` is final: once written, the step never looks at the rows again. A
  database must not be given the marker by hand, and rows imported from another vocabulary after the marker are not
  examined.
- **L38-f.** Every apply is preceded by the dry run on a copy and a reading of its row list (§5); that reading is the
  only check for the shapes above.

### 9.3 Remaining risks

- The cell D tripwire and E2 follow id references only. Name-form references (`decision_id`, `vision_retrieval_id`)
  are not followed; resolving them would need name parsing.
- Sidecar reach of the vendor integer writers is established by grep, not by a runtime trace.
- A text `model_type` column with a numeric 128 is refused, not migrated (§2.2); no such database is known.
- "A refused lab server start still creates `fork_dataset_profile`" rests on the call order in `InitDB`
  (`database.go:395-398`, `:603-616`), read, not run. Pin P22 does not depend on it; H3's closure for that path does.
