# Review U14-D / U14-C / cite-check, round 1

Reviewer: codex gpt-6.2-sol (profile: default). Raw output: /tmp/claude-1000/s/375885480386/scratchpad/codex_u14d.out (exit 0, tree left clean).
Scope: U14-D 3bc93af1a..c4374933e (scope widened by the lead mid-run; the first Codex run on ..2a8f41087 was stopped and restarted), U14-C c2aabebc2..3bc93af1a, inputs/u14/cite_check.py and its outputs.
Every finding below was re-read at the code by the Claude reviewer. Doc line numbers are at c4374933e.

## Impact checked
CodeGraph was initialized at the worktree. Codex used `codegraph explore`/`callers` and Serena for method values. The reviewer re-checked these:
- removeChunkImage: callers UpdateChunk (chunk.go:1752) and restoreChunkImage (:2700). restoreChunkImage is called from AddChunk (:2224) and UpdateChunk (:1641). Both take acquireChunkEditLock (:1475-1478, :2145-2148).
- UserDeletionService.DeleteTx: CE caller admin Service.DeleteUser (internal/admin/service.go:302, call at :328, passes dao.DB). Test callers include user_delete_postcommit_test.go:60 (outer tx).
- GetDeepDocInferenceConcurrency/CPUCores: called only at register_cgo.go:92/96 with arguments.Deepdoc*. No CE kingpin flag sets them (cmd/ragflow_server.go:70-101; registerEEFlags in the !ee stub is a no-op).
- autoMigrateRuntimeModels: test-only (internal/dao/database_test.go:684). migration.Migrate/NeedsMigration: runServer only (cmd/ragflow_server.go:550-569).
- GetSession/authorizeChatSessionOwner/chatSessionResource, implicitScope, the six DeleteChunks sinks: the cites resolve (see Verified clean).

