# Enumeration E1: conflict files (global.go, doc_engine_config.go, environments.go, database.go, admin/service.go, admin/user_delete.go)

Baseline: HEAD spike/go-qdrant-rc1, MB db1cd5929, origin/main f9a53a377. Format per design.md. Line ranges are HEAD lines.
Conflict column: y/n + the upstream change that collides.

## 1. internal/engine/global.go (lab +17/-0; upstream +3/-0; conflicts: y)

| file | HEAD lines | class | what it does | invariant | conflict | untangle |
|---|---|---|---|---|---|---|
| engine/global.go | 22-36 (imports: net/http, time, dao, qdrant, forkindex) | D | imports serving the qdrant case | L17 | y: upstream adds `opensearch` import in the same import block (adjacent line, textual) | n/a (follows the case). |
| engine/global.go | 72-83 (`case "qdrant"`: build REST client, `qdrant.NewDocEngine` with `forkindex.TextWriteFence` over `SQLStateStore{dao.DB}`) | A (body) + D (registration) | registers the qdrant DocEngine and wires the lexical-migration write fence | L17 (anchor listed: "the `qdrant` case in global.go") | y: upstream adds `case "opensearch"` directly before `case "infinity"`; lab case is after `serenedb` (nearby, different anchor; git reported only the import block as the overlap candidate, still counted y) | Hook shape: one line `case "qdrant": globalEngine, err = qdrant.NewEngineFromConfig(globalConfig)` where the 11-line body (client + timeout + fence closure with dao.DB, forkindex) moves to a new fork-owned `internal/engine/qdrant/factory.go` (qdrant may need forkindex via an injected `func() StateStore` to avoid an engine->ingestion import cycle; pass the fence from a fork-owned `internal/engine/qdrant_register.go` in package engine instead). Removes dao/forkindex/http/time imports from global.go. Callers: `InitDocEngine` only (see Impact). |

## 2. internal/server/config/doc_engine_config.go (lab +65/-1; upstream +62/-6; conflicts: y)

| file | HEAD lines | class | what it does | invariant | conflict | untangle |
|---|---|---|---|---|---|---|
| doc_engine_config.go | 32 (`Qdrant QdrantConfig` field in `DocEngineConfig`) | D | struct field for the qdrant section | L17 (config section) | y: upstream rewrote the whole struct (gofmt realignment + `OpenSearch` field), so every line of the struct conflicts | Field must stay (config.GetQdrantConfig reads `c.docEngine`); the rest moves out. Alternative: keep the struct field only. |
| doc_engine_config.go | 83-143 (`QdrantConfig`, `Endpoint`, `ExportConfigs`, `parseQdrantConfig`, `GetQdrantConfig`) | A | the fork's qdrant config keys, defaults (host qdrant, 6333, timeout 10), REST endpoint, export, parser, getter | L17 (config section with fork keys/defaults; pin `TestQdrantConfigUsesTheForksKeys`) | n (upstream inserts at 114-120/382+, different positions; no overlap) | Move whole block to a fork-owned `internal/server/config/qdrant_config.go` (same package, so the methods compile unchanged). Leaves 1 field + 1 call in the upstream file. Callers of `GetQdrantConfig`: global.go qdrant case, and `GetAllConfigs` (server/config.go; see Impact). |
| doc_engine_config.go | 173-174 (`c.parseQdrantConfig(v)`; `return c.parseForkSidecarConfig(v)` replacing `return nil`) | D | two hooks in `ParseDocEngineConfig`: qdrant parse, fork sidecar parse with error return | L17 (qdrant), L22 (fork_sidecar config); hook shape is minimal | y: upstream adds `c.parseOpenSearchConfig(v)` one call earlier in the same call list (adjacent lines in the same hunk context) | Could collapse to a single `c.parseForkConfig(v)` (fork-owned) calling both, so the upstream file has one added line. |

## 3. internal/server/config/environments.go (lab +1/-44; upstream +6/-13; conflicts: y)

