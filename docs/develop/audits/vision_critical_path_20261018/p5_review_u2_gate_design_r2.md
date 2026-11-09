Reviewer: codex gpt-6.1-sol (profile: default), plus an in-model review run alongside it; every finding checked against the code
(Codex raw output: /tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/u2_r2_codex.out. Codex exited 0. `git status --short` in /home/jo/rf/ragflow_go-p5bounds shows only the untracked design and review files plus .codegraph/ and .serena/, so the worktree is unchanged.)

# Review round 2 of 2: p5_u2_gate_design.md v2 (does v2 resolve F1-F9, and does v2 add any defects?)

## Impact checked
- CodeGraph is initialized in the worktree. Codex ran `codegraph` impact, callers and callees on ResolveMarker, EnrichmentBackfill.Queue, Runner.Run, SourceBytes, maxSource and MAX_SOURCE. I re-ran the callers check myself:
  - `codegraph callers Queue`: only ResolveMarker (enrichment_marker.go:157).
  - `codegraph callers SourceBytes`: Store.SourceBytes is called by Run (runner.go:254) and Queue (enrichment.go:776). The other definitions are test fakes.
  - `codegraph callers ResolveMarker`: sweepForkEnrichmentMarkers plus tests.
- Construction of EnrichmentBackfill: grep found exactly one site, `&forkrun.EnrichmentBackfill{Planner: runner.Sidecar, Store: runner.Store, ...}` at service/fork_enrichment.go:268. That struct (enrichment.go:713-720) has no lock field.
- Lease and cancellation path, read in full: SlotLock.Shared(slots=1) -> hold -> holdSplit (vg_lease.go:149-195), LeaseLost (lease.go:60), leaseError (sidecar.go:556). runTask classifies errors at ingestion_service.go:910-960: LeaseLost(ctx, err) at :944 leaves the task for redelivery; context.Canceled at :948 marks it STOPPED. ProcessSidecar.Plan and Canonical (sidecar.go:160, 164) return the call error unwrapped. Only Index applies leaseError (sidecar.go:200, 223, 253, 296). runner.go never calls leaseError or LeaseLost.
- Grep sweep for G2 literals (128<<20, 134217728/9, 187345580, 254454444, 178956972, "128 MiB") over internal/, the sidecar's top-level *.py, CANONICAL.md and the RFC. The vendor tree was excluded.

## Findings

R2-1 UNIT G1 VERDICT FIX (VERIFIED; Codex and in-model agree)
REASON: v2 says "the rest of the run uses the gate's context", so the gate context is a child of the context runTask holds. When the gate lease is lost after it was acquired, holdSplit cancels only that child, with cause errLeaseLost. A Plan or canonical call running at that moment returns a bare context.Canceled, because only Index translates the cause. runTask then checks LeaseLost(ctx, err) against its own parent context, whose Cause is nil, so that check fails. The error does match errors.Is(err, context.Canceled) at :948, and the task is marked STOPPED with "Task stopped by user." That contradicts the design's "a lost gate lease gives LeaseLost" and lease_test.go:18. The design states the outcome but not the mechanism.
EVIDENCE: p5_u2_gate_design.md:40-41, 63; vg_lease.go:149-195; lease.go:60-62; sidecar.go:160, 164, 556-558; ingestion_service.go:944-957; runner.go (no leaseError).
SCOPE: G1 text and its pin. Run (and Queue) must translate their return at one exit with `leaseError(gateCtx, err)`. The pin must call Run with a plain parent context, cancel the gate lease mid-plan, and assert that the returned error satisfies `LeaseLost(parentCtx, err)` and is not `context.Canceled`. A pin through `LeaseLost(gateCtx, …)` passes trivially and does not count.

