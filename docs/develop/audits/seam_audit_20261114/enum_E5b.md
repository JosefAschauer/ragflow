# Seam audit enumeration, unit E5b (2026-11-14)

Scope: 24 non-conflicting files (batch_E5b.txt). Method: `git diff -U2 db1cd5929 HEAD -- <file>` for lab hunks, `git diff db1cd5929 origin/main -- <file>`
for upstream's change. Lines = added + removed (numstat). HEAD line numbers. Merge risk = what upstream changed that the hunk relies on (n = nothing).
Row ids are `section.row`. Classes per design.md. L-numbers are sections of go_lab_rebase_prompt.md.

Cross-file upstream fact: upstream wrapped most handlers in `common.StartOperationLog(c, ...)` / `defer common.FinishOperationLog(c)` / `SetOperationResource`
(operation-log refactor); fork branches the lab inserted before/after those lines are covered by the same defer automatically, none of the lab hunks below touch those lines.

## 1. internal/handler/document_apply_parser_config.go (lab +7/-1; upstream +3/-0)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 4-5, 29-35 | C | success message names the `reparse_required_documents` count (new `fmt` import; `message` var reused from `GetUser`) | L38 (apply-parser-config on fork datasets, rebase_prompt.md:2717-2730; pin `TestApplyDatasetParserConfigHandlerReportsReparseRequired`) | n; upstream added 3 lines (StartOperationLog/defer) at the function top, 15 lines above the hunk, adjacent but not overlapping | - |

## 2. internal/handler/document.go (lab +112/-17; upstream +120/-79)

Upstream's changes are the operation-log refactor, `dao.IsNotFoundErr` 404/500 split, error text now carrying `err.Error()`; none of the lab hunks is touched. Nearest: upstream adds 3 lines (StartOperationLog) at `UpdateDatasetDocument` top (line ~1651), 47 lines above lab row 11; upstream's `ListDocuments` message edits (`"failed to get documents: "+err.Error()`) are 80 lines above row 3.

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 31-33 | D | imports `forksettings`, `pyvalue` | L31 / L34 | n | - |
| 2 | 90-92 | D | `documentServiceIface` gains `ForkDocumentConfigs`, `ForkSettingsMode`, `UpdateForkDocument` (3 methods; every handler test double must implement them) | L31, L18 | n | - (interface growth is the hook; tests doubles are the cost) |
| 3 | 716-721 | D | `ListDocuments` calls `projectForkDocumentList`, 500-style refusal on error | L31 + ledger go_migration_execution.md:247 (no rebase-prompt text names the projection) | n | hook minimal; body is row 8 |
| 4 | 751-757 | C | duplicate-selector message: `Should not provide both 'id':%s and 'ids'%s` with `pyvalue.Repr` (capital S, Python list repr) | L34 (rebase_prompt.md:2439, `dataset_api_service.py:845`, `document_api.py:1022`) | n | - |
| 5 | 1062-1065, 1124-1127, 1165-1168 | D | three upload routes call `h.uploadNameRefusal(name)` instead of `ValidateNameRunes` | L41 (Name limits, O-a, rebase_prompt.md:3002; pin `TestUploadNameRefusalFollowsTheEngine`) | n | - |
| 6 | 1139-1156 | A | `uploadNameRefusal`: engine switch, fork 255-BYTE rule and message vs upstream 255 runes (18 lines) | L41 | n | move to `internal/handler/fork_settings.go` (fork-owned, already holds `readForkSettingsBody`); the three call sites (row 5) stay as the hook |
| 7 | 1336-1362 | A | `projectForkDocumentList`: loads fork configs for the page, projects `parser_config.metadata`, rewrites `chunk_method` to fork vocabulary (27 lines) | L31 / ledger :247 (F14, G-N2, L38:2094) | n | move verbatim to `internal/handler/fork_settings.go`; call site row 3 stays. Only caller: `ListDocuments` (codegraph) |
| 8 | 1700-1718 | D | `UpdateDatasetDocument`: on `ForkSettingsMode()` read body, call `UpdateForkDocument`, project, return (19 lines, one early-return block) | L31 (Gate F; rebase_prompt.md:2063) | n; sits below upstream's new StartOperationLog, so the fork path runs inside the operation log | could shrink to `if h.forkUpdateDocument(c, user) { return }` with the body in fork_settings.go (A-lite, not required) |
| 9 | 1746-1749 | D | comment only, explains why type errors stay in the handler after the fork branch | L31 | n | stale-risk: comment documents fork behavior in an upstream function |
| 10 | 1756-1764 | C | type-error `Value`: `pyvalue.JSONLoads` + `pyvalue.Str` replaces ad hoc scalar rendering; `document.ValidationValue(value)` cut | L34 (rebase_prompt.md:2455) | n | - |
| 11 | 1793-1808 | A | `projectForkPatchResponse`: fork config projection on PATCH answer, failure answers the unprojected document (16 lines) | L31 (F14) | n | move to `fork_settings.go`; caller is the row 8 block only (codegraph callers) |

