# Seam audit enumeration, unit E5a (2026-11-14)

Scope: 25 non-conflicting files (batch_E5a.txt). Method: `git diff -U2 db1cd5929 HEAD -- <file>` for lab hunks, `git diff db1cd5929 origin/main -- <file>`
for upstream's change. Lines = added + removed (git numstat). HEAD line numbers. Record format per design.md; "Merge risk" = what upstream changed
that the hunk relies on (n = upstream did not touch the file or nothing the hunk relies on).

## 1. cmd/ragflow_server.go (lab +181/-82; upstream: untouched)

Merge risk for the whole file: n (upstream did not modify it). Future upstream edits to the help text would conflict with rows 3-4.

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 125-132, 149-154, 200-210 | D | declares 5 fork flags (`fork-abstain,dataset,doc-id,model,language`) and stores them in `args.*` | L43 | n | already minimal (one line per flag); could move into one `registerForkFlags(fs,&args)` in cmd/fork_abstain.go but not required |
| 2 | 231-233 | D | one call to `forkAbstainArgs(args, modeSet, help)` | L43 | n | - |
| 3 | 261-302 | A | body of `forkAbstainArgs`: cross-flag validation of the abstain commands (42 lines in the upstream file) | L43 | n | move function verbatim to the fork-owned `cmd/fork_abstain.go` (already holds `runForkAbstain`, `reportArgsError`); call site row 2 stays |
| 4 | 337-450 | A | `printHelp` rewritten onto `printHelpTo(w io.Writer, ...)` so a test can capture help: every `os.Stderr` -> `w` in all 6 mode blocks (~84 changed lines of upstream text) plus 3 fork help blocks (migrate-section line, 2 fork-abstain cases, ~25 lines) | L43 (`TestParseArgsForkAbstain` family) | n today; every future upstream help edit conflicts | restore the original `fmt.Fprintf(os.Stderr, ...)` lines; keep `printHelp` as is, add `case *args.Mode == "fork-abstain": forkAbstainHelp(os.Stderr, args)` (one line, body in cmd/fork_abstain.go) and the single `--fork-abstain` usage line in the migrate block; test captures via the fork-owned function. Callers: `codegraph callers printHelp` below |
| 5 | 458-462 | D | `reportArgsError(os.Stdout, os.Stderr, os.Args, err)` replaces the single `fmt.Printf("Failed to parse arguments")` | L43 | n | fork-owned function, one line; ok |
| 6 | 538-541 | D | adds `common.ServerTypeForkAbstain` to the "no port embedding" case list | L43 | n; relies on `common.ServerType*` consts (see task.go section: upstream changed common/task.go, lab adds const there) | - |
| 7 | 616-624 | D | early dispatch `runForkAbstain` before doc-engine init (8 lines incl. comment) | L43 | n; relies on `engine.InitDocEngine` still following in main | - |

## 2. internal/agent/runtime/retrieval.go (lab +6/-2; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 35-42 | D | `RetrievalChunk.CitedContent` field (the fork's citation text; 2 neighbouring fields realigned by gofmt) | L42 (rebase_prompt.md:3049) | n | - (a data field, no logic) |

## 3. internal/agent/tool/agentic_search.go (lab +11/-10; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 56-58, 66-82, 123, 132 | B | agentic search modes: keep each mode's VECTOR weight (`weight`->`vectorWeight`) and send the complement as `KeywordsSimilarityWeight`; upstream sent vector weight as keyword weight so `vector_search` ran keyword-only and `bm25_search` vector-only | L42 bullet "Agentic search modes" (rebase_prompt.md:3075), ledger go_migration_execution.md:2883 | n; relies on `RetrievalRequest.KeywordsSimilarityWeight` semantics (retrieval_nlp.go, upstream untouched) | - ; PR candidate. Register: `production_bug_register.md` has no entry (grep of `vector_search`/`bm25_search` finds nothing); correct since production has no such tools (ledger :2887), but then it is an upstream-only defect: upstream PR, not register |

