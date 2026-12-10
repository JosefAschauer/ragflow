# RC-579 agent half: seed `canvas_template` on the versioned lab DB (plan r1, 2026-12-10)

Review: sol r1 APPROVE WITH CHANGES, 7 findings, all verified against the code and folded in (record:
`review_r1.md`). Finding 5 is taken as an ordering change (§4.1), not a wording change.

Unit: the first code unit after WP17 U15 (handover 10k, "Next" item 1). Register entry: RC-579, "Still open, C".
Goal: the lab agent gallery (`GET /api/v1/agents/templates`) lists the agent templates of
`internal/agent/templates/*.json`, and every later `--migrate` keeps that set current.

## 0. Hard facts (verified in this session, 2026-12-10)

- Main checkout `spike/go-qdrant-rc1` at `bd5bd068e` (v1.1.0 merged, `fef4c4e5d`). Lab api, ingestor and admin run
  binary `607ad247…` on `docker/compose.go-app.yml` alone. Lab DB is versioned (`database_version` rows 0 and 1).
- `canvas_template` has 0 rows in the lab DB (register RC-579). The api container has no
  `/ragflow-go/internal/agent/templates` and no `/ragflow-go/conf/canvas_templates` (`ls` in `ragflow-go-app-api-1`).
- `SeedCanvasTemplates` (`internal/dao/canvas_template_seed.go:39`) has one caller: `MigrateLegacy`
  (`internal/dao/database.go:846`). `MigrateLegacy` is the baseline, and `migrate` runs it only on an unversioned
  DB (`internal/migration/runner.go:104-116`).
- `migration.Migrate` runs `migrateForkSteps` on every call, after the numbered steps and under the migrate lock
  (`runner.go:78-91`). `NeedsMigration` adds `forkStepsReady` (`runner.go:66-71`). `runServer`
  (`cmd/ragflow_server.go:551-564`) refuses to start a server mode while `NeedsMigration` is true.
- `--migrate` on the lab runs as `docker compose -f docker/compose.go-app.yml run --rm --no-deps api --migrate -f
  /ragflow-go/lab-conf/service_conf.yaml`, so it sees the api service's binds. WORKDIR is `/ragflow-go`.
- `findAgentTemplatesDir` (`canvas_template_seed.go:189-206`) tries `utility.ConfDir()/canvas_templates` first, then
  `internal/agent/templates` relative to the working directory. The first candidate does not exist in the
  container, so a bind at `/ragflow-go/internal/agent/templates` resolves through the second.
- The seeder returns before its `DELETE … id NOT IN` when the directory is missing (`:45-48`) or when no file parses
  (`:83-85`). A missing bind therefore cannot wipe rows.
- The seeder is byte-identical in `origin/main` (fetched 2026-12-10, tip `a319f41ec`, committed 2026-12-10).

## 1. Upstream check: no later upstream tag re-seeds a versioned DB

- No GA tag after `v1.1.0` (`git tag` after `git fetch origin --tags`). The merge rule allows GA tags only.
- `origin/main` also seeds only in the baseline. `git grep SeedCanvasTemplates origin/main` finds one non-test
  caller (`database.go:1044`), inside `MigrateLegacy` (function starts at `:923`). The numbered steps
  `v000002`-`v000006` on `origin/main` do not call it (`git grep -n Seed origin/main -- internal/migration/` is
  empty). The runner on `origin/main` still runs the baseline only when the DB is unversioned.
- Upstream now occupies numbered IDs 2-6, so a lab numbered step would collide at the next merge. The step is a
  versionless fork step.
- So upstream has the same gap: a versioned upstream DB never receives template changes. That belongs in the
  register as an upstream observation (§6), not as a reason to wait.

## 2. Writer enumeration: who writes `canvas_template`

| Writer | Where | Reached in the lab? |
|---|---|---|
| Go seeder (upsert by id, then `DELETE … id NOT IN`) | `internal/dao/canvas_template_seed.go:86-101` | Yes: baseline only today; this unit adds the fork step |
| Go DAO | `internal/dao/canvas_template.go`: `GetAll` only (read) | Read only (`service/agent.go:354,486` → `ListTemplates`) |
| Go AutoMigrate (schema) | `database.go` `autoMigrateModels` | Baseline only |
| Go baseline model-data rewrite of `canvas_template.dsl` | `RunMigrations` (`internal/dao/migration.go:110`, from `MigrateLegacy` `database.go:749`) → `migrateModelData` (`internal/dao/model_migration.go:1161,1334`) | Baseline only; a no-op on today's templates (their `llm_id`/`rerank_id` are `""`) |
| Python `add_graph_templates` (`filter_delete([1 == 1])`, then save) | `vision_sidecar/vendor/api/db/init_data.py:114-138` | No. Its only caller is `init_web_data` (`:148-158`), whose only importer is `vendor/api/ragflow_server.py:42,118`. No lab container runs that file: api, ingestor and admin run the Go binary (`docker/compose.go-app.yml:82,153,190`); the Python code runs as children spawned by the Go binary in the canonical modes (`vision_sidecar/canonical*.py`). |
| Python sidecar services | `canvas_app.py:59`, `agent_api.py:654`: `CanvasTemplateService.get_all` | Read only |