R2-2 UNIT G1 (Queue, F2) VERDICT FIX (VERIFIED)
REASON: The placement is correct as far as the switch goes. Queue returns ("", "", err) on failure (enrichment.go:776-778 pattern), so a busy gate misses every earlier case:
- outcome is not Queued;
- queueErr is not nil;
- the pass context is live;
- LeaseLost is false, provided ErrLargeSourceBusy wraps neither errLeaseLost nor ErrNotAdmitted.
Two gaps remain:
(a) "A case before the retry count" can be read as either before `case attempts+1 >= MaxEnrichmentRetries` (:175) or before the Updates fallthrough (:177). The pin starts at retry_count 0, and 0+1 >= 3 never fires, so both placements pass it. A marker that already has two real failures is then deleted as MarkerExhausted by the wrong placement.
(b) Wiring names only `Runner.LargeSourceLock`. EnrichmentBackfill is built once (fork_enrichment.go:268) from runner fields and has no lock field. The design gives no field, no wiring and no nil-lock rule for Queue. If a nil lock returns a plain error, ResolveMarker counts it, and the marker of every large document is exhausted after 3 passes, which is the same failure F2 described.
EVIDENCE: enrichment_marker.go:157-185; enrichment.go:713-720, 746-814; service/fork_enrichment.go:268; p5_u2_gate_design.md:49-51, 58-59, 64-65.
SCOPE: G1 text and pins. Name the case explicitly: before `case attempts+1 >= MaxEnrichmentRetries`. Add a pin cell that starts at retry_count = MaxEnrichmentRetries-1, held for 2 or more passes, so the marker stays and the count does not change. Add `EnrichmentBackfill.LargeSourceLock`, set at fork_enrichment.go:268 from the runner. State the nil-lock rule for Queue and pin it, or derive the lock from the runner. State that ErrLargeSourceBusy wraps neither errLeaseLost nor ErrNotAdmitted. State that Queue holds the gate through Plan and releases it at return.

R2-3 UNIT M VERDICT FIX (Codex said BLOCK; downgraded after checking)
REASON: The acceptance rule tests anon + shmem against 16 GiB, but the cgroup limit is charged on memory.current. That total also includes non-reclaimable kernel charges: pagetables, kernel_stack, sock, slab_unreclaimable and percpu. These are normally hundreds of MB, not GiB, which is why this is FIX and not BLOCK. Still, as worded, the rule does not prove "a 4 GiB margin under 20 GiB". Round 1's F8e asked for anon and shmem to be read so that page cache is excluded, not to drop the kernel charges.
EVIDENCE: p5_u2_gate_design.md:87-88, 93, 98; memory.stat on kernel 5.15 exposes those counters.
SCOPE: M text. Make the threshold anon + shmem + kernel (the memory.stat kernel components), or memory.current minus file, and keep anon + shmem for the scaling.

R2-4 UNIT M VERDICT FIX (VERIFIED, Codex)
REASON: The window "plan to last index range" starts after SourceBytes (runner.go:254) and the base64 build (:264). Both happen before the plan call (:272), and the Go-side source copies peak there. F8b asked for the whole run.
EVIDENCE: p5_u2_gate_design.md:90-91; runner.go:254-272.
SCOPE: M text. Sample from the gate's acquisition, or the task start, until Run returns. Report the source-read and base64 phase as its own row.

R2-5 UNIT M VERDICT NOTE (VERIFIED)
REASON:
(a) "Four ordinary TCM-sized documents ... for the whole measured window": a 3-13 MB PDF finishes in minutes and the large run takes hours, so four documents cannot cover the window. The design needs a re-queue loop or a fixed queue depth that keeps four workers busy.
(b) "Extrapolated peak" should be defined as control peak + scaled increment, not the scaled increment alone.
(c) Per-kind peaks need a way to map each pid to a call kind. The bootstrap's argv[1] is the mode.
EVIDENCE: p5_u2_gate_design.md:89-90, 96-99.
SCOPE: M text.

