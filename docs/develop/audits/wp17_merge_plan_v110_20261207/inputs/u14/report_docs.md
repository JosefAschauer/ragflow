# U14-D record: go_lab_rebase_prompt.md doc edits (2026-12-09, lead)

**Inputs:** `worklist_u14.md` items 1-21, `review_worklist_dispositions_r1.md` (wins), `report_cite_check.md`, the
verifier reports. **Base:** wp17 tip `3bc93af1a`. The doc blob is unchanged since `b3435a7e5` (`git diff --stat
b3435a7e5..3bc93af1a -- docs/develop/go_lab_rebase_prompt.md` is empty), so the worklist's line numbers hold for the
doc. Code cites are read at `3bc93af1a`. Code files changed after `b3435a7e5`: `cmd/fork_mode_wiring_test.go`,
`internal/common/environments.go`, `internal/forkquery/route/{api_token_user_test.go,store_mysql_integration_test.go}`,
`internal/ingestion/service/ingestion_service.go`, `internal/server/bootstrap/admin_heartbeat_test.go`,
`internal/server/config/ingestor_config.go`, `internal/service/chunk/chunk.go`, `internal/service/user_delete.go`.

## Checklist

Status: OPEN / DONE / DROPPED (reason) / UNVERIFIED (reason).

| # | Item | Source | Status |
|---|---|---|---|
| 1 | L5 body: fork outlines through the run's own replay (M9); drop the "rewritten in U14" note | worklist 1 | DONE |
| 2 | L13 adapter paragraph (per-context tokenizer language since `72032afa8`, F-Q-15); delete if dead | worklist 2 | DONE |
| 3 | L21 coverage gap: fold order not caught | worklist 3 | DONE |
| 4 | L28 F-T-2 vs the TOC stamp refusal; gap "no pin covers the region stamps of a refused body" | worklist 4 | DONE |
| 5 | L29 F1 and F2 edges after the Callers bullet | worklist 5 | DONE |
| 5b | L29 D8 second exception, A1's `GetSession` narrowing (PLAN.md:74) | disposition C2 | DONE |
| 6 | L29 stale `KnowledgebaseDAO.Accessible` present tense (`:2031`, `:2036`), `access.go` range, M3 `policy.go` range (cite check: `:2072` TOUCHED) | worklist 6, cite check | DONE |
| 7 | L108 RV-1..RV-3 status line: done in U4 (`a6ad1c9b9`) | worklist 7 | DONE |
| 8 | L7 `:336` "runs once, in `SetDocumentMetadata`" | worklist 8 | DONE |
| 9 | L41 `SeedSystemSettings` baseline-only; `migrateColumnWidths` rename (check L38 first) | worklist 9 | DONE |
| 10 | L38 D2 foreign-DB limit; runner.go ranges | worklist 10 | DONE |
| 11 | L18 migrate lock names at cut-over; `ApplyDatasetParserConfig` | worklist 11, C3/W10 | DONE |
| 11b | L30 `:2289` "only `autoMigrateRuntimeModels`" (now a test-only helper) | disposition C3/W10 | DONE |
| 12 | L23 nil-engine sentence, both branches (PLAN §8 F1 wording is U14-R's) | worklist 12, W12/C4 | DONE |
| 13 | L6 deleted stale-search test | worklist 13 | DONE |
| 14 | L34 multi-field sentence | worklist 14 | DONE |
| 15a | L108 Q-TT: two upstream tests under `forkmodetest.Off` | worklist 15 | DONE |
| 15b | L108 router comment divergence (compare the tag's comment first) | worklist 15 | DONE |
| 15c | L108 deferred-refusal (d) cite | worklist 15 | DROPPED (W1: `:544-546` is exact) |
| 15d | L108 S2-F3 external-package form not restored | worklist 15 | DONE |
| 15e | L108 U14-T pins (names from the code after `c2aabebc2`) | worklist 15 | DONE |
| 15f | L108 U14 verifier record (W3 wording for L96; "covers U12"; UNVERIFIED list incl. W6; six engine-delete sinks SUSPECTED, owner U14-V) | worklist 15, W3, W6 | DONE |
| 15g | L108 U14-C record (`b69712df5`, `3bc93af1a`) | 09u | DONE |
| 16 | PLAN §7 rows 342/345 | worklist 16 | DROPPED (W5/W9: PLAN already carries them) |
| 17 | L17 `global.go` → `backends_default.go`; L19 `docState.apply`; L60 two shorthand paths | worklist 17, W11 | DONE |
| 18 | L27 `:1860`; L30 `:2216`, `:2270` | worklist 18 | DONE |
| 19 | L39, L40, L47, L57 | worklist 19 | DONE |
| 20 | L58, L64, L71-L79 | worklist 20 | DONE |
| 21 | Row 60: L27 `:1827`, L30 `:2197`, L39 `:3073`, L57 `:3691-3742` | worklist 21 | DONE |
| B | L96 line: separator pre-existing, reach changed by upstream `df95cdb6b` (both reach changes), RC-614, not covered | U14-B, C1/W2, W3 | DONE |
| CC1 | L108 R09: `:2710-2711` corrected in U14-C; drop `:2605-2606` from the claim | cite check, 09u | DONE |
| CC2 | L108 `fork_mode_wiring_test.go:304` → `:412` | cite check | DONE |
| CC3 | L108 `ingestion_service.go:1227,1284` → `:1223,1280`; `:1149` → `:1145` | cite check | DONE |
| CC4 | L24 `:1354-1355` `ingestion_service.go:1777` → `:1773`, `:1801-1816` → `:1797-1812` | cite check | DONE |
| J | L77 locale jest pin: run, or record UNVERIFIED | worklist "Owners" | DONE |

Note on W6's count: verify_a's sink diff found nine new sink lines (`comm -13`); six of them are engine deletes
(`knowledge_compile/writer.go:1150,1967,1979,2006`, `task/knowledge_compiler_wiring.go:635`,
`task/pipeline_executor.go:967`, verify_a :51-54). The L108 record names the six.

## Evidence per item

(filled per item below)

### 1 (L5)
- `runForkDocument` replays the run's writes itself: `replayForkMetadata` at `internal/ingestion/service/fork_document.go:293`
  (WARN on failure, `:293-295`; comment `:290-291` "upstream's merge is not used for them").
- `replayForkMetadata` (`doc_state.go:344-359`): metadata lock, one read, `forkrun.ReplayMetadata`
  (`internal/ingestion/forkrun/metadata.go:147-169`, the rule per writer, a split after each write), one
  `SetDocumentMetadata`.
- `forkPipelineResult` (`fork_document.go:309-320`) sets no `Metadata`, so `docStateUpdater.apply` skips
  `mergeDocMetadata` (`doc_state.go:93`). The pin `TestForkRunOutlineReachesDocumentMetadata`
  (`fork_document_test.go:47-83`) checks `result.Metadata == nil` and the stored `_version`/`author`.

### 2 (L13)
- The vendored tokenizer language is a `ContextVar` (`vendor/rag/nlp/rag_tokenizer.py:31`, `set_language` `:65-75`).
- The vendored `TaskHandler.handle` now sets it (`vendor/rag/svr/task_executor_refactor/task_handler.py:256`), so
  "the refactored executor never sets it" is false. The sidecar runs no `TaskHandler`.
- Sidecar setters: index mode's adapter `canonical_index.set_task_language` (`canonical_index.py:867-877`, called
  `:917`, before embedding) and chunk mode's build (`canonical_bootstrap.py:686`). Artifact enrichment calls the
  adapter (`canonical_enrich.py:1007`). `SetterTests` pins exactly these two (`test_canonical_index_language.py:192-204`)
  and the vendored setter list (`VENDOR_SETTERS`, `:41-43`, `task_handler.py` included).
- **Decision: the adapter stays.** Without it a fresh index process tokenises with the `ContextVar` default, English.
  The paragraph is rewritten; "keep the adapter the sidecar's only setter" becomes "these two".
- The query setter is `Dealer._set_query_language` (`vendor/rag/nlp/search.py:935-950`).
- The vendored `task_executor.py:816, 855, 1315` cites moved (the `content_ltks` sites are now at `:908`, `:981`,
  `:1563`…). The rewrite drops those line numbers rather than re-pinning vendored lines.

### 3 (L21)
- The runner appends each range's writes in range order (`internal/ingestion/forkrun/runner.go:535`). The only runner
  pin of the writes is `TestRunnerIndexesEachRangeAndFoldsMetadata` (`runner_test.go:432`; `:462-465` counts two
  writes). Both ranges write the same outline, so a reversed append passes. The gap is stated as such.

### 8 (L7)
- `common.SplitCombinedMetadataValues` runs in `SetDocumentMetadata` (`internal/service/document/document_metadata.go:68`)
  and in the tag's `writeDocumentMetadataStore` (`:640`). Its callers are `patchDocumentMetadata` (`:763`) and
  `writeDocumentMetadataSnapshot` (`:675`), which are separate paths from `SetDocumentMetadata`.
- `doc_state.go` holds no split.
- The fork run's replay splits after each writer with its own port (`forkrun.splitCombinedValues`, `metadata.go:441`,
  called `:166`), as the fork's per-writer `update_document_metadata` calls do. The setter's split then runs on the
  replayed record. `TestReplayThenTheSettersSplit` (`metadata_test.go:204`, M14) pins the composition against the
  fork's records with the registered limits.
