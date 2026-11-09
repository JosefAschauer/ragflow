Reviewer: codex gpt-6.1-sol (profile: default) — plus in-model verification. Codex returned SHIP with one NOTE; the in-model pass found one doc FIX Codex missed (F1).

Scope: commit a1f53ff1c in /home/jo/rf/ragflow_go-p5bounds (lab/p5-bounds). Contract: p5_u2_gate_design.md v3. Codex left the tree untouched (git status: only untracked .codegraph/ and .serena/).

## Impact checked
- holdLargeSource (codegraph callers): Runner.Run (runner.go:258), EnrichmentBackfill.Queue (enrichment.go:786). Nothing else calls it.
- Store.SourceBytes readers (grep for the call literal, because CodeGraph misses interface dispatch): exactly two, runner.go:274 (run) and enrichment.go:803 (queueSource). Both are behind the gate, so G1 covers every fork source read.
- Runner.Run: codegraph lists only tests (interface/method miss). Grep finds the production caller at service/fork_document.go:241. The errors it returns go to runTask (ingestion_service.go:944-948), which checks LeaseLost(ctx, err) before context.Canceled.
- EnrichmentBackfill.Queue: only ResolveMarker (enrichment_marker.go:158) plus tests. ResolveMarker: only sweepForkEnrichmentMarkers (fork_enrichment.go:274) plus tests.
- leaseError (codegraph): Queue, Enrich (enrich.go:281, 314), Run, TestLostLeaseIsNotAUserStop. Its body is unchanged.
- maxSource: admit.go:363-364 (admission refusal text), sidecar.go:35/41/53 (maxRequest, maxIndexRequest, MaxSourceBytes of every mode). Through maxIndexRequest it reaches ChatModel.InputLimit at runner.go:658 and enrich.go:194.
- Python: MAX_SOURCE feeds MAX_INPUT (canonical.py:24), the stdin read (canonical.py:122), INDEX_MAX_INPUT (canonical_index.py:35), plan/enrich caps and DOC_MAXIMUM_SIZE (canonical_bootstrap.py:405). RLIMIT_FSIZE now comes from MAX_FILE (canonical_bootstrap.py:226, 295).

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Low | docs/develop/go_lab_rebase_prompt.md:1117-1118, 1346-1347 | Two rebase invariants still state the old bound. One reads "Source limits follow the fork's DOC_MAXIMUM_SIZE (128 MiB) on both sides, and the sidecar's file-size limit allows writing several sources' worth to /tmp". The other reads "maxIndexRequest = base64(128 MiB) + 64 MiB + 8 MiB = 254,454,444". After G2 both are false (512 MiB; MAX_FILE allows one source; 791,325,356). | Update both bullets to 512 MiB, MAX_FILE = one source and 791,325,356 (docs only). | VERIFIED |
| F2 | Low | docs/develop/go_lab_rebase_prompt.md:1492-1497 | The new L26 bullet has two inaccuracies. Queue holds the gate until Queue returns, which includes the row create and publish (enrichment.go:794-797), not just "through the plan". "A large document without a configured gate is refused before the read" holds for Run only; Queue turns it into ErrLargeSourceBusy and the marker is left. | Reword with F1. | VERIFIED |
| F3 | Low | internal/ingestion/forkrun/large_source_test.go:202-209 | The `lost run lease` sub-pin passes even when Run returns err == nil: line 202 does not require an error, and LeaseLost(ctx, err) is true from the test ctx's cause alone. This is the self-declared weak pin. The production mapping is still correct, because runTask also checks LeaseLost on the run ctx. | Add `err == nil` → Fatal (and optionally `errors.Is(err, context.Canceled)`). | VERIFIED |
| F4 | Info | internal/ingestion/forkrun/large_source.go:36; enrichment.go:787-790 | The ErrLargeSourceBusy text "held the large-source gate for 48 h; re-run" is wrong for the backfill's single try and for the nil-lock case. ResolveMarker returns MarkerLeft, nil (enrichment_marker.go:171-174), so the text never reaches a user. | None needed. | VERIFIED |

Per-finding records:
- F1. UNIT: G2 docs. VERDICT: FIX. REASON: the invariant document that future rebases are checked against states numbers the diff retired. EVIDENCE: go_lab_rebase_prompt.md:1117-1118, 1346-1347 vs sidecar.go:34-41 and canonical_bootstrap.py:226/295. SCOPE: docs/develop/go_lab_rebase_prompt.md only.
- F2. UNIT: G1 docs (L26 addition). VERDICT: FIX (wording). REASON: two clauses describe behaviour the code does not have. EVIDENCE: enrichment.go:786-797, large_source.go:49-51. SCOPE: the same bullet only.
- F3. UNIT: G1 pins. VERDICT: NOTE. REASON: the pin does not bite on a nil error. EVIDENCE: large_source_test.go:202-209. SCOPE: large_source_test.go only.
- F4. UNIT: G1 error text. VERDICT: NOTE. REASON: the message is cosmetic and is swallowed on the backfill path. EVIDENCE: large_source.go:36, enrichment_marker.go:171-174. SCOPE: none.