R2-6 UNIT G2 VERDICT NOTE (VERIFIED)
REASON: The pin list is complete (Codex and the grep sweep agree; test_canonical_index_vision.py:182's 178956972 is inside 181-183). The literal sweep found two more things:
- Two numeric comments go stale: sidecar.go:39 "(254,454,444)" and canonical_index.py:34 "pinned at 254,454,444". The design lists only the "128 MiB" comments.
- test_canonical_enrich.py:188 allocates c.MAX_INPUT+1 bytes symbolically. It needs no edit, but the lab-image unittest run grows from about 187 MB to about 724 MB per allocation, and to about 1.4 GB transient with the concatenation.
EVIDENCE: sidecar.go:39; canonical_index.py:34; test_canonical_enrich.py:188.
SCOPE: G2 comment list; a line in Order and verification about test memory.

R2-7 UNIT G1 (F1) VERDICT NOTE (VERIFIED)
REASON: The claim is narrowed correctly. "Recorded gap" exists only in the design itself: there is no FetchBinary entry in docs/develop/production_bug_register.md or go_migration_execution.md, in the worktree or in the main checkout.
EVIDENCE: grep for FetchBinary in both files: no hits.
SCOPE: One ledger or register line when the diff lands. Upstream Go code is lab-only, so the ledger is the natural home.

## F1-F9 disposition
| Finding | Disposition |
|---|---|
| F1 | RESOLVED (claim narrowed). The gap is recorded only in the design (R2-7). |
| F2 | PARTIAL. The switch placement is correct. The pin cannot tell the two placements apart, and Queue's lock wiring and nil rule are missing (R2-2). |
| F3 | RESOLVED. "No fork-output write" distinguishes the start writes correctly. |
| F4 | RESOLVED. Held worker, non-FIFO starvation and one-at-a-time re-admission are stated. |
| F5 | PARTIAL. Stop during the wait leads to ctx.Err() and STOPPED (:948). Run-lease loss during the wait leads to parent Cause and redelivery (:944). Only ErrLeaseUnavailable becomes Busy, mirroring sidecar.go:186-190. Gate-lease loss after acquisition is not mapped (R2-1). F5b got only a log line, which is acceptable as optional. |
| F6 | RESOLVED. Numbers verified: 536870912 / 724216492 / 791325356; fixture 536870913; base64 summand 715827884. Two stale comments (R2-6). |
| F7 | RESOLVED. MAX_FILE = 512 MiB is today's 4 x 128 MiB, so the pin moves to MAX_FILE. |
| F8 | PARTIAL. (c), (d) and (e) are in. (b) misses the source-read phase (R2-4), the threshold misses kernel charges (R2-3), and (a) is not feasible as worded (R2-5a). |
| F9 | RESOLVED. NATS 95-104 / 277-285; about 14 minutes; no MaxAge. |

## Verified clean
- G2 arithmetic, recomputed: (S+2)//3*4 + 8 MiB = 724,216,492; plus 64 MiB = 791,325,356; S = 536,870,912. Admission message `outside 1-%d` at admit.go:364 uses maxSource. InputLimit = maxIndexRequest at runner.go:638 and enrich.go:194. DOC_MAXIMUM_SIZE = MAX_SOURCE at canonical_bootstrap.py:401, and the stdin read uses max(MAX_INPUT, INDEX_MAX_INPUT)+1 at canonical.py:499. All follow by formula.
- RLIMIT_FSIZE: today 4 * MAX_SOURCE = 512 MiB (canonical_bootstrap.py:290), so MAX_FILE = 512 MiB keeps today's value. test_canonical_query.py:1433 is the pin.
- The F5 mapping during the wait, both cells: a stop leads to STOPPED, and a run-lease loss leads to redelivery.
- Cited lines checked: ingestion_service.go:584 (leaseForkRun), sharepoint.go:44 (256 MiB), admit.go:361-364.
- Lock order: not reopened (round 1 clean).

## Tests touched
None (read-only design review).

## Verdict
- G1: SHIP with fixes. R2-1 (gate-lease cause translation plus a parent-context pin) and R2-2 (exact case placement, a retry_count=2 pin cell, EnrichmentBackfill lock field, wiring and nil rule) go into the design text before implementation. No further review round is needed for text-level fixes; the astra pass on the diff already planned for G1's failure mapping should check R2-1 explicitly.
- G2: SHIP (with G1, same diff). Update the two stale comments (R2-6).
- M: SHIP with fixes. Threshold on non-reclaimable total (R2-3), window from the source read (R2-4), a sustained ordinary load and the extrapolation definition (R2-5).

## Remaining risk
- R2-1, a lost gate lease reported as a user STOP: a regression the design would introduce if implemented as worded. It is caught only if the pin is written against the parent context.
- R2-2b, large-document markers exhausted by a nil or unwired Queue lock: a regression the design would introduce.
- M accounting and window gaps: measurement-only, with no runtime effect. If missed, they could under-state the peak by a few hundred MB (kernel) plus the source-read phase.
- The ungated non-fork FetchBinary read of sources over 128 MiB: pre-existing, upstream code, excluded from the claim and not yet in the ledger.
- Docling/tmpfs (one 512 MiB copy fills half the tmpfs; SIGXFSZ above 512 MiB): pre-existing limit, recorded; TCM does not use Docling.
