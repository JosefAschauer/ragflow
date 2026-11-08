# Test adaptation report: internal/service/document + internal/service/chunk

Worktree /home/jo/rf/ragflow_go-v100 (lab/d16-v100, merge in progress). No git add, commit or stash was run. No production (non-_test.go) file is changed; md5 before and after every mutant is identical (listed below).

## Impact checked
- `codegraph callers PrepareForkReparse`: the only callers are document_reparse_test.go:698 and :725. Production reaches it through `PrepareForkReparseWith` (document_ingest.go:158) and `chunk.go:788` (a method value that CodeGraph does not list, found with grep).
- `forkGuard` is a field of type `dao.ForkGuard` (CodeGraph miss). It is set at chunk.go:132 and called at chunk.go:211, after the `CheckResource` loop at :176-181.
- The identity reads that now decide the result: document_parse.go:122 (StartParseDocuments), document_ingest.go:31/36, document_upload.go:35/142/277, file2document.go:182 (convertFiles), and `CheckResource` (RetrievalTest, ApplyDatasetParserConfig routing). `ChunkService.Parse` reads no identity while `checkDatasetAccessFunc` is stubbed.

## Files changed (tests only)
chunk: chunk_image_restore_test.go, chunk_reparse_test.go, retrieval_fork_test.go
document: document_apply_parser_config_test.go, document_dataset_update_r7_test.go, document_reparse_test.go, document_test.go, document_toc_status_test.go, document_vision_status_test.go, fork_apply_mysql_integration_test.go (integration), fork_apply_parser_config_test.go, fork_document_update_test.go, fork_reset_supersede_test.go, fork_reset_test.go, fork_snapshot_test.go, ingest_vision_toggle_test.go, lock_order_mysql_integration_test.go (integration), sync_document_test.go

How identity was moved into ctx: each call got the same identity that the removed argument carried.
- A removed "tenant-1" argument became `documentTestContextFor(ctx, "tenant-1")`. This applies to the reparse fixture's ingest/startParse/patch, every BatchUpdateDocumentStatus call (14 sites: 1 toc, 12 t.Context() and 1 ctx-form in the vision status test), Ingest, IngestDocuments, and UpdateDatasetDocument.
- A removed "user-1" argument became `documentTestContext` (user-1, tenant-1) for fork_snapshot :74, because its kb is in tenant-1. In chunk it became `permission.WithIdentity(ctx, "user-1", "user-1")`.
- convertFiles "u" became `documentTestContextFor(..., "u")`.
- `permission.WithSubject`/`Subject{tenant-1,tenant-1}` became `WithIdentity(ctx, "tenant-1", "tenant-1")`.
- At sites whose ctx already carried the identity, the extra argument was simply dropped: DeleteFiles x4, UploadEmptyDocument at document_test.go:1565, and the ApplyDatasetParserConfig calls.

Merge-introduced defect fixed: sync_document_test.go `TestSyncDocumentAutoParseRejectsMissingConnectorOwner` and `TestSyncDocumentReenqueuesParseWithConnectorOwner` were ported from v1.0.0 onto the lab's `newSyncFixture`, but they never created kb-1 and failed with "record not found" (sync_document_test.go:1310/1326). The fix adds `insertTestKB(t, "kb-1", "tenant-1", 0, 0, 0)`, which is what the sibling lab sync tests do.

## Strengthened assertions (before -> after)
- chunk/retrieval_fork_test.go:59 (ownership): `err == nil || errors.Is(ErrForkRetrieval)` -> also `!errors.Is(err, permission.ErrUnauthenticated)` and `err.Error() == "Resource not found"`.
- chunk/retrieval_fork_test.go:65 (empty question): `errors.Is(err, ErrForkRetrieval)` -> `err.Error() == "question is required"`.
- chunk/chunk_reparse_test.go:191 (admission failure): code + non-nil + not ErrNotAdmitted -> also contains "worker: crashed".
- chunk/chunk_reparse_test.go:236 (TestParseRefusalKeepsAQueuedTask): `code == CodeDataError` -> also `errors.Is(err, forkrun.ErrNotAdmitted)`.
- document/document_reparse_test.go:567 (TestForkReparseAdmissionFailureFailsClosed): also contains "worker: crashed".
- document/fork_apply_parser_config_test.go:470 (TestForkApplyChecksPermissionFirst): `err == nil || code == CodeSuccess || result != nil` -> `code == CodeNotFound && err.Error() == "Resource not found"`. The old condition passes on 401 "Authentication required", so it was vacuous under mutant (a).
- document/fork_apply_parser_config_test.go:385 (write failure): `err == nil` -> must contain "write failure".
- document/document_apply_parser_config_test.go:162 (upstream outsider apply): `err == nil || code == CodeSuccess` -> CodeNotFound + "Resource not found". Same file :173: canceled ctx `err == nil` -> `errors.Is(err, context.Canceled)`.
- document/ingest_vision_toggle_test.go:63 (refused admission): `code == CodeSuccess || err == nil` -> CodeDataError + ErrNotAdmitted + the exact text "document doc-1: fork profile: stage not admitted: vision:sparse_mode".
- document/ingest_vision_toggle_test.go:121 (request order): `code == CodeSuccess || err == nil` -> CodeExceptionError + "document location is empty". The old form was vacuous: an unauthenticated request also leaves doc-2's row untouched.
- document/document_vision_status_test.go:197 and :411: `err == nil` -> CodeServerError + per-doc error prefix "Vision availability update failed" (new nil-safe helper `docStatusError`).
- chunk/chunk_image_restore_test.go:
  - :212 (A7 stats fail): now also requires "stats down".
  - :229 (TestAddChunkWithoutImageLeavesStorageAlone): `err == nil` -> must contain "insert refused". The old form was vacuous under 401, because storage is unchanged either way.
  - :259 (TestAddChunkRestoresAfterTheRequestContextEnds): `err == nil` -> must contain "insert refused".
  - :405 (TestUpdateChunkRestoresAfterTheRequestContextEnds): `err == nil` -> must contain "update refused".
  - :362 and :390 already pinned "update refused", and :185 already pinned the case's wantError.