- So the verifier's "no path splits twice" holds per store write, but not for the fork run as a whole. The L7 text
  says which split runs where.

### 4 (L28)
- **F-T-2 no longer shows.** The vendored fork hands the TOC thread a snapshot taken before insert and the vision
  step (`vendor/rag/svr/task_executor_refactor/task_handler.py:1090-1093`, `[dict(c) for c in chunks]`). Index mode
  does the same (`canonical_index.py:930`). The vision step adds the stamp to the original dicts, which the shallow
  copies do not see.
- The gateway refuses a stamped TOC (`internal/ingestion/forkindex/toc.go:383-387`). Pins:
  `TestTOCWithTheVisionStampIsRefused` (`toc_test.go:833`) and the "the vision stamp injected" edit (`:806-808`).
- **Gap confirmed.** `TestRefusedBodiesLeaveNoTOCEvidence` (`toc_test.go:533-575`) pins that a refused body leaves
  no canonical digest and no admitted TOC id. No test checks that a refused body's region stamps stay uncommitted.

### 5, 5b, 6 (L29)
- **F1:** `permission.ListReadableDocumentIDs` is at `internal/permission/query_scope.go:76`. Upstream calls it at
  `43ee1ef65:internal/service/nlp/retrieval.go:183`. The lab maximum (55 per dataset) and the trigger come from
  `inputs/u4/review_callers_dispositions_r1.md:13,21`.
