# Unit 8 design v1, review round 1 (TIER complex)

Reviewer: codex gpt-6-astra (profile: default). Codex output: `/tmp/ragflow-go-codex-review.out` (exit 0, tree unchanged). Every finding below was re-checked against the code by the invoking agent; one Codex point was not upheld, four were added by the verification pass (marked "added in verification").

Scope: `docs/develop/audits/unit8_modeltype_20261117/design.md` at `d80ed7549` (commits `8aa5801a7` + `d80ed7549`). Design only; no builds or tests.

## Impact checked

| Symbol | Tool | Callers / reach found |
|---|---|---|
| `migrateSchema` | `codegraph callers` | `InitDB` (`internal/dao/database.go:379`), `TestConcurrentMigratesRunOneAfterTheOtherOnMySQL` (`migrate_lock_mysql_integration_test.go:98,123`). Matches design §1. |
| `RunMigrations` | `codegraph callers` | `migrateSchema` (`database.go:449`), `TestVastbaseMetaManualMigrationsConverge`. Matches. |
| `InitDB` | `codegraph callers` | `main` (`cmd/ragflow_server.go:663`), `TestManualReplayTheOracleRange`, `TestDecisionLiveAgainstConfiguredModel`. Migrate path: `InitDB` -> `withMigrateLock` -> `migrateSchema` with no DDL before it (`database.go:375-381`). |
| `migrateForkSettingsBackfill` | `codegraph callers` | `migrateSchema` (last step, `database.go:518`) plus four `fork_settings_test.go` tests. Only S1 writer: `markForkSettingsBackfilled` (`migration.go:1282`). |
| `requireForkSettingsBackfill` | `codegraph callers` | `InitDB` server path (`database.go:398`) and three tests. Server path runs `autoMigrateRuntimeModels` first (`database.go:603-616`): no `Dialog`, so a refused server start cannot create S2. |
| `resolveModelType` | `codegraph callers` | `AlterModel` (`model_service.go:2846`) only; `float64` arm stores the client integer (`:2911`). |
| `ModelTypeDecision` | `codegraph impact` | 19 symbols (count matches design §1). Includes `finalizeGoogleModelList` (`internal/entity/models/google.go:79`), `llmSettingModelType` (`chat.go:481`), `route/models.go byID/providerInstance`, `dispatch_model.go resolveModelConfigByID` - all via the constant, unaffected by a stored-value change. |
| `labdata.Import` | read (`importer.go:364-400,685-693`), grep for literal `system_settings` | Imports one `system_settings` row only: `qdrant.text_lexical_migration.<collection>` (`statements.go:50`). Cannot carry or clobber S1/S3. |
| admin `SetVariable` | read (`internal/admin/service.go:1048-1079`) | Can create/update any `system_settings` row by name, no delete path (`DeleteByName` callers: `forkindex/sql.go:44` and a test). Only reachable on a database whose server started, i.e. with S1. |
| S1 literal | `git grep fork_settings.backfill` (non-Go) | Docs/runbooks only; no documented "delete the marker" procedure. |
| Sidecar | grep (literals) | No `decision_id` anywhere in `vision_sidecar/vendor`; Peewee `init_database_tables` cannot produce S2. `ensure_vision_retrieval_from_env` writes bare 128 (vision retrieval). |

Serena not used: no callback or method-value sites among the touched symbols (the step is a direct call). Lab DB (read-only, 2026-11-17): histogram `1x2, 9x1, 130x2, 272x1`; S1 `gate-f-d`; S3 absent; `dialog.decision_id`/`tenant_decision_id` present; `system_settings` PK on `name`. Matches design §0.

## Findings