| file | HEAD lines | class | what it does | invariant | conflict | untangle |
|---|---|---|---|---|---|---|
| environments.go | 21 (import `net/mail` removed) | B | follows the removal below | L33 | n | n/a |
| environments.go | 42 (removal of `DefaultSuperUser` field from `Environments`) and removal of type `DefaultSuperUser` (old 114-119) | B | removes the superuser config (it held the password in every mode's config) | L33 ("`internal/server/config` no longer reads `DEFAULT_SUPERUSER_*`") | n (upstream touches PaddleOCR lines, ConnectorKey, doc-engine switch only) | stays; candidate upstream PR (bug: password held in config of every mode; `GetEnvDefaultSuperUserNick` returned the email). |
| environments.go | 154 (doc-engine switch: `"qdrant"` added to the accepted list) | D | accepts `DOC_ENGINE=qdrant` | L17 ("`DOC_ENGINE=qdrant` accepted in environments.go") | y: upstream edits the same case line (adds `"opensearch"`) and deletes the `case "opensearch": return not implemented` that follows | One word; stays. Resolution is mechanical: `"oceanbase", "opensearch", "seekdb", "qdrant", "vastbase"`. |
| environments.go | old 207-232 (removal of the DEFAULT_SUPERUSER_EMAIL/PASSWORD/NICKNAME env reads, incl. ADMIN_DEFAULT_PASSWORD alias) | B | same removal | L33 | n | stays; as above. |
| environments.go | old 627-634 (removal of `GetEnvDefaultSuperUserEmail`, `GetEnvDefaultSuperUserNick`) | B | same removal; no callers remain (grep of internal for GetEnvDefaultSuperUser: none) | L33 | n | stays. |

## 4. internal/dao/database.go (lab +106/-78; upstream +7/-4; conflicts: y)

Upstream changes: removes the four `Evaluation*` models from `autoMigrateModels` (old line 281-284) and adds `migrateIngestionLegacyConfigs` as the last step of the inline migrate sequence in `InitDB`.

| file | HEAD lines | class | what it does | invariant | conflict | untangle |
|---|---|---|---|---|---|---|
| dao/database.go | 244-248 and 311 (`autoMigrateModels` doc comment, `dataModels`->`models` rename, `append(append(...))` return form; about +5/-6) | A (churn) | cosmetic reshaping of upstream's function, no behaviour | NONE (L18 anchors `migrateSchema`, not this reshaping) | n (upstream's Evaluation removal is 25 lines away) | Revert to upstream's text; the fork additions go in as `dataModels = append(dataModels, forkAutoMigrateModels()...)` (one line, body in a fork-owned dao file). |
| dao/database.go | 306-309 (+4: `ForkDatasetProfile`, `ForkDocumentConfig`, `ForkObjectInventory`, `ForkEnrichmentDecision` in `autoMigrateModels`) | D | registers the fork tables for the migrate mode | L18 (fork profile/config tables; pins `TestMigrateOnAnEmptyDatabaseRecordsTheBackfill`) | n | Collapsible to the one-line `forkAutoMigrateModels()` hook above (the same list serves the runtime list at 612-615 so the two cannot drift). |
| dao/database.go | 372-382 (`InitDB` migrate branch: `withMigrateLock(... migrateSchema)` replaces the inline sequence; about +6/-78 with the removed sequence) | A | takes the MySQL migrate lock and runs the whole upstream migration sequence under it | L18 ("migrate lock", `migrateSchema` named as anchor; pins `TestMigrateLockRunsWithoutALockOffMySQL`, `TestConcurrentMigratesRunOneAfterTheOtherOnMySQL`) | y: upstream appends `migrateIngestionLegacyConfigs` to the inline sequence that the lab deleted from InitDB (the new step must be re-applied inside `migrateSchema` by hand on every merge that touches the sequence) | Leave the upstream sequence inline and unindented in `InitDB`; take the lock with a fork-owned `release, err := acquireMigrateLock(ctx, DB)` + `defer release()` (the lock session is a pinned conn; the sequence already runs on the pool, see `withMigrateLock` comment in migration.go:1347-1352) placed one line before the sequence, and `migrateForkTail(ctx, DB)` one line after the "Database schema migrated successfully" log. Upstream additions then merge without touching the lab. Callers of `migrateSchema`: `InitDB` only (plus tests). |
| dao/database.go | 395-400 (`requireForkSettingsBackfill` in the non-migrate branch) | D | server start refuses to run until the fork settings backfill has been recorded | L18 (pin `TestServerStartRequiresTheForkSettingsBackfill`) | n | One call; stays. |
| dao/database.go | 439-521 (new `migrateSchema`: the upstream sequence moved verbatim onto `db`, plus the fork tail `migrateForkSettingsGeneration`, `migrateForkSettingsBackfill`, about +85) | A (moved upstream text) + D/A (fork tail, 8 lines) | holds the migrate sequence as a function; fork tail runs after it | L18 | y (see 372-382: upstream's new step is in the moved block's old place) | As above: the sequence stays in `InitDB`; the fork tail becomes `migrateForkTail(ctx, db)` in fork-owned `internal/dao/migrate_fork.go`. |
| dao/database.go | 612-615 (+4 fork models in `autoMigrateRuntimeModels`) | D | creates the fork tables for non-migrate (runtime) start | L18 | n | Same `forkAutoMigrateModels()` hook as above. |

