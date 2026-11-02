# S6 diff review r1 — feat/lab-enrichment b31b0827c..64c721d6a

Reviewer: codex gpt-6-astra (profile: default); every finding re-verified in-model against the code. Codex left the tree clean (`git status --short`: only untracked .codegraph/ .serena/). Codex raw output: /tmp/claude-1000/-home-jo-rf-ragflow-go/08a90ed4-dc97-4d06-a697-32c3249e3877/scratchpad/codex_s6_diff_r1.out

## Impact checked
| Symbol | Tool | Callers / writers / readers |
|---|---|---|
| forkPatchEffects.WriteParserConfig / TriggerEnrichmentBackfill | CodeGraph (codex) + source | UpdateForkDocument -> DocumentPlan.Execute (document.go:379) via DocumentEffects; golden docRecorder (golden_test.go:406) is the other implementer. Trigger is now a no-op (fork_document_update.go:472). Serena was not run (codex sandbox; no Serena here); grep for literal TriggerEnrichmentBackfill found only these sites. |
| UpdateDocumentConfig (all writers of fork_document_config) | codegraph callers | WriteParserConfig (marks), applyForkKB :492 (re-parse flow, enqueue follows), applyForkVisionToggle :585 (enable_vision_rag, not an enrichment key), propagateForkVisionSettings :532 (unparsed docs; W-b marks all docs anyway). No unmarked writer of the three keys on a parsed doc. |
| EnrichmentKeysChanged | source | W-a, W-b, port EnrichmentBackfill. Same pyEqual as VisionKeysChanged (dataset.go:194), so a change of only enrichment keys always yields change != nil and reaches applyInTx (fork_routes.go:506-513). ApplyConfigWrite deep-copies (copyObject -> deepCopy), so stored vs next is a real comparison. |
| MarkEnrichmentDue | source + GORM mysql v1.5.2 mysql.go:204-237 | Writers W-a, W-b only. AssignmentColumns' `excluded.` values render as VALUES(col) under ON DUPLICATE KEY UPDATE; constant assignments as bound vars. task has only the PK as unique key (entity/task.go:22-37). task_type "artifact_enrichment_backfill" = 28 chars <= size 32. |
| DueMarkers | source | Marker goroutine only. NOT EXISTS on ingestion_task with IN over []string (common.ActiveTaskStatuses), same join shape already live in forkPurgeCandidates. |
| ResolveMarker / dropMarker / Queue / Create(+RearmSupersededOrDone) / rearmRow | codegraph (codex) + source | Option passed only by Queue (enrichment.go ~805); parse createEnrichmentRow passes none (P6/P61a unchanged). Every marker write guarded by chunk_ids = revision (enrichment_marker.go:161,175). |
| task-table readers (marker reach) | grep for entity.Task / FROM task, plus `\.GetByDocID\b|\.GetAllTasks\b` without the paren for method values | Ledger (task_type=''), forkPurgeCandidates (t.task_type=''), supersede/row sweep (artifact_enrichment), PurgeDocument IN list; doc_id deletes take it; TaskDAO.GetByDocID/GetAllTasks have no non-test call or method-value site (the one hit, ingestion_task_service.go:186, is ingestionTaskDAO.GetAllTasks, another table); labdata selectActiveTasks reads production MySQL. Matches design §0. |
| startForkEnrichmentMarkers / sweepForkEnrichmentMarkers / enrichmentMarkerCursor / forkSweepInterval / forkSweepWg | source | Started once in Ingestor.start (ingestion_service.go:268); cursor touched only by that goroutine; Stop waits forkSweepWg after e.cancel (:1396). forkSweepInterval written only by the M25 test before start, restored in Cleanup after Wait. |
| Removed EnrichmentBackfills / EnrichmentBackfiller / ErrEnrichmentBackfillNotConfigured / startForkEnrichmentBackfill | grep (literals) | No remaining reference outside audits; fork_sidecar config still consumed by newForkRunner. |
| bounded_adjudicator / BundleProxy / EnrichRun.install | source vs vendor artifact_enrichment.py:1047-1092, 1173-1185 | Vendored _adjudicate_candidate uses only bundle.async_chat; ERROR_PREFIX reply -> ("error", None); except Exception -> error. Loop is sequential. |

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium (breaks the stated L19 'three failed attempts' invariant; mitigated today: the lab runs one ingestor, compose.go-app.yml:106) | internal/ingestion/forkrun/enrichment_marker.go:153,158-160 | The attempt count is the snapshot DueMarkers read before the lease; the retry update writes `m.Attempts+1` guarded only by the revision (which a retry never changes), so two ingestors resolving the same marker overwrite each other's count (1,1,2,2 -> exhausted on the 5th failure; a late snapshot can also lower 2 to 1). | Re-read the marker under the lease (`id = ? AND chunk_ids = ?`, take its retry_count; gone/changed -> MarkerChanged) or write `retry_count = retry_count + 1` and decide exhaustion from the stored value. Add a stale-snapshot pin. | VERIFIED (code read; codex reproduced the SQL sequence in SQLite). S6 regression (new code). |
| 2 | Low (pin gap) | internal/ingestion/forkrun/enrichment_marker_test.go:282-300 | M13 re-reads the marker (dueMarker) before every attempt, so it cannot catch #1; the "three failed attempts delete it" claim in the rebase prompt (L19) holds only for one resolver. | Pin with a retained EnrichmentMarker reused across two attempts; or qualify the doc line. | VERIFIED. S6. |

