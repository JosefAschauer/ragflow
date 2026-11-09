# Review r2 (last): p5_range_parallel_design.md v2 (design commit be6ac24f2, HEAD 5dfd23403)
Reviewer: codex gpt-6.1-sol (profile: default), merged with in-model verification. Raw Codex output:
/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/codex_r2.out (exit 0, tree untouched).
Codex found F2 independently. F1, F3, F4 and F5 come from the in-model pass; each was checked against the code.

## Impact checked (codegraph CLI, then source)
- Runner.run <- Runner.Run (runner.go:265) only; service entry runForkDocument (fork_document.go:241).
- Runner.canonicalRange <- run:362 only. rangeError <- run:364,371 only.
- SlotLock.Shared <- holdLargeSource (large_source.go:58), ProcessSidecar.Index/vision/tenant (sidecar.go:187,327,331), slot_lock tests.
- Canonical child: ProcessSidecar.Canonical (sidecar.go:165-166, shared p.Command) -> visioncanonical.Call -> runProcess
  (caller.go:66-100: cmd.Run reaps, then returns bare ctx.Err()); cleanupProcess SIGKILLs the group (process_linux.go:25-29).
- Lock.Release = DistributedLock.Release -> DeleteIfEqual (kvrocks/redis.go:1114-1119): token-checked.
- Sidecar (literal reads): canonical.py main() 486-515 (isolate() :512 before read_request :513; request_id is validated at :134);
  canonical_bootstrap.py isolate 260-332 (env :302-312, write_inert_config :321 -> :342-347 mkdtemp in /tmp);
  docling_parser.py:1365-1366 (mkdir parents=True); test_q1e_prod.py:883-893 (AST keyword pin).

## Findings

