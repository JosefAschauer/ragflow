# RC-649 A6/A8 scenario note: review r1

Reviewer: codex gpt-6.1-terra, reasoning effort high (profile: default). The model was set by the invoker's brief (operator rule 2026-12-11), not by the agent file's sol default. Every finding was checked against the code by the wrapper agent. F3 comes from the wrapper.
Scope: docs/develop/audits/rc649_acceptance_20261212/a6_a8_scenario.md (untracked, 103 lines). Read-only. Codex left the tree unchanged. The new untracked a6.sh and snap.py are not Codex's and were not reviewed.

## Impact checked (codegraph CLI callers/explore)
- documentStatuses <- processBatch <- processClaim
- runTask <- executeTaskWithHeartbeat (through settleMessage, body(taskCtx.Ctx) = perTaskCtx)
- completeOrSettle <- completeTask <- runTask; settleToTerminal <- completeOrSettle
- pollCancelInterval <- pollCancel (cancels perTaskCtx)
- BatchUpdateDocumentStatus <- document handler route; revertStatusToggle <- BatchUpdateDocumentStatus, updateDocumentStatusOnly
- CancelDocParse <- Ingest, StopParseDocuments
- Publish (scheduler.go) <- PublishCompleted/Deleted/Enabled/Disabled; publishPendingCompileEvent <- runTask
- newKnowledgeCompileConsumer <- startDatasetKnowledgeCompile (ingestor only): stopping the ingestor stops the only consumer
- Wrapper check: LoadDocProductsByDocs is not filtered by document status. Only LoadDocumentWikiPagesBySlugs uses enabledDocumentIDs (reader.go:455). So the pre-U5 rule really does merge d2 in A6b.2.

## Findings

F1. UNIT A8.3 (U6 data point) | VERDICT FIX (Low) | STATUS VERIFIED (code), inference partial
REASON: The signature "Task <id> completed" + STOPPED shows that the settle path ran. It does not show that this attempt staged a compile event. stagePendingCompileEvent deletes the entry when CompiledVariants is empty (ingestion_service.go:1646-1653). In that case the pre-U6 unconditional publish would also have published nothing, so "no doc_completed" passes on both binaries. Clean parses of the same document make a non-empty stage likely, but they are not evidence for this attempt.
EVIDENCE: ingestion_service.go:1646-1653; design §2.6 notes the same vacuity for G1 (rc649_fix_design_20261211.md:~677). Pre-U6 comparison base: d10292db46^1 (U6 merge), not d155488d10^1.
SCOPE: A8.3: add per-attempt evidence that compilation ran (for example d5's per-document compiled rows rewritten by this attempt, with a newer timestamp or content than before), or score the cell as "settle path exercised" without claiming that it discriminates U6.

F2. UNIT A6.3 (overlapping rounds) | VERDICT FIX (Low) | STATUS VERIFIED (code path), not observed
REASON: Two concurrent toggles can leave d2's source-chunk available_int different from its final status, with both requests successful. BatchUpdateDocumentStatus does this in sequence: status read, then UpdateByID, then the store write, then publish (document_dataset_update.go:~50, :113-125, :137, :177), with no lock. Example: the disable commits 0; the enable reads 0, commits 1 and writes available_int 1; the delayed disable then writes available_int 0. The final status is 1 with available_int 0, the merged products still match E_REF, and the note's repair ("if the status is 0, enable d2") does nothing. Step 4.1's API disable and 4.3's enable repair it only if step 4 runs to the end. An abort in between leaves the shared fixture inconsistent, which the note does not name.
SCOPE: A6.3: read d2's source-chunk available_int after the rounds. On a mismatch, repair with a real transition (disable, then enable), and do the same in the abort path.

F3. UNIT A8.3 classification (wrapper finding) | VERDICT FIX (Medium) | STATUS SUSPECTED (outcome inferred from code, not run)
REASON: The classes are incomplete for the race A8 targets. runTask runs on perTaskCtx, which pollCancel cancels (ingestion_service.go:974-996, :1421ff). Suppose the 500 ms poll sees STOPPING after the pipeline's last ctx.Err() check but before or while completeTask runs. MarkCompleted then runs on a cancelled ctx. backoff.Retry runs the operation once and then returns context.Cause (backoff v5.0.3 retry.go:86-105). runTask logs the ERROR "Task <id> update status failed", clears the staged event and returns false, so the message is nacked with the task still STOPPING (ingestion_service.go:1101-1108). The redelivery then most likely stops at the pre-pipeline cancel check: "cancel detected before pipeline start", then "Task <id> cancelled", then STOPPED. The note would score that attempt as "gate not exercised (base path)". It would also leave an ERROR line that step 4's scan must account for. This outcome falls in the same window as the U6 path, so a sweep aimed at that window can produce it.
EVIDENCE: ingestion_service.go:1101-1108, :1202-1209, :974-996; ~/go/pkg/mod/github.com/cenkalti/backoff/v5@v5.0.3/retry.go:86-105.
SCOPE: A8.3: add a class keyed on "Task <id> update status failed" (plus "cancel detected during polling" and the redelivery lines). It is scored for no doc_completed and is not counted as a U6 data point. Step 4's scan lists these ERROR lines as expected.

## Verified clean
- A6.4 (A6b) discriminates in both sub-cells. 4.1: under U5 the status-event winner with status "1" merges d2 (consumer.go:797-831); the pre-U5 rule strips d2 (consumer.go:834-838). 4.2: under U5, status "0" retracts d2; the pre-U5 rule takes doc_enabled as completed and loads d2's products through LoadDocProductsByDocs, which has no status filter, so d2 stays merged.
- The 4.1 backlog gate is reachable: a toggle publishes only the status event (document_dataset_update.go:173-177, no recompile publish), and the ingestor is the only consumer.
- A8 log literals exist: "Task %s completed" (ingestion_service.go:1124), which is emitted after the settled-status gate, also for STOPPED, and the publish line at scheduler.go:363, which carries doc_id and event_type.
- A8's pre-U6 unconditional publish was confirmed with git show d10292db46^1.

## Tests touched
None (a scenario note; nothing was run).

## Verdict
APPROVE WITH FIXES (F1-F3; all three are confined to the note's A6.3 and A8.3 steps).
