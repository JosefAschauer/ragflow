# Unit 4 (RC-154/155) code review r1 — astra

Reviewer: codex gpt-6-astra (profile: default). The reviewer agent verified Codex's F1–F3 against the code and added F4–F6, the narrow-question answers and "Verified clean" from its own in-model review. Each finding carries its source.

Scope: `git diff spike/go-qdrant-rc1...lab/u4-enrich -- internal/ cmd/ vision_sidecar/` in /home/jo/rf/ragflow_go-u4enrich (HEAD 280256067), 53 files, 202 hunks. Read-only: no builds or tests were run. The coordinator's suite, mutant, MySQL and NATS results are taken as supplied evidence.

## Impact checked

CodeGraph is initialized in the worktree. Codex used `explore`, `impact`, `callers` and `callees`, and Serena `find_referencing_symbols` for Go callbacks and method values. Serena cannot resolve the git-ignored Python vendor subtree, so Codex traced Python dispatch through CodeGraph and the install sites in `EnrichRun.install`. The reviewer agent separately read every symbol in the table below in source. Its own `codegraph callers` queries returned several same-name definitions per symbol, so the call relations below rest on Codex's run and the agent's source reads.

| Symbols / contract | Tool (Codex) | Callers, writers and readers found |
|---|---|---|
| `Claim`, `Finish`, `HandBack`, `handlerFence`, `updateRow`, `finishedVerdict` | CodeGraph + Serena | `handleForkEnrichment` calls Claim, Finish and HandBack. Claim writes executions and the fence token. Finish and HandBack compare the fence. The sweep also writes through `updateRow`. |
| `holdKeys`, `ensureHolds`, `lockHolds`, `openHolds`, `applyHolds`, `failHold`, `proveHold` | CodeGraph | Finish writes the records (rules 1, 4 and 5). `release` reserves trials. Claim reads open holds without a lock. |
| `release`, `trialFree`, `trialHead`, `waitingDue`, `due` | CodeGraph | `SweepRow` releases waiting rows. FIFO reads the due waiting rows that declare the key. Trial liveness reads the trial row's progress, so purge and supersede effects are covered. |
| `sweepKinds`, `SweepCandidates`, `sweepEligible`, `SweepRow`, `rearmedByCode` | CodeGraph | `sweepForkEnrichment` → `sweepEnrichmentRow`, under the document run lease. |
| `handleForkEnrichment`, `prepareForkEnrichment`, `runForkEnrichment` | CodeGraph + Serena | Broker → lease → prepare → Claim → run and classify → Finish or HandBack → ack/nack. |
| `PrepareEnrich`, `Runner.Enrich`, `ProcessSidecar.Enrich`, `ChildGrant.Observed` | CodeGraph + Serena | Model and config resolution, admission, gateway, child run, journal. |
| `ClassifyEnrichment`, `resourceCode`, `evidence`, `CodeIdentity`, `codeFamily` | CodeGraph + Serena | Handler → Finish (verdict and evidence). The sweep reads `Tried`. |
| `Create`, `rearmRow`, `markerRearms`, `fenceToken`, `supersede`, `PublishUnpublished` | CodeGraph | Parse completion (`createEnrichmentRow`, `publishPendingEnrichment`) and the marker's `queueSource`. |
| `MarkEnrichmentDue`, `DueMarkers`, `ResolveMarker`, `Queue`, `queueSource`, `markerToken`, `dropMarker` | CodeGraph + Serena | Config writers → revisioned marker → plan, create, publish → delete or defer. |
| `EnrichmentCodeIdentity` | CodeGraph | `newForkRunner`, cached by `forkOnce`. Read by the handler (`prepared.childIdentity`) and the sweep (`runner.EnrichmentIdentity`). |
| `MigrateLegacyEnrichmentVerdicts`, `RequireEnrichmentVerdictsMigrated` | CodeGraph | Wired at cmd/ragflow_server.go:683 (`--migrate`) and :692 (start check, ingestor only). Agent-verified. |
| `ResourceCalls.call`, `resource_bundle_class`, `mark_bind` (Python) | CodeGraph + source | Installed by `EnrichRun.install`. Reaches the bind encode, the title encode (`thread_pool_exec`) and the GROUP batch encode (`@timeout(60) batch_encode`). |
| `bounded_adjudicator`, `CHAT_ERROR_NOTES`, `note_chat_error` (Python) | CodeGraph + source | Armed per candidate. The handlers of Base, QWenCV, OllamaCV, GeminiCV (two) and AnthropicCV append to it. Zhipu4V does not (F6). |
| `serveEnrichmentResource`, `noteResourceLocked`, `Resources` (forkindex) | CodeGraph + Serena | Child events write the journal. `Work` is set only when `bind` is false (resource.go:104-105, agent-verified). |
| Resource wire golden | source | The same `vision_sidecar/testdata/enrich_resource_wire.json` is read by forkindex/resource_test.go:29, forkrun/enrich_test.go:184, visioncanonical/enrich_wire_test.go:15 and test_canonical_enrich.py:980 (agent-verified). |