Result: no user-facing path creates a `canvas_template` row. The only rows the seeder's `DELETE … id NOT IN` can
remove are rows of an earlier seed whose file is gone, Python's legacy dataflow templates (ids 23, 24, 25 and
33; pinned upstream by `TestSeedWorkflowTemplatesRemovesIngestionTemplates`), and an `id ''` row from an earlier
unfiltered Go seed (§3). All three removals are intended. Python
itself wiped the whole table on every start. The register's "removes user-added templates" constraint is settled:
no such rows can exist.

## 3. Upstream defect found while planning: `compiler.json` seeds an empty-id row

- `internal/agent/templates/` holds 16 JSON files. 15 are catalogue templates: they have an `id` and a `dsl` object.
  `compiler.json` is a bare pipeline DSL (top-level `components`): no `id`, no `dsl`, no `title`.
- Python skips it: `is_canvas_template_payload` requires `dsl` to be a dict (`vendor/api/db/template_utils.py:23-25`;
  prod has the same check, `ragflow_p1/api/db/init_data.py:129`).
- Go has no such filter. `parseCanvasTemplateFile` returns a template with `ID ""`, and `BaseModel.BeforeCreate`
  does not set ids (`internal/entity/base.go:112`). So every Go baseline seed, upstream included, inserts a
  `canvas_template` row with `id ''`, no title and no DSL. `GET /api/v1/agents/templates` returns it; the web
  gallery hides it, because `normalizeAgentTemplates` drops blank ids (`web/src/utils/agent-template.ts:30-33`). So
  the effect is a junk catalogue row that any other API client sees, and a divergence from Python and prod.
- The fix in this unit mirrors Python: `seedCanvasTemplates` skips a file whose `dsl` is not a JSON object (debug log,
  like Python). It is a three-line change in upstream code, so it carries an L-section and is an upstream PR
  candidate. Register: new entry RC-636 (§6).

## 4. Design

### 4.1 Fork step S1: seed on every `--migrate`

- `migration.migrateForkSteps` (`internal/migration/fork_steps.go:21`) calls `dao.SeedCanvasTemplates(ctx, db)`
  last, after the enrichment-verdict conversion, and wraps its error ("failed to seed canvas templates"). Placing it
  last means a seed error can never stop a readiness-gated step (the dao fork steps and the verdict conversion) from
  running (review r1 finding 5). `dao.MigrateForkSteps` is unchanged, so its direct test callers
  (`migrateFreshDatabase`, `vision_generation_mysql_integration_test.go:121`) are unaffected. The seeder itself is
  reused unchanged apart from the §3 filter. The `migrateForkSteps` doc comment names the new step.
- Every `--migrate` re-seeds: an upsert of 15 rows plus a `DELETE` in one transaction. It is idempotent, and a
  template change from a later upstream merge reaches the lab at the next deploy's `--migrate`, matching Python's
  per-start reseed.
- On an unversioned DB the baseline seeds and the fork step seeds again right after it. That is redundant but
  idempotent; splitting it would need a "fresh DB" flag through the hook for no gain.

### 4.2 Readiness: no new term in `ForkStepsReady` (decision)

- `NeedsMigration` runs at the start of api, ingestor and admin, and only api carries the template bind (§4.3). A
  readiness term must therefore be DB-only.
- "Rows > 0" is wrong: with the directory missing at `--migrate`, the seeder warns and returns nil, the table stays
  empty, and every server would refuse to start until someone binds the directory. A missing gallery must not take
  the lab down.
- A marker row (written by the step) would only say "seeded once" and would not track template changes, so it would
  add a gate without protecting anything a server depends on. No server path fails on an empty `canvas_template`
  (the handlers return an empty list).
- Consequence: installing the new binary does not force a `--migrate`. The deploy recipe (§5) runs `--migrate`
  explicitly, as every lab deploy already does.

