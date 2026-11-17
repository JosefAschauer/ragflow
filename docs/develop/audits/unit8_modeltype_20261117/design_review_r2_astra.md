# Unit 8 design v3, review round 2 of 2 (TIER complex, final)

Reviewer: codex gpt-6-astra (profile: default). Codex output: `/tmp/ragflow-go-codex-review-u8r2.out` (exit 0, tree unchanged per `git status --short`). Every Codex claim below was re-checked against the code by the invoking reviewer agent; one finding (R2-1) was added in verification, and the lab DB check Codex could not run (Docker socket denied in its sandbox) was run by the verifier.

Scope: `git diff ba8072d57 1851b301f -- docs/develop/audits/unit8_modeltype_20261117/design.md` (design v3). Design only; no builds or tests.

## Impact checked

| Symbol / invariant | Tool | Callers / writers / readers found |
|---|---|---|
| `migrateSchema` | `codegraph callers/impact` (Codex) | `InitDB` (`internal/dao/database.go:379`, inside `withMigrateLock`), `TestConcurrentMigratesRunOneAfterTheOtherOnMySQL`. Nothing in `InitDB(..., true)` creates tables before it (`database.go:315-381`, verified by read). |
| `autoMigrateRuntimeModels` | `codegraph callers` (Codex) + read | Server-mode `InitDB` only (`database.go:395`), runs **before** `requireForkSettingsBackfill` (`:398`) and creates `fork_dataset_profile` (`:612`). Creates no `dialog`. Upstream `origin/main` has the function without any `ForkDataset*` model (`git show origin/main:internal/dao/database.go`). |
| `ensureMigrationVersionTable` | `codegraph callers` (Codex) | `migrateModelData`, `markForkSettingsBackfilled`, tests; plain `CreateTable` (`model_migration.go:92-98`). U3 adds a caller before its transaction. |
| `mergeTenantModelTypeBits` | `codegraph callers` (Codex) + read | `loadTenantModelRowMap`, `mergeTenantModelTypes`; name map then `strconv.Atoi`, else 0 (`model_migration.go:1085-1094`). |
| `ModelTypeDecision` / vision constants, `ModelTypeFromString`, `resolveModelType` | `codegraph impact` (Codex) | Same reach as design §3 (round 1 confirmed 19 symbols); `resolveModelType` float64 arm unchecked (pre-existing, noted §8). |
| S1 `fork_settings.backfill` | read | Only writer `markForkSettingsBackfilled` (`migration.go:1282`); reader `requireForkSettingsBackfill` (`migration.go:1438`). |
| E1 `fork_dataset_profile` | read + `git grep origin/main` | Creators: `autoMigrateModels` (`database.go:306`) and `autoMigrateRuntimeModels` (`:612`). Absent from upstream `internal/` and from the fork's Python models. |
| E2 `parser_config.tenant_vision_retrieval_id` | read (fork) | Fork writer `dataset_api_service.py:277,280` (tenant_model id); validation accepts str/int (`validation_utils.py:594`). Lab Go readers `forkquery/route/vision.go:67`, `forksettings/vision.go:34`, `forkrun/visionmodel.go` (not reached in cell E). `tenant_model.id` is `varchar(32)` (`entity/tenant_model.go:21`). |
| E3 `tenant.tenant_vision_retrieval_id` | read + grep (literal) | Fork `db_models.py:1153,2679`; lab Go has no entity column; `labdata` drops it on import (`forkquery/labdata/columns.go:47,293`). |
| Entry point | read | `docker/entrypoint.sh:3` (`set -e`), `:159-162`: `--migrate` runs before any server mode when the image entrypoint is used. |

Serena not used: no callback or method-value sites among the touched symbols.

Lab DB, read-only SELECTs 2026-11-17 (verifier): `tenant_model.model_type` histogram 1x2, 9x1, 130x2, 272x1; S1 `gate-f-d`; S3 `model_type.layout` absent; `fork_dataset_profile` 27 rows; no column matching `%vision_retrieval%` on any table in `ragflow_go`; 0 `knowledgebase.parser_config` rows mentioning `tenant_vision_retrieval_id`. The lab DB lands in cell D (marker only); E0-E3 are not evaluated there (cell E only), so they cannot divert it.

## F1-F6 status

