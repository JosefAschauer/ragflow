# U14-V diff check, range B (L24-L33) at `fde54cfcd`

Tree `/home/jo/rf/ragflow_go-wp17`, read-only; all reads via `git show fde54cfcd:<path>`. Doc lines are at
`fde54cfcd:docs/develop/go_lab_rebase_prompt.md`. Hunks in range: L24 (1376-1377, 1418-1420), L27 (1884),
L28 (2010-2016), L29 (2060-2069, 2096, 2103-2104, 2107, 2162-2179), L30 (2266-2267, 2320, 2338-2348). L31-L33:
no hunks. Attribution by `git blame -L`: skipped as lead-checked: 1377 (`1e460aeab`), 2107 (`c7ad78c3c`, L29 D4),
2338-2344 and 2348 (`1e460aeab`/`0e2a67c02`, incl. the known L30 `knowledgebase` column finding). In scope from L30
2338-2348: lines 2345-2347 (`c4374933e`).

Impact checked: CodeGraph `callers` for `PrepareChatChannelCompletion` (does the fork branch run before the channel
guard? production callers are `handler/chat_session.go:250` and `handler/agent.go:1133`), `guardForkDocuments` (only
caller `preStage`, `user_delete.go:217`, so the nil-engine refusal order is that one path), `implicitScope` (only
caller `Shell.serve`, `route.go:702`), `ListReadableDocumentIDs` (lab reach through `route/store.go:189`, upstream
through `service/document_permission.go:29` and `Retrieval`), `authorizeChatSessionOwner` (`GetSession`,
`DeleteSessions`, `DeleteSessionMessage`; the A1 claim is about `GetSession` only). Serena not used.

## L24

| UNIT | CLAIM | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|
| L24 doc:1376 | `recoverStoppingTasks` at `ingestion_service.go:1773` | HOLDS | func decl at 1773 | `internal/ingestion/service/ingestion_service.go:1773` | - |
| L24 doc:1377 (head) | `finalizeStoppingTask` at `:1797-1811` | HOLDS (line from `1e460aeab`, re-read anyway) | decl 1797, closing brace 1811 | `ingestion_service.go:1797-1811` | - |
| L24 doc:1418 | nil engine skips the qdrant memory refusal (`:214`) | HOLDS | `if docEngine != nil && docEngine.GetType() == "qdrant" && ...` | `internal/service/user_delete.go:214` | - |
| L24 doc:1418-1419 | nil engine skips "these drops" (`:233`) | HOLDS | `if docEngine != nil {` wraps the legacy-vision delete and the qdrant `DropChunkStore` loop | `user_delete.go:233-251` | - |
| L24 doc:1419 | with fork targets `guardForkDocuments` refuses a nil engine (`:651-652`) | HOLDS | `if docEngine == nil \|\| store == nil { return nil, fmt.Errorf(...) }` after targets found (only when `forkmode.Enabled()`, `:617`); guard runs at `:217` before `preStageExternal` `:221` | `user_delete.go:617,648-653,217-221` | - |

## L27

| UNIT | CLAIM | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|
| L27 doc:1884 | anchor `internal/service/user_delete.go` exists | HOLDS | file exists at rev | `git show fde54cfcd:internal/service/user_delete.go` | - |
| L27 doc:1884 | `preStageExternal` `:229` | HOLDS | func decl at 229 | `user_delete.go:229` | - |
| L27 doc:1884 | legacy-vision loop `:234-240` | HOLDS | `for _, dataset := range data.datasets {` at 234, `DeleteDatasetLegacyVision` call 238-240 (loop continues to 250 with the qdrant drop) | `user_delete.go:234-240` | - |
| L27 doc:1884 | `dropDatasetVisionAfterDelete` `:684` | HOLDS | func decl at 684, calls `forkrun.DropDatasetVisionCollections` | `user_delete.go:684-689` | - |

## L28