## 5. internal/admin/service.go (lab +38/-288; upstream +2/-48; conflicts: y)

Upstream changes: removes both `dao.ApplyDefaultTenantInviteEnabled` calls (in `CreateUser` and in `addTenantForAdmin`), adds an `opensearch` branch in `ListServices`, deletes the dead `GetServiceDetails` (commented-out body). Lab moved the bootstrap (`InitDefaultAdmin` and the password helpers) out of this file into `internal/admin/bootstrap.go` (L33), and `ListServices`, `GetServiceDetails` are untouched by the lab. `ApplyDefaultTenantInviteEnabled` is still called from lab `createOwnerTenant` (service.go:1303); `internal/dao/stub.go` keeps it as an open-source no-op, so after the merge the lab's call stays valid even though upstream dropped its own.

| file | HEAD lines | class | what it does | invariant | conflict | untangle |
|---|---|---|---|---|---|---|
| admin/service.go | 19-42 (imports: drops `encoding/base64`, `os`, `path/filepath`, `strings`) | B | follows the bootstrap removal below | L33 | n | n/a |
| admin/service.go | 214-229 (`CreateUser`: inline tenant creation and default-model literals replaced by `createOwnerTenant` + `withConfiguredDefaultModels`; about +10/-52) | C | one shared tenant-creation path for admin CreateUser and the bootstrap; tenant name uses the fork's U+2018 suffix, 128-rune truncation, default models on the owner membership | L33 (bootstrap tenant uses `createOwnerTenant`/`withConfiguredDefaultModels`, U+2018 name "both sites changed, review_round6 B3"), L38 (models on owner `user_tenant` row since D15) | y: upstream deletes the `ApplyDefaultTenantInviteEnabled` block (lines 253-256 of base) inside the region the lab replaced | Stays; resolution: take the lab side, the call survives in `createOwnerTenant` (stub no-op in OSS). |
| admin/service.go | 1113-1118 (`ListEnvironments`: DEFAULT_SUPERUSER_EMAIL value from `envOrDefault(...)`, drops `GetEnvDefaultSuperUserEmail`) | B | environment listing shows email from env with default, never a password | L33 ("Both env listings show only DEFAULT_SUPERUSER_EMAIL ...") | n | Stays; depends on the environments.go removal (E1 section 3). |
| admin/service.go | 1288-1325 (new `ownerTenantNameSuffix`, `createOwnerTenant`, `withConfiguredDefaultModels`; replace `addTenantForAdmin`; about +38) | A | fork-ruled tenant builders (U+2018 name, full parser-id list, default-model assignment) living in upstream's service file | L33, L38 | y: upstream edits `addTenantForAdmin` (drops its `ApplyDefaultTenantInviteEnabled`), which the lab deleted at the same place (modify/delete overlap) | Move the three symbols to the fork-owned `internal/admin/bootstrap.go` (same package; the other caller is bootstrap.go:378, 392); `CreateUser` keeps its two calls. Callers: `CreateUser` (service.go 215, 222), bootstrap.go (378, 392); `addTenantForAdmin` no longer exists. |
| admin/service.go | 1337-1558 region removed (`adminBootstrapPasswordFile`, `configuredSuperuser*`, `superuserPasswordForNewAdmin`, `bootstrapSuperuserPassword`, `read/writeBootstrapPassword`, `InitDefaultAdmin`; about -230) | C (r1 F3: upstream already generated a random password; precedence change is fork policy, L33 stale) | removes upstream's `InitDefaultAdmin` (hard-coded default password `admin`, status filter, user_tenant check) in favour of the fork's bootstrap rule in bootstrap.go | L33 (explicit "lab fix of upstream Go"; pins `TestBootstrap*`) | y (shares the region with the `addTenantForAdmin` edit above) | Stays; candidate upstream PR (literal default password in a host-execution admin panel). |