### 4.3 Compose

- Add one read-only bind to the **api** service in `docker/compose.go-app.yml`:
  `source: /home/jo/rf/ragflow_go/internal/agent/templates`, `target: /ragflow-go/internal/agent/templates`,
  `read_only: true`, `create_host_path: false`, next to the knowledge-compile templates bind from `7e750daf8`
  (`docker/compose.go-app.yml:138`, the last entry of the api service's `volumes`, `:110-138`).
- api only: `--migrate` runs through the api service, and no server mode reads the directory at runtime (the only
  reader is `findAgentTemplatesDir`, called only by `SeedCanvasTemplates`).
- Go-live: the image should COPY the directory as upstream does (`Dockerfile:315`). That stays an open go-live
  item in RC-579, not part of this unit.

### 4.4 Failure states

| Step | Failure | Behaviour |
|---|---|---|
| Directory missing at `--migrate` | Seeder warns "No template directories found" and returns nil; the table is unchanged | `--migrate` succeeds. The deploy gate (§5, step 5) catches it: seeded count 0. |
| One file unreadable or unparsable | Warn and skip that file | The others are seeded, and the `DELETE` removes the skipped file's old row. The gate catches a count below 15. |
| DB error in the upsert or `DELETE` | The transaction rolls back and `migrateForkSteps` returns the wrapped error | `--migrate` fails with the old rows intact. Every readiness-gated step has already run (the seed is last), so `NeedsMigration` is false and servers start on the old gallery. |
| `parser_ids` column add fails | Error, as today in the baseline | Same as the row above: `--migrate` fails, after the gated steps have run. |

### 4.5 Callers of `Migrate` and `NeedsMigration` (what S1 does in each)

| Caller | DB | Working directory | Effect of S1 |
|---|---|---|---|
| `runServer` `--migrate` / standalone (`cmd/ragflow_server.go:551-564`) | lab MySQL | `/ragflow-go` | Seeds from the bind. |
| `runServer` server modes | lab MySQL | `/ragflow-go` | None (`NeedsMigration` unchanged). |
| `TestMigrateFreshSQLite`, `TestMigrateRemovesLegacyDatabaseVersion` (`runner_test.go`) | SQLite | `internal/migration` | `../agent/templates` resolves to the real directory, so each `Migrate` seeds 15 rows again. They assert versions and steps, not `canvas_template`. |
| `TestMigrateResumesFromLastRecordedStep` (`runner_test.go:103-114`) | SQLite | `internal/migration` | None: it calls the private `migrate` with an injected baseline and never reaches `migrateForkSteps`; its `NeedsMigration` call is unaffected. |
| `TestSecondMigrateAppliesAPendingLabStep`, `TestPendingLabStepNeedsMigration` (`fork_steps_test.go`) | SQLite | `internal/migration` | Seeds as above. Unaffected, because readiness is unchanged. |
| `TestMigrateWaitsForTheMigrateLockOnMySQL` (`lock_mysql_integration_test.go:397`, integration tier) | MySQL | repo root (`t.Chdir("../..")`, `:311`) | `internal/agent/templates` resolves; seeds inside the locked section. Run it in the integration tier as a check. |
| `migrateIntegrationDatabase` → `runServer --migrate` (`cmd/ragflow_server_integration_test.go:44`; `TestSingleProcessStartupAndShutdown`), integration tier | MySQL | `cmd` | No candidate resolves from `cmd`, so the seeder warns and seeds nothing; `--migrate` succeeds. Run it as a check. |
| `dao.MigrateForkSteps` direct callers: `migrateFreshDatabase` (`internal/dao/model_type_layout_mysql_integration_test.go:43`), the closure at `vision_generation_mysql_integration_test.go:121` | MySQL | `internal/dao` | None: the seed is in `migration.migrateForkSteps`, not in `dao.MigrateForkSteps` (§4.1). |

Before implementing, the implementer re-runs `codegraph callers Migrate` / `NeedsMigration` /
`MigrateForkSteps` / `migrateForkSteps` / `SeedCanvasTemplates` and Serena `find_referencing_symbols` on the same
symbols. A caller not in this table stops the unit.

## 5. Pins, verification and deploy

Pins (unit tier, `bash build.sh --test ./internal/dao/... ./internal/migration/...`), each with a mutation check:

- P1 (`internal/migration`): on a versioned SQLite DB (after a first `Migrate`), delete one seeded row and change
  the `title` of another, then run `Migrate` again. Expect exactly the catalogue id set of
  `internal/agent/templates` (computed in the test from the files whose `dsl` is an object, so a new upstream
  template does not break the pin) and the changed row's title back to its file value. Mutations, each must fail
  P1: (a) drop the `SeedCanvasTemplates` call from `migrateForkSteps`; (b) seed only when the table is empty.
- P2 (`internal/dao`): a temp directory with an accepted fixture (`"id":"keep","dsl":{}`), a bare-DSL file (no
  `id`, no `dsl`) and a file with a non-empty id and a non-object `dsl` (`"id":"bad","dsl":[]`). Seeding yields
  exactly the `keep` row. Mutations, each must fail P2: (a) remove the `dsl` filter; (b) replace it with an
  empty-id filter.
- The existing `TestSeedCanvasTemplatesIsIdempotentAndRemovesStaleRows` and
  `TestSeedWorkflowTemplatesRemovesIngestionTemplates` stay green (their fixtures carry `"dsl":{}` or real files).
- Integration tier: `TestMigrateWaitsForTheMigrateLockOnMySQL` and the `cmd` startup test
  (`TestSingleProcessStartupAndShutdown`) pass.

Lab deploy (after review and merge; only when no ingestion task is RUNNING):

1. Back up the lab DB (`mysqldump` to `ragflow-go-lab/backups/ragflow_go-pre-rc579-<ts>.sql`) and the current
   binary.
2. Offline build to a new `build-u2adm/bin-rc579`, then install it with `.new` + rename. Run `--help` for each mode
   through `--entrypoint` and check that `ld.lld` is 20.
3. Stop api, ingestor and admin. Add the §4.3 bind.
4. `docker compose -f docker/compose.go-app.yml run --rm --no-deps api --migrate -f
   /ragflow-go/lab-conf/service_conf.yaml`, with its output kept in the unit's `res/`.
5. Gate, both parts required: (a) this run's output has the line `Seeded canvas templates` with `"count": 15` (zap
   console encoder, fields as JSON) and no "No template directories found" warning; the log line is what proves
   the directory was read, since on a populated DB a missing directory leaves old rows in place. (b)
   `SELECT COUNT(*), SUM(id = '') FROM canvas_template` returns `15, 0`, and the id set equals the 15 file ids.
