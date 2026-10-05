# Gate D5 follow-up review (fixes for review_gate_d5_diff.md 1-10)
Reviewer: codex gpt-6.1-sol (profile: default), exit 0, tree untouched; every finding re-verified locally.
Raw codex output: /tmp/ragflow-go-codex-review.out (final answer from line 7316). Patch: /tmp/ragflow-go-review.patch.

## Prior findings
| # | Status | Evidence |
|---|---|---|
| 1 | FIXED | fork_document.go:314-321 re-reads forkPurgeCandidates(held, db, docID) under the lease; pinned by TestForkPurgeSweepRechecksUnderTheLease |
| 2 | PARTLY FIXED | every hook now goes through PurgeUnderLease, but the lease covers only the purge (purge.go:130-139); see N1-N4 |
| 3 | FIXED | dataset/crud.go:711 {"id": docIDs}; no caller passes doc_id to DeleteMetadata/SearchMetadata (metadata.go:113-115,145; document_metadata.go:131; elasticsearch/metadata.go:459; user_delete.go:387; purge.go:69) |
| 4 | FIXED | fork_document.go:322-325 ApplyDocCounts before PurgeDocument; ApplyDocCounts (document_crud.go:164) is idempotent |
| 5 | RECORDED-DEVIATION, wording inaccurate | see N6 |
| 6 | FIXED | ingestion_service.go:555-566 busy -> releaseTask + renewDuplicateHandle; other error -> releaseTask + nack |
| 7 | FIXED (compensation) + RECORDED-DEVIATION (fencing) | sidecar.go:102-108; lease.go:90-97 cancel at ttl-renewEvery; recording accurate |
| 8 | FIXED | user_delete.go:232 + 400-436 purge under lease before objects/rows; inventory rows removed at 734-739 |
| 9 | FIXED for deleteDocumentFull (document_crud.go:282 before 287); same shape remains in RemoveDocumentKeepFile (N2) |
| 10 | PARTLY FIXED | see Tests section |

## New findings
| # | Sev | File:Line | Issue | Status |
|---|---|---|---|---|
| N1 | Medium | internal/service/dataset/crud.go:363-399 | Source objects (377) and the bucket (389) are removed before the per-document purge loop (397); a busy lease then fails the delete with rows left and sources gone. Contradicts L24 "fails before it removes anything". Retry after stop converges | VERIFIED |
| N2 | Medium | internal/service/document/document_crud.go:331-346 | RemoveDocumentKeepFile removes the (terminal) ingestion task before PurgeIfForkProfile; a refusal (sweep holding the lease) or any purge error leaves a ledger the sweep can never select (needs the ingestion_task row); file blob already removed by deleteSingleFile (file_delete.go:64); convertFiles (file2document.go:191) only logs. A RUNNING task is NOT deleted: dao/ingestion.go:142-150 refuses it | VERIFIED |
| N3 | Medium | user_delete.go:425-434, connector.go:1254-1261, dataset/crud.go:396-400 | Sequential purge aborts on a later busy document after earlier documents were purged; those keep COMPLETED status and counts with no index/ledger until a retry | VERIFIED |
| N4 | Medium | purge.go:138 + connector.go:1113-1117, dao/connector.go:335-352 | Lease released after the purge; connector rebuild then deletes ledger (task) and document rows with no status guard, so a SCHEDULED delivery that takes the lease in that gap writes output for a deleted document that the sweep cannot select. deleteDocumentFull is safe here (Remove refuses RUNNING) | VERIFIED code path; timing window |
| N5 | Low | document_parse.go:438 + document_dataset_update.go:176 | resetDocumentForReparse's new purge (and its lease refusal) runs after parser_config was already persisted; a failure leaves new parser_config with the old parser_id | VERIFIED (transient race with sweep or purge error) |
| N6 | Low | docs/develop/go_lab_rebase_prompt.md (L24 deviation 1) | "stays RUNNING ... until a user stops, reruns or deletes": stop -> STOPPING with no worker (ingestion_task_service.go:339), rerun refused for RUNNING/STOPPING (document_parse.go:123,145), delete purges then fails at Remove (dao/ingestion.go:142 refuses RUNNING/STOPPING). The document is stuck, not recoverable by the user | VERIFIED |
| N7 | Low | L24 purge-side paragraph | "the caller's delete or rerun fails before it removes anything" is false for dataset delete (N1), RemoveDocumentKeepFile (N2), batch callers (N3), parser reset (N5) | VERIFIED |

## Tests
- Pinned as claimed: TestForkRunLeaseDispositions (busy vs error), TestLostForkLeaseLeavesTheTaskForRedelivery, TestIndexSkipsCompensationAfterALostLease / TestIndexCompensatesACancelledAttempt, TestPurgeUnderLeaseRefusesWhileARunHoldsIt, TestForkPurgeSweepRechecksUnderTheLease, TestForkPurgeZeroesCountsBeforeTheLedgerGoes.
- Gaps: nothing pins lease-before-PrepareValidatedRun or release via handleAndExecute's defer; TestForkPurgeSweepPurgesFailedAndStoppedRuns claims the KB delta but asserts only document counts; no test for N1-N5.
- Not run: codex's build.sh --test stopped on missing office_oxide; mutation claims unconfirmed.

Verdict: SHIP WITH FIXES (N1-N4 before Gate D5 is called closed; N6/N7 are L24 wording).