### F1
- UNIT: U2 (origin rule) / §9 operator question
- VERDICT: FIX (operator gate), High, BLOCKS the start of implementation. VERIFIED against the primary text.
- REASON: The binding decision (`../handover_20261116_lab_next.md:126-133`, `../seam_audit_20261114/all_dataset_decisions.md:40-42`: "If no reliable discriminator exists, bring that back to the operator before any code"; "a blind remap would corrupt them") requires a reliable discriminator; the design admits the rule is not reliable for H1 (false no-op) and H2 (false renumber of fork vision rows), but puts only cell F to the operator. The lineage itself is the design's own H2, not a new path; the defect is the missing operator acceptance.
- EVIDENCE: `design.md:124-128` (H2: fork vision 128 without any 256/512 row passes the cell E precondition), `design.md:354-356` ("not for every conceivable mixed one"), `design.md:362-366` (operator question covers cell F only). Writer of bare 128 on the fork side: `vision_sidecar/vendor/api/db/joint_services/tenant_model_service.py:402-406`. In cell E the step writes S3 in the same transaction, so a wrong renumber is then frozen by cell A on every later run; only the pre-apply backup undoes it (`design.md:270`).
- SCOPE: §9 only: add H1 and H2 to the operator question (accept as recorded residuals, or narrow cell E). No code change implied by the review; the operator decides.

### F2
- UNIT: U1 (origin read), U2 cell D tripwire
- VERDICT: FIX, Medium. VERIFIED.
- REASON: U1 reads `user_tenant.tenant_decision_id` and `dialog.tenant_decision_id` before any schema migration but defines handling only for missing tables, not missing columns; on older schemas the read errors and `--migrate` can never proceed.
- EVIDENCE: `design.md:303` (U1 reads the references unconditionally; "a missing table is a defined value"). At upstream's decision commit `5a6b09406` the default decision columns live on `tenant` (`internal/entity/tenant.go:43-44` at that commit), `user_tenant` has none; they are moved later by `migrateTenantDefaultModels` (`internal/dao/tenant_default_models_migration.go:81`), which runs after the step. Two concrete paths: (a) an upstream DB from `5a6b09406`..`e4ab718ca` (cell E, which does not even need the references) fails on the U1 read; (b) a lab DB from before D15 (S1 since 2026-10-10, decision columns only since 2026-11-03, lab parent `cf43e46ec` has none) with its 130 rows reaches cell D and the tripwire query fails on a missing column. Retrying hits the same schema.
- SCOPE: U1: test `HasColumn` before each reference read, treat a missing column as "no references"; read the legacy `tenant.tenant_decision_id` where present (it is the pre-move home of the default). Add pins: cell D with S1 and no decision columns (expect mark, no error); cell E with `tenant.tenant_decision_id` and no `user_tenant.tenant_decision_id`.