## 6. internal/admin/user_delete.go (lab +421/-34; upstream +4/-35; conflicts: y)

Upstream changes: replaces the inline evaluation cleanup with one `deleteEvaluationsEE(ctx, tx, userID, ownedTenantID, result)` call inserted right before `owner := data.ownedTenantID` (the stub lives in upstream `admin/stub.go`), and deletes the evaluation id selections and `removeIDs` blocks (the last removed block ends directly before the `ingestion task logs` removal the lab rewrote).
Rows are by purpose; line ranges are HEAD lines. Line counts are exact from `git diff -U0` hunk headers.

| file | HEAD lines | class | what it does | invariant | conflict | untangle |
|---|---|---|---|---|---|---|
| admin/user_delete.go | 21-41 (imports: errors, math/rand/v2, slices, sort, strings, forkrun, mysqldriver, clause; +8) | A | imports of the fork code below | follows rows 4, 8, 10 | n | Vanish with the move to `user_delete_fork.go`. |
| admin/user_delete.go | 76-80 (`refuseBlockedTasks` pre-check before any external delete; +5) | D | refuses the delete while a task it removes is RUNNING/STOPPING or its output is unpurged | L18 (user delete refusal, rebase prompt line 880) | n | One call into a fork helper; stays. |
| admin/user_delete.go | 89-109 (`guardForkDocuments` call + `defer forkGuard.Release()`; row-transaction wrapped in `retryLockConflicts`; +19/-7) | D | holds fork run leases across the delete; retries the row transaction on a lock conflict | L24 (guard site named at prompt line 1322), L18 (retry, line 880) | n | The retry wrapper could be one fork helper `forkDeleteTx(ctx, fn)`; otherwise minimal. |
| admin/user_delete.go | 143-177 (`lockConflictAttempts`, `isLockConflict`, `retryLockConflicts`; +35) | A | MySQL 1213/1205 retry loop | L18 / L39 (pins `TestDeleteUserRetriesTheTransactionOnALockConflict`) | n | Move to fork-owned `internal/admin/user_delete_fork.go` (same package). Callers: `deleteUserData` only. |
| admin/user_delete.go | 226-228 (`sort.Strings(data.documentIDs)`; +3) | C | primary-key order for the chunked document deletes | L18 (lock order: "document rows in id order") | n | Stays. |
| admin/user_delete.go | 280, 289-296 (`deleteExternalData` takes `forkGuard`; qdrant refuses memory owners; `forkGuard.Purge()`; +9/-1) | D | fork guard purge before external deletes; qdrant memory refusal | L24; L17 (qdrant refusal, pins `TestDeleteUserOnQdrantRefusesMemoriesBeforeTouchingStorage`) | n | Both bodies could sit behind one `data.forkPreflight(ctx, docEngine, forkGuard)`; the 4-line qdrant check is borderline. Callers of `deleteExternalData`: `deleteUserData` (+ tests). |
| admin/user_delete.go | 396-402 and 412-417 (`forkrun.DropDatasetVision` for owned datasets and for datasets in other tenants; +13) | D | drops each fork-profile dataset's vision collection | L27 | n | Stays (one call each). |
| admin/user_delete.go | 471-515 (`guardForkDocuments`; +45) | A | maps documents to fork-profile datasets and takes the run-lease guard | L24 | n | Move to `user_delete_fork.go`. Callers: `deleteUserData`. |
| admin/user_delete.go | 517-519 (`dropUserChunkStore`: qdrant drops per dataset like Infinity; +3/-1) | D | never drops a whole tenant text collection on qdrant | L17 ("Admin user delete on qdrant drops per dataset") | n | Stays. |
| admin/user_delete.go | 530-731 (`ingestionTasks`, `blockedTask`, `blockedTasksError`, `unpurgedCandidate`, `deletionScope`, `scope`, `rangeLedgerDocuments`, `unpurged`, `refuseBlockedTasks`, `lockDeletedTasks`; +202) | A | the refusal checks, range-ledger read and task row locking | L18 (line 880), L39 (`lockDeletedTasks`, R3-2, line 2839) | n | Move to `user_delete_fork.go`; callers `deleteUserData` (pre-check), `deleteDatabaseRows` (ingestionTasks, lockDeletedTasks, rangeLedgerDocuments, unpurged). |
| admin/user_delete.go | 771-774 (`user := result.Username ...`; +4) | A | name for the refusal message | L18 | y: upstream inserts the `deleteEvaluationsEE` call at exactly this spot (before `owner := data.ownedTenantID`) | Compute the name inside the fork helpers from `result`, leaving `deleteDatabaseRows` untouched here. |
| admin/user_delete.go | 835-838 (ingestion-task id query via `data.ingestionTasks` + `sort.Strings(ingestionTaskIDs)`; +2/-13) | D | one shared query for pre-check and delete, ids sorted | L18 | n | Stays. |
| admin/user_delete.go | 929-960 (removal order: documents, `lockDeletedTasks`, ingestion task logs/tasks; the task rows moved to the end; +18/-11) | C | pure permutation of upstream's `removeIDs` sequence forced by the lock order, plus the `lockDeletedTasks` call | L18 (lock order), L39 (R3-2) | y: the first changed line follows directly after the block upstream deletes (evaluation `removeIDs`), adjacent change | Candidate design: leave upstream's order and take all fork-order locks (documents, ingestion_task, knowledgebase, fork rows, task) in a fork-owned pre-lock step at the start of the transaction, so the `removeIDs` order is free. Needs its own design and a lock-order pin check (`TestDeleteUserRowsFollowTheLockOrder`); not claimed safe here. |
| admin/user_delete.go | 1005-1006 (comment on KB then fork rows; +2) | C | follows the lock-order ruling | L18 | n | Stays. |
| admin/user_delete.go | 1025-1031 (counter updates in sorted kb order; +7/-1) | C | id order for knowledgebase counter updates | L18 | n | Stays. |
| admin/user_delete.go | 1040-1056 (remove fork profile, inventory, document configs; +15) | A | deletes the fork tables' rows for the user's datasets and documents | L18 (pin `TestForkProfileDeleteScopes`; line 856 names the user delete) | n | One call `deleteForkRows(ctx, tx, ...)` in the fork file; leaves a one-line hook. |
| admin/user_delete.go | 1057-1077 (range-ledger check under FOR SHARE; `Task` rows removed last; +21) | C | task rows last, refusing when a surviving document still has a ledger | L18 (lock-order design B.3, r2 R2-1/R2-3) | n | Stays; part of the permutation in 929-960. |
| admin/user_delete.go | 1078-1085 (`dao.DeleteDatasetRows` per 1,000 ids, `dao.MarkVisualGraphDue`; +10) | D | retires the visual-graph rows, marks surviving datasets due | L39 (pins `TestDeleteUserRemovesTheDeletedDatasetsVisualGraph`, `TestDeleteUserMarksSurvivingDatasetsDue`) | n | One hook could cover both calls (`retireVisualGraph`). |