## 3. internal/handler/error.go (lab +27/-2; upstream +1/-2: a doc comment of `jsonInternalError`)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 22-27 | D | imports `regexp`, `forkquery/route` | L30 | n | - |
| 2 | 44-64 | A | `datasetRetrievalPath`, `repeatedSlashes`, `forkRulePath`, exported `IsForkRetrievalPath`: Werkzeug path-match emulation (21 lines) | L30 (rebase_prompt.md:1990-2000; Gate Q1 deviation table, Q1-d3) | n | move to a fork-owned `internal/handler/fork_route.go`; `IsForkRetrievalPath` has one caller (`Router.noRoute`, router.go:783), `forkRulePath` two (codegraph) |
| 3 | 71-78 | D | `HandleNoRoute` list gains a dataset-retrieval case and answers through `route.WriteMethodNotAllowed` (fork bytes) instead of `RespondError(CodeExceptionError, ...)` for all parity rows | L30 | n; upstream edited only the doc comment 40 lines above | fold the new case into one fork-owned predicate `isForkMethodNotAllowed(c)` so the upstream condition is `isOAuthLoginNoRoute(c) \|\| isForkMethodNotAllowed(c)` (optional) |

## 4. internal/handler/searchbot.go (lab +4/-1; upstream +15/-0)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 342-346 | C | `Ask`: after the stream, the closing `code 0` frame has message `""` (fork's), and a comment records that an error delta ends the stream | L42 (rebase_prompt.md:1981: "/searchbots/ask sends no code-0 frame after an error"); L30 (:2018) | n; upstream added `StartOperationLog`/`FinishOperationLog` pairs and one mid-function `FinishOperationLog(c)` 35 lines above (line ~308), no overlap | - |

## 5. internal/ingestion/pipeline/builtin_registry.go (lab +3/-3; upstream +1/-1: a comment at line 18)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 15-16, 141-143 | C | `builtinAliases()` returns `entity.BuiltinParserAliases()` (one alias table) instead of the inline `{"naive":"general"}`; adds the `entity` import | L28 (rebase_prompt.md:1860-1866; pin `TestBuiltinAliasesAreTheEntityTable`) | n; upstream edited a comment 120 lines above | - |

