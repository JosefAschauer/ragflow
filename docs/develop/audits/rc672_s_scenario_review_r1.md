# RC-672 S scenario review, round 1

Reviewer: codex gpt-6.1-terra, high effort (profile: default), each finding re-checked by the Claude agent against HEAD 6131a1c354.
Document under review: `docs/develop/audits/rc649_acceptance_20261212/r672_scenario.md` (90 lines).
Question: can a pre-release claim strip s with doc_deleted as s's winner, so that an unfixed binary also ends without Tartu or located_in? Are any pass criteria wrong against the code?

## Impact checked

| Symbol | Tool | Callers, readers and writers found |
|---|---|---|
| `mysqlScheduler.claimRow` | codegraph callers | `Claim` (notify path), `TryClaim` (poll and sweep, via `findClaimableID`). Both lock the row, refuse a live lease (scheduler.go:425-427), fold inflight first, log the fold with the attempt count before the increment (:433-439), and increment on the claim (:495). |
| `findClaimableID` | read | excludes failed rows and rows with a live lease (scheduler.go:869-871) |
| `Publish` / `publishEntry` | codegraph callers | `PublishCompleted` (ingestion_service.go:1675 `publishPendingCompileEvent` from `runTask`; knowledge_compiler_wiring.go:456), `PublishDeleted` (document_parse.go:575 `publishDocumentCleanup` from `clearParseResults` :527 and `deleteDocEngineData`; user_delete.go:301), `PublishEnabled`, `PublishDisabled`. A failed row is re-armed only by deleted, enabled or disabled (scheduler.go:73-80, :345-351). |
| `clearParseResults` (the re-parse) | codegraph callers, read | publishes D(s) only if s has compiled rows with routing metadata (document_parse.go:517-526), then deletes s's rows by `doc_id = s` (wiki_refresh.go:163-230). Dataset-level rows carry `doc_id = kb` (writer.go:767, :821, :2256), so the re-parse cleanup itself does not touch Tartu or located_in at dataset level. |
| `SetError` | codegraph callers | only `recordClaimFailure`; writes `error_msg` and leaves the lease (scheduler.go:616-634) |
| `processClaim` heartbeat | read | `TouchClaim` every 20 s with the consumer ttl (consumer.go:303-325); stopped on done (:345) |
| lease TTL | read | stamped by `claimRow` from `s.leaseTTL` (scheduler.go:491), set to 2 min at service.go:127 and :162. consumer.go:119 is the heartbeat's touch ttl. |
| `processBatch` winner and `replaced` | read | last event per doc wins; `replaced` = winner completed or enabled with a doc_deleted seen (consumer.go:740-777). The strip block (:846-900) runs before the factory (:915). |
| `StripStructureSources`, `DeleteStructureForDocs` | read | called only inside the retraction block above |

## Findings

### F1. Repeat from step 2

- UNIT: Failure states, `D and C not in one claim` (lines 85-87).
- VERDICT: DEFECT (High). VERIFIED.
- REASON: The scenario allows one repeat from step 2. By then the first attempt has already run the re-parse. s's doc-level rows are the new Tartu-less parse, because `clearParseResults` deletes s's compiled rows and the stub run is never swapped (line 31). Any D(s)-only claim, or one that lists D(s) before E(s2), has also stripped Tartu and located_in from the dataset rows. The repeat skips the step 1.4 control, so Tartu and located_in are absent on any binary and the after check passes on an unfixed binary too. The same holds after the `parse failed` abort and after any wait bound that passes once D(s) is queued: the release claim takes [E(s2), D(s)] with the model restored and strips s on both binaries.
- EVIDENCE: scenario lines 31, 42-44, 85-87; document_parse.go:517-529; consumer.go:747-762, :846-900.
- SCOPE: The failure-state text. Either drop the repeat, or require a restore from the step 0 dump (or a parse that reproduces Tartu) plus a fresh step 1.4 control before any second attempt.

### F2. T0 is never defined

- UNIT: Steps 4.3 and 6.
- VERDICT: DEFECT (Medium). VERIFIED.
- REASON: Gate 4.3 (`no S claim between T0 and the ack`) and the step 6 scan both start at T0, but no step defines T0 (it appears only at lines 62 and 68). Gate 4.3 is what catches a claim that strips s with D(s) as winner. Without a fixed start the gate's interval depends on the script.
- EVIDENCE: r672_scenario.md:36-62, :68.
- SCOPE: Define T0 in the scenario as the time the step 1.4 control passes (at the latest just before 2.1), and record it in the run's output.

### F3. Lease-window source and W_END

- UNIT: Facts "The window" (lines 21-24), steps 2.4 and 4.1.
- VERDICT: DEFECT (Low). VERIFIED. The run is still sound.
- REASON: The lease end is stamped by the scheduler's `leaseTTL` (scheduler.go:491, 2 min from service.go:127). consumer.go:119 sets the heartbeat touch ttl. The value is the same. A heartbeat touch (every 20 s, consumer.go:308-318) moves the lease end. That happens only if the held batch runs longer than 20 s, or if a touch is in flight when processing ends, and then the expiry can be later than claim + ttl. Step 2.4 reads `claim_expires_at` from the row after the failure line, which is the right source, and any later move makes the window longer, so the W_END − 5 s bound stays safe. The release claim comes on the next poll (2 s) or sweep after expiry, not at the expiry itself.
- EVIDENCE: scheduler.go:491-493; service.go:127; consumer.go:119, :303-325, :345.
- SCOPE: The facts paragraph's citation and wording. No change to the gate.

## Verified clean (the question answered)

- No claim before the release can see D(s) without C(s) in a run where every gate passes. During the live lease every claim path (notify `Claim`, poll and sweep `TryClaim`, other workers) goes through `claimRow`, and `findClaimableID` and `claimRow` both refuse it (scheduler.go:425-427, :869-871). `SetError` keeps the lease. D(s) does not re-arm, because the row is `running`, not `failed` (scheduler.go:345-351), and attempts stay at 1, well under the cap.
- Step 2.2's held batch [E(s2)] has no retraction, so the strip block does not run before the factory fails (consumer.go:846, :915).
- The re-parse's own cleanup deletes only `doc_id = s` rows. Dataset rows have `doc_id = kb`, so the cleanup does not remove Tartu or located_in at dataset level.
- At release the fold puts E(s2) ahead of D(s) and C(s). The batch size is 32 (scheduler.go:233), so all three are claimed together. s's winner is doc_completed with `sawDeleted`, so s is in `replaced` (consumer.go:770-772). Only the fixed binary strips s; the unfixed one keeps s on Tartu and located_in. The run discriminates.
- Gate 4.2's numbers are right. The fold line logs `claim_attempts` 1 (the value before the increment, scheduler.go:433-439), and the claim line logs 2 (:495). Ack resets the count to 0 after the setup batches (scheduler.go:533 ff.).
- C(s) is published only after the parse task ends (`publishPendingCompileEvent` from `runTask`, ingestion_service.go:1116, :1664-1677). Gate 3.2 waits for C(s) in the queue, not only for progress 1, which is correct.

## Verdict

The run discriminates once fixed: a first attempt that passes every gate does tell the fixed binary from the unfixed one. F1 must be fixed before the script runs, because the allowed repeat can give a false PASS. F2 should be fixed in the same edit. F3 is a citation fix only.