- **F2:** `Shell.implicitScope` is at `internal/forkquery/route/route.go:761`. It reads the readable list at `:762`
  and the counts at `:769`. The non-flip reasoning is in `review_callers_dispositions_r1.md:26-34`.
- **5b, A1:**
  - `ChatSessionService.GetSession` needs session `Update` for a non-embed session
    (`internal/service/chat_session.go:212-218`, then the session `Read` at `:219`).
  - The CE `authorizeChatSessionOwner` checks the session resource (`internal/service/stub.go:430-435`).
  - The session resource's owner is the chat's tenant id. Its creator holds every operation; tenant members hold
    `Read` only (`internal/permission/database_source.go:1133-1150`).
  - So a chat owner who neither created the session nor is the tenant loses `GET` of a non-embed session. This is
    upstream code and needs no lab code; the source is `inputs/wp17s2_access.md` A1.
- **6:**
  - `KnowledgebaseDAO.Accessible` is deleted (U4; L29's own Callers bullet). The opening paragraph moves to the past
    tense, and a present-tense lead names the current rule.
  - `FileOwnerUserID` is at `internal/service/file/access.go:20-37`, and its owner check at `:68-70`. The verifier's
    `:20-38` takes one line more; `:37` is the closing brace.
  - `resolveResourceForUser` (`internal/permission/policy.go:519`) after M3 `a8a27c49d`:
    - the owner arm with the M3 membership check is `:537-550`;
    - the tenant arm is `:552-573`.
  - The `:2072` cite becomes `:537-573`.

### 12 (L24 user-delete paragraph; the worklist says L23, but the text is at doc `:1386-1398`, in L24)
- In `user_delete.go` (unchanged line count in U14-C):
  - the qdrant memory refusal is `docEngine != nil && …` at `:214`;
  - the per-dataset drops sit under `if docEngine != nil` at `:233`;
  - `guardForkDocuments` refuses a missing engine or storage when there are fork targets (`:651-652`).
- The sentence states both branches.

### 15e (U14-T pins, read at `3bc93af1a`)
- `cmd/fork_mode_wiring_test.go`: `TestRunServerWiresForkModeAroundInitDB` `:292`, `TestRunServerMigratesOnEveryMigrateRun`
  `:366` (P1, P2, P5 with the one-level alias of r1 F1, P7). The shared `topLevelCalls` helper (`:62`) also serves
  `TestRunServerInstallsKnowledgeCompilePublisherAfterQueue` (`cmd/knowledge_compile_wiring_test.go:17`) for P4.
- `internal/server/bootstrap/admin_heartbeat_test.go`: `TestServerRunsStartAdminHeartbeat` `:217` (P3, with the
  handle `!= nil` condition of r1 F2).
- RV-2: `TestAPITokenUser` (`internal/forkquery/route/api_token_user_test.go:66`, SQLite) and `TestAPITokenUserMySQL`
  (`store_mysql_integration_test.go:53`, integration tier). Cells: NULL, `''`, a real user, an unknown token.
- `TestRunServerRefusesStandaloneUnderForkMode` moved to `:412` (cite check CC2).

### Agent tables
- Items 17-18 (L17-L30): `scratch_anchor_a.md`, 22 rows.
  - The lead spot-checked rows 1 and 6 at the code. `backends_default.go:73-86` is the `qdrant` case;
    `doc_state.go:83` `apply` ends at `:120`.
  - Row 15 (the OPEN apology clause) was settled by the lead. `ChatChannelRESTClient.HandleIncomingMessage`
    (`internal/service/chat_channel_rest.go:34`) turns any error of a chat (non-agent) channel into the apology reply
    (`:56-61`): an HTTP or JSON-code refusal (`:88-101`) or a stream error frame (`:131-132`).

### J (L77 locale jest pin): RUN, green
- `web/node_modules` was symlinked for the run only (`/home/jo/rf/ragflow-go-lab/web/deps-e0aeecf4/node_modules`, 09l)
  and removed afterwards. `git status` in wp17 shows only the doc change and the untracked `.codegraph/` and `.serena/`.
- `npx jest src/pages/dataset/setting/fork-profile/__tests__/locale-keys.test.ts` → EXIT 0, 74/74 passed. Log:
  `u14d_l77_jest.txt`.

### W6 `b5.log` (verify_d "not verifiable here"): checked by the lead
- `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/end/b5.log` holds the probes: every mode `--help` and the three
  compose command lines give rc=0 with usage; the negative control (`neg-api`, an unknown flag) gives rc=1 with an
  unknown-flag error; the standalone commands `--fork-abstain` and `--repair-linked-files` print usage.
- The bcheck `write-tree` is the same before and after. So the R16 claim holds; it is not in the UNVERIFIED list.

### B (L96 / RC-614)
- `parser.go:635` holds the `JoinPageContinuations` call; `page_continuations.go:155` holds `pageContinuationSeparator`.
- The PDF backend switch is at `internal/parser/parser/pdf_parser_common.go:477`. The non-DeepDOC methods return
  before the DeepDOC call (`:477-497`, DeepDOC from `:498`).
- The BASE General chunker cite and the `!customDelimiter` reach are taken from sol r1 C1 (the lead checked
  `72032afa8:general.go:259-261` at r1).

### Set B and the records (agents' tables: `scratch_anchor_b.md`, `scratch_records.md`; lead spot checks)
- The lead read these at the code:
  - `SeedSystemSettings`' only caller, `MigrateLegacy` (`database.go:827`);
  - `runner.go:84-89`, `:104-116`;
  - `ragflow_server.go:560-563`;
  - `migration.go:1494-1501`, `:1554-1556`, `:87`;
  - `database.go:737`, `:741`, `:749`;
  - the vendored `document_service.py:1023`, `:2155`, `:1999`;
  - `llm_service.py:421`;
  - `enrich_failure.go:149` (= 5);
  - `user_delete.go` `deleteExternalData` `:439`, whose non-qdrant branch is `:537-538`;
  - `admin/service.go:328`;
  - `newKeepFixture` `:40`;
  - `deletionStorage` `user_delete_test.go:79`.
- **Corrections to the worklist sources, found at the code:**
  - **R23 (L18):** the tip holds only `ragflow:migrate:`; the old `ragflow_migrate:<db>` name is the pre-merge
    build's. The clash is old binary against new binary. The claim is at PLAN.md:717.
  - **R42 (L6):** no file was deleted. Upstream `3d9a070f8` removed the test function and its fake engine from
    `document_test.go`.
  - **R41 (Q-TT):** there are three tag tests, not two. R21 was already right.
  - **R65:** the external form also needs `deletionStorage`.
  - **R38:** L38-h states the reach. A database this build baselined cannot reach the state; a foreign versioned one
    can (from the code, not run).
- **Set B OPEN rows 21, 22, 27, 29 (lead rulings):**
  - The "keep at X or later" rules stay; they still bind a re-vendor.
  - Row 21's "moving the base past" now says it was done (L105, `de13f98db`).
  - Row 22 marks `22bb64331` as the then base.
  - Row 26 (L76 "so 10 remain") is rewritten as base entries.
- **Item 21 (row 60):** "L39 `:3073`" and "L57 `:3691-3742`" are numbers from an older doc revision. At `b3435a7e5`
  those lines are in L38 and L50-L53, with no cite there. The verifier's newer reading of L39 and L57 is what set B
  applied (rows 2-3 and 8-14). Nothing more is owed.
- **Q-TT and the R21 files:** no doc change beyond the L108 record line.

## Result
- **Every checklist row is DONE or DROPPED.**
- The stale strings are gone from the doc: each SHIFT old cite, `global.go`, `admin/user_delete.go`, the
  `RC*_COMMIT` names, `policy.go:537-576`, `access.go:19-36`, `migrateNameColumnWidths` in, and the U14 "rewrites"
  notes (grep counts 0).
- `.serena/project.yml` md5 is `d6814b433ff906ebda80e2aa1a5791a7` (09t's wp17 value), unchanged.

## Commit and checks
- **The commit:** wp17 `2a8f41087` (parent `3bc93af1a`), with `docs/develop/go_lab_rebase_prompt.md` the only
  file. `git diff --stat 3bc93af1a..2a8f41087 -- . ':!docs'` is empty.
- **The cite-check rerun at `2a8f41087`** (`cite_check_{scoped,all,leftovers}_2a8f41087.md`): scoped SAME 63; all
  SAME 88; no SHIFT and no TOUCHED. Two UNRESOLVED rows remain, both audit files outside the tree.
- **The rerun found one set-B row the lead had missed:** L57 `crud.go:64, :869` (row 9). It is now applied:
  `DatasetService.ForkSettingsMode`, `fork_routes.go:41`; callers `crud.go:1134`, `handler/dataset.go:286`,
  `fork_models.go:22`.
- **The BASE cite in L96 is pinned** as `72032afa8:…general_pdf_continuation.go:19`.
- **Leftovers:** `PLAN.md:N` cites and the `:100` JSON code. None is in a code file.

## Follow-up commit `c4374933e` (parent `2a8f41087`)
- **Item 11b was marked DONE above by mistake.** The bulk status change set it, but the edit was missing. It is now
  applied.
  - The old L30 text said a server-mode start migrates "only `autoMigrateRuntimeModels`".
  - At the tip, `autoMigrateRuntimeModels` is a DAO test helper (`internal/dao/database_test.go:684`).
  - A server mode refuses while `NeedsMigration` is true. Only standalone runs the locked `migration.Migrate`
    (`cmd/ragflow_server.go:555-569`).
- **L41 is corrected the same way.** "Every server mode refuses" was imprecise, because standalone migrates. Even so,
  no unlocked tail runs `SeedSystemSettings`.
- **The sol review was told** to cover `3bc93af1a..c4374933e`.

## Sol r1 (2026-12-09)
- **Review and dispositions:** `../../review_u14d_sol_r1.md` and `../../review_u14d_sol_r1_dispositions.md`.
- **Fixes:** wp17 `1e460aeab` and `c7ad78c3c`. The final U14-D tip is **`c7ad78c3c`**.
- **Owed by U14-R:** RC-617 (the L30 versioned-database column gap) and the #9 register line (an outer-transaction
  `DeleteTx` test).

## Final
- **U14-D is six commits on `wp17/merge-v110`,** not squashed, because the records cite the SHAs: `2a8f41087`,
  `c4374933e`, `1e460aeab`, `c7ad78c3c`, `0e2a67c02`. The worklist's "one commit" does not hold.
- **Final U14-D tip: `0e2a67c02`.** The non-docs diff from `3bc93af1a` is empty.
- **The L108 record says "this commit";** read it as this U14-D series.