## Findings

### F1 — High — Codex, agent-verified — a mid-run embedding batch failure strands the child until its budget, classified interrupted

- UNIT: canonical_enrich resource boundary (Python child)
- VERDICT: FIX
- REASON: `ResourceFailure` inherits from `SideEffectDenied(BaseException)`. The fork's `@timeout(60) batch_encode` runs `encode` in a raw thread whose target catches only `Exception`. A resource failure therefore kills that thread without filling its result queue, and the caller then blocks on `result_queue.get()`, which has no timeout.
- Scope of the defect:
  - The bind encode and the title encode run through `thread_pool_exec` (ThreadPoolExecutor), and the `BaseException` propagates there. In a sustained outage those calls fail first and classify correctly.
  - The defect hits failures that start inside the GROUP batch loop: a mid-run outage, or a 4xx specific to one batch.
- Failure interleaving:
  1. Bind and title succeed.
  2. A content batch gets 503 (or 400). `ResourceCalls.call` raises and posts `end` in its `finally`, so the journal no longer shows the resource in flight.
  3. The thread dies.
  4. `ENABLE_TIMEOUT_ASSERTION` is unset anywhere in the lab tree, so the caller blocks.
  5. Go kills the child at the budget. With `Journal.InFlight == ""` the run becomes `waiting/interrupted` at row scope.
- Consequences:
  - The run slot is held for the full budget.
  - No embedding hold is fed.
  - A batch-specific 4xx is deterministic but never becomes `failed`: it re-runs on the row's yield indefinitely, each run costing the full budget.
  - The fork's three-attempt `batch_encode_with_retry` is bypassed.
- EVIDENCE:
  - vision_sidecar/canonical.py:42 (`class SideEffectDenied(BaseException)`)
  - vision_sidecar/canonical_enrich.py:50 (`ResourceFailure`)
  - canonical_enrich.py:109-119 (raise at :115; `end` in `finally` at :119)
  - vision_sidecar/vendor/common/connection_utils.py:43 (`except Exception`) and :55 (`result_queue.get()` without a timeout)
  - vision_sidecar/vendor/rag/svr/task_executor.py:2381 (`@timeout(60)` batch_encode) and :2386 (retry loop)
  - vision_sidecar/vendor/rag/svr/task_executor_refactor/artifact_enrichment.py:965 and :1636 (the enrichment calls `embedding(...)`)
  - internal/ingestion/forkrun/enrich_failure.go:310-314 (InFlight empty → interrupted)
- SCOPE: The lab boundary in canonical_enrich.py only; never the vendored timeout or executor. For example, record the failed call's code on the run where the run end reads it even when the exception is stranded in a thread, and end the run with that code. The pin must go through the real `@timeout` batch path.
- Status: VERIFIED (source trace, no runtime reproduction).

### F2 — High — Codex, agent-verified — a transient model-store read becomes terminal `failed/model`

- UNIT: forkrun PrepareEnrich / admitModels typing
- VERDICT: FIX
- REASON: `Image2TextConfig` deliberately keeps a failed store read non-refused (`storeReadError`, "it is transient"), and `byID` does the same for the provider and instance reads. `PrepareEnrich` then wraps both that error and every `admitModels` error (vision, chat and embedding config reads) as `setupError(CodeModel)`, which classifies as terminal `failed`.
- Failure interleaving: the provider or instance read hits a dropped connection or a lock-wait timeout during prepare. SQL is back for Claim and Finish. The row persists `failed/model` with `tried: [rules:1]`. Only a rules bump, a configuration write (D2) or a re-parse re-runs it.
- EVIDENCE:
  - internal/ingestion/forkrun/chatmodel.go:97-113 (Image2TextConfig)
  - chatmodel.go:125 (`readFailure`)
  - chatmodel.go:160 and :167 (provider and instance reads)
  - internal/ingestion/forkrun/enrich.go:133-135 (`admitModels` → CodeModel)
  - enrich.go:150 (VLM non-refused error → CodeModel)
  - internal/ingestion/forkrun/runner.go:661 and :683 (config reads inside admitModels)
  - enrich_failure.go:267-268 (SetupError → failed)
