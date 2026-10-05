# Gate D5 guard follow-up review (forkrun.Guard and its call sites)
Reviewer: codex gpt-6.1-sol (profile: default), exit 0, tree untouched (git status identical before/after). Every finding re-verified locally.
Raw output: /tmp/ragflow-go-codex-review.out (final answer from line 6746). Patch: /tmp/ragflow-go-review.patch (git diff HEAD).

## Prior findings N1-N7
| # | Status | Evidence |
|---|---|---|
| N1 | FIXED | dataset/crud.go:368-375 guards and purges every document before the source-object loop (376-392) and RemoveBucket (402) |
| N2 | PARTLY FIXED | task/ledger order fixed: document_crud.go:338-345 before the task removal at 354. Still open: file_delete.go:64 removeFileObject deletes the blob before deleteSingleFileRecords -> RemoveDocumentKeepFile (104) reaches the guard (see G2) |
| N3 | FIXED | HoldGuard purge.go:153-187 takes every lease or none (rollback at 172); dataset, connector and admin callers purge only after. Partial engine/storage failure is recorded in L24 (go_lab_rebase_prompt.md:580) |
| N4 | FIXED | connector.go:1113-1117 guard deferred across connectorDAO.RebuildConnector (1119) |
| N5 | PARTLY FIXED | lease refusal now precedes persistence (document_dataset_update.go:137-142); a Purge error (230) still comes after parser_config was persisted (175/188), before resetDocumentForReparse (233). Retry converges (G3) |
| N6 | FIXED | go_lab_rebase_prompt.md:590-597 states the stuck STOPPING/refusal outcome and operator recovery |
| N7 | PARTLY FIXED | L24 :563-565 "takes a forkrun.Guard ... before it changes anything" still false for file-manager delete (G2) and delete-only ingestion (G4) |

## New findings
| # | Sev | File:Line | Issue | Status |
|---|---|---|---|---|
| G1 | Medium | internal/ingestion/forkrun/purge.go:180-185 (+ every caller) | A lost lease cancels only the guard's private ctx, which only Purge uses; Guard exposes no Err/Context, so callers keep deleting rows on their own ctx after the lease is lost. L24 :567-568 "no delivery starts between the purge and the row deletion" then does not hold: renewal failing for TTL-renew (4 min) cancels, the key expires ~1 min later, a delivery can take it while the caller still deletes. Needs a sustained renewal failure mid-call (Codex rated High; downgraded for the timing window). Fix: expose g.Err()/Context and check it before the row transaction, or document as a recorded deviation beside the run-side fencing one | VERIFIED (mechanism) |
| G2 | Medium | internal/service/file/file_delete.go:64 -> :104 -> document_crud.go:338 | Residual N2: file-manager delete (and folder delete) removes the source blob before RemoveDocumentKeepFile takes the guard; a busy lease fails the request with document, task and mapping kept but the source gone, so a later rerun cannot read it | VERIFIED |
| G3 | Low | internal/service/document/document_dataset_update.go:230 | Residual N5: a Purge engine/storage error returns after parser_config was persisted (175/188) and before the parser_id/pipeline_id reset (233). Retrying the request converges | VERIFIED |
| G4 | Low | internal/service/document/document_ingest.go:152-160 -> document_parse.go:151 | Delete-only ingestion sets progress=0 before clearDocumentParseResults takes the guard; a refusal (e.g. the sweep holding the lease) leaves progress=0 on a COMPLETED document | VERIFIED |
| G5 | Low | internal/ingestion/forkrun/purge.go:173-174 | Refusal message "document X is being parsed; stop the run first" is also returned when the holder is the purge sweep (fork_document.go:309) or another concurrent guard; the user is told to stop a run that does not exist (retry would succeed) | VERIFIED |
| G6 | Low | internal/ingestion/forkrun/purge.go:162-187, lease.go:78-98 | A guard spawns one renewal goroutine + ticker and one Kvrocks Renew/min per document, and acquires sequentially before anything; dataset delete / admin user delete of a large fork-profile dataset holds N leases (e.g. 10k docs -> ~167 Renew/s) | VERIFIED code; operational impact SUSPECTED |

Checked and clean: no deadlock between two overlapping guards (AcquireWithin bounded at 1 s, full rollback; worst case both refused); AfterFunc closures capture per-iteration lease (Go 1.22 semantics), normal Release cancels with Canceled so no false propagation; zero Guard (&Guard{}) Purge/Release are no-ops; no caller uses a nil guard (all return on err); every successful acquisition is followed immediately by defer Release or explicit Release on error (GuardForkDocuments engine/storage nil path, deleteConnectorDocumentChunks error paths); no err shadowing that loses an error in deleteDocumentFull, RemoveDocumentKeepFile, clearDocumentParseResults, UpdateDatasetDocument, deleteDataset, RebuildConnector, deleteUserData; renewal keeps a healthy guard alive past the TTL; meta_fields applied then wiped by the reparse purge matches the fork's order (document_api.py:308 then reset_document_for_reparse deletes metadata, document_api_service.py:172) - not a defect; no remaining doc_id metadata conditions after the Qdrant adapter dropped them.

## Pins vs L24
| Test | Pins | Does not pin |
|---|---|---|
| TestGuardTakesEveryLeaseOrNone (purge_test.go) | all-or-none, rollback of taken leases, no purge on refusal, leases kept until Release, idempotent Release | lost-lease propagation (AfterFunc) - deleting lines 180-185 keeps it green |
| TestForkRunLeaseRefusesDocumentRemovalFirst (document_test.go:4438) | both helpers keep ingestion task + document on refusal | outer file-blob deletion (G2); that callers hold the guard through row deletion (an early Release after Purge stays green) |
| TestDeleteDatasetRefusesALiveForkRunFirst (crud_delete_test.go) | source object + KB row survive refusal | hold-through-transaction lifetime |
| TestForkRunLeaseHeldForTheRunAndReleased (fork_document_test.go:395) | lease held during runDocumentTask, released and acked after | L24 :548-550 "before PrepareValidatedRun": moving the lease below PrepareValidatedRun stays green (still open from the previous review) |
Unpinned L24 claims: UpdateDatasetDocument "takes the guard before it persists any field", clearDocumentParseResults refusal under a busy lease, connector rebuild refusal. (admin path pinned by TestDeleteUserPurgesForkDocumentOutput.)
Not run: Codex's build.sh --test stopped on missing office_oxide; no mutation reproduced.

Verdict: SHIP WITH FIXES (G1 fix or record as deviation, G2 + L24 wording (N7) before Gate D5 is called closed; G3-G6 and pin gaps are follow-ups).