### F2 (Codex + in-model): head advances ahead of the index
- UNIT: U2 (head + look-ahead window)
- VERDICT: FIX (High)
- REASON: the head is "the lowest range whose canonical has not finished" (:38), and the window is bounded by head + K - 1 (:56).
  Both move when a canonical finishes, not when an index finishes. Trace: K=2 and no free slot. canonical(0) finishes, then
  index(0) starts. Range 1 becomes the head and runs without a slot, finishes, and range 2 becomes the head. With a slow index
  (vision VLM, waiting on the vision lease or the index slot), results pile up without bound. This contradicts :22-23 ("without
  free slots exactly as today"), :56 (at most K - 1 results waiting), :61 (K = 1 or C = 0 is today's behaviour) and the U4 pin
  :73 ("no free slot -> today's interleaving"). It reopens r1 #1 for the K=1 and no-slot control.
- EVIDENCE: design :38, :56, :61, :73; runner.go:360-372 (today canonical(i+1) starts only after index(i) and CompleteRange).
- SCOPE: U2 text and its U4 pins. Anchor the window to the index position n (the lowest range not yet indexed). Only
  canonical(n) may run without a slot, started when the index loop needs it, as today. Look-ahead runs only for n+1..n+K-1,
  each with a slot. With K=1 this reduces to today's loop.

### F1: the per-call directory is not known when isolate() runs
- UNIT: U1 (and D9)
- VERDICT: FIX (Medium)
- REASON: U1 has the child set DOCLING_OUTPUT_DIR=/tmp/docling/<request_id> as the os.environ.update keyword, and moves the
  write_inert_config directory under it. Both happen inside isolate(). In canonical mode isolate() runs before read_request()
  parses the request, and request_id is validated as an identifier only inside read_request (:134). As written, U1 cannot be
  built without changing that order, and the value is used as a path component.
- EVIDENCE: canonical.py:511-513 (isolate() at :512, read_request at :513); canonical.py:131-134; canonical_bootstrap.py:307,
  :321, :342-347; sidecar.go:166 (one shared p.Command).
- SCOPE: U1 must choose one of two options. (a) Go passes the directory per call (Args or Env on a per-call copy of the
  Command, Go-built from the hex ledger id, runner.go:779-781); isolate() reads it before os.environ.clear(), checks it is
  /tmp/docling/<identifier>, and creates it before write_inert_config. (b) Parse and validate request_id before isolate(),
  under the input deadline only, and pass it to isolate(). Either way the keyword pin (test_q1e_prod.py:883-893) holds,
  because the value is a variable and the keyword name does not change.

### F3: try errors other than "no slot"
- UNIT: U3
- VERDICT: FIX (Low)
- REASON: the non-blocking try returns either ErrLeaseUnavailable or a Kvrocks error from intent or slot AcquireWithin. The
  design maps only the first ("no slot"). If a try error becomes the origin error, a lock that is only a budget fails a
  document that today never touches it. Intent-key contention between concurrent tries also reads as "no slot" while slots
  are free (slot_lock.go:86-90). That is harmless, but M's "tries without a slot" counts it.
- EVIDENCE: slot_lock.go:56-57 (C=1 -> hold on the base key), :59-72, :85-102.
- SCOPE: one U3 sentence: any try error means no look-ahead, is logged, and is never a range failure.

### F4: look-ahead failures caused by pressure are origin errors; /tmp has no M claim
- UNIT: M (and U2)
- VERDICT: FIX (Low)
- REASON: a look-ahead child that fails from load the look-ahead itself adds (ENOSPC in the 1 GiB tmpfs, OOM kill at
  oom_score_adj 1000) becomes the origin error and fails a document that the sequential order would have finished. With
  per-call directories, up to 5 heads + C working copies sit in /tmp at once, each up to 128 MiB ungated, plus page renders
  (canonical_bootstrap.py:293-296). At C=3 the worst case is 8 x 128 MiB = 1 GiB. M records "/tmp peak" (:87) but sets no
  claim on it. The term in C is a regression; the 5-worker term is pre-existing.
- EVIDENCE: design :49-54, :59-61, :87-89; large_source.go:30 (largeSource 128 MiB).
- SCOPE: add an M claim that /tmp peak at the chosen C stays below 1 GiB with headroom (or cap C from it).

### F5: head context on an origin error
- UNIT: U2 (D2)
- VERDICT: FIX (Low)
- REASON: look-ahead runs under the pool context and index under the run context; the head's context is not stated. If the
  head runs under the run context ("as today"), an origin error from a look-ahead cannot kill it. The run then waits up to
  Limits.Canonical.Timeout for a result it will throw away before it returns. That costs latency, not correctness.
- EVIDENCE: design :48-54; caller.go:66-72 (timeout per call).
- SCOPE: one U2 sentence: run the head under the pool context too. Its pool-caused Canceled is discarded by the existing rule.

## Verified clean
- D3/D4: the slot child runs under the pool context, not the held context (newLockSet derives held from the context passed
  in, slot_lock.go:180-185). Explicit release after reaping is safe even after a lapse, because Release is DeleteIfEqual
  (redis.go:1118) and cannot delete another holder's slot.
- D2: index under the run context, origin error, then pool cancel, reap and release. A user stop or a lost lease still
  surfaces as Canceled/leaseError, as today (runner.go:265-266).
- D6: Go removes the directory after cmd.Run has reaped the process and the group has been SIGKILLed (caller.go:85-86,
  process_linux.go:28). Descendants that were killed cannot write. Docling creates the directory itself
  (docling_parser.py:1366). Ledger ids are hex (runner.go:779-781), so they are safe as a path component.
- D10: a look-ahead slot is never held while waiting on another lock, and the try does not block, so there is no cycle.
- D1: overlap and gated plans run the sequential loop. Gated means doc.Size > 128 MiB (large_source.go:46-48), and
  large_source_test.go:105-147 stays unchanged, provided a runner with no look-ahead lock configured means no look-ahead.

## Round-1 resolution
| r1 | Resolved | Note |
|---|---|---|
| D1 | Partly | Overlap and gated: yes. "K=1 / no slot = today's order": no until F2 |
| D2 | Yes | F5 is latency only |
| D3 | Yes | |
| D4 | Yes | Token-checked release |
| D5 | Partly | No wait and no busy error: yes. The "no slot -> today's" fallback is broken by F2 (Codex: No) |
| D6 | Yes | Buildable once F1 is fixed |
| D7 | Yes | |
| D8 | Yes | F4 adds the /tmp claim |
| D9 | Partly | Canonical-only and the keyword are kept; the value's source is undefined (F1) |
| D10 | Yes | |

## Remaining risk
- F2: a regression the design introduces (unbudgeted canonical work overlapping index; the memory bound does not hold).
  A one-sentence contract fix.
- F1: a gap that makes U1 impossible to build as written; no runtime effect until it is coded.
- F4: a regression in the C term; worst case only at the ungated bound.
- If the Go ingestor restarts during a call, its /tmp/docling/<request_id> directory is left behind. Per-call names let these
  pile up where today's single shared name did not; a startup sweep of /tmp/docling/canonical-* would close it. Low.
- G5 (/tmp/canonical-* of non-canonical modes): pre-existing, recorded.

## Verdict
SHIP WITH FIXES: amend U2 for F2 and U1 for F1 before any code; F3-F5 are one sentence each. No redesign.
