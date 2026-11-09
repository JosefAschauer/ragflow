Reviewer: codex gpt-6.1-sol (profile: default), plus an in-model review run alongside it; every finding checked against the code
(Codex raw output: /tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/u2_codex.out. Codex exited 0, and `git status` shows the worktree unchanged.)

# Review: p5_u2_gate_design.md (G1 gate, G2 bound, M measurement)

## Impact checked
- Codex: ran CodeGraph impact, callers and callees, and Serena find_referencing_symbols, on Runner.Run, EnrichmentBackfill.Queue, SourceBytes, SlotLock.Shared/Exclusive, HoldRunLease, and how the vision lease and tenant lock are taken. It also checked the exclusive holders: enrich, VG and the settings route.
- In-model: `codegraph callers SourceBytes` gives Store.SourceBytes <- Runner.Run (runner.go:254) and EnrichmentBackfill.Queue (enrichment.go:776). The other definitions are test fakes. Queue's only caller is ResolveMarker (enrichment_marker.go:157), called from sweepForkEnrichmentMarkers (fork_enrichment.go:273).
- Code that reads a whole source but is not SourceBytes (Codex, then grep-verified): non-fork pipeline Parser readParserBinary -> FetchBinary (component/parser.go:675-686), PDF crop newPDFEngineFromUpstream -> FetchBinary (chunker/pdfcrop_cgo.go:40-45), FetchBinary -> storage.Get with no cap (component/document_storage.go:47-58). All three run in the ingestor for datasets without a fork profile (ingestion_service.go:1288-1292 routes fork profiles away). API reads (document_artifact.go:267, document_crud.go:81, handler/file.go:543) run in the API process. The syncer fetch (sync_runner.go:413) runs in the syncer process.
- Enrich and VG requests carry no Source. Confirmed: the request types in visioncanonical/enrich.go and visualgraph.go have no Source field, and BytesB64 is built from a source only at runner.go:264 and enrichment.go:784.
- Who takes which lock:
  - Vision lease: ProcessSidecar.Index only (sidecar.go:179-190), then the tenant lock (holdTenant, sidecar.go:318-338).
  - Exclusive tenant lock: enrich (enrich.go:274), the API settings route (fork_vision_settings.go:255) and VG (visualgraph.go:150).
  - Run lease: taken at delivery (ingestion_service.go:584), by the marker pass (enrichment_marker.go:138) and by the row sweep (fork_enrichment.go:226). HoldRunLease waits 1 s.

## Findings

F1 UNIT G1 VERDICT BLOCK (on the claim as worded)
REASON: The design says "two paths read a document's source" and claims at most one source over 128 MiB in the ingestor. Both statements are false. The non-fork canvas pipeline in the same ingestor reads a whole source with FetchBinary, without a gate or a size check. The PDF chunker reads it a second time for crops. Non-fork documents over 128 MiB can reach storage:
- the SharePoint connector default is 256 MiB (syncer/connector/sharepoint.go:44);
- MAX_DOCUMENT_UPLOAD_SIZE can raise the upload cap;
- how the four TCM PDFs passed the 128 MiB upload cap is still open (enum Open question 3).
This gap exists today, but it breaks M's memory budget, which assumes every other worker holds at most an ordinary source.
EVIDENCE: ingestion/component/parser.go:675-686; ingestion/component/chunker/pdfcrop_cgo.go:40-45; ingestion/component/document_storage.go:47-58; ingestion/service/ingestion_service.go:1288-1292.
SCOPE: Either narrow the claim and the hard fact to fork-profile documents, and record the unbounded non-fork read in production_bug_register.md / the lab ledger as a known gap, or add the gate (a stat before the read) to FetchBinary's callers. Narrowing is enough for the TCM goal.

F2 UNIT G1 (Queue) VERDICT BLOCK
REASON: The design says the marker pass treats ErrLeaseUnavailable as "try next pass" and cites fork_enrichment.go:201. That line is in the row sweep, not the marker pass. ResolveMarker maps ErrLeaseUnavailable to MarkerLeft only when HoldRunLease returns it (:138-140). When Queue returns that error (:157), it misses every case of the switch:
- the outcome is not Queued;
- the error is not nil;
- ctx is not done;
- LeaseLost is false, because ErrLeaseUnavailable is not errLeaseLost;
- it is not ErrNotAdmitted.
So it lands in the attempt counter. After MaxEnrichmentRetries=3, the marker is deleted as MarkerExhausted. The marker pass runs every 30 s, so the backfill marker of a large document is dropped about 90 s after another large run takes the gate. That document is then never enriched until a re-parse or a config change.
EVIDENCE: forkrun/enrichment_marker.go:137-178; forkrun/enrichment.go:465; service/fork_document.go:266 (forkSweepInterval 30 s); service/fork_enrichment.go:199-202 (the row sweep).
SCOPE: G1 design text and ResolveMarker. A busy gate in Queue must return a distinct outcome or sentinel, and ResolveMarker must map it to MarkerLeft without counting an attempt. Pin it through ResolveMarker, not Queue alone: with the gate held for more than MaxEnrichmentRetries passes, the marker stays and retry_count does not change.