6. `docker compose -f docker/compose.go-app.yml up -d --force-recreate api ingestor admin` (as U15 did,
   `inputs/u15/record.md`), so the api picks up the new bind. All three are up with 0 restarts, none logs
   "database migration required", and the api mounts list `/ragflow-go/internal/agent/templates`.
7. `GET /api/v1/agents/templates` returns 15 entries.
8. Stop the app, run `--migrate` a second time: the gate of step 5 holds again with the same 15 ids. Then
   recreate as in step 6.
9. Post-deploy smokes: F7 and F22 through a scratch copy of `inputs/u13/rc625_rc579/verify.sh`, retrieval on music,
   Psychology and TCM, and the log scan for `byte drift|traceback|panic`.

Rollback: re-install the previous binary, drop the bind, then recreate with the step 6 command. The 15 rows are
harmless to the old binary, which reads them through `GetAll`. To restore the exact earlier state,
`DELETE FROM canvas_template`.

Standing rule from this unit on: every lab deploy whose merge or change touches `internal/agent/templates` runs
`--migrate`, because nothing forces one (§4.2). The rebase prompt's L-section and the deploy reference say so.

## 6. Documentation in the unit's commits

- Register: RC-579's agent half → FIXED in the lab (commit ids, gate output). New RC-636: the upstream Go seeder
  inserts an empty-id row for `compiler.json`; the API returns it, the web gallery hides it (lab: fixed by the §3
  filter). Proposed class D (corrected at registration to C → DONE in the lab: the seeder reaches the lab): upstream code, fixed
  here, an upstream PR candidate; prod is not affected (Python filters it). Also record upstream's gap that a
  versioned DB never re-seeds, as an observation on RC-579.
- Rebase prompt (`docs/develop/go_lab_rebase_prompt.md`): one L-section for the fork step and the filter. Removal
  condition: drop the step when upstream seeds or re-seeds templates on a versioned DB; drop the filter when
  upstream's seeder skips non-catalogue payloads.
- Ledger checkpoint (`docs/develop/go_migration_execution.md`) and handover.

## 7. Out of scope

- Image COPY of both template directories (the go-live item in RC-579).
- Any readiness gating for templates (§4.2).
- The unrelated findings listed in handover 10k.