## Verified clean
- G1 Run: the gate is taken after Profile/TenantDefaults and before SourceBytes (runner.go:248-262 → 274). It waits LargeSourceWait = 48h and is released by defer when Run returns. src and source live only in run(), under the gated ctx. Every error passes through leaseError(gated, err) (runner.go:266).
  - Only ErrLeaseUnavailable maps to ErrLargeSourceBusy (large_source.go:57-59).
  - A stop or a lost run lease during the wait comes back as `large-source gate: %w` around ctx.Err(), so errors.Is(context.Canceled) holds. runTask then maps it through LeaseLost(ctx) first, or treats it as a stop. This matches the design.
- G1 Queue: tries once (wait 0 → DistributedLock.AcquireWithin makes one SetNX, then returns false), before SourceBytes (enrichment.go:786 → 803). Errors go through leaseError(gated, ...) (enrichment.go:797).
  - The ErrLargeSourceBusy case sits after the LeaseLost and ErrNotAdmitted cases and before `attempts+1 >= MaxEnrichmentRetries`. It returns MarkerLeft, nil, so retry_count is not written.
  - ErrLargeSourceBusy wraps neither errLeaseLost nor ErrNotAdmitted (it is a plain errors.New).
- Wiring:
  - fork_document.go:128-133: LargeSourceLock = kvrocks.Get().NewLock(key, "", 5m, wait), the same form as VisionLock and CollectionLock (fork_document.go:104-109), with LockTTL 5m and LockRenewEvery 1m.
  - fork_enrichment.go:268-269: the backfill takes runner.LargeSourceLock, runner.LockTTL and runner.LockRenewEvery, so it uses the same Kvrocks key and lock.
  - SlotLock.Shared(ctx, 1) → hold → holdSplit: a lapse cancels with errLeaseLost.
- G2 arithmetic, checked by hand:
  - (536,870,912+2)/3*4 = 715,827,884
  - +8 MiB = 724,216,492
  - +64 MiB = 791,325,356
  - Old fsize 4×128 MiB = 512 MiB = new MAX_FILE (today's value, as the design requires).
- G2 pins and comments: the moved pins match the design's list.
  - vision_test.go:277-279; test_canonical_index_vision.py:182-186 (adds the literal MAX_SOURCE and MAX_INPUT); test_canonical_query.py:1433-1434 (MAX_FILE).
  - document_reparse_test.go:630/636 (536,870,912 / 536,870,913).
  - large_source_test.go:104-109 (literal 536,870,912, largeSource 128 MiB < maxSource, 48h).
  - Comments at sidecar.go:28-29/40, canonical.py:18-22 and canonical_index.py:34 are updated.
  - No stale 134217728, 254454444 or 187345580 literal remains in Go, the sidecar .py files, CANONICAL.md or the RFC. The only stale literals are in the rebase prompt (F1).
- Pin cells vs design G1: each cell has a pin.
  - small: :112
  - large, success and failure: :125
  - second waits, then proceeds: :149
  - timeout busy with no plan, purge, ledger or sidecar event: :170
  - stop during the wait: :191
  - lost gate during a range: :221. It asserts LeaseLost(Background, err) and !Canceled, so it bites on a dropped leaseError.
  - Queue busy without a plan: :319
  - ResolveMarker over 4 passes, from 0 and from Max-1: :329-339
  - Queue with a nil lock: :347
  - Run with a nil lock: :253
  - Extra: Queue with a lost gate: :369
  - Mutant outputs exist in the scratchpad's u2mut/ directory. I did not re-run them.
- Declared deviations, all acceptable:
  - largeSource is a var: the pin fixes its value at 128 MiB.
  - Per-marker Warn on a nil lock: production always wires the lock, so this only fires on a misconfiguration.
  - Run nil-lock → errNoLargeSourceGate (FAILED): this is what the design text actually says ("fails the run before SourceBytes"), so it is not a real deviation.
  - "index call" in the leaseError text: log wording only.
- Lock order (obvious-level only): the gate is taken inside the run lease and before any vision or tenant lock. No holder of a later lock takes the gate (only Run and Queue call holdLargeSource). Deferred to the astra pass.

## Tests touched
- Go: large_source_test.go (new), vision_test.go, document_reparse_test.go.
- Python: test_canonical_index_vision.py, test_canonical_query.py.
- Not run by this review: Go suites and lab-image modules (implementer reports them green). Codex ran 3 Python input-cap tests (pass) and vendor_tool verify (1,331 files OK) in its read-only sandbox.

## Verdict
SHIP with fixes. G1 and G2 match the design, and every design pin cell has a pin. The fixes are docs only (F1, F2), plus an optional tightening of one pin (F3). No code defect.
