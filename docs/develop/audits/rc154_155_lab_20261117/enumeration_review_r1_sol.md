# RC-154/155 lab enumeration review r1

Reviewer: codex gpt-6.1-sol (profile: default). Scope: enumeration.md @ 5ce3b607b. Spot-verified by the invoking reviewer: enrichment.go:216 (rearm restriction), :410-435 (claim resume without retry increment), artifact_enrichment.py:1637-1644 (GROUP insert before member stamps), admission.go:691 (OOM refusal conditions).

## Impact checked

CodeGraph is initialized. Reviewed checkout `5ce3b607bc4c2017b62760b468f7bfb27cb59448`, matching the requested commit. Ran CLI `impact`, `callers`, and `callees` for the document’s named symbols; supplemented graph gaps with direct source reads. Serena was unavailable.

| Symbols | Tool | Callers / writers / readers checked |
|---|---|---|
| `createEnrichmentRow`, `completeTask`, `PublishUnpublished` | CodeGraph + source | Parse completion → row creation → publication; marker backfill and sweep publication |
| `handleForkEnrichment`, `Claim`, `runForkEnrichment`, `Runner.Enrich` | CodeGraph + source | Dispatch → lease → claim → sidecar; redelivery of claimed rows |
| `ClassifyEnrichment`, `Finish`, `writeTerminal` | CodeGraph + source | Result classification; terminal writes from handler, claim, supersession and sweep |
| `sweepForkEnrichment`, `SweepCandidates`, `SweepRow`, `forkSweepInterval`, `MaxEnrichmentRetries` | CodeGraph + source | Startup/ticker sweep; retryable, capped, unpublished and stale rows |
| `ResolveMarker` | CodeGraph + source | Marker pass → backfill → `Create`/`rearmRow`; marker retry counter and deletion |
| `_run_artifact_enrichment`, `resolve_vision_runtime`, `build_and_index_vision_groups`, `pool_group_vectors` | CodeGraph + source | Discovery, VLM lane, GROUP writers, member stamps, GC and version stamp |
| `EnrichBudget`, `configureProcess`, `cleanupProcess` | CodeGraph + source | Child timeout; `runProcess` starts, waits and cleans the process group |
| Additional state owners | CodeGraph + source | `Create`, `rearmRow`, `supersede`, `WriteVersion`, `MarkEnrichmentDue`, `SQLDecisionStore`; parse reset and purge |

Important enumeration additions: document PATCH writes markers at `internal/service/document/fork_document_update.go:526`; dataset updates at `internal/service/dataset/fork_vision_settings.go:494`; parse reset clears the version at `internal/service/ingestion_task_service.go:345`; purge deletes enrichment rows and decisions at `internal/ingestion/forkrun/purge.go:149`.

The following are defects in the enumeration. No files changed.

### 1. Four executions per row is not a valid bound

**UNIT:** Summary; A.2 “Can it loop?”; C rows 9/11.  
**VERDICT:** Correct the bound and crash path.  
**REASON:** Three limits **counted sweep retries**, not executions. Broker redelivery can claim a 0.01 row again without incrementing `retry_count`; failed terminal persistence can consequently repeat completed sidecar work. A crash need not wait for the stale sweep.

The production RC-154 entry also describes restarting **enrichment discovery**, not restarting parsing. Avoiding a parse restart therefore does not distinguish the lab from that reported mechanism.

**EVIDENCE:** `internal/ingestion/forkrun/enrichment.go:415` accepts previously claimed rows; `:435` refreshes the claim without changing retries. `internal/ingestion/service/fork_enrichment.go:137` nacks failed terminal persistence. NATS separately configures `MaxDeliver: 16` at `internal/engine/nats/nats.go:281`. Production’s discovery restart is documented at `docs/develop/production_bug_register.md:3228`.

**SCOPE:** Execution-count guarantees and RC-154 comparison. No unbounded execution loop was established; the asserted four-execution ceiling is nevertheless false.  
**Severity:** Medium. **VERIFIED.**

### 2. Partial GROUP state is missing, and Q6’s existence test is insufficient

**UNIT:** A.2; C; Q6.  
**VERDICT:** Add partial-write shapes and strengthen the resume question.  
**REASON:** A GROUP point is inserted before its members are stamped individually. Failure can leave the parent plus only some member stamps. Vision writing additionally deletes the text twin before stamping members. Those mutations survive the failed run.

Skipping an existing GROUP would leave incomplete membership unrepaired. Moreover, the gateway currently requires member stamps to reference a GROUP written **by this attempt**, so resuming an existing parent also needs an admission-contract decision.

**EVIDENCE:** Ordinary insert/stamping order: `vision_sidecar/vendor/rag/svr/task_executor_refactor/artifact_enrichment.py:1637`, `:1644`. Vision insert/twin deletion/stamping: same file `:1831`, `:1836`, `:1838`. Attempt-local requirement: `internal/ingestion/forkindex/enrichment.go:338`. No compensating cleanup follows the child call in `internal/ingestion/forkrun/enrich.go:315`.

**SCOPE:** Failed runs, exhausted/refused rows, and Q6. Ask what constitutes a complete GROUP—including member stamps, twin deletion and remaining GC—not merely whether its point exists.  
**Severity:** Medium. **VERIFIED.**

### 3. “Until a config change” overstates recovery

**UNIT:** A.1 item 8; C rows 3/5; L3/L4 descriptions; Q3/Q4.  
**VERDICT:** Qualify recovery by row identity.  
**REASON:** A marker that plans the same expected version does not rearm an exhausted or lane-error row. `rearmRow` permits only completed or superseded rows; the marker is then cleared. Changing configuration away and back can therefore return to the same failed row without recovering it.