Merge note: the user_delete conflict is two spots (771-774 and 929-960). Upstream's `deleteEvaluationsEE` call must be kept ahead of `user :=`; the lab's own evaluation deletion code is the base's and is deleted by the upstream hunks.

## Totals (rows of this file; a row is one purpose, line counts exact from `git diff -U0`)

Per class (rows; added/removed lines):

| class | rows | added | removed |
|---|---|---|---|
| A | 12 | 510 | 94 |
| B | 7 | 2 | 267 |
| C | 6 | 55 | 60 |
| D | 15 | 81 | 24 |
| E | 0 | 0 | 0 |
| total | 40 | 648 | 445 |

By file: global.go A1 D2 (+11 A, +6 D); doc_engine_config.go A1 D2 (+62 A, +3/-1 D); environments.go B4 D1 (-43 B, +1/-1 D); database.go A3 D3 (+95/-78 A, +11 D); admin/service.go A1 B3 C1 (+33/-16 A, +2/-224 B, +3/-48 C); admin/user_delete.go A6 C5 D7 (+309 A, +52/-12 C, +60/-22 D). Mixed row in global.go (case body = A, registration line = D) counted in both classes, so the class total is 40 while the tables hold 39 physical rows.

NONE-invariant hunks (a hunk with no owning invariant is itself a finding):
1. internal/dao/database.go 244-248 and 311: reshaping of `autoMigrateModels` (comment, `dataModels`->`models` rename, `append(append(...))` return). Class A (churn), revert.