## 6. internal/ingestion/service/doc_state.go (lab +35/-19; upstream +2/-4: two comments, lines 65 and 100)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 28, 37-39, 44-46 | D | `utility` import; `docStateSvc` gains `WithDocumentMetadataLock`; struct doc comment says "merges ... filling only keys not already present" | L6 (rebase_prompt.md:283) | n; the interface is implemented by `*service.DocumentService` and the test stubs only (git grep on origin/main: `stubDocStateSvc` in doc_state_test.go, lab-modified) | - |
| 2 | 84-109 | C | `mergeDocMetadata`: read+merge+write inside the document metadata lock; `utility.UpdateMetadataTo(metadata, existing)` (stored scalars win, lists unioned) replaces the incoming-wins loop and `SplitCombinedMetadataValues` (split now inside `SetDocumentMetadata`) | L6 lock, L7 merge (D1/D2; rebase_prompt.md:269-338); L36 records upstream's rc2 change to this function | n; upstream edited the comment at old line 100 only | - |
| 3 | 130-141 | C | `applyBuiltInMetadata` no longer calls `mergeDocMetadata`; carries its own 13-line locked read-merge-write with arguments reversed (`UpdateMetadataTo(existing, builtIn)`: built-in values win) | L6 (named at :283) | n | - (duplicate of row 2's closure; see finding F6) |

## 7. internal/ingestion/task/pipeline_executor.go (lab +18/-12; upstream +88/-15)

Upstream wrapped the index write and compiled-product reads with `agentruntime.TrackIO` / progress reporters (hunks at HEAD-equivalent 233-411, 508-520, 630-650, 701-710) and edited comments. The lab hunks are the inline-block extraction at 343 and the helper at 644.

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 343-344 | E | the 13-line inline "reload status, then `applyDocumentAvailability`" block of `processOutput` replaced by `s.stampDocumentAvailability(ctx, chunks)` | NONE (d15_rc3_merge_log.md:36 and d16_silent_blend_hunt.md:81 record it as a lab helper; no rationale, no L-section) | n; upstream's edits in `processOutput` start 20 lines below (index write at HEAD ~363-411) | revert to the inline block: no behavior difference, one caller (codegraph callers), no test names the helper |
| 2 | 644-659 | E | the extracted helper (same code), inserted between `applyDocumentAvailability`'s doc comment and its declaration | NONE | n; upstream edited the doc-comment line directly above (`matching Python's doc_id-scoped availability`, HEAD 641) and the lab insertion starts 2 lines later, separated by one unchanged line (`// toggle.`): clean today, one-line margin | revert with row 1; see finding F2 (orphaned doc comment) |

## 8. internal/ingestion/testutil/helpers.go (lab +13/-1; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 23, 47-49, 52-57, 70 | B | `SetupTestDB`: DSN carries a process sequence number and the DB is closed in `t.Cleanup`, so `-count>1` and a second call in one test never see earlier rows (upstream names the shared-cache DB by test name only) | NONE | n for the file; unverified: 10 upstream-changed tests call `testutil.SetupTestDB` (e.g. ingestion/service/handle_and_execute_test.go, task/pipeline_e2e_test.go); a test that relies on two calls sharing rows would now fail | candidate upstream PR; no register entry (the register is production-fork bugs; see finding F9) |
| 2 | 78-82 | D | the default auto-migrate set gains the four fork tables (`ForkDatasetProfile`, `ForkDocumentConfig`, `ForkObjectInventory`, `ForkEnrichmentDecision`) | L18 (fork-owned tables) | n | - (a fork entity list in an upstream test helper; could be a fork-owned `testutil.ForkTables` appended by tests that need them) |

## 9. internal/router/router.go (lab +64/-2; upstream +6/-5: model-group routes at HEAD ~600-610, no overlap)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 21-22 | D | `net/http` import (for `noRoute`) | L30 | n | - |
| 2 | 63-82 | D | `Router` fields `forkRetrieval`, `forkEval` and setters `SetForkEval`, `SetForkRetrieval` | L30 (Q1), L43 (WP9) | n | - |
| 3 | 199-208 | D | registers the fork's `/retrieval` and `/retrieval/` for every method outside AuthMiddleware when installed | L30 (rebase_prompt.md:1995-2000) | n | - |
| 4 | 339-341 | D | `POST /chats/:chat_id/sessions/:session_id/messages/:msg_id/citation_feedback` behind `forkEval != nil` | L43 | n | fold rows 4-6 into one `r.registerForkEval(v1)` in a fork-owned file: three hook points (chats, v1, datasets groups) become one call plus the guard |
| 5 | 353-359 | D | `POST /retrieval` registered only when no fork handler (upstream route made conditional); `GET /symbol_maps` always; `POST /eval/citation_feedback` behind `forkEval` | L30 (conditional), L43; `/symbol_maps`: ledger go_migration_execution.md:223,230 (no L-section names the route) | n | `/symbol_maps` has no guard: it is registered on every deployment, not only fork ones (finding F10) |
| 6 | 370-378 | D | seven dataset routes (coverage x2, gold_cases x2, evaluation x2, abstain_eval) behind `forkEval` | L43 | n | see row 4 |
| 7 | 773-786 | A | `engine.NoRoute(r.noRoute)` and the `noRoute` method: forwards every method except OPTIONS on a slash variant of `/api/v1/retrieval` to the fork handler (14 lines of dispatch logic) | L30 (rebase_prompt.md:1995-2000, `Router.noRoute`) | n; upstream still registers `handler.HandleNoRoute` and did not touch it | move `noRoute` to a fork-owned `internal/router/fork_routes.go`; the one-line `engine.NoRoute(r.noRoute)` stays as the hook. Callers: `codegraph callers noRoute` = `Setup` only |

## 10. internal/server/admin/server.go (lab +4/-7; upstream +8/-1)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 57-63 removed, 98-101 added | B | drops the `InitDefaultAdmin` call (default `admin`/`admin` account) and calls `adminService.Bootstrap(args.InitSuperUser)` after `SetLogger`; a failure now aborts the start | L33 (rebase_prompt.md:2354-2383; "lab fix of upstream Go": upstream creates a superuser with a literal default password) | n for the file (upstream's `CustomRecovery` is at line 80 and `startMetrics` at HEAD ~108, two lines below the lab insertion: clean, narrow margin); depends on `internal/admin/service.go` and `default_admin_password_test.go` (conflict files, covered in E1/E2) | stays B; candidate upstream PR; see F9 |

## 11. internal/server/api/server.go (lab +66/0; upstream +8/-61)

**MERGE BREAK (clean merge, does not compile).** Upstream deleted the 54-line retrieval-service construction from `startServer` (it now lives in `bootstrap.InitializeRetrievalServices`, new file `internal/server/bootstrap/retrieval.go`, also called by upstream's `ingestor/server.go:176`). The lab's row 3 passes the local variable `retrievalAdapter`, which that block defined and upstream deleted: after a clean merge `wireForkRetrieval(forkGateway, retrievalAdapter, ...)` is `undefined: retrievalAdapter`. `InitializeRetrievalServices` returns nothing, and `agenttool.SetRetrievalService` / `runtime.SetRetrievalService` write the same singleton (upstream's own comment, retrieval.go:42-45), so the adapter cannot be read back from the registry. Not detected by the 12-file conflict list. See F1.

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 62 | D | `forkeval` import | L43 | n | - |
| 2 | 205-260 | A | 56 lines of fork start-up inside `startServer`: `wireForkModels`, `forkeval.CheckStore`, `startForkRetrieval` (+ embedding-check wiring, key file read), `startForkAdmission`, `startForkValidate`, `startForkAnswer` (+ `SetForkAnswer`), each with its own `defer stop` | L31 (F-SET-4a, ledger :191), L30 (:1921), L32 (:2251), L37 (:2655), L43 (:3095) | upstream deleted the block directly above (old lines 148-201); lab insertion at old 203: separated by one line, clean; the stops' defer order is load-bearing (comments say so) | one fork-owned `startForkServices(globalConfig, datasetsService, chatSessionService) (*forkServices, func(), error)` in `internal/server/api/fork_services.go` that owns the order and the defers; `startServer` keeps one call and one `defer stop()`; `forkGateway`, `forkRetrieval`, `forkEval` come back in the returned struct for rows 3-4. Callers of the helpers: all in this function (codegraph) |
| 3 | 341-343 | D | `wireForkRetrieval(forkGateway, retrievalAdapter, chunkService, datasetsService, difyRetrievalHandler)` | L42 (rebase_prompt.md:3059) | **breaks: `retrievalAdapter` no longer exists after upstream's extraction** | make `InitializeRetrievalServices` return the adapter (one-line signature change in an upstream file) or let `wireForkRetrieval` take the adapter from a fork-owned accessor set by that function; decide before the merge |
| 4 | 408-413 | D | `r.SetForkRetrieval`, `startForkEval`, `defer stopForkEval`, `r.SetForkEval` | L43 | n | fold into the `forkServices` struct (row 2): `forkServices.Install(r)` |

## 12. internal/server/bootstrap/args.go (lab +10/-1; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 25, 49-56 | D | `Mode` comment lists `fork-abstain`; five fork-abstain fields (`ForkAbstain`, `Dataset`, `DocID`, `Model`, `Language`) on `ServerArgs` | L43 (rebase_prompt.md:3082) | n | - (data fields) |

## 13. internal/server/bootstrap/bootstrap.go (lab +8/-1; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 52, 73-77, 96-97 | D | `ResolveServerName` and `GetServerType` gain the `fork-abstain` case (server name `fork_abstain`, `ServerTypeForkAbstain`) | L43 | n; relies on `common.ServerTypeForkAbstain` (E5a, common/task.go) | - |

## 14. internal/server/config/base.go (lab +1/-0; upstream +1/-0)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 27 | D | `Config.forkSidecar ForkSidecarConfig` field | fork_sidecar config (L13, rebase_prompt.md:480; no section names the field) | n; upstream added `ingestLog IngestLogConfig` 21 lines below, no overlap; the type lives in a fork-owned file | - |

## 15. internal/server/config/ingestor_config.go (lab +12/-0; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 65-68, 116, 141-147 | D | `IngestorConfig.VisualGraphSweep` field, default false, parsed from `ingestor.visual_graph_sweep` (a non-bool is an error) | L40 (rebase_prompt.md:2875) | n | - |

## 16. internal/server/syncer/server.go (lab +4/-0; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 38-41 | D | comment only: `forkrun.Admitters` keeps its default in syncer mode, so a connector sync of a changed source into a fork-profile dataset is refused | L32 (rebase_prompt.md:2323) | n | - (a fork-behavior comment in an upstream file; no code) |

## 17. Storage: the object-size capability (gcs.go +15, memory.go +13, minio.go +18, s3base.go +31, types.go +17; upstream: gcs.go +10/-1, minio.go +22/-10, memory.go/s3base.go/types.go untouched)

One feature, five files: `storage.ObjectSizer` and its `ObjectSize` method on every backend, consumed only by `forkrun.Admissions.checkSource` (forkrun/admit.go:346, a type assertion, so codegraph shows no callers of the interface). Upstream's gcs change is `Put` (named return, line 78) and minio's is the struct and `Health` (lines 36, 123-145); the lab insertions are at 145 and 250, no overlap. Upstream added no storage backend; `OSSStorage` gets the method through `s3Base`.

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | gcs.go 146-160 | A | `GCSStorage.ObjectSize` via `Attrs` (negative size is an error) | L32 (rebase_prompt.md:2232, 2327, 2348; pins `TestObjectSize*`) | n | all five rows: one fork-owned `internal/storage/object_size.go` in package `storage` holding the interface, the `var _ ObjectSizer` assertions and the four methods (Go allows methods on a type from another file of the same package); the upstream files then carry no lab hunk |
| 2 | memory.go 147-159 | A | `MemoryStorage.ObjectSize` | L32 | n | same file |
| 3 | minio.go 253-271 | A | `MinioStorage.ObjectSize` via `StatObject` (size < 0 is an error, NoSuchKey/NoSuchBucket is "absent") | L32 | n | same file |
| 4 | s3base.go 22, 217-246 | A | `s3Base.ObjectSize` via `HeadObject` plus `headObjectContentLength` (missing or negative Content-Length is an error, never 0) | L32 | n | same file |
| 5 | types.go 111-128 | A | `ObjectSizer` interface and the five compile-time assertions | L32 | n | same file |

## 18. internal/syncer/connector/rest_api.go (lab +111/-222; upstream: untouched; no other file uses the helpers the lab deleted: git grep on origin/main)

The REST API connector's text coercion is rewritten onto `internal/pyvalue` so its output equals CPython's `repr`/`str`/`float` on a `json.loads` value. It is global: every deployment's REST API connector changes, not only fork datasets (finding F8).

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 27, 38-40 | C | imports `math/big`, `pyvalue` | L34 (rebase_prompt.md:2465) | n | - |
| 2 | 1340-1400 | C | `convertRestAPITypedValue`: nil string -> "", `number` via `restAPIPyFloat` (bool, `pyvalue.ParseFloat`, huge ints as `*big.Int`), nil kept for the "other" arm; `restAPIToFloat` renamed and rewritten | L34 | n | - |
| 3 | 1432-1438 | C | `parseRestAPIDatetime`: bool is a timestamp (`isinstance(True, int)`), `pyvalue.Strip` | L34 | n | - |
| 4 | 1480-1485, 1525-1531 | C | `itemToDocument`: configured id = `str(raw_id)`; fallback id hashes `repr(item)` (`restAPIItemRepr`); semantic text `.strip()[:100]` by code points. These change document ids: an existing REST connector's fallback ids differ after the change | L34 (rebase_prompt.md:2468, 2485-2486) | n | - |
| 5 | 1638-1700 | C | `restAPIStableText` replaced by `restAPIItemRepr`, `restAPIValueText`, `restAPIPyValue` (pyvalue model: ints as big.Int, keys sorted) | L34 | n | - |
| 6 | 1705-1745 | C | `coerceRestAPIToText`, `serializeRestAPIMetadataValue` rewritten and the hand-written `pyJSONDumpsTo` / quoting helpers deleted (~150 lines) in favour of `pyvalue.JSONDumps` | L34 | n | - |
| 7 | 1743-1753 | C | `restAPIStripHTML` collapses whitespace with `pyvalue.IsSpace` instead of an RE2 `\s+` | L34 | n | - |

## 19. internal/utility/metadata.go (lab +71/-89; upstream: untouched)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 19-97 | C | `UpdateMetadataTo` rewritten to the fork's `update_metadata_to` branch by branch (all-string lists merged and deduplicated; structured values set only when absent; scalars replace or append into a string list; empty strings are values) | L7 (operator D1; rebase_prompt.md:307-338) | n for the file; callers on origin/main: `indexdoc/process.go:203` (upstream touched that file only for comments) and `component/extractor_test.go:834-835` (upstream test, untouched by both sides; its string-list union still returns `[]string`, so it holds) | - |
| 2 | 97-125 | C | helpers `listItems`, `stringItems`, `isMetadataScalar` replace `isStructuredMetadataValue`, `normalizeMetaValue`, `metadataStringList` (no more `reflect`) | L7 | n | - |

## 20. internal/server/config.go (lab +191/-48; upstream +8/-0: `ParseIngestLogConfig` call at ~168 and an `opensearch` case at ~223)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 23, 24, 27 | B | imports `net/url`, `regexp`, `unicode` for the redaction code | ledger D6 follow-ups (go_migration_execution.md:104-123; no L-section) | n | goes with row 4 |
| 2 | 182-187 | D | `SaveConfig()` returns a restore func for the global config and viper; only test callers (`TestVGSweepFlagComesFromTheConfig`, fork_visual_graph_test.go:870; codegraph callers) | NONE | n | test support in a production file; move to a `_test.go` helper or an `export_test.go` if only tests need it (a non-test `config_testing.go` is not available to other packages' tests, hence the production placement; unresolved design choice, not a merge risk) |
| 3 | 235-236 | C | `GetAllConfigs` gains the `qdrant` doc-engine case (`GetQdrantConfig().ExportConfigs()`) | L17 (Qdrant is a registered DocEngine, rebase_prompt.md:778) | n; upstream added the `opensearch` case 12 lines above in the same switch: not adjacent (clean), but the same list is where both land | - |
| 4 | 311-496 | B | replaces upstream's `sensitiveConfigKeys` map + `maskConfigCredentials` (exact lower-cased key list, `******`) with a structural redactor: secret-noun and qualified-`key` suffix classification on separator-stripped names, whole subtree under a secret key, URL userinfo, bare `user:pw@`, secret query parameters, env `NAME=VALUE` items (~175 added lines, ~45 removed). Upstream's list missed viper-lowercased camelCase keys and URL/DSN-embedded passwords | ledger go_migration_execution.md:104-123 (D6 review rounds 2-4; pins in `config_redact_test.go`); no rebase-prompt section | n; upstream still has the old function on origin/main (config.go:307-352) and did not change it, so no conflict; any upstream test of `maskConfigCredentials` would fail to compile (none on origin/main per git grep) | stays B; move the redactor into `internal/server/config_redact.go` (or `config/redact.go`) so config.go carries a 2-line diff and upstream's future edits to the old function conflict in the deleted block only; candidate upstream PR |
| 5 | 497-498 | B | `PrintAll` calls `redactSettings(globalViper.AllSettings())` | same as row 4 | n | with row 4 |

## Totals

Counts are rows and approximate changed lines (numstat added+removed, apportioned per row; the sum of the 24 files is 1,283 and the table sums to about 1,290).

| Class | Rows | ~Changed lines | Row ids |
|---|---|---|---|
| A fork logic in an upstream file (untangle) | 11 | ~253 | 2.6, 2.7, 2.11, 3.2, 9.7, 11.2, 17.1, 17.2, 17.3, 17.4, 17.5 |
| B upstream bug fix | 5 | ~248 | 8.1, 10.1, 20.1, 20.4, 20.5 |
| C operator-ruled port | 17 | ~587 | 1.1, 2.4, 2.10, 4.1, 5.1, 6.2, 6.3, 18.1-18.7, 19.1, 19.2, 20.3 |
| D minimal hook | 25 | ~172 | 2.1, 2.2, 2.3, 2.5, 2.8, 2.9, 3.1, 3.3, 6.1, 8.2, 9.1-9.6, 11.1, 11.3, 11.4, 12.1, 13.1, 14.1, 15.1, 16.1, 20.2 |
| E deletion / cleanup | 2 | ~30 | 7.1, 7.2 |
| UNRESOLVED | 0 | 0 | - |

The C mass is `rest_api.go` (333) and `utility/metadata.go` (160), both L34/L7 rewrites of upstream text. The A mass is the storage size capability (94, one fork-owned file removes it), the 56-line fork start-up block in `api/server.go`, and the document-handler projections. The B mass is the config redactor (~225 lines), which should move to its own file.

## NONE-invariant rows (no L-section names them)

- 7.1, 7.2: `stampDocumentAvailability` extraction (only merge-log mentions, no rationale).
- 8.1: `SetupTestDB` unique DSN and close.
- 20.2: `SaveConfig` (test-only function in a production file).
- Ledger-only (a ruling or review record exists, no rebase-prompt invariant to protect the hunk at merge time): 2.3, 2.7, 2.11 (document list and PATCH projection, ledger :247 and F14), 9.5 (`GET /symbol_maps`, ledger :223/:230), 20.1/20.4/20.5 (config redactor, D6 follow-ups :104-123), 14.1 (`forkSidecar` field, only L13's neighbourhood).

## Findings beyond the table

F1. **Merge break in a clean-merging file.** `internal/server/api/server.go:343` passes `retrievalAdapter`; upstream moved the construction into `bootstrap.InitializeRetrievalServices` (new `bootstrap/retrieval.go`, also used by upstream's `ingestor/server.go`) and deleted the local. After the trial merge the file is `undefined: retrievalAdapter`. `InitializeRetrievalServices` returns nothing; the shared registry cannot be read back (upstream comment retrieval.go:42-45). Needs a decision before WP17: return the adapter from `InitializeRetrievalServices`, or a fork accessor. Also check the lab's ingestor wiring (`internal/server/ingestor/server.go` is outside this batch) for the same local.
F2. `internal/ingestion/task/pipeline_executor.go:636-647`: the lab inserted `stampDocumentAvailability` between `applyDocumentAvailability`'s doc comment and its declaration. The doc comment now precedes (and is merged into) the new helper's comment, and `applyDocumentAvailability` at 661 has none. Cosmetic, but proof the extraction was unreviewed; reverting it (rows 7.1/7.2) removes the hunk.
F3. Extra DB reads on non-fork paths: `DocumentService.ForkDocumentConfigs` (document_crud.go:438) runs `ForkProfileDAO.AnyForkProfile` on every document-list page with at least one document and on every PATCH response (document.go:716 via `projectForkDocumentList`, :1797 via `projectForkPatchResponse`). A failure of that read turns a non-fork list into the "failed to get documents" code-100 answer (document.go:716-721), so a fork-table problem fails upstream's own list.
F4. `searchbot.go:344`: the closing SSE frame message changes from `"success"` to `""` for every dataset (not only fork ones); any client or upstream test that asserts the old message would see it (not checked). Owner L42 covers the no-frame-after-error part; the empty message is named only in the hunk comment.
F5. `error.go` 71-78 changes the bytes of the three pre-existing parity answers (OAuth login, `/chats//sessions`, `PATCH .../sessions/`) from `RespondError(CodeExceptionError, ...)` to `route.WriteMethodNotAllowed` (HTTP 200 and the fork's exact body). L30 records it; upstream tests on those rows (if any new ones land) would see the new bytes.
F6. `doc_state.go` rows 6.2/6.3: `applyBuiltInMetadata` duplicates the 13-line lock-read-merge-write closure instead of calling `mergeDocMetadata` (the argument order differs on purpose: built-in wins). One shared helper `mergeUnderLock(ctx, svc, docID, func(existing) merged)` would remove the copy; stale comment in `mergeDocMetadata` cites Python `task_executor.py:572`, while upstream's own edits strip Python references from this file (they edited two such comments), so the next merge may conflict on comment text.
F7. `document.go` 1746-1749: a fork-behavior comment sits in an upstream function without code (hunk 2.9); `server/syncer/server.go` 38-41 is comment-only (16.1). Both document fork refusals the reader of the upstream function cannot see.
F8. `rest_api.go` is global: the fallback document id (`hash128("rest_api_item:" + repr(item))`), the configured-id text, number coercion and metadata JSON of every REST API connector change, so existing non-fork connectors re-sync under new document ids where the old text differed (L34 records the fix, not the migration effect). Upstream untouched, no merge risk, but a behavior change for upstream users.
F9. B-class fixes with no production-bug-register entry (the register is production-fork scoped, so these are upstream-Go fixes recorded only in ledger or rebase prompt): default superuser password (10.1, L33), config secret redaction (20.4, ledger D6), `SetupTestDB` isolation (8.1, none), L34/L7 text and metadata rewrites (ledger). Each is a candidate upstream PR; none is tracked as one.
F10. `GET /symbol_maps` (router.go:355) is registered unconditionally, not behind `forkEval` or a fork flag; it is a fork feature on every deployment.
F11. `SetupTestDB` (8.1) now closes the SQL DB in `t.Cleanup`: any upstream test that keeps using the `*gorm.DB` after cleanup (goroutines outliving the test) now errors. Ten upstream-changed tests call it; not run (read-only unit).
F12. Not a conflict, but order-dependent: `admin/server.go` row 10.1 depends on the E1/E2 outcome for `internal/admin/service.go` (conflict file) keeping `Service.Bootstrap`; if that merge drops it, `server.go` fails to compile cleanly-merged.

## Impact checked

Commands run (codegraph CLI, read-only): `codegraph callers projectForkDocumentList`, `callers projectForkPatchResponse`, `callers uploadNameRefusal`, `callers IsForkRetrievalPath`, `callers forkRulePath`, `callers readForkSettingsBody`, `callers noRoute`, `callers stampDocumentAvailability`, `callers ObjectSizer` (0: consumed by type assertion at forkrun/admit.go:346, found by grep), `callers redactSettings`, `callers SaveConfig`, `callers wireForkRetrieval` (index lists only the test; the server.go:343 call site was found by grep, so the index misses it), `node ForkDocumentConfigs`. Git evidence: `git diff -U0/-U1 db1cd5929 HEAD|origin/main -- <file>` for all 24 files, `git grep` on origin/main for `docStateSvc`, `retrievalAdapter`, `InitializeRetrievalServices`, `maskConfigCredentials`, the rest_api helpers, `UpdateMetadataTo`, `ObjectExists` implementers. Not done: Serena `find_referencing_symbols` (no class-A move touches a callback or method value; `noRoute` is a method value reference to `engine.NoRoute`, covered by codegraph's "references" edge).

Covered: all 24 files in batch_E5b.txt.