## 4. internal/agent/tool/dataset_navigation.go (lab +40/-2; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 81-86, 101 | D | `forkGuard dao.ForkGuard` field, set to `dao.NewForkGuard(dao.ErrForkNavigation)` in the constructor | L42 (rebase_prompt.md:3056) | n | - |
| 2 | 157, 167-179 | D | `compactStrings(...)` on the dataset ids and a 13-line inline guard block (nil-check, resolve, guard call) before the nav search | L42 | n | collapse the block to one `if err := d.guardFork(ctx, tenantID, datasetIDs); err != nil { return "", err }`, body in a fork-owned `internal/agent/tool/fork_guard.go` (none exists today; only `*_fork_test.go`) |
| 3 | 328-346 | A | `datasetEntriesAndResolvedIDs` (19 lines): resolves entries via `resolveDatasetEntries` for the guard; extra `GetByIDs`/`GetByName` DB reads | L42 | n; relies on `resolveDatasetEntries` (a lab function in retrieval_nlp.go) | move to `internal/agent/tool/fork_guard.go` with `guardFork` (row 2); callers: only row 2 (`codegraph callers`/grep: single caller) |

## 5. internal/agent/tool/retrieval.go (lab +8/-2; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 532-549 | D | `referenceChunksFromRetrieval` shows `CitedContent` (fallback `Content`) in `content`/`content_with_weight` | L42 (rebase_prompt.md:3049) | n | could be one `refText(c)` helper; 4 inline lines, acceptable |

## 6. internal/agent/tool/retrieval_nlp.go (lab +136/-41; upstream: untouched)