No High finding.

## Verified clean
- MySQL: upsert renders `INSERT ... ON DUPLICATE KEY UPDATE chunk_ids=VALUES(chunk_ids),update_time=VALUES(update_time),update_date=VALUES(update_date),retry_count=?,progress_msg=?` (gorm.io/driver/mysql v1.5.2 mysql.go:231-237); no raw `excluded.` reaches MySQL. VALUES() is deprecated-with-warning on MySQL 8.0.20+, not an error. DueMarkers: id > ? / ORDER BY id over lowercase hex is collation-safe; correlated `task.doc_id` reference valid. Not executed against MySQL (no DryRun probe run): stated gap, as design §6.
- Revision guard on every marker-pass write (retry update and every delete); W-a/W-b markers in the config transaction (UpdateDocumentConfig tx; applyInTx inside UpdateConfig tx, refusal rolls back); W-b fires only on EnrichmentKeysChanged.
- Re-arm limited to option + progress 1 or -1/superseded; parse path unchanged; live row -> BackfillCurrent -> marker cleared; failed rows untouched (M20a).
- Outcome table rows all present in ResolveMarker/Queue (lease, waiting, nothing parsed incl. doc gone / empty generation, disabled, current, queued incl. publish failure, refused, retried/exhausted, shutdown/lease lost = no attempt).
- Concurrency: marker goroutine separate from purge/row sweep (M25 pin bites: blocked plan, purger count >= 3); shutdown joins via forkSweepWg after cancel; a plan cancelled by shutdown maps to MarkerLeft.
- Sidecar: proxy matches the vendored lane; error_prefix wired from rag.llm.chat_model.ERROR_PREFIX at install. SE (raise vs reply) and SF (shared proxy) equivalence claims hold for the sequential vendored loop (except Exception at the end of the try; stats.stopped short-circuits before any second blocked call).
- Leases: the row sweep takes HoldRunLease per document (fork_enrichment.go:212) and so serialises with ResolveMarker; a stale in-flight wake-up for a re-armed row reads Published=false at the claim (enrichment.go:422) and does not run; requeue's `from` predicate cannot resurrect a -1 superseded row (progress >= 0). The concurrent publish class predates S6 (API-mode Queue under the same lease) and is closed by the lease either way.
- Removed API backfill: no dangling code references; no orphaned config key.
- Docs: named pins in the rebase prompt all exist; design §0 reader table matches the code.

## Tests touched
Not run by this reviewer (read-only). Implementer-reported: Go 43 ok via docker/go-lab-test.sh; sidecar host 86, lab 73/13/22, vendor verify true. Codex ran six focused sidecar wrapper tests (pass); host suite load failed in its sandbox (no temp dir).

## Verdict
SHIP WITH FIXES (finding 1 + its pin are small; or ship with #1 recorded as a single-ingestor assumption, since the lab runs one ingestor).