| UNIT | CLAIM | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|
| L28 doc:2010-2011 | U14: F-T-2 no longer shows | HOLDS (follows from the rows below) | snapshot isolates the top-level stamp key | see below | - |
| L28 doc:2011-2012 | vendored fork hands the TOC thread a snapshot taken before insert and vision (`task_handler.py:1090-1093`, `[dict(c) for c in chunks]`) | HOLDS | comment 1090-1092, `asyncio.create_task(... self._build_toc, ctx, [dict(c) for c in chunks] ...)` 1093; `insert_chunks` at 1106 and `run_vision_sidecar` at 1132 come after | `vision_sidecar/vendor/rag/svr/task_executor_refactor/task_handler.py:1090-1093,1106,1132` | - |
| L28 doc:2013 | index mode does the same (`canonical_index.py:930`) | HOLDS | `toc_thread = asyncio.create_task(asyncio.to_thread(handler._build_toc, ctx, [dict(c) for c in chunks], ...` at 930-931, before `insert_chunks` 936 and `run_vision_sidecar` 957 | `vision_sidecar/canonical_index.py:930-931,936,957` | - (side note, not in the doc: the code comment at `canonical_index.py:928` cites `task_handler.py:1008-1011`, now 1090-1093) |
| L28 doc:2013-2014 | the stamp the vision step adds never reaches the shallow TOC copy | HOLDS | the stamp is a new top-level key on the original dict (`chunk["source_region_provenance"] = ...`), which a shallow `dict(c)` copy does not see | `vision_sidecar/vendor/rag/svr/task_executor.py:1483` | - |
| L28 doc:2014-2015 | gateway refuses a stamped TOC point (`forkindex/toc.go:383-387`, `TestTOCWithTheVisionStampIsRefused`) | HOLDS | comment 383-385, `if _, present := payload[provenanceKey]; present { return errors.New(...) }` 386-387; test exists and asserts the "carries source_region_provenance" refusal | `internal/ingestion/forkindex/toc.go:383-388`; `internal/ingestion/forkindex/toc_test.go:837-860` | - |
| L28 doc:2015-2016 | `TestRefusedBodiesLeaveNoTOCEvidence` pins: a refused body leaves no canonical digest and no admitted TOC id | HOLDS | test refuses a TOC point against the refused body's payload (no digest) and asserts `AdmittedTOCID() == ""` | `toc_test.go:535-554` | - |
| L28 doc:2016 | no pin covers the region stamps of a refused body | HOLDS (negative; by search) | no `forkindex` test name matching refus/stamp/provenance/region covers it (`TestVisionCreateRefusesDeviations`, `TestGatewayKeepsItsFirstRefusal`, `TestRefusalsKeepOnlyVerdictChains`, `TestVisionWithoutPageUnitsAdmitsRegionsOnTheSentinel` are the only hits in `*vision*_test.go`) and their bodies were not read | `git grep -n "func Test" -- internal/ingestion/forkindex/*vision*_test.go` | - |

## L29

