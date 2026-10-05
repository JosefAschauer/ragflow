# Gate D5 diff review — FINAL
Reviewer: codex gpt-6.1-sol (profile: default), exit 0; every finding re-verified locally + own parallel pass.
Raw codex output: /tmp/ragflow-go-codex-review.out (final answer from line 7143).

| # | Sev | File:Line | Issue | Status |
|---|---|---|---|---|
| 1 | High | internal/ingestion/service/fork_document.go:268-318 | Sweep purges stale candidates; no re-check of task status / ledger under the lease -> purges+zeroes a rerun that COMPLETED between SELECT and lease | VERIFIED (codex+own) |
| 2 | High | internal/ingestion/forkrun/purge.go:106-123 + all hooks | Upstream purge hooks run without forkrun_<doc> lease; resetDocumentForReparse and connector rebuild have no RUNNING guard, deleteDocumentFull/RemoveDocumentKeepFile delete a RUNNING ingestion task first; the in-flight run keeps writing, its ledger is gone, sweep and next pre-purge (runner.go:128-135, ledger-conditional) never see the residue. Invalidates L24's "no barrier needed" argument | VERIFIED |
| 3 | High | internal/service/dataset/crud.go:711 | deleteDatasetEngineData now fails on DeleteMetadata {"doc_id": ...}: Infinity (conf/doc_meta_infinity_mapping.json: id,kb_id,meta_fields) and SereneDB metadata tables have no doc_id column -> every non-fork dataset delete on those engines aborts after the bucket was removed; retry repeats. Use {"id": docIDs} (as user_delete.go:383, purge.go:68) | VERIFIED code-level (not run) |
| 4 | Medium | internal/ingestion/service/fork_document.go:315-318 + purge.go:73-78 | Ledger deleted (purge txn) before ApplyDocCounts; count failure (e.g. shutdown cancels held ctx) leaves stale doc/KB counts forever since sweep keys on ledger | VERIFIED |
| 5 | Medium | fork_document.go:280-287 | N2/C3 RUNNING-orphan reaping not implemented; MaxDeliver 16 (~13 min backoff budget) exhaustion leaves fork task RUNNING + partial index forever; deviation not recorded in L24 | VERIFIED |
| 6 | Medium | fork_document.go:221-238 | Lease *errors* (profile read error, no Kvrocks, SETNX error) handled as contention -> renewDuplicateHandle; task never fails, burns MaxDeliver; for non-fork datasets a profile-read DB error now defers the run (behaviour change) | VERIFIED |
| 7 | Medium | forkrun/lease.go:38-77, forkrun/sidecar.go:102 | No Owned() fencing (plan K1/C5): definitive loss (Renew Lua 0) treated like transient error, cancel only after ttl-renewEvery; Gateway.Compensate after lease loss not ownership-checked -> can delete a replacement run's identical point ids after a >TTL stall | VERIFIED code path; scenario needs >5 min stall |
| 8 | Medium | internal/admin/user_delete.go:688-693 | Admin user delete drops fork_object_inventory rows but never removes the inventoried objects for the user's documents in datasets it keeps (collaborator uploads) -> objects orphaned with their record erased (plan N9) | VERIFIED |
| 9 | Low | internal/service/document/document_crud.go:279-296 | deleteDocumentFull removes ingestion_task before fork purge; failed purge leaves ledger the sweep can never select (needs FAILED/STOPPED ingestion_task); retry only by repeating delete | VERIFIED |
| 10 | Low | fork_document_test.go | No test drives handleAndExecute through lease (order vs PrepareValidatedRun, renew on contention, release on return); no sweep-race or count-failure test | VERIFIED |

Verified clean: post-switch block removal equivalent; owner tokens unique + CAS release/renew; lease-lost cause reaches runTask via perTaskCtx; LeaseLost checked before Canceled; ES/Infinity/Qdrant DeleteChunks tolerate missing stores; MinIO Remove tolerates NoSuchBucket; ledger written before any object/index write; STOPPED-after-apply (delta -N) and FAILED-before-apply (delta 0) count math; sweep joins on shutdown.
Note: docs/develop/audits/go_applier_20261003/d6-first-live-run.md became modified at 13:42 during the review (not by this reviewer; codex ran -s read-only).
Verdict: DO NOT SHIP (fix 1-3 first; 4-8 before Gate D5 is called closed).