- Sibling sites (agent enumeration of every `setupError` / `SetupError{}` site, to fix in the same round):
  - Configuration or deterministic facts, correct as `failed`:
    - CodeNoSidecar enrich.go:107
    - CodeNoForkProfile enrich.go:115 and enrichment.go:830
    - CodeModelMismatch enrich.go:152
    - CodeModel from `ChatEndpoint` enrich.go:156 (URL validation)
    - CodeChatKey enrich.go:160
    - CodeObjectOutside enrich.go:173
    - CodeSetup (json.Marshal) enrich.go:182
    - CodeVLMDisagree enrich.go:273
    - CodeAdmission enrich.go:280 (Admit returns only classify errors or `errNoChildExclusion`)
    - CodeVisionUnrecorded enrich.go:309
    - CodeSourceSize enrichment.go:856
    - CodePanic
  - I/O, wrongly terminal:
    - enrich.go:135 and :150 (this finding)
    - CodeGateway at enrich.go:344-346: `net.Listen("tcp","127.0.0.1:0")` fails on EMFILE or port exhaustion, which is transient (Low)
    - CodeGateway enrich.go:285 (`qdrant.NewClient`) and :336 (`forkindex.New`): not read, SUSPECTED
  - CodeRunner (service/fork_enrichment.go:192): the error from `newForkRunner` is cached by `forkOnce`. A broken sidecar deploy therefore fails every delivered row terminally, and a fixed redeploy does not re-arm them, because the rules family is unchanged. Design F12 accepts the terminal write; the missing recovery is not addressed there.
- SCOPE: PrepareEnrich and admitModels error typing. A `storeReadError` that is not `ErrRecordNotFound` maps to `storeError` (a store wait), and only configuration facts stay CodeModel. Raise `enrichmentRulesVersion` (pin 37).
- Status: VERIFIED. The window is narrow, but the result is terminal.

### F3 — Medium — Codex, agent-verified — two builds on one stream can bounce a code re-arm indefinitely