F3 UNIT G1 VERDICT FIX
REASON: "Fails before any write" is true only for fork output. The gate wait is inside Run, so these writes have already happened before it:
- TransitionTaskToRunning;
- PrepareValidatedRun: resetDocumentForRun zeroes the counts and moves the KB totals, the enrichment stamp is cleared, the open log advances, and the RUNNING message and event are written.
When the wait times out, the FAILED state and the terminal log are written too. Any failure before the plan behaves the same way today, and L32 holds because prior output is untouched. But the contract and its pins should say "no purge, ledger, object or point write", not "no write".
EVIDENCE: service/ingestion_service.go:596, 647; service/ingestion_task_service.go:330, 364-379.
SCOPE: G1 failure-state wording and the no-write pin. The pin is at runner level, so it proves "no fork output" only.

F4 UNIT G1 VERDICT FIX
REASON: A waiting document holds a worker. consumeLoop pulls a message only for a free worker (no prefetch), so each large document waiting on the gate holds one of the 5 workers for up to 48 h.
- Re-admitting "the other three (the gate serializes them)" holds 3 of the 5 workers for the whole large run.
- Five or more queued large tasks stop all other work in the ingestor: ordinary parses, fork-enrichment tasks and memory tasks all use the same consumer.
- The gate is not FIFO: each waiter polls SetNX every 100 ms. If each large run takes more than 16 h, the fourth document can pass the 48 h limit and fail with ErrLargeSourceBusy.
The operator decision accepts this cost, but the design must state it. The re-admission step should admit one large document at a time, or record the held workers as accepted.
EVIDENCE: service/ingestion_service.go:353-372 (consumeLoop), :537-558 (memory and fork enrichment use the same pool); engine/kvrocks/redis.go:1056-1083.
SCOPE: design text (G1 failure state, Order and verification).

F5 UNIT G1 VERDICT FIX
REASON: Two cells of the wait path have no rule and no pin.
(a) Stop or lease loss during the wait. holdSplit -> AcquireWithin(ctx) returns ctx.Err() when the task is stopped (pollCancel cancels perTaskCtx) or the run lease is lost (cause errLeaseLost). Only ErrLeaseUnavailable may become ErrLargeSourceBusy, as sidecar.go:186-190 already does for the vision lease. Otherwise a user stop is recorded as FAILED, or a lease loss gets a terminal status.
(b) No progress during the wait. progress.Total runs only after the plan and the ledger, so the task shows "Task is running..." for up to 48 h with nothing saying it is queued.
EVIDENCE: forkrun/vg_lease.go:149-156; forkrun/sidecar.go:185-190; service/ingestion_service.go:838-857; forkrun/runner.go:336.
SCOPE: G1 pins. A stop during the wait gives STOPPED; a run-lease loss during the wait gives LeaseLost. Optionally add a progress step before the wait.

F6 UNIT G2 VERDICT FIX
REASON: The pin list is incomplete.
- document_reparse_test.go pins the old bound in its error text and refuses 128<<20+1. After the raise that input is admitted, so the test fails.
- vision_test.go:279 recomputes the expected value with a 128<<20 literal; the design lists only :277-278.
EVIDENCE: internal/service/document/document_reparse_test.go:630, 632-633, 636; internal/ingestion/forkrun/vision_test.go:277-279.
SCOPE: G2 pin list, and add internal/service/document to G2's test set. New values (Codex, arithmetic checked against the formulas):

| Item | New value |
|---|---|
| maxSource | 536870912 |
| maxRequest / MAX_INPUT | 724216492 |
| maxIndexRequest / INDEX_MAX_INPUT | 791325356 |
| reparse refusal fixture | 536870913 |
| RLIMIT_FSIZE pin | (536870912, 536870912) |