| UNIT | VERDICT | REASON / EVIDENCE |
|---|---|---|
| F1 operator gate | RESOLVED | Option (b) recorded `seam_audit_20261114/all_dataset_decisions.md:50-51`; limits L38-a..f `design.md:427-446`. E3 itself is still awaiting acceptance (`design.md:422-423`). |
| F2 missing reference columns | RESOLVED | `HasColumn` before each of the three reads, missing = no references (`design.md:305-310`); pins P18-P20. |
| F3 P13 mutant | RESOLVED | P13a/P13b split (`design.md:393-394`). |
| F4 DDL inside tx | RESOLVED | `ensureMigrationVersionTable` before the tx (`design.md:301-304`, U3 `:359`); P21 on MySQL. |
| F5 Arm 2 fixture | RESOLVED | Arm 2 now upstream-built; edited lab copy ruled out by E1 (`design.md:334-337`). |
| F6 text "128" | RESOLVED | Text values parsed like `mergeTenantModelTypeBits`; refusal `text_layout_with_bit_128` (`design.md:100-104,274`); P5/P5b. |

## Findings (round 2)

### R2-1 (added in verification)
- UNIT: E1 / U2 (cell E check), §9.2 limits
- VERDICT: FIX (record), Low. VERIFIED code path; lineage requires a direct server start outside the image entrypoint.
- REASON: E1 refuses a clean upstream database on which any lab server mode was started before the first lab `--migrate`: that start creates `fork_dataset_profile` and only then refuses, so the next `--migrate` reads E1 true and refuses with `lab_tables_in_upstream_database` on every retry. Fail-safe (no wrong write), but the design states the very same fact (`design.md:278`, `:454-455`) only as support for closing H3 and gives no recovery for the converse.
- EVIDENCE: `internal/dao/database.go:395-398` (runtime AutoMigrate incl. `ForkDatasetProfile` at `:612` before `requireForkSettingsBackfill`); design E1 is table existence by intent (P22 mutant "test for rows in the table instead"). Through the image this does not happen: `docker/entrypoint.sh:3,159-162` runs `--migrate` first under `set -e`. Direct `bin/ragflow_server --api|--ingestor|--admin` before `--migrate` reaches it.
- SCOPE: §9.2 (add an L38 entry: E1 also refuses an upstream database a lab server was started on before `--migrate`; recovery after reading the refusal's row list = drop the empty Go-created fork tables, then re-run) and the E1 refusal message text in U2. Do not reorder `InitDB`'s server path in this unit (that would reopen the refused-server H3 variant already recorded as L38-d).

No other defect found. Codex's claims re-checked: E1-E3 are read at the first statement of `migrateSchema`, before `RunMigrations`/AutoMigrate can create the objects (`database.go:442-464`); upstream never creates `fork_dataset_profile` or `tenant.tenant_vision_retrieval_id`; E2 text comparison against `varchar(32)` ids is consistent, and a coincidental legacy integer id match could only cause a refusal, never a renumber.

## Q2: E1-E3 soundness
- E1: true lab-only fact, read before AutoMigrate. Misses only L38-d (recorded). False refusal: R2-1.
- E2: true fork-only key; partial by design (unused model, name-only key, legacy integer id), recorded in §2.4/§9.3. No false-refusal path on a clean upstream DB (upstream Go never writes the key).
- E3: true fork-only column, survives upstream's `tenant_default_models_migration.go` drop list; absent from the lab DB (verified). No false refusal on clean upstream. Acceptance still outstanding (design §9.1).
- Lab DB: cell D confirmed live; S3 absent; step writes the marker only.

## Q3: U1-U3
- Idempotence: S3 in the same tx as the row updates; cell A early return; P15. Sound.
- Ordering: step first in `migrateSchema`, `ensureMigrationVersionTable` outside the tx. Only leftover of a failed tx is an empty `system_settings` table, harmless (re-run is cell C/E again).
- Text parsing: same parser as the later merge; any bit-128 value refuses. Sound.
- Refusal codes: all checks read-only before any write; U2 maps unmapped combinations to refusal. No partial-write path found. Concurrent migrators: second waits on the MySQL lock, then sees S3 (cell A). Non-MySQL dialects unlocked (pre-existing).

## Remaining risks
- Regression risk introduced by v3: R2-1 only (false refusal, fail-safe, recoverable by hand).
- Pre-existing / recorded: H1 (L38-a), H3 remainder (L38-d), name-form references not followed, `resolveModelType` float64 arm unchecked, non-MySQL migrate unlocked, sidecar reach by grep.
- Not verified here: implementation and pins (design only); E3 operator acceptance.

## Verdict
Codex (gpt-6-astra): SHIP (design only). After verification: **SHIP WITH FIXES** - one documentation fold-in (R2-1: an L38 entry plus the E1 refusal message naming the recovery), small enough to fold into the implementation brief. No further review round needed for it.
