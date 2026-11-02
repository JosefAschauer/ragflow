# S6 design review r2 (final round, cap reached): s6_backfill_marker_design.md draft r2 @ 0e04c57a1

Reviewer: codex gpt-6-astra (profile: default). I re-checked every finding in-model; N2-N4 are my additions. Raw Codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/08a90ed4-dc97-4d06-a697-32c3249e3877/scratchpad/codex_s6_r2.out. The tree is unchanged after Codex (only .codegraph/ and .serena/ are untracked).

## Impact checked
- Codex used the CodeGraph CLI (explore/callers) for EnrichmentRows.Create, supersede, SweepCandidates, sweepEligible, parseOutcome, PublishUnpublished, Claim and bounded_adjudicator to _adjudicate_candidate. This round Serena find_referencing_symbols did run: its first two calls failed and the retries completed (log lines 5225-5308). It confirmed that GetByDocID and GetAllTasks have only test callers.
- In-model, `codegraph callers` on EnrichmentRows.Create found two non-test callers: Queue (enrichment.go:734) and the parse path's createEnrichmentRow (service/fork_enrichment.go:33). This means a Create semantics change reaches the parse path too.
- ingestion_task.document_id has a unique index (entity/ingestion_task.go:22), so there is one row per document. The active statuses are CREATED, SCHEDULED, RUNNING and STOPPING (common/constants.go:42).

## R1 closure
| r1 | Closed? | Evidence |
|---|---|---|
| F1 | Yes | The IN list is not widened (design :57, :70). M14b covers the window between the config read and the purge. |
| F2 | **No: the fix over-reaches** (R2-1 below) | design :153 re-arms every terminal row. |
| F3 | Yes | The per-call proxy with a `blocked` flag returns ERROR_PREFIX. The vendored code uses only `bundle.async_chat` (artifact_enrichment.py:1078). ERROR_PREFIX = "**ERROR**" (chat_model.py:68), and the real-call path already imports it. Go reads the wrapper's stats.errors (canonical_enrich.py:457), which is now 0, so the row is classified LaneCapped. The lane loop still raises ResidualVlmLaneError because of the wrapper's pre-check errors, as before. |
| F4/F5 | Yes | The revision token in chunk_ids guards every pass write, and the upsert sets the fields explicitly. No other reader of chunk_ids collides: the sweep LIKE patterns are filtered by task_type, and DecodeEnrichmentVerdict checks the type. |
| F6 | Yes | Non-terminal parses are excluded and the cursor is kept across passes (id order). |
| F7 | Yes, but the prose is stale (N4) | The marker pass now has its own goroutine, sharing forkSweepWg; forkRunner is a sync.Once. |
| F8 | Recorded as residual | §6. |
| F9/F10 | Yes | Table rows at :136 and :139. |
| F11 | Yes | Batches of 100. Not verified on MySQL. |