Weak anchors (an invariant exists but does not name the exact site): doc_engine_config.go 173-174 (`parseForkSidecarConfig` call: L32 names `fork_sidecar_config.go admit`, not this call line); migrate-lock restructure in database.go is named only as "`migrateSchema`" in L18.

UNRESOLVED: none.

Resolution dependencies between files in this unit: environments.go removal of `GetEnvDefaultSuperUserEmail` and service.go `ListEnvironments` must land together (service.go no longer calls it; no other callers in `internal`). After the merge, `createOwnerTenant` still calls `dao.ApplyDefaultTenantInviteEnabled` (kept by `internal/dao/stub.go`), upstream having removed its own two call sites.

## Impact checked

Commands run (codegraph CLI):
- `codegraph callers InitDocEngine` (callers: tests and manual/integration tests only; production caller is the engine package init path, not listed)
- `codegraph callers GetQdrantConfig` (callers: `InitDocEngine`, `GetAllConfigs` server/config.go:236, `startForkRetrieval`, `runForkAbstain`, `newForkRunner` (ingestion/service/fork_document.go:99), `TestQdrantConfigUsesTheForksKeys`, one manual test)
- `codegraph callers parseForkSidecarConfig` (config tests and `ParseDocEngineConfig`)
- `codegraph callers migrateSchema` (`InitDB`; a MySQL concurrency test)
- `codegraph impact migrateSchema` (self only)
- `codegraph callers createOwnerTenant` (`bootstrap.go:378`, `CreateUser`)
- Literal greps (not graph): `GetEnvDefaultSuperUser` (no callers left), `autoMigrateRuntimeModels`, `deleteEvaluationsEE` (defined in origin/main `admin/stub.go`, absent in HEAD), `withMigrateLock` (migration.go:1353).
- Not run: Serena `find_referencing_symbols` (no callback or method-value site was in question for the symbols moved here).