## Findings
| # | Unit | Severity | File:Line | Issue | Fix scope | Status |
|---|---|---|---|---|---|---|
| 1 | cite-check | Medium | cite_check.py:150-165 (resolve), :202-215 (mapping) | A basename can bind to the wrong file "by context", and the mapping never checks the line against the file's length, so the wrong binding is reported SAME or skipped silently. L21 doc 1259 `runner.go:535` (meaning forkrun/runner.go, 1179 lines) resolves to internal/migration/runner.go (154 lines). That file did not change after the merge, so the row is dropped as "file unchanged". | Add a bounds check (line > wc -l at base or tip → its own status). Report every multi-hit basename as AMBIG unless the context path also passes the bounds check. | VERIFIED |
| 2 | U14-D | Low | go_lab_rebase_prompt.md:1376 (L24) | `finalizeStoppingTask` is cited as `:1797-1812`, but ingestion_service.go has 1811 lines and the function is 1797-1811. The script reports it SAME (the same bounds gap as #1). | The cite only. | VERIFIED |
| 3 | U14-D | Medium (pre-existing text on a changed line) | go_lab_rebase_prompt.md:2336-2337 (L30) | "`ragflow_server --migrate` adds it" is true only for a fresh database. On a versioned database, Migrate skips the baseline (runner.go:104-116). The dataModels AutoMigrate runs only there (database.go:759-763). MigrateForkSteps (dao/fork_steps.go:19-31) adds no knowledgebase column, and no numbered step is registered except v000001. The same paragraph's "a deploy that adds a fork column runs one --migrate" inherits this. | L30 wording (fresh DB only). Whether the lab DB lacks the column is a register question, not a fix in this doc. | VERIFIED |
| 4 | U14-D | Low | go_lab_rebase_prompt.md:488-491 (L13) | "The sidecar runs no `TaskHandler`" is false as written: canonical_index.py:926, canonical_enrich.py:1011 and canonical_vg.py:470 instantiate it. Only `handle` is not run. The adapter's callers list index (:917) and enrich (:1007) but omits visual-graph (canonical_vg.py:464). | L13 wording: "runs no `TaskHandler.handle`", plus the vg caller. | VERIFIED |
| 5 | U14-D | Low | go_lab_rebase_prompt.md:3155 (L38-h) | "every server mode refuses" contradicts c4374933e's own correction for L30/L41: standalone does not refuse on NeedsMigration. It runs Migrate and continues (cmd/ragflow_server.go:554-569). | L38-h wording, aligned with L41. | VERIFIED |
| 6 | U14-D | Low | go_lab_rebase_prompt.md:2815-2818 (L34) | The precedence statement leaves out the earlier returns. An explicit null name returns first (document_dataset_update.go:615-617). Immutable-field and name errors (:624-637), and "not supported yet" for visual/presentation (:647-648), also come before the registry check. So "alone, it answers unknown builtin parser_id" holds only for a non-visual, non-presentation document with no other error. | L34 sentence. | VERIFIED (Codex said Medium; downgraded: the same paragraph already cites "not supported yet") |
| 7 | cite-check | Low | cite_check.py:36-42 | DEFAULT_SECTIONS lacks L24. U14-D edited L24 (the record's "add it to the edit list"), so the scoped rerun that report_cite_check.md asks U14-V to run (step 4) does not cover it. | Section list, or U14-V uses `--sections all`. | VERIFIED |
| 8 | cite-check | Low | cite_check.py:192 | `changed` is MERGE..tip, but the mapping base is the blame revision. A cite written before the merge, in a file the merge itself changed, is skipped as "file unchanged since merge". A probe with the filter removed shows two such rows: L13 doc 517 `service_conf.yaml:51-53` (prose: "the running fork's", so not this tree's file) and L57 doc 3938 `crud.go:66` (a historical "is removed" reference). Neither is stale in effect, so the class is real with no current miss. | Filter on base..tip (or drop the filter: hunks() already returns empty). | VERIFIED |
| 9 | U14-C | Low (pre-existing test) | internal/service/user_delete.go:149-152 vs internal/service/user_delete_postcommit_test.go:53-60 | The corrected comment says an outer transaction handle is not supported. TestDeleteUserTxDefersExternalCleanupUntilCommit still calls DeleteTx inside an outer tx and pins the rolled-back snapshot. The comment is true for the code, so the test now protects a usage the contract disowns. | The test (narrow it to dao.DB or delete it), or a bug-register line. Not this comment. | VERIFIED |

Killed or downgraded Codex items:
- L5 "reads the stored record once" (Codex Low). The replay reads once (doc_state.go:348-357, and the code's own comment at :340-341 says so). The setter's existence probe is the write path's own detail. Not a defect.
- L5 "Body rewritten in U14" and R09 still citing `:2605-2606` (Codex Low). Worklist item 1 asked to remove the stale "is rewritten in U14" note, which is gone; a dated record note replaced it. C6/W14 asked to drop `:2605-2606` from the defect claim, and R09 now cites it only as true of the store's own modes (doc 5055-5056). Intent met.
- `crud.go:64, :869` mixed form (Codex Low). The leftovers output surfaces it and report_cite_check.md records it, so it is not hidden.

## Verified clean
- U14-C is comment-only: every +/- line in c2aabebc2..3bc93af1a is a `//` line (filter check). Codex counted 18 lines in and 26 out, with no directives changed.
- U14-C comments are true for CE code:
  - No --deepdoc-inference-*, --ingestor-concurrent-workers or --ingestor-page-concurrency flag is registered (cmd/ragflow_server.go:70-101).
  - The `> 0` guard (ingestor_config.go:232) and the unchecked CPU-cores value (:265-267) match their comments.
  - The removed ingestion_service.go paragraph is duplicated verbatim at :721-724.
  - removeChunkImage locks bucket/objectKey (chunk.go:2723), and its callers hold the edit lock.
  - DeleteTx: preStage does the external work, then RetryLockConflicts wraps only the row tx (user_delete.go:163-180).
- UNVERIFIABLE from this checkout: whether the ee parser registers the deepdoc flags, and the comment's kept sentence "the version cleanup uses it" (removeChunkImage has no CE version-cleanup caller).
- U14-D cites re-read and true:
  - W12 nil-engine (user_delete.go:214, :233, :651-653).
  - C2 GetSession (chat_session.go:212-218, stub.go:430-435, database_source.go:1133-1150).
  - F2 implicitScope (route.go:761, :762, :769).
  - The six SUSPECTED sinks: writer.go:1150, 1967, 1979, 2006, knowledge_compiler_wiring.go:635 and pipeline_executor.go:967 are all DeleteChunks calls.
  - L13 task_handler.py:256.
  - c4374933e L30/L41: cmd/ragflow_server.go:555-569; autoMigrateRuntimeModels at database_test.go:684, test-only.
- The W6 UNVERIFIED list and the six SUSPECTED sinks are present with owners. The C3/W10 L30 item is now applied (c4374933e).
- Codex reproduced all six saved cite-check outputs byte-for-byte.

## Tests touched
None in this scope. U14-D is docs only. U14-C is comments only; the lead re-ran the chunk tier and `build --go` (report_comments.md).

## Verdict
APPROVE WITH CHANGES (Codex: REVISE).
- U14-D: fix #2-#6. These are wording and cite fixes in go_lab_rebase_prompt.md only. #3 is pre-existing text and may also need a register entry.
- cite-check: fix #1 before U14-V uses the script as a gate. #7 and #8 are cheap to fold in.
- U14-C: approve. #9 is a follow-up on a pre-existing test.