- These pins already asserted their own error and were left alone: the L32 document pins (ErrNotAdmitted + exact text), TestForkPatchIsRefusedByName (ErrForkDocumentPatch), the fence pins (ErrLeaseUnavailable), the r7 and document_test validation tables (exact messages), TestIngestEnableVisionRAG arg error (exact), and TestIngestWithApplyKBRefusesBeforeTheClear (ErrNoDocumentConfig).

## Mutation table (each run: `go test -count=1 -run '^<pin>$' <pkg>`, CGO off; driver /tmp/claude-1000/-home-jo-rf-ragflow-go/e63d4158-c19c-4c48-bc69-020f5d4e3a77/scratchpad/mutate.py, logs in .../scratchpad/mut/)

| Pin | Mutant | Result | Observed failure | md5 restored |
|---|---|---|---|---|
| L32 TestForkReparseRefusalLeavesTheDocumentUntouched | (a) fixture ingest ctx without identity | FAIL | document_reparse_test.go:372: Ingest = 401, Authentication required | test file a50a0308… = |
| same | (b) PrepareForkReparseWith swallows ErrNotAdmitted (document_reparse.go) | FAIL | :372: Ingest = 100, document doc-1: fork profile: stage not admitted: raptor (the clear re-admits and refuses; the pin catches the code) | 2f134743… = |
| L38 TestForkPatchIsRefusedByName | (a) patch ctx without identity | FAIL | :888: PATCH = 401, Authentication required | a50a0308… = |
| same | (b) ForkGuard(ErrForkDocumentPatch) call removed (document_dataset_update.go:252) | FAIL | :888: PATCH = 0, <nil> | 723b137c… = |
| L38 TestForkApplyChecksPermissionFirst | (a) outsider ctx -> bare t.Context() | FAIL | fork_apply_parser_config_test.go:471: outsider apply = <nil>, 401, Authentication required | b07cd4fc… = |
| same | (b) routing CheckResource removed (document_apply_parser_config.go:198-201) | FAIL | :473: transactions locked tables [[document knowledgebase fork_dataset_profile]], want [] | bb0367d2… = |
| L30 TestRetrievalTestRefusesForkProfileDatasets | (a) owner ctx without identity | FAIL | retrieval_fork_test.go:58: error Authentication required, want ErrForkRetrieval | 27bc729d… = |
| same | (b) forkGuard call removed (chunk.go:211) | FAIL | :58: error failed to get embedding model … no such table: tenant_model | 1714525e… = |

Production md5s after all mutants (`md5sum -c`): document_ingest.go, document_parse.go, document_dataset_update.go, document_apply_parser_config.go, chunk/chunk.go all OK; document_reparse.go was not in that snapshot. The driver's own before/after md5 covers it (2f134743 both times), and so does the md5 of each mutated test file in the table. No *.mutbak files are left. Final chunk run after the image-restore strengthening: `ok ragflow/internal/service/chunk 0.834s`. The integration, manual and e2e compiles are still ok.

## Commands and results
- Compile, all tiers: `GOMODCACHE=… GOPROXY=off GOFLAGS=-mod=mod GOTOOLCHAIN=local CGO_ENABLED=0 go test -tags {"",integration,manual,e2e} -count=1 -run '^$' ./internal/service/document/... ./internal/service/chunk/...` -> ok for both packages under all four tag sets.
- Run, CGO off: `go test -count=1 ./internal/service/document/ ./internal/service/chunk/` -> `ok ragflow/internal/service/document 24.940s`, `ok ragflow/internal/service/chunk 1.660s` (exit 0). Chunk re-run after gofmt: `ok 0.995s`. The first run had 2 failures (the sync tests above), which are now fixed.
- `gofmt -l` on all test files of both dirs -> clean (import order fixed in chunk_image_restore_test.go).
- The native build.sh run has not been done; it is still owed by the caller.

## Open items / risks
- UNIT: L32 mutant (b) / VERDICT: pin bites / REASON: with the batch refusal swallowed, StartParseDocuments' per-document admission (document_parse.go:446) refuses again with CodeExceptionError. The pin fails on the code only, and it cannot tell "batch refusal gone" apart from "refusal answered with the wrong code". This is the two-layer design, not a gap. / EVIDENCE: mut/L32b.log / SCOPE: none.
- `internal/service/document/fork_apply_parser_config.go` shows ` M` (worktree change) in git status. I never edited it; it came from the merge resolver.
- `ChunkService.Parse` tests stub `checkDatasetAccessFunc`, so removing identity from the chunk Parse ctx would not fail them. Identity is set there for fidelity only.