- UNIT: forkrun sweep (`rearmedByCode`) / handler identity
- VERDICT: FIX, or narrow the F10a claim
- REASON: Eligibility uses the sweeper's identity B, but whichever ingestor pulls the message runs the row. When build A runs it and fails, it records `child:A`, which is already in `Tried`, and B re-arms the row again on its next pass.
- Failure interleaving: A and B consume the shared `RAGFLOW_CONSUMER`. Row R has `Tried=[child:A]`. B re-arms, A runs and fails, `Tried` is unchanged, and B re-arms again. This repeats every sweep while both builds are live, and each repeat is a full run, possibly with paid VLM calls.
- EVIDENCE:
  - internal/ingestion/forkrun/enrichment.go:545-551 (`rearmedByCode`)
  - enrichment.go:699-706 (the re-queue records no target identity)
  - internal/ingestion/service/fork_enrichment.go:153-155 (the executor's identity is recorded)
  - internal/engine/nats/nats.go:281 (shared consumer, MaxDeliver 16)
- SCOPE: Recoded verdict and Claim or Finish. For example, record the identity the re-arm targets (`rearm_for`) and spend the re-arm only when a run under that identity ends. Adding B to `Tried` at scheduling time would spend B's chance without a run (rejected).
- Reach: needs two ingestor builds live on one stream (deploy overlap or a stale container). Design F10a says this cannot happen, so the claim is wrong as written.
- Status: VERIFIED (logic). Reach is CONDITIONAL.

### F4 — Medium — in-model — the FIFO trial head is chosen without regard to whether the sweep can release it

- UNIT: forkrun release / trialHead
- VERDICT: FIX, or record as a binding gap. R2-1 and design §5.3 rule 3 do not address a non-releasable head. The r2 accepted risks are only risk 3 and risk 4.
- REASON: `trialHead` picks the earliest-`Since` due waiting row that declares the key. `release` gives the trial to that row only, and nothing skips a head the sweep cannot act on.
- Failure interleaving (VERIFIED path):
  1. Head row W of open hold H belongs to document D. A re-parse of D holds D's run lease for the whole parse (ingestion_service.go:585), possibly hours.
  2. `sweepEnrichmentRow` for W gets `ErrLeaseUnavailable` on every pass, so every other row waiting on H is "not head".
  3. W is abandoned only after the new parse completes (`!current`).
- Why the blast radius is wide: every row declares the base keys `store`, `objects` and `memory`. A stalled head on an open base-key hold therefore stops recovery for every waiting enrichment row in the lab.
- SUSPECTED unbounded variant: a head whose `SweepRow` errors persistently, for example `LiveDocument` "document not found" while task rows outlive their document, or `settingsGenerationOf` "dataset has no fork profile". Reachability was not established.
- EVIDENCE:
  - internal/ingestion/forkrun/enrichment_hold.go:38-47 (head required for each open declared hold)
  - enrichment_hold.go:134-151 (`trialHead` checks yield and key only)
  - internal/ingestion/service/fork_enrichment.go:273-279 (lease busy → skipped)
  - internal/ingestion/forkrun/enrichment.go:687-694 (abandon only once the parse moved on)
- SCOPE: trialHead and release. For example, skip a head the pass could not release (lease busy or a SweepRow error) for that pass, or restrict the head to rows whose document is current and whose lease is free. Keep R2-1's no-mutual-wait property.
- Status: VERIFIED for the lease case (bounded delay, not loss). SUSPECTED for the persistent-error variant.

### F5 — Low — in-model — trialHead cost per release attempt

- UNIT: forkrun trialHead
- VERDICT: NOTE
- REASON: Each release of a non-head row runs a full `LIKE '%"cause":"waiting"%'` scan and a JSON decode of all waiting rows, per open declared hold. That is up to 100 candidates per 30 s pass, so O(100·N) decodes in an outage. This affects performance, not correctness.
- EVIDENCE: internal/ingestion/forkrun/enrichment_hold.go:134-151; internal/ingestion/service/fork_document.go:297
- SCOPE: compute the head once per key per pass.
- Status: VERIFIED.

### F6 — Medium — in-model — a Zhipu4V VLM outage becomes terminal `failed/lane_local`

- UNIT: lane error facts (bounded_adjudicator) / cv_model notes
- VERDICT: FIX
- REASON: `Zhipu4V.async_chat` has no `try`/`except`, so its exception is never noted. It propagates through `LLMBundle.async_chat`, which re-raises, to `_adjudicate_candidate`'s `except Exception` → decision `error` with an empty note list. `bounded_adjudicator` counts that as a plain error, not as unavailable, rejected or unusable, and the classifier then writes terminal `failed/lane_local`.
- Failure interleaving: the dataset's VLM is a Zhipu GLM-4V model. Its endpoint times out or returns 503 during the lane. The row ends `failed/lane_local`, not `waiting/unavailable(vlm)`, and no VLM hold opens. It re-runs only after a child identity change or a configuration write.
- EVIDENCE:
  - vision_sidecar/vendor/rag/llm/cv_model.py:645-661 (Zhipu4V.async_chat, no handler)
  - vision_sidecar/vendor/api/db/services/llm_service.py:638-643 (`except BaseException: … raise`)
  - vision_sidecar/vendor/rag/svr/task_executor_refactor/artifact_enrichment.py:1082 and :1091-1093 (`except Exception` → "error")
  - vision_sidecar/canonical_enrich.py bounded_adjudicator (`if called and noted` gates the unavailable and rejected counts)
  - internal/ingestion/forkrun/enrich_failure.go:334-335 (`errors > 0` → CodeLaneLocal)
- Other `async_chat` overrides:
  - Noted: Base :296, QWenCV :533, OllamaCV :970, GeminiCV :1120, AnthropicCV :1285.
  - GoogleCV :1415 delegates to AnthropicCV or GeminiCV, so it is noted as well.
  - GptV4 subclasses inherit Base, so the lab's qwen3-vl via OpenRouter is noted.
  - Only Zhipu4V raises un-noted.
- SCOPE: Lab boundary only. An exception escaping the model call after a granted call, inside the adjudicator wrapper, should be noted. For example, wrap `bundle.async_chat` on the image2text bundle and note the exception there, rather than editing vendored cv_model.py further.
- Reach: Zhipu VLM tenants only. The lab's configured VLM is not affected.
- Status: VERIFIED (source trace).

## Narrow question — answers (in-model; Codex concurs on the lock-order and cv_model points)

- (a) Double-run. Every start is a Claim under the document run lease. Handler writes are fenced on `progress = 0.01 AND retry_count = token`. A lost lease writes nothing, and the redelivery turns the row `interrupted`. No concurrent double run was found. The only sequential repeat is F3.
- (b) Row lost forever. No row was found that is never re-run and never terminal:
  - A published 0 row that the broker dropped (MaxDeliver 16) is re-sent by the stale kind.
  - A 0.01 row with no handler becomes `interrupted`.
  - An unpublished row is published by the unpublished kind.
  - A recoded row becomes unpublished and is then published.
  - A trial slot pointing to a dead row is freed by `trialFree`.

  F4 is a stall bounded by the parse duration, with a SUSPECTED unbounded variant.
- (c) Hammering. Claim gates each non-trial row on an open hold, and `release` takes one trial per hold under the hold lock (re-checked in the transaction, `errNotReleased`). The only ungated window is Claim's unlocked read against a Finish that opens the hold, which r2 accepted as benign. F1 (mid-run batch) and F6 (Zhipu) are failures that feed no hold at all, so no protection applies to them.
- (d) Wrongly done or failed.
  - Done: requires the gateway stamp to equal the expected version (classify), or the stored version (Claim, SweepRow). No false done was found.
  - Wrongly failed: F2 and its siblings, and F6.
  - Wrongly never-failed: F1's rejected batch.
- cv_model.py: `CHAT_ERROR_NOTES` defaults to `None`, and `note_chat_error` appends only when armed. Non-lab callers' returns, retries and logging are unchanged. The byte change is declared in manifest.json `lab_change` (fork sha 74bae051…, new sha 881907fe…, RC-154) and in the test_vendor.py allow-list. The agent did not recompute the file's sha256. Coverage gap: F6.
- Lock order. The task row comes first, then hold records in key order:
  - Finish: `UPDATE` of the row, then sorted `lockHolds`.
  - release: `SELECT … FOR UPDATE` on the row, then sorted `lockHolds`.

  `ensureHolds` runs outside the transaction. `trialFree`'s read of the trial row is a non-locking consistent read whose snapshot is taken after the hold locks. It sees a committed Finish, and it reads an uncommitted one as still live, which is the conservative side. Claim, writeTerminal, supersede, rearmRow, PublishUnpublished and the purge transaction take no hold lock. No inversion was found beyond the pinned pairs.

## Verified clean (in-model)

- Fence: Claim sets `retry_count = executions-1`. Re-arm keeps executions, and HandBack keeps them and returns the row to 0.
- Hold rules:
  - `failHold`: a suspect, then a second document opens the hold.
  - `proveHold`: `Any > Since` clears a suspect, and only the hold's own trial with `Work > Since` closes it. `Work` excludes the bind (resource.go:104-105).
  - Rule 5 frees the slot.
- `ForkResourceHold` is keyed by `resource` (entity/fork_profile.go:95).
- D2: `markerRearms` re-arms done, superseded and failed or refused rows, never waiting, queued or claimed ones. `MarkerRevision` makes it once per write.
- Legacy migration: CAS on the verdict text (idempotent), converting to `failed/legacy` with no `Tried`, so the first identity re-arms once. The ingestor start is blocked while legacy rows remain.
- Shutdown hand-back is fenced and the message nacked. If the hand-back fails, the redelivery turns the row `interrupted`.
- The marker defer cost reads `update_time`, which `BaseModel.BeforeUpdate` refreshes on map `Updates`.

## Tests touched

The diff adds or changes pins in:
- `forkrun/`: enrich, enrichment_run, sweep, recovery, rowscope, marker, MySQL, outage and lock-order integration tests
- `service/`: fork_enrichment, the NATS integration test, forkmode_off
- `visioncanonical/` enrich_wire
- `cmd/` enrichment_verdicts
- the sidecar's test_canonical_enrich and test_vendor

None of them covers:
- F1: a failure inside the real `@timeout` batch_encode
- F2: a transient store read in model resolution
- F3: alternating identities
- F4: a lease-busy head
- F6: an un-noted provider exception

## Verdict

SHIP WITH FIXES: F1 and F2 (High) are required. F6 and F3 should be fixed, or F3's reach recorded. F4 should be fixed or recorded as a binding gap, and F5 is optional.