### F3 (added in verification)
- UNIT: §7 pin P13
- VERDICT: FIX, Low. VERIFIED (against the design's own cells).
- REASON: P13's second mutant ("after AutoMigrate with `dialog.decision_id` dropped beforehand") cannot be killed by P13's stated expectation "128 renumbered": with the column dropped the correct, step-first behaviour is cell F `origin_undetermined`, and it is the mutant that renumbers.
- EVIDENCE: `design.md:333` vs cell F `design.md:105`. With the shape as written (S2 present), moving the step after AutoMigrate changes nothing, so the mutant survives.
- SCOPE: §7: split P13 into P13a (S2 present, expect renumber; kills "after the backfill") and P13b (S2 absent, 128 rows, no S1; expect `origin_undetermined` and nothing written; kills "after AutoMigrate").

### F4 (added in verification)
- UNIT: U3 apply / §4.4
- VERDICT: FIX, Low. VERIFIED (MySQL semantics).
- REASON: The design does not say that `ensureMigrationVersionTable` (a `CREATE TABLE`) runs before the U3 transaction; on MySQL DDL commits implicitly, so inside the transaction it would break the "nothing partial" claim, and P14 runs on SQLite (transactional DDL) and would not notice.
- EVIDENCE: `design.md:259-260` (step calls `ensureMigrationVersionTable`), `design.md:305` (U3 "nothing partial"), `internal/dao/model_migration.go:92-98` (plain `CreateTable`). Consequence if violated: if the DDL comes after every update, the rows are committed without S3 and a re-run lands in cell C (right final state). If it comes first or between updates, the earlier updates autocommit and a mid-way failure leaves mixed 128/512 rows that the re-run refuses with `lab_bits_in_upstream_database` (stuck until restore). In cell E the table normally already exists, hence Low.
- SCOPE: §4.4/U3: call `ensureMigrationVersionTable` before opening the transaction; state it in U3.

### F5 (added in verification)
- UNIT: U5 dry run Arm 2
- VERDICT: FIX, Low. VERIFIED.
- REASON: The cheaper Arm 2 variant ("lab copy with S1 removed and the vision rows deleted") hits `lab_bits_in_upstream_database` instead of cell E unless the 272 row (vision rerank + rerank) is deleted too, and the 130 rows must go or they are renumbered.
- EVIDENCE: `design.md:285-286`, precondition `design.md:239`, lab histogram (272 x1, 130 x2).
- SCOPE: §5: name the rows to delete (every row with bit 128 or 256) or prefer the upstream-binary variant (§9 already leaves the choice to the implementer brief).

### F6 (added in verification)
- UNIT: U1 (R128 on a text `model_type` column)
- VERDICT: FIX, Low. Code path VERIFIED; lineage contrived (SUSPECTED to exist anywhere).
- REASON: R128 is defined empty for a text column, so the step marks S3 (cell C) and then `mergeTenantModelTypes` turns numeric text "128" into integer 128 via its `Atoi` arm, which the lab reads as vision retrieval: a wrong no-op outside H1-H3.
- EVIDENCE: `design.md:94-96` (R128 empty when the column is not integer), `internal/dao/model_migration.go:1085-1094` (`mergeTenantModelTypeBits`: name map, then `strconv.Atoi`), rewritten table at `:1062-1078`. Lineage: a text-layout database that a decision-capable upstream server (server modes do not migrate) wrote a decision row into, then adopted by the lab. A fork database has an integer column; upstream Python has no decision type.
- SCOPE: U1: on a text column, evaluate each value with the same parse as `mergeTenantModelTypeBits` and treat a numeric value with bit 128 as an R128 member (or refuse with `origin_undetermined`); one pin (text column holding "128", no S1, S2 present).

### Not upheld from Codex
- "Sidecar init and oracle harness writers make the inventory incomplete": the harness writes fork-semantics integers (128 = vision retrieval) into its own world, and no vendored path can create S2. Not a defect of the design; §3.4 already marks sidecar reach as grep-based.

## Answers to the four questions

1. Origin rule: sound for every lineage that exists today (lab DB = cell D, verified live) and for a clean upstream DB (cell E). No new wrong-renumber path and one contrived wrong-no-op path (F6) beyond H1-H3 were found; S1 has one writer (`markForkSettingsBackfilled`), labdata import cannot carry S1/S3, admin `SetVariable` cannot delete rows, the server path cannot create S2, the sidecar has no `decision_id`. H1-H3 are complete except for the text-layout arm (F6, contrived). F1 is about who accepts H1/H2, F2 is a crash path, not a misclassification.
2. Placement first in `migrateSchema`: correct; nothing in `InitDB(..., true)` runs DDL before it (`database.go:315-381`: dialector and pool setup only; Codex reached the same result), and the server path never creates `dialog`. S2 read before AutoMigrate observes the pre-run state on every `--migrate` path. Re-run behaviour as stated, subject to F4. Note: the MySQL lock's `fn` uses the pool, not the lock session (`migration.go:1357`); the design's "on the lock's connection" (`design.md:258`) is imprecise but harmless. Non-MySQL dialects run unlocked (pre-existing).
3. Readers/writers: the Go writer list is complete; no writer persists decision at 128 after the migration (SystemOne emits the name `decision` -> 512; catalog JSON has no decision). The only path that can store 128-for-decision is `resolveModelType`'s `float64` arm (`model_service.go:2911`), pre-existing and already noted in design §8. Frontend and `sdk/`: grep for a numeric `model_type` literal found none (the design's names-only claim holds as far as literals go). §3.2 omits four constant readers from the impact list (`google.go:79`, `chat.go:481`, `route/models.go`, `dispatch_model.go:238`); they read the constant, so no effect.
4. Dry run and pins: add the pins from F2, F3 and F6; fix Arm 2 (F5). Otherwise sufficient.

## Verdict

Codex (gpt-6-astra): DO NOT SHIP, driven by F1. After verification: SHIP WITH FIXES, gated. F2-F6 are design edits. F1 blocks the start of implementation whichever label is used: the binding decision sends an unreliable discriminator back to the operator, so H1 and H2 must be accepted as recorded residuals (or cell E narrowed) by the operator before any code. The verdict differs from Codex only in treating that as an operator gate on a sound-for-existing-lineages design, not as a design rejection.