## New findings
| # | Sev | File:Line | Issue | Fix | Status | Class |
|---|---|---|---|---|---|---|
| R2-1 | High | design :153-157; enrichment.go:158-163; enrichment_test.go P6 (:120-143), P61a TestEnrichmentCapRaiseCannotLoop (:459) | The §3a re-arm fires on any terminal row with stored != expected. Every failed row qualifies, because a failure never stamps the version: -1 capped, exhausted, refused, retryable and abandoned. Failures: (a) a marker whose effective expected version is unchanged re-runs the row at the same cap and spends paid VLM calls. This happens with W-b, which marks every document of the dataset, and with a marker that outlives a reparse whose own row failed. (b) Exhausted and refused rows restart with retry 0. (c) Because Create is shared, the parse path loses the "plain create is a no-op" contract. The S4 pins P6 (existing rows at 1 and -1 untouched) and P61a fail once the change is in. | Make re-arm an explicit backfill-only option (a Queue/marker-pass parameter, so the parse path keeps P6/P61a). Restrict it to the A->B->A shapes: progress 1, or -1 with cause superseded (and abandoned of the same generation if wanted). Never re-arm capped, exhausted, refused or retryable rows, because their own rules own them. Amend P6/P61a in the text. Add pins for capped, exhausted, refused and a repeated marker. | VERIFIED | S6 regression |
| R2-2 | Low | design :213 (C1d) vs §4 :176-177; artifact_enrichment.py:1071-1074 | C1d says the later candidate is asked. But an existing crop that cannot be read returns "error" before async_chat, the wrapper counts it and stops (stop-on-error), so the later candidate gets no call. The pin as written cannot pass against correct code. | C1d expected: calls 0, errors 1, later candidate not called, lane: error. Keep calls == 1 for C1a-c. | VERIFIED | S6 (pin spec) |
| N2 | Low | design :206 (M19) | M19 expects "B row superseded", but in that shape B completed (progress 1, stored = B), and supersede only touches progress < 1 rows (enrichment.go:189). | M19 expected: A row re-armed, B row stays 1. M20, where B may still be live: B superseded. | VERIFIED | S6 (pin spec) |
| N3 | Low | design :124-125 | "a document without a task is selected" needs an outer join (LEFT JOIN with `it.id IS NULL OR status NOT IN active`, or NOT EXISTS). The selection also must not inner-join `document`. Otherwise a marker of a deleted document whose delete path skipped DeleteByDocIDs is never selected, and M22 ("document deleted -> deleted") cannot bite. Multiple rows per document are impossible (unique index). | State the predicate, NOT EXISTS (active ingestion_task for the doc), with no join to document, and have M22 delete the document row itself. | VERIFIED (design text) | S6 |
| N4 | Low | design :160-162 | The "Cost" paragraph still says plans run "sequential in the sweep goroutine" and delay the purge sweep, which contradicts :122 and §6. | Rewrite: sequential in the marker goroutine; the purge pass is not delayed. | VERIFIED | doc |
| N5 | Low | design :156-157 | The reason given for the parse path never hitting a re-arm ("the generation id prevents" a repeat) is inaccurate. RUNNING recovery can reuse a generation (Codex, ingestion_service.go:571). No concrete re-arm scenario was found, and R2-1's backfill-only option removes the question. | Rely on the backfill-only option and drop the argument. | VERIFIED (claim), no failure shown | doc |

## Interaction checks (clean)
- Re-arm with supersede: Create resets Cause/Lane/Published (enrichment.go:143), so the old "superseded" cause is cleared. supersede skips only `-1 && superseded` and the keep id.
- Re-arm with the row sweep's unpublished kind: a progress 0, unpublished row is picked up, and parseOutcome publishes only when the generation and the COMPLETED parse match.
- A stale wake-up for a re-armed id: Claim answers Unpublished before the publish. After the publish, the duplicate deliveries see 0.01 or a terminal row.
- Proxy against the real code path: correct. The ERROR_PREFIX string goes through the vendored `startswith` check and comes back as "error" with one warning log per run (later candidates are cut off by the wrapper's stopped check). The import needs nothing new.
- Goroutine split: separate cursors; HoldRunLease serializes per document; shutdown goes through e.ctx and forkSweepWg.

## Remaining risk (cap reached; for the operator)
| Risk | Class |
|---|---|
| R2-1: re-arm scope (paid VLM re-runs, broken P6/P61a) if implemented as written | REGRESSION (S6). Must be fixed in the design before implementation. |
| R2-2, N2: pin specs that cannot pass or are wrongly specified | REGRESSION (S6 pin spec); doc fix |
| N3: selection predicate under-specified | REGRESSION risk (S6); doc fix |
| Upsert, outer-join and keyset SQL not run on MySQL (SQLite unit tier only) | REGRESSION class, verification gap (as S4/S5) |
| Plan cost of a dataset-wide marker set not measured (it now delays only the marker goroutine) | REGRESSION class, stated |
| A vendored enrichment version bump does not re-enrich DONE documents (F8) | PRE-EXISTING vs the fork, recorded |
| DISABLE retains groups | PRE-EXISTING (fork semantics) |
| A crashed-RUNNING document with no lease holder keeps its marker until a reparse | PRE-EXISTING (stuck parse); harmless |

## Verdict
SHIP WITH FIXES. Fix R2-1 in the design (backfill-only re-arm limited to 1/superseded). The rest are text and pin fixes that need no further review round.