| UNIT | CLAIM | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|
| L29 doc:2060 | since U4 the lab takes the tag's model (`internal/permission`) with the lab's M3 check | HOLDS | the owner arm requires an active `TenantMember` for dataset/document owners | `internal/permission/policy.go:537-550` | - |
| L29 doc:2061 | fork routes reach it through `forkquery.DatasetReadable` | HOLDS | `DatasetReadable` calls `permission.NewDatabaseChecker(db).CheckResource(... OperationRead)`; `DBStore.Accessible` and `Registry.Recheck` call it | `internal/forkquery/dataset_readable.go:24-47`; `internal/forkquery/route/store.go:103-105`; `internal/forkquery/registry.go:394` | - |
| L29 doc:2062 | `KnowledgebaseDAO.Accessible` (`internal/dao/kb.go`) deleted in U4 | HOLDS (history checked by git) | present at `a6ad1c9b93~1` (`kb.go:377`, plus `AccessibleE` `:383`), absent at `a6ad1c9b93` ("fix(wp17 u4): fork access callers on the tag's checker") and at `fde54cfcd` | `git show a6ad1c9b93~1:internal/dao/kb.go`, `git show fde54cfcd:internal/dao/kb.go` (no `Accessible`) | - |
| L29 doc:2062-2069 | fork rule of the old `Accessible`; upstream checked only status; until rc2 `GetKBByIDAndUserID`/`GetKBByNameAndUserID` answered through it | HISTORY | no rev named; both getters are absent at `fde54cfcd` (no `func` match under `internal/`) | `git grep "func .*GetKBByIDAndUserID" fde54cfcd -- internal` (none) | - |
| L29 doc:2096 | `FileOwnerUserID` at `internal/service/file/access.go:20-37` | HOLDS | func 20-37: `user_id`, else `created_by`, else the requesting user when `file.TenantID == tenantID && userID == tenantID` | `internal/service/file/access.go:20-37` | - |
| L29 doc:2096 | owner check `:68-70` | HOLDS | `if FileOwnerUserID(file, userID, tenantID) != ownerUserID { return ErrPermissionDenied }` | `access.go:68-70` | - |
| L29 doc:2103 | `policy.go:537-573`, owner arm `:537-550` with M3's membership check | HOLDS | 537 `if userID == resource.OwnerUserID`, 538-546 `checkTenantForUser(..., TenantMember)` for dataset/document, closes 550 | `internal/permission/policy.go:537-550` | - |
| L29 doc:2104 | tenant arm `:552-573` | HOLDS | 552 is `switch resource.Visibility` (553-554 the private case), the `VisibilityTenant` case is 555-573; range contains the arm | `policy.go:552-573` | - |
| L29 doc:2163 | `permission.ListReadableDocumentIDs` at `query_scope.go:76` | HOLDS | func decl at 76 | `internal/permission/query_scope.go:76` | - |
| L29 doc:2163-2164 | it builds one `IN` over every readable id of a partly readable dataset | HOLDS | no policy implements `documentReadScope` (only the interface assertion at `:78-79`), so the fallback runs `checker.QueryScope` per dataset (`:150-154`); `communityPolicy.QueryScope` returns unsupported for documents under a dataset (`policy.go:185-189`), so `Checker.QueryScope` builds `queryScopeForIDs` = `clause.IN` over the authorized ids (`types.go:411-415`, `query_scope.go:178-196`) | as cited | - |
| L29 doc:2164 | that list goes into `Delegation.Documents` and the `Recheck` `IN` | HOLDS | `DBStore.ReadableDocumentIDs` returns `ListReadableDocumentIDs` (`store.go:189`); `Documents []string` (`registry.go:67`); `Recheck` runs `Where("id IN ? AND kb_id IN ?", e.Documents, kbIDs)` | `internal/forkquery/route/store.go:189`; `registry.go:67,411` | - |
| L29 doc:2165 | upstream does the same (`43ee1ef65:internal/service/nlp/retrieval.go:183`) | HOLDS | `readableDocIDs, err := permission.ListReadableDocumentIDs(ctx, dao.DB, req.KbIDs, candidateDocIDs)` at 183 | `git show 43ee1ef65:internal/service/nlp/retrieval.go` line 183 | - |
| L29 doc:2165 | lab maximum is 55 documents per dataset (2026-12-09) | UNVERIFIABLE | lab database state; not readable from the tree, and this pass is read-only on the tree | - | - |
| L29 doc:2166-2167 | no upstream `documentReadScope` implementation today | HOLDS | only the interface assertion and its call reference the name | `git grep documentReadScope fde54cfcd -- internal` → `query_scope.go:79,92` only | - |
| L29 doc:2168 | `Shell.implicitScope` at `route.go:761`, readable list `:762`, counts `:769` | HOLDS | 761 decl, 762 `s.Store.ReadableDocumentIDs(ctx, kbIDs, nil)`, 769 `s.Store.DocumentCounts(ctx, kbIDs)` | `internal/forkquery/route/route.go:761-786` | - |
| L29 doc:2169-2170 | a swap between the two reads can widen the scope to nil | HOLDS | two separate reads; `len(readable) == valid` plus every non-valid readable returns `nil, nil` (`:773-785`); a removal/addition between 762 and 769 can make the counts match | `route.go:762-785` | - |
| L29 doc:2170-2171 | same kind as RV-1 (a)2's accepted window; D8's flip condition not hit | UNVERIFIABLE | design judgment against PLAN D8 / RV-1, not a code fact | - | - |
| L29 doc:2171 | `Recheck` does not re-check per-document readability | HOLDS | `Recheck` checks deadline, `DatasetReadable` per dataset and document existence (`id IN ... AND kb_id IN ...`), no per-document permission check | `internal/forkquery/registry.go:378-425` | - |
| L29 doc:2173 | A1 is D8's second exception (`PLAN.md:74`) | HOLDS | D8 row: "Two exceptions: **M3** and **A1's `GetSession` narrowing**". Note: `PLAN.md` and `inputs/wp17s2_access.md` are not in the `fde54cfcd` tree; read from `/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/` | `PLAN.md:74`; `inputs/wp17s2_access.md:3` (`## A1`) | - |
| L29 doc:2174-2175 | non-embed session needs session `Update` (`chat_session.go:212-218`) through CE `authorizeChatSessionOwner` (`stub.go:430-435`) | HOLDS | `ownerOperation := OperationUpdate`, embed source → `OperationRead`; `authorizeChatSessionOwner` = `checker.CheckResource(... ChatSession ..., operation)` | `internal/service/chat_session.go:212-219`; `internal/service/stub.go:430-435` | - |
| L29 doc:2176-2177 | session owner = chat's tenant id; creator every operation; other tenant members `Read` only (`database_source.go:1133-1150`) | HOLDS | `OwnerUserID: chat.TenantID`, `CreatorOperations` all five, `TenantOperations: {Read}`, `TenantRequirement: TenantMember` | `internal/permission/database_source.go:1133-1151` | - |
| L29 doc:2177-2178 | a chat owner who neither created the session nor is the tenant loses `GET`; the list still filters by `Read` | HOLDS | such a user falls to the tenant arm (`Read`), fails `Update`; `ListChatSessions` filters with `FilterResources(..., OperationRead)` | `policy.go:555-573`; `chat_session.go:176` | - |
| L29 doc:2179 | no lab code and no lab pin | HOLDS (negative; by search) | the three tests calling `GetSession(` gain no `GetSession(` or `func Test` line versus the tag | `git diff 43ee1ef65 fde54cfcd -- internal/service/chat_session_test.go internal/service/bot_completion_history_test.go` (no such `+` lines); `internal/handler/session_history_test.go` unchanged | - |