F7 UNIT G2 VERDICT NOTE
REASON: At MAX_FILE = MAX_SOURCE = 512 MiB, RLIMIT_FSIZE drops from 4x the source to 1x for sources over 128 MiB. The bootstrap comment justified 4x with "files may be several sources large". TCM parses with DeepDOC, so TCM never reaches this. But G2 is the general bound, so the design should either show that Docling writes at most one file the size of the source, or name the failure state: SIGXFSZ/EFBIG on a Docling parse of a source over 128 MiB.
RLIMIT_FSIZE also limits each file, not the whole /tmp. One 512 MiB copy plus four ordinary 128 MiB copies fill the 1 GiB tmpfs, and tmpfs pages count against the 20 GiB cgroup. The bootstrap comment changes with the constant.
EVIDENCE: vision_sidecar/canonical_bootstrap.py:288-291, 299-300; vision_sidecar/test_canonical_query.py:1433.
SCOPE: G2 text and the bootstrap comment.

F8 UNIT M VERDICT BLOCK
REASON: M does not prove its claim:
(a) "Ingestor otherwise in normal use" does not require four ordinary workers to be busy. A pass with idle workers says nothing about fitting beside four. Large tasks waiting on the gate hold workers but are not ordinary load (F4).
(b) It reads the plan, one canonical range and one index range, not the whole run. The heaviest call is a vision index range (source base64 plus chunks, sidecar.go:40). Sample the whole large run.
(c) It measures 270 MB and admits up to 512 MiB, and per-call memory scales with the source (about 5S in Go and 5-7S in the worker, per the enumeration). Either apply the 16 GiB test to the measured large-document increment scaled by 512/270, or state that M proves 270 MB only and 512 MiB is extrapolated.
(d) No code reports a child's VmHWM or Maxrss (grep for Maxrss|SysUsage|VmHWM over internal/ finds nothing). Name the method, for example polling /proc/<pid>/status of each sidecar child at the same 200 ms cadence.
(e) memory.current includes reclaimable page cache. Read anon and shmem from memory.stat alongside it.
EVIDENCE: p5_u2_gate_design.md, the M section; service/ingestion_service.go:741 (the worker stays busy until handleAndExecute returns); p5_enum_source_bound.md "Peak memory".
SCOPE: M text. Require four active ordinary workloads during the large run, give the control the same ordinary workload, sample the whole run, and state how the result applies to 512 MiB.

F9 UNIT G1 (hard facts) VERDICT NOTE
REASON: The redelivery arithmetic is wrong. The consumer has BackOff 5/15/30/60 s, so 16 deliveries take about 14 min, not about 30. The conclusion (wait inside the run) still holds. The stream has no MaxAge, and the heartbeat sends InProgress, so a 48 h wait keeps its message.
EVIDENCE: internal/engine/nats/nats.go:95-104, 277-285.
SCOPE: design text.

## Verified clean
- Lock order run lease -> gate -> vision lease -> tenant lock:
  - The gate is taken only in Run before the plan, and in Queue (wait 0), both under a run lease.
  - No vision-lease or tenant-lock holder ever takes the gate: Index, enrich Exclusive, settings Exclusive and VG.
  - HoldRunLease waits 1 s, so no holder blocks long on a run lease.
  - The marker (run lease X, then a single try on the gate) cannot deadlock with Run (run lease Y, then a wait on the gate).
  - No cycle (Codex and in-model agree).
- The 48 h wait. The heartbeat runs on context.Background (ingestion_service.go:529-531) and keeps sending NATS InProgress. The run lease renews every minute. No stale-RUNNING reaper and no execution deadline exist. Kvrocks AcquireWithin polls until its blockingTimeout. If the gate is lost after it is taken, holdSplit cancels with errLeaseLost. A user stop cancels the wait. All checked in the source; nothing was observed at runtime.
- Source path into Run: API admission only stats the object (admit.go:345-366). Edge: the gate is keyed on doc.Size, and Run's size check runs after the full read (runner.go:258-262). A row that understates the object would therefore read one large source without the gate before failing. Admission checks stat == doc.Size, so this is an edge case only.
- G2: the derived-cap formulas are consistent, and the separate 512 MiB RLIMIT_FSIZE is consistent with them (per-file only, see F7).

## Tests touched
None (read-only design review).

## Verdict
- G1: BLOCK until F1 (narrow the claim to fork-profile documents, or gate FetchBinary) and F2 (ResolveMarker leaves a gate-busy marker uncounted) are in the design. F3-F5 are wording and pin fixes. Once those are folded in, G1 is SHIP WITH FIXES (one pass to confirm).
- G2: SHIP WITH FIXES (F6 pins, F7 wording), after G1.
- M: BLOCK until F8 (a-e) is in the design.