Upstream changed nothing in `internal/agent/tool` that this file relies on (grep of upstream's agent diff for `KeywordsSimilarityWeight|compactStrings|resolveDatasetEntries|RetrievalChunk|ForkGuard` is empty).

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 43-45, 69, 81 | D | doc comment about the fork route, `errors` import (used by row 8), `forkretrieval` import | L42 | n | - |
| 2 | 102-107, 169-175 | D | `forkRetrieval` field + `SetForkRetrieval` setter (the wiring hook; 5 callers incl. `wireForkRetrieval`) | L42 ("Wiring: wireForkRetrieval") | n | - |
| 3 | 148-163 (base) | E | deletes `NewNLPRetrievalAdapter` (only user was its own nil-test; test rewritten to `&NLPRetrievalAdapter{}`) | NONE (AGENTS.md "Reduce public surface"); not mentioned in L42 | n today; `origin/main` still has the function and its test at retrieval_nlp_test.go:233 (unchanged since MB, so no conflict, but a new upstream caller would not compile) | none needed; add an invariant line or restore the function (14 lines) to keep the seam unambiguous |
| 4 | 195-200 | D | `db == nil` -> `dao.DB` in `Search` (the agentic search tools pass no connection; classification would nil-deref) | L42 | n | needed by row 5 (the classify read) |
| 5 | 248-257 | D | after `resolveDatasets`: `ForkProfileDAO.Classify` then mixed -> refuse, all-fork -> `searchFork`. One extra DB read (`fork_profile` classify) on EVERY non-fork agent retrieval | L42 | n | hook is 10 lines; fold into `if res, handled, err := a.forkBranch(ctx, db, req, userID, datasets, topN); handled { return res, err }` in fork-owned file. The classify read cannot be avoided without a cache; see findings |
| 6 | 328-384 | A | `searchFork`: 57-line translation of `RetrievalRequest` to `forkretrieval.Request` (weights, lexical-only past 0.99, rerank candidates, compilation) | L42 | n | move verbatim to fork-owned `internal/agent/tool/retrieval_fork.go` (same package, method on `*NLPRetrievalAdapter`); only the dispatch (row 5) stays. `codegraph callers searchFork`: one caller (Search) |
| 7 | 520-580 | C | `resolveDatasets` body reshaped to call new `resolveDatasetEntries` (id-then-name resolution, trimmed entries, `requireAll`), shared with the navigation guard; error text kept (`retrieval: dataset %q was not found`) | L42 (guard "entries and their resolved ids") | n today; a future upstream edit of `resolveDatasets` conflicts | the upstream loop is replaced, not wrapped. Untangle option: leave upstream's `resolveDatasets` byte-identical and give the guard its own `forkguard_resolve.go` copy (duplicates 25 lines) or accept; I rate it C because it keeps one resolver. Behaviour change to check: upstream `err != gorm.ErrRecordNotFound` became `!errors.Is(...)` (B-grade strictness fix, harmless) |
| 8 | 677 | D | `translateChunk` maps `cited_content_with_weight` to `CitedContent` | L42 | n | - |

## 7. internal/common/http.go (lab +29/-0; upstream +44/-40, SSRF client singletons -> `sync.OnceValue`, hunks at base lines 91-146)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 717-745 | A | `SuccessNoMessage` + `noMessageResponse` and `ForkJSONResult` + `forkJSONResponse`: the fork's `get_result`/`get_json_result` envelopes for the fork-wire routes (29 lines of response writers) | L38 (rebase_prompt.md:2735 `SuccessNoMessage`), L41 (:2991 `ForkJSONResult`) | n; hunk at base line 715 is >500 lines from upstream's hunks (91-146); merged clean | move to a fork-owned `internal/common/fork_response.go` (same package, no import change); callers via `codegraph callers SuccessNoMessage` / `ForkJSONResult`. The new code has no blank line before `func ParseRequestIntPositive` (http.go:745-746; gofmt accepts it, style only) |

## 8. internal/common/status_message.go (lab +1/-0; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 42 | D | `ServerTypeForkAbstain ServerType = "fork_abstain"` | L43 | n | - |

## 9. internal/common/task.go (lab +4/-0; upstream +34/-7)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 38-41 | D | `TaskTypeForkEnrichment = "fork_enrichment"` task-type const (NATS wake-up of artifact-enrichment rows; published at forkrun/enrichment.go:309,675, consumed at ingestion_service.go:556) | NONE found: grep of rebase_prompt.md for the const is empty (L24/L40 describe enrichment under the run lease but not this const) | adjacent: upstream rewrote the `TaskTypeMemory` comment directly above (base 34-36) and added `Tier`/`SubjectForTier`; merged clean. The lab publishes on `common.TaskSubject`; upstream's community build keeps `subjectForTier(TierDefault) == TaskSubject` and the consumer (`tier_policy_community.go`) subscribes to it, so the publish still lands | - |

## 10. internal/common/metadata_utils.go (lab +65/-44; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 561-615 (base 559-634) | C | `SplitCombinedMetadataValues` rewritten to mirror the fork's `_split_combined_values` exactly (strip then split, keep original when no part remains, de-dupe by Python `str()`); removes `splitCombinedStringList`, `dedupeMetaStrings`, adds `dedupePythonStr` | L7 (rebase_prompt.md:307, operator D-ruling) | n today; relies on `PythonStr` (L34 `internal/pyvalue`) | stays |
| 2 | 640-663 | A | `StructuralMetadataKeys` + `DocumentAttributes` (fork `document_attributes`; hides the PDF outline from rendered attributes) appended to the upstream file (24 lines) | L12 (rebase_prompt.md:413-415) | n | move to fork-owned `internal/common/fork_metadata.go`; callers via `codegraph callers DocumentAttributes` |

## 11. internal/dao/connector.go (lab +35/-15; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 307-312, 328-331, 340-377 | C | `RebuildConnector` reshaped to the lock order (document rows, knowledgebase row, fork config rows, then task rows): per-document counter accumulation and the task delete move; `NewForkProfileDAO().DeleteDocumentConfigs` joins the transaction | L18 lock order (rebase_prompt.md:860, :893 pin `TestRebuildConnectorFollowsTheLockOrder`) | n (upstream untouched) | lines are lab-only, no clean split; keep |
| 2 | 343-372 | B | counters drop only by documents locked and still present (`SELECT ... FOR UPDATE` of id/token_num/chunk_num); upstream decremented by the caller's earlier read, so a single delete committed in between was subtracted twice | ledger go_migration_execution.md:1042 ("RebuildConnector decrements only the documents it deletes"); L18 | n | upstream defect: PR candidate. Register: none found (grep `RebuildConnector` in register hits only an unrelated tenant-id entry :2858) |

## 12. internal/dao/document.go (lab +26/-0; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 181-205 | A | `DocumentDAO.DocumentIngestionStatus`: one document's ingestion status + pipeline_log_id by reusing `buildDocumentListIngestionStatusExpression` and `latestIngestionTaskJoin`; single caller `internal/forkeval/abstain/wire.go:80` | L43 (abstain export; the symbol itself is not named in rebase_prompt.md by grep: owner NONE for this function) | n today; relies on the two upstream helpers staying unexported-compatible (same package) | move to a fork-owned `internal/dao/document_fork.go` (same package, so the unexported helpers stay reachable); no upstream edit remains |

## 13. internal/dao/dsl_version_migration.go (lab +2/-2; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 37, 58 | E | renames the two calls `isDuplicateColumnError` -> `isDuplicateColumnErr` (the lab keeps one 1060 classifier, defined in migration.go:970) | ledger go_migration_execution.md:1042 ("one 1060 classifier"); owner for the rename itself: NONE | upstream still defines `isDuplicateColumnError` (origin migration.go:582) and uses it at 4 sites + its test (migration_test.go:145); upstream added no new call site since MB (count 4 -> 4), so a merge compiles today; any future upstream call of `isDuplicateColumnError` breaks the build | keep upstream's name for the shared classifier and name only the lab's new callers; see migration.go section |

## 14. internal/dao/ingestion_task.go (lab +15/-1; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 147-157, 165-169 | D | `IngestionTaskDAO.Delete`: a task read as COMPLETED is deletable only as COMPLETED and writes the dataset's visual-graph due marker (`MarkVisualGraphDue`) in the same transaction; other statuses never match COMPLETED, closing a read/delete race | L39 (rebase_prompt.md:2838 "R3-2") | n | 15 lines inline; optionally `deletable, afterDelete := vgDueOnDelete(taskStatus, datasetID)` in dao/visual_graph_ledger.go. Not required |

## 15. internal/dao/kb.go (lab +37/-1; upstream +2/-6, `EmbeddingBaseName` at base 106-125, far from the lab hunk)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 366-401 | A | `KnowledgebaseDAO.Accessible` (test-only caller) and `AccessibleE` (callers: forkquery/registry.go:386, route/store.go:87): the fork's "owner or team + joined" dataset access rule | L29 (rebase_prompt.md:1902 "AccessibleE keeps the fork rule for internal/forkquery only") | n | move both to a fork-owned `internal/dao/kb_fork.go` (with `IsJoinedTenant`, user_tenant row 1). The lab's hunk also DELETES the doc comment of `DuplicateName` (kb.go:403 now has none): lost upstream comment, restore it (finding) |

## 16. internal/dao/task.go (lab +6/-0; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 67-72 | A | `TaskDAO.UpdateChunkIDs` (fork's `update_chunk_ids`); single caller `ingestion/forkindex/sql.go:74` | NONE named (L13 index mode family; symbol not in rebase_prompt.md) | n | move to fork-owned `internal/dao/task_fork.go` |

## 17. internal/dao/user_tenant.go (lab +28/-0; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 81-93 | A | `IsJoinedTenant`: valid "normal" membership of a valid tenant (the fork rule); callers: kb.go:400, forkquery/route/store.go:235 | L29 (rebase_prompt.md:1888) | n | move to `internal/dao/kb_fork.go` or `user_tenant_fork.go` |
| 2 | 95-106 | A | `GetJoinedTenantIDsByUserID`: no non-test caller at all (only `kb_test.go:215`); L29 says listings use it but rc2 superseded those (rebase_prompt.md:1899) | L29 (superseded in part) | n | dead since D14: delete with its test (class E candidate), else move with row 1 |

## 18. internal/dao/migration.go (lab +371/-22; upstream +33/-10: hunks only at base lines 66-190, `migrateNameColumnWidths` -> `migrateColumnWidths`, connector credential migration call)

The lab's hunks are at base 20-34 (imports), 483-600, 963, and one 338-line append after `applyColumnSpec` (base 1248). Upstream's hunks are all above base line 190; textual overlap none, and no new `isDuplicateColumnError` call site was added upstream (4 sites before and after).

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 21-41 | D | imports `sha256/sql/driver/hex/utf8/time`, `forksettings`, `mysqldriver`, `clause` for rows 4-6 | L18 | n; upstream added no import in this block (trial merge clean) | imports leave with rows 4-6 (a `forksettings` import in an upstream file is the only fork-package edge) |
| 2 | 493, 511, 521, 531, 538, 588 | E | upstream's inline `strings.Contains(... "Error 1060")` checks and 4 `isDuplicateColumnError` calls replaced by the lab's one classifier `isDuplicateColumnErr` | ledger go_migration_execution.md:1042 ("one 1060 classifier"); rename itself NONE | upstream's definition (base 555-568, deleted here) is still referenced by upstream's `migration_test.go:145` (the lab test was renamed too); a new upstream use of the old name breaks the build after a clean merge | keep upstream's name `isDuplicateColumnError` and make it the one classifier (change its body, not its name): the rename in this file, `dsl_version_migration.go` and 2 tests drops out, ~12 lines of churn |
| 3 | 959-975 | C | `addColumnIfNotExists` tolerates a concurrent add (dup-column error is success); new `isDuplicateColumnErr` (MySQL errno 1060 via `errors.As`, else Postgres duplicate-object) | L18 (migrate lock; concurrent migrators), ledger :1042 | n | stays; behaviour change vs upstream's text match: a wrapped non-driver error containing the text "Error 1060" no longer matches (check migration_test.go cases) |
| 4 | 1260-1298 | A | fork-settings backfill marker (`forkSettingsBackfillMarker`, `forkSettingsBackfilled`, `markForkSettingsBackfilled`, system_settings upsert) | L18 (rebase_prompt.md:973 "backfill, marker, start check, migrate lock") | n | move to a fork-owned `internal/dao/fork_migration.go` (same package, unexported helpers stay reachable); callers all in `database.go` lines 378-518 (E1/E2 conflict file, already hooks) |
| 5 | 1299-1437 | A | migrate lock: `withMigrateLock` (MySQL `GET_LOCK` on one pinned connection, 30-minute wait, 2 s liveness check), `migrateLockName`, 5 error vars; 138 lines | L18 (rebase_prompt.md:931-944; pins `TestMigrateLockRunsWithoutALockOffMySQL`) | n; sole caller `database.go:378` | same move as row 4 (it protects the whole migrate, including upstream steps, but it is fork-motivated: second `--migrate` containers) |
| 6 | 1438-1597 | A | `requireForkSettingsBackfill` (start check refusing server modes), `migrateForkSettingsGeneration`, `migrateForkSettingsBackfill`, `backfillForkDataset` (fork_dataset_profile/fork_document_config completion per dataset; imports `forksettings`) | L18, L31 | n; callers `database.go:398,513,518` | same move; the fork-owned file also takes the `forksettings` import, so `migration.go` ends with the 4-line classifier and the `addColumnIfNotExists` hunk only |

Per class for this file: A 3 rows (~338 changed lines), C 1 (~17), E 1 (~12), D 1 (~9 import lines).

## 19. internal/engine/infinity/metadata.go (lab +53/-16; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 143-175, 235-241, 314-337, 549-556, 999-1017 | B | `InsertMetadata`/`UpdateMetadata`/`DeleteMetadataKeys` encode `meta_fields` through new `metaFieldsJSON` (error on a non-finite float) instead of `utility.ConvertMapToJSONString`, which wrote an empty string over the stored record on an encode failure; `InsertMetadata` encodes before `checkoutDatabase` and before the delete | L34 fix rounds 8-9 (rebase_prompt.md:2517-2522, pins `TestMetadataWritersRefuseAnUnencodableRecord`) | n; relies on `utility.ConvertMapToJSONString` no longer being used here (import `utility` may become unused: check `go vet` after a merge) | upstream PR candidate; no register entry found (grep `metaFieldsJSON`/non-finite in register: only the unrelated citation_index NaN entry) |

## 20. internal/engine/serenedb/metadata.go (lab +30/-10; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 62-80, 96-110, 128-150, 173-182 | B | `metaFieldsJSON` returns `(string, error)` instead of substituting `"{}"` for an unencodable value; every writer checks it (insert encodes all rows before the first write) | L34 fix round 8 (review_round7 N1) | n; upstream edits to the same call sites (origin still has `metaFieldsJSON(...) string` at 97,124,131) would conflict | upstream PR candidate; same register gap as row above |

## 21. internal/engine/kvrocks/redis.go (lab +97/-0; upstream +55/-0 at base 929-985: `deleteBatchSize`, `splitIntoBatches`, `DeleteMany`)

Lab hunks sit at HEAD 46-71, 195-221, 1000-1108; upstream's insertion is at base 929, 70+ lines before the lab's `NewLock`; trial merge clean.

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 48, 66-72, 197 | D | `luaRenewIfEqual` field, `luaRenewIfEqualScript` (token-checked `PEXPIRE`), registration in `Init` | L6 (rebase_prompt.md:286) | n | the script and field could live in a fork-owned lock file if the struct literal in `Init` called one `newLockScripts()`; not worth it |
| 2 | 211-222 | A | `NewClient(ctx, addr, password, db)` standalone client for tools that do not load the server config; sole caller `tools/golabforkindex/main.go:177` (a lab tool) | NONE | n | move to fork-owned `internal/engine/kvrocks/client_fork.go` (same package) or move the tool onto `Init` |
| 3 | 1002-1010 | A | `(*Client).NewLock` constructor (callers: forkrun/vg_lease.go:82, ingestion/service/fork_document.go, service/document/metadata_lock.go:56) | L6 (:286), L24 | n | move to `kvrocks/lock_fork.go` |
| 4 | 1046-1108 | A | `ErrLockUnavailable`, `lockPollInterval`, `DistributedLock.AcquireWithin`, `Renew`, `Owned` (63 lines): bounded cancellable acquire, token-checked renewal, ownership probe; callers forkrun/lease.go, service/document/metadata_lock.go | L6 (rebase_prompt.md:286-289), L24 | n | move rows 3-4 and `luaRenewIfEqual` use to one fork-owned `kvrocks/lock_fork.go`; `DistributedLock` fields stay in redis.go (same package access) |

## 22. internal/entity/dataset.go (lab +44/-0; upstream +1/-1: `TenantEmbdID` size 32 -> 35 at base 112)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 69-106 | A | `BuiltinParserAliases`, `GoParserID`, `LegacyParserID` and the inverse table: the fork/Go parser-id translation (`naive` <-> `general`); callers in forksettings, service/dataset/fork_routes.go, forkrun/runner.go, labdata/columns.go, dao/migration.go:1566, and `pipeline/builtin_registry.go:142` (upstream file reads the table) | L28 (rebase_prompt.md:1859-1866 "Parser-id translation (T-c-2)", pins `TestBuiltinAliasesAreTheEntityTable`) | n; origin's builtin_registry.go changed only a comment | move to fork-owned `internal/entity/parser_alias_fork.go`; `builtinAliases()` already calls `BuiltinParserAliases()` so the hook stays one call |
| 2 | 189-193 | C | `Knowledgebase.StructurePublished *string` (`structure_published`, `type:text`, `json:"-"`); Go only declares it so `--migrate` adds the shared column | L31 (rebase_prompt.md:2048; schema shared with the sidecar, AGENTS.md "Shared database schema") | n (upstream hunk at base 112 is 75 lines away) | stays |

## 23. internal/entity/document.go (lab +5/-0; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 46-50 | C | `Document.ArtifactEnrichmentVersion *string` (`artifact_enrichment_version`, size 32): shared column the sidecar's Peewee model also declares | ledger go_migration_execution.md:730 (deploy of the column); no L-section by grep: owner NONE in rebase_prompt.md | n | stays (schema shared with the sidecar); add an invariant line (one sentence) |

## 24. internal/entity/types.go (lab +25/-5; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 22-52, 93-98, 132-137, 161-166 | C | adds `ModelTypeVisionRetrieval` (1<<7) and `ModelTypeVisionRerank` (1<<8) with their `String`/`HumanReadable`/`ModelTypeFromString` arms, and moves `ModelTypeDecision` from 1<<7 to 1<<9 so the lab's bits match the fork's shared `tenant_model.model_type` | L38 (rebase_prompt.md:2736: "A new upstream type must take a free bit") | HIGH-value: upstream uses `ModelTypeDecision` symbolically (agent/component/llm_credentials.go, categorize.go, agentic_rag/decision_config.go) and in SQL as `model_type & ?` with the const, so the shift is invisible to upstream code; but any stored `128` in an upstream-created `tenant_model` row for a decision model now reads as `vision_retrieval`; no data migration seen in this file (check `--migrate` handles it: UNRESOLVED below) | stays |

UNRESOLVED (types.go row 1): does an existing database that holds upstream-written decision models (`model_type` bit 128) get re-mapped to 512 by `--migrate`? Rebase_prompt.md:2736 states the const value only; grep of `internal/dao/model_migration.go` for `ModelTypeDecision`, `128` and `512` is empty, and rebase_prompt.md has no migration for it. Only a database that already holds upstream-written decision models is affected (the lab is a fresh deployment, ledger: no prod data migration). Question for the operator: accept as a lab-only deviation, or document that adopting an upstream-populated database needs a bit remap.

## 25. internal/handler/dify_retrieval_handler.go (lab +122/-24; upstream +3/-3: three error messages in `Retrieval` now append `err.Error()`, base 181-219)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 34, 146-155, 158-168, 185 | D | `forkretrieval` import; `forkScope` and `forkRetrieval` handler fields; `classifyForkScope` default (4 lines); `SetForkRetrieval` setter; constructor sets `forkScope` | L42 (rebase_prompt.md:3033, 3059) | n | - |
| 2 | 228 | A | deletes one blank line inside `Retrieval` (no purpose) | NONE | n | revert (cosmetic churn in an upstream function) |
| 3 | 266-279 | D | after dataset lookup: `forkScope(...)` then mixed -> 500 refusal, all-fork -> `retrievalFork`; one extra `fork_dataset_profile` read on EVERY non-fork dify retrieval | L42 | n; sits 45 lines below upstream's message hunks | collapse to `if handled := h.serveFork(c, ctx, req, pageSize, scoreThreshold); handled { return }` with the switch inside the fork-owned file |
| 4 | 366-391, 439-512 | C | tail of `Retrieval` split so both paths share it: `difyDocuments` (document load) and `difyRecords` (record build) extracted, the metadata block moved up; text unchanged apart from `docs, err :=` and error returns | L42 (WP3) | n today; any future upstream edit of the moved lines conflicts | the extraction is what lets `retrievalFork` reuse upstream's response shape; alternative: keep `Retrieval` byte-identical and give the fork path its own record builder (duplicates ~45 lines) |
| 5 | 394-437 | A | `retrievalFork`: builds `forkretrieval.Request` (top_k as page, threshold default 0.0, metadata_condition forward), maps refusals to 400, answers records (44 lines of fork logic) | L42 (rebase_prompt.md:3045-3054) | n | move to fork-owned `internal/handler/dify_retrieval_fork.go` (same package), with the `forkScope` switch of row 3 |

## Totals (rows and changed lines, git numstat added+removed; per-row line counts are estimates from the hunks, the sum is about 1,610 of the 1,650 in the batch, the rest being comment/blank shares)

| Class | Rows | ~Changed lines | Rows |
|---|---|---|---|
| A fork logic in an upstream file (untangle) | 20 | ~880 | 1.3, 1.4, 4.3, 6.6, 7.1, 10.2, 12.1, 15.1, 16.1, 17.1, 17.2, 18.4, 18.5, 18.6, 21.2, 21.3, 21.4, 22.1, 25.2, 25.5 |
| B upstream bug fix | 4 | ~160 | 3.1, 11.2, 19.1, 20.1 |
| C operator-ruled port | 8 | ~330 | 6.7, 10.1, 11.1, 18.3, 22.2, 23.1, 24.1, 25.4 |
| D minimal hook | 21 | ~190 | 1.1, 1.2, 1.5, 1.6, 1.7, 2.1, 4.1, 4.2, 5.1, 6.1, 6.2, 6.4, 6.5, 6.8, 8.1, 9.1, 14.1, 18.1, 21.1, 25.1, 25.3 |
| E deletion / cleanup | 3 | ~50 | 6.3, 13.1, 18.2 |
| UNRESOLVED | 0 rows; 1 open question attached to 24.1 | | |

(Row ids are `section.row`.) The A mass is dominated by three blocks: the 338-line fork-migration append in dao/migration.go (18.4-18.6, ~340), the cmd help-text rewrite (1.4, ~110) and the Kvrocks lock extensions (21.2-21.4, ~85). The first two move without touching an upstream line (append-only / pure move).

## NONE-invariant rows (no L-section or ruling found)

- 1.3-1.4 owner is L43 for the flags but `printHelpTo` os.Stderr->w churn has no ruling of its own (test seam only)
- 6.3 (delete `NewNLPRetrievalAdapter`), 9.1 (`TaskTypeForkEnrichment`), 12.1 (`DocumentIngestionStatus`), 13.1 and 18.2 (rename to `isDuplicateColumnErr`), 16.1 (`UpdateChunkIDs`), 21.2 (`kvrocks.NewClient`), 23.1 (`ArtifactEnrichmentVersion`), 25.2 (blank-line deletion).

## Findings beyond the table

1. Lost comment: internal/dao/kb.go:403 `DuplicateName` lost its doc comment (the lab hunk replaced it when inserting `Accessible`).
2. Dead or test-only code: `UserTenantDAO.GetJoinedTenantIDsByUserID` has no non-test caller (superseded by rc2, rebase_prompt.md:1899); `KnowledgebaseDAO.Accessible` is called only from tests (`AccessibleE` is the live one).
3. Extra DB reads on non-fork paths: `ForkProfileDAO.Classify` runs on every agent retrieval (`retrieval_nlp.go:248`) and every dify retrieval (`dify_retrieval_handler.go:266`); `dataset_navigation_by_tree` adds `GetByIDs`/`GetByName` reads before the nav search (`dataset_navigation.go:328`). None is gated on "fork stack configured" (a nil-forkRetrieval deployment still pays the read).
4. Clean merge, risky name: the lab deleted upstream's `isDuplicateColumnError` and renamed callers to `isDuplicateColumnErr` (migration.go, dsl_version_migration.go, 2 tests). Upstream still defines and tests the old name (origin migration.go:582, migration_test.go:145); a merge compiles today (call-site count 4 -> 4) but any new upstream use breaks the build. Cheaper seam: keep the old name as the one classifier.
5. `retrieval_nlp.go` deletes upstream's `NewNLPRetrievalAdapter` (origin still has it and a test at retrieval_nlp_test.go:233); lab rewrote the test, so no conflict, but the deletion has no invariant.
6. ModelTypeDecision moved 1<<7 -> 1<<9 (types.go): UNRESOLVED question above.
7. B-class fixes with no register entry found: agentic search weights (3.1; only ledger :2883), RebuildConnector double-decrement (11.2; ledger :1042), metadata encode `"{}"` overwrite (19.1/20.1; L34). Production has no counterpart for 3.1, so these are upstream-PR candidates, not production register items.
8. Style: internal/common/http.go:745-746 no blank line between `ForkJSONResult` and `ParseRequestIntPositive`.
9. common/task.go: the lab const sits in the same const block upstream rewrote (comment of `TaskTypeMemory`, new `Tier`/`SubjectForTier`); merged clean; the publish subject stays `TaskSubject`, which upstream's community build still consumes.
10. migration.go row 3 changes classification from text match to `errors.As(*MySQLError).Number == 1060`: a non-driver error whose text contains "Error 1060" (as upstream's old tests may build) no longer matches. Check migration_test.go cases before merge.

## Impact checked

Commands run (CLI, read-only): `codegraph callers printHelp`, `codegraph callers NewAgenticSearchTool`, `codegraph callers SetForkRetrieval`, `codegraph callers SuccessNoMessage`, `codegraph callers DocumentAttributes`, `codegraph callers Accessible --file internal/dao/kb.go`, `codegraph callers IsJoinedTenant`, `GetJoinedTenantIDsByUserID`, `UpdateChunkIDs`, `DocumentIngestionStatus`, `AccessibleE`, `MarkVisualGraphDue`, `withMigrateLock`, `requireForkSettingsBackfill`, `migrateForkSettingsGeneration`, `migrateForkSettingsBackfill`, `forkSettingsBackfilled`, `markForkSettingsBackfilled`, `NewLock`, `AcquireWithin`, `Renew`, `Owned`, `NewClient --file internal/engine/kvrocks/redis.go`, `GoParserID`, `LegacyParserID`, `BuiltinParserAliases`. Literal sweeps by grep: `NewNLPRetrievalAdapter(`, `isDuplicateColumnError`/`isDuplicateColumnErr`, `GetJoinedTenantIDsByUserID`, `TaskTypeForkEnrichment`, `metaFieldsJSON`, `ModelTypeDecision`, `kvrocks.NewClient(`. Upstream side: `git diff db1cd5929 origin/main -- <file>` for all 25 files, plus `git grep` of origin/main for `TaskSubject`/`SubjectForTier`, `isDuplicateColumnError`, `ModelTypeDecision`. Serena not used (no callback or method-value sites among the moved symbols; `SetForkRetrieval` callers came through CodeGraph).

Covered: all 25 files in batch_E5a.txt.