## L30

| UNIT | CLAIM | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|
| L30 doc:2266 | `PrepareChatChannelCompletion` at `chat_channel_context.go:40`, guard `:93` | HOLDS | decl 40; `forkprofile.Guard(dao.ErrForkChat)(ctx, nil, kbIDs)` at 93 | `internal/service/chat_channel_context.go:40,92-95` | - |
| L30 doc:2266-2267 | refused before it creates a channel session | HOLDS | guard 93 precedes `GetOrCreateForChannel` 97; the handler calls it (`handler/chat_session.go:250`) before the fork branch (`:281-285`); pinned by `TestChannelCompletionRefusesForkChatBeforeTheSession` (no session row) | `chat_channel_context.go:93-97`; `internal/handler/chat_session.go:244-256`; `internal/service/chat_fork_test.go:1070-1119` | - |
| L30 doc:2267 | a chat channel's user gets the apology reply (`chat_channel_rest.go:56-61`) | HOLDS | non-agent channel: any error → deferred `answer = "Sorry, I couldn't process your message right now."` (57-62; the `}()` is 62). The refusal reaches it as a non-SSE JSON body → error at `:91-102`. Observation, outside the diff: the handler answers the channel refusal with code 101 (`CodeArgumentError`, `handler/chat_session.go:252-254`), not the 102 the section's preamble states for all entries; the service error itself is code 102 | `internal/service/chat_channel_rest.go:56-62,91-102`; `internal/common/error_code.go:28-29` | doc:2261 preamble only if the lead wants the wire code per entry |
| L30 doc:2320 | test renamed `TestChannelCompletionRefusesForkChatBeforeTheSession` | HOLDS | exists; old name `TestChannelMessageRefusesForkChatBeforeTheSession` absent | `internal/service/chat_fork_test.go:1070` | - |
| L30 doc:2345-2346 | a server-mode start migrates nothing; refuses while `NeedsMigration` is true; only standalone runs the locked `migration.Migrate` (`cmd/ragflow_server.go:555-569`) | HOLDS | `requireMigration` is standalone or `--migrate` (555); any other mode returns "database migration required" when `needsMigration` (560-563); `Migrate` runs under `withMigrationLock` (`runner.go:84`). Standalone is itself refused under fork mode (`:544-546`) | `cmd/ragflow_server.go:544-569`; `internal/migration/runner.go:78-90` | - |
| L30 doc:2347 | `autoMigrateRuntimeModels` is now a DAO test helper at `internal/dao/database_test.go:684` | HOLDS | decl at 684 in a `_test.go`; every reference is in `internal/dao/*_test.go` | `internal/dao/database_test.go:683-684`; `git grep autoMigrateRuntimeModels fde54cfcd -- internal cmd` | - |

## L31-L33

No hunks in the diff.

## Counts

HOLDS 42, FALSE 0, STALE-CITE 0, HISTORY 1, UNVERIFIABLE 2 (45 rows).

Non-HOLDS rows:
- L29 doc:2062-2069, HISTORY: the old `Accessible` rule and "until rc2 `GetKBByIDAndUserID`/`GetKBByNameAndUserID`
  answered through `Accessible`" (no rev named; both getters are absent at `fde54cfcd`; the U4 deletion itself is
  verified, `a6ad1c9b93`).
- L29 doc:2165, UNVERIFIABLE: "the lab maximum is 55 documents per dataset (2026-12-09)" is lab database state.
- L29 doc:2170-2171, UNVERIFIABLE: "same kind as RV-1 (a)2's accepted window, D8's flip condition not hit" is a
  design judgment, not a code fact.

Observations (not verdicts on diff lines): `vision_sidecar/canonical_index.py:928` code comment cites
`task_handler.py:1008-1011` (now 1090-1093); the channel refusal goes out as code 101 (`handler/chat_session.go:252-254`),
while L30's unchanged preamble (doc:2261) gives code 102 for every entry (the channel user sees the apology either way).