**EVIDENCE:** Identity derives from parse generation and expected-version digest at `internal/ingestion/forkrun/enrichment.go:86`. Rearm restriction: `:216`. Marker clearing: `internal/ingestion/forkrun/enrichment_marker.go:164`. Existing coverage explicitly asserts this behavior in `internal/ingestion/forkrun/enrichment_marker_test.go:552`.

**SCOPE:** Recovery promises. State “new parse generation, or a configuration change producing an eligible different row,” and explicitly decide same-version recovery.  
**Severity:** Medium. **VERIFIED.**

### 4. Retry/back-off enumeration omits the embedding and VLM layers

**UNIT:** A.1 item 4; C rows 1/5; L2/L4; Q1/Q2/Q4.  
**VERDICT:** Keep L2/L4, but distinguish retry layers.  
**REASON:** Embedding content batches already retry three times with 2 s/8 s delays. The base VLM adapter retries transient errors with exponential back-off; its default is five retries. L4 applies after those attempts fail, rather than after every transient provider response.

The document’s sweep-level “no back-off” finding remains correct. Its runtime-failure inventory is incomplete, however, and `lane error` also includes malformed replies and crop failures—not exclusively transient provider errors.

**EVIDENCE:** Embedding retries: `vision_sidecar/vendor/rag/svr/task_executor.py:2386`. Title encoding takes a separate direct path at `:2375`. VLM defaults/delay: `vision_sidecar/vendor/rag/llm/chat_model.py:437`, `:447`; retry loop: `:1087`; asynchronous back-off: `:616`. Lane error conversion: `vision_sidecar/vendor/rag/svr/task_executor_refactor/artifact_enrichment.py:1082`, `:1091`.

**SCOPE:** Retry ownership, load estimates and classification design. Q1/Q4 must preserve enough cause information to distinguish retry exhaustion from deterministic lane errors.  
**Severity:** Medium. **VERIFIED.**

### 5. “No document stamp … on a failure” is too strong

**UNIT:** A.1 item 6; A.3; Q5.  
**VERDICT:** Distinguish stage failure from failure after stamp persistence.  
**REASON:** W8 commits the version before final progress, result serialization, process completion and the Go terminal-row write. A failure after W8 can leave a version stamp without a successful terminal row. This needs no additional stamp writer.

That is a possible execution path, **not an explanation verified for the 26 historical rows**.

**EVIDENCE:** W8 persists at `internal/ingestion/forkindex/enrichment.go:578`. Python stamps before final progress at `vision_sidecar/vendor/rag/svr/task_executor_refactor/task_handler.py:950`, `:959`; serialization follows at `vision_sidecar/canonical_enrich.py:755`. Classification prioritizes process errors at `internal/ingestion/forkrun/enrich.go:440`; `Finish` occurs later at `internal/ingestion/service/fork_enrichment.go:137`.

**SCOPE:** Failure-state interpretation and Q5. Compare stored stamps with each row’s **expected version and parse generation**; stamp presence alone does not establish current completion.  
**Severity:** Medium. **VERIFIED.**

### 6. A deterministic heading-prefix refusal is omitted

**UNIT:** A.1 item 4; C’s input-shape inventory.  
**VERDICT:** Add the heading-prefix write-refusal path.  
**REASON:** An eligible heading re-embed encodes and then upserts the existing child. The gateway rejects that upsert, producing terminal `refused`, potentially after GROUP writes and GC. This is distinct from the heading encode timeout already listed.

**EVIDENCE:** Recompute and write: `vision_sidecar/vendor/rag/svr/task_executor_refactor/artifact_enrichment.py:908`, `:923`; actual insert: `:952`. Gateway refusal: `internal/ingestion/forkindex/enrichment.go:193`. Terminal classification: `internal/ingestion/forkrun/enrich.go:433`. The existing design already records this gap at `docs/develop/audits/vision_critical_path_20261018/artifact_enrichment/design.md:623`.

**SCOPE:** Documents requiring heading-prefix application or rollback.  
**Severity:** Medium. **VERIFIED.**

### 7. “Child OOM → refused” lacks a necessary condition

**UNIT:** C row 8.  
**VERDICT:** Split proven admission refusal from other child OOMs.  
**REASON:** OOM becomes `ErrChildTooLarge` only with specific evidence that the child cannot fit the cgroup alone. A global/shared OOM or ordinary process death does not automatically qualify; it can follow the retryable child-error path.

**EVIDENCE:** Refusal conditions: `internal/ingestion/forkrun/admission.go:680`, especially `:691`. Admission refusal propagation: `internal/ingestion/forkrun/enrich.go:323`; other child-error classification: `:440`.

**SCOPE:** C’s failure classification and Q1.  
**Severity:** Low. **VERIFIED.**

L1–L4 remain valid operational gaps: deterministic misclassification, no **sweep-level** back-off, no automatic exhausted-row recovery, and no later sweep retry for lane errors. L3/L4 are also explicit existing design choices; this review does not establish regressions.

Q1–Q7 are useful, with the corrections above. Missing design decisions are actual-execution accounting across redelivery, partial GROUP completion/admission, same-version recovery, and reconciliation after a stamp commits but terminal persistence fails.

For RC-155, process-group cleanup supports the architectural assessment (`internal/visioncanonical/process_linux.go:10`, `:25`). The historical idle probe does not verify post-OCR release; retain Q7 and qualify the categorical absence claim. Historical `[obs]` measurements were not reproduced during this review.

**ACCEPT WITH FIXES**
