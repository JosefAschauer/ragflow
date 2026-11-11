# Design: U2, exclusive large run (P5, 2026-11-11, v2)

v2 folds the sol r1 review (`review_u2_exclusive_r1.md`, 13 findings, SHIP WITH FIXES; no deadlock and no missed
spawn found). Operator decision on finding 7 (2026-11-11): the backfill exception is accepted. No round 2 of the
design; the code gets sol and one astra pass, so the pins and units below are written for the implementer's brief.

Operator decision 2026-11-11: **"Exclusive now, adaptive later."** Rule, stated exactly: **a large document's parse
run (`Runner.Run`) is exclusive: no other sidecar child in the ingestor overlaps its source read or any of its
children.** Exception, accepted: a large document's backfill `Queue` plan (`enrichment.go:786`) holds the gate with
shared only; its cost is one plan child (619 MiB at 270 MB in M) plus about 2.33 × source in the Go heap (the source
and its b64, `enrichment.go:803` and the request). A rule derived from the gate, not a number. Measured basis:
`f9478b05` alone peaked at 8.51 GiB non-reclaimable, `/tmp` 262 MiB, `oom_kill 0` (`p5_u2_measurement_m.md`, "The
f9478b05 run"; M's "alone" segment excluded the plan and ranges 0-8, which `69f1d25c` measures for the first time).
The adaptive admission (`p5_u2_fewer_workers_design.md` v2, sol r2 DO NOT SHIP, `ba79a71a4`) is a later track.
Design only; no code, no lab change.

The invariant precisely (finding 8): exclusive is taken after the gate and released before it, so while the large
run holds the gate and **drains**, an in-flight shared holder that is still waiting on a vision or tenant lease can
still spawn its child; none of those children overlaps the large run's `SourceBytes` or any child of its own, which
is what the 8.51 GiB basis measured. "No child starts while the gate is held" is not the invariant.

## 1. Enumeration: every path that starts a sidecar child (reviewed before code)

One spawn point in the ingestor process: `runProcess` (`internal/visioncanonical/caller.go:66-102`). Every ingestor
child reaches it through one `*forkrun.ProcessSidecar`, built once per process in `newForkRunner`
(`internal/ingestion/service/fork_document.go:91-112`, under `forkRunner()`'s `sync.Once` `:44-52`): the runner's
`Sidecar` and `Enricher` (`:114-115`), the backfill's `Planner: runner.Sidecar` (`service/fork_enrichment.go:268`),
the VG sweep's `runner.Sidecar.(visualGraphBuilder)` (`service/fork_visual_graph.go:94`). The only other
`ProcessSidecar` literal is `forkeval/abstain/wire.go:123`, built by the standalone `--fork-abstain` process. So a
process-local lock on that object reaches every in-process path:

| Path | Chain (file:line) | How the rule reaches it |
|---|---|---|
| plan, parse | `Runner.run` `forkrun/runner.go:307` → `ProcessSidecar.Plan` `sidecar.go:161` → `CallPlan` `plan.go:128` | the large run holds exclusive before its own plan; an ordinary plan takes shared |
| plan, backfill, document above `largeSource` | marker sweep `fork_enrichment.go:274` → `ResolveMarker` `enrichment_marker.go:158` → `Queue` `enrichment.go:786` (gate try-once, wait 0) → `queueSource :801` → `Plan` | gate busy (a large `Run` holds it) → `ErrLargeSourceBusy`, marker left, not counted (`enrichment_marker.go:171-174`, today); gate free → shared only (the accepted exception) |
| plan, backfill, document at or below `largeSource` (finding 6) | the same chain; `holdLargeSource` returns `ctx` without a gate (`large_source.go:47-48`) | its plan takes shared and waits behind a large run for hours, while `ResolveMarker` holds that document's run lease (`enrichment_marker.go:139`) and the marker sweep, one serial goroutine (`fork_enrichment.go:230-287`), stalls with it: accepted (markers are background, never counted for a shutdown, `:166-168`); pinned below |
| canonical, head | `run :378` → `canonicalRange :443` → `ProcessSidecar.Canonical` `sidecar.go:172` → `Call` `caller.go:46` | shared in `Canonical`; the large run's own heads pass under its exclusive |
| canonical, look-ahead | `lookahead.fill :164-234` (budget grant `:180`, slot `:193`) → `start :257-263` → the same `Canonical` | shared in `Canonical`, same entry, taken while the grant and the slot are held; the large run never has a look-ahead (`lookahead.go:83`) |
| index (+ its render grandchild, `pdf_render_isolated.py:127-128`, same process group) | `run :414` → `indexRange` → `ProcessSidecar.Index` `sidecar.go:184` (vision lease `:197-206`, tenant lock `:228`, spawn `:256`) → `CallIndex` | shared at the top of `Index`, before the vision lease; the grandchild lives inside the parent's call and dies with its group (`process_linux.go:25-30`) |
| enrich | `handleForkEnrichment` `fork_enrichment.go:126` → `Runner.Enrich` `runner.go:196` → `ProcessSidecar.Enrich` `forkrun/enrich.go:235` → tenant lock exclusive `:274` → `CallEnrich` | shared at the top of `Enrich`, before the tenant lock |
| visual graph | sweep build `fork_visual_graph.go:347` (under `forkvg_<kb>`) → `ProcessSidecar.VisualGraph` `forkrun/visualgraph.go:161` → `CallVisualGraph :205` | shared after the precondition checks (`:163-169`) and before the build lease object; a wait error is classified by the existing switch (finding 1, below) |

Same cgroup, other process (a process-local lock cannot reach them; the procedure does):

| Path | Evidence | Procedure |
|---|---|---|
| `--fork-abstain=export/ab` | `cmd/fork_abstain.go:40` `runForkAbstain`, standalone (`cmd/ragflow_server.go:281-282`: "a standalone command and combines with no mode flag"), run in the ingestor container (`wp9_u11_design.md:30`); children via `forkrun/abstain.go:93` → `CallAbstain` | preflight: no `--fork-abstain` process in the container; none started while a large run holds the gate (operator rule, `ps` inside the container) |
| operator `docker exec` probes | M's `tmp1s.sh` and `cleanup.sh` run inside the container; the memory samplers read the cgroup from the host | keep probes to `df`/`ls`/`cat` |

Not under the ingestor's cgroup (API container, `compose.go-app.yml:64`): the admission, validation, retrieval and
answer pools (`worker.NewPool` only under `internal/server/api`), `forkquery/worker/process.go:78`. Serena
`find_referencing_symbols`: `Sidecar` → `Runner.Sidecar`; `EnrichSidecar` → `Runner.Enricher`; `canonicalFunc` →
`lookahead` and the budget tests. No spawn entry calls another (no nested shared). Fork-run writer: `Runner.Run` ←
`runForkDocument` `fork_document.go:248` only.

## 2. Mechanism: a process-local exclusion lock on the one `ProcessSidecar`

`ChildExclusion` (`forkrun/exclusion.go`, new), one per process, a field of `ProcessSidecar` with no nil-safe
default: a nil `Exclusion` makes every entry return `errNoChildExclusion` (loud, as `errNoLargeSourceGate`).
`Runner` holds no second field: `Run` reaches the lock through an optional interface on its `Sidecar`
(`interface{ Exclusion() *ChildExclusion }`); a large document on a `Sidecar` without it fails before `SourceBytes`
with `errNoChildExclusion` (finding 2: one instance by construction).

- **Shared** at the top of the five entries (`Plan`, `Canonical`, `Index`, `Enrich`, `VisualGraph`), before any
  Kvrocks lease, released when the boundary call returns (shared's `defer` is registered first in each entry, so it runs
  last: shared outlives the leases taken under it).
- **Exclusive** in `Runner.Run` right after `holdLargeSource` returns (`runner.go:274-278`), under `gated`, only when
  the document is above `largeSource` (the same test `holdLargeSource` makes, `large_source.go:47`), deferred before
  the gate's `release` so it is released first, and before `r.run` reads the source (`:281`, `:290`). One placement
  (finding 10). The context `Run` passes to `r.run` carries the holder token (an unexported type); every entry reads
  it, and a shared take under the owner's token passes, so the large run's own plan, canonical and index children
  run under its exclusive.
- **Writer preference**: a pending exclusive blocks new shared takes, so in-flight shared holders drain and the
  large run starts next. A pending exclusive that is cancelled (stop, lost gate lease) clears the preference at once
  (finding 3).
- **Context-aware waits** (a mutex with channels, not `sync.RWMutex`); a wait ends with `context.Cause(ctx)` of the
  caller's context, so a lapsed lease is `errLeaseLost` from the lock itself, before any caller's wrap (finding 3:
  that is the layer the bare-Canceled mutant is pinned at).

Why not "take the whole budget B": `ChildBudget` counts fork runs after their plan (`runner.go:384` vs the plan at
`:307`) and look-ahead calls (`budget.go:88-97`); it never sees the plan child, the backfill plan, enrich or the VG
build. Why not the gate itself: a lab-wide Kvrocks lease, one holder, not FIFO (`slot_lock.go`); a lab-wide
exclusion would block the API's pools, which share no cgroup with the ingestor.

**Lock order (rebase invariant L26 gains one step, finding 5):** run lease → large-source gate → [for a look-ahead
call: budget grant, then look-ahead slot] → **child exclusion (exclusive for a large `Run`; shared for every spawn)**
→ vision lease → tenant lock. The enrichment row lease and the `forkvg_<kb>` build lease are the callers' contexts,
taken before shared (per-document and per-KB keys). L26's sentence "a slot is held only around one canonical call,
never while another lock is acquired" becomes "never while a Kvrocks lock is acquired; the process-local child
exclusion is taken under it". Shared is never taken under the vision lease or the tenant lock (the deadlock pin).

**Deadlock and starvation, checked:**
- A large `Run` waiting exclusive holds its NATS worker, its run lease (renewed) and the gate, nothing else (no
  vision lease, no tenant lock until its own index runs under exclusive, when no other child is in flight).
  In-flight shared holders need none of those: they hold shared and, inside, the vision lease or the tenant lock,
  released before shared. The writer gets exclusive once they return: no cycle.
- Ordinary runs blocked at shared hold: their NATS worker, their run lease, and their payload in the Go heap
  (finding 12): at the plan's shared take the source and its b64 (`runner.go:290, 300`, 2.33 × source); at a
  canonical's, the range request too (`:449-455`, 3.7 × source); with C=1 one run may also hold a look-ahead request
  (+1.33 ×). Ordinary sources go up to `largeSource` 128 MiB: four blocked runs ≈ 4 × 128 MiB × 3.7 = 1.85 GiB of
  payload beside the 8.51 GiB basis, under 16 GiB; payload only, not a heap bound (GC slack on top). A blocked
  look-ahead also holds its grant and slot (preemptable, `budget.go:50-63`; a cancelled wait returns preempted,
  `lookahead.go:270-271`). They hold no vision lease and no tenant lock: no cycle.
- Drain bound (finding 4): shared spans the lease waits taken under it, so the large run's wait is at most the
  longest in-flight entry: `Canonical` 81 min (`CanonicalBudget`, `sidecar.go:43`); `Index` up to `VisionWait` 3 h
  + the tenant wait `IndexBudget` 3 h (`:87, :325`) + the call 3 h = 9 h; `Enrich` the tenant exclusive wait 3 h
  (`enrich.go:274`) + `EnrichBudget` 3 h = 6 h; `VisualGraph` its tenant wait + 24 h (`sidecar.go:48`). In practice
  minutes (M: 73-109 s per child); hours only with an enrichment or a VG build in flight, which the re-parse
  preflight excludes. `LargeSourceWait` 48 h bounds the gate acquisition only, not the drain. No new timeout.
- Two large documents: the second waits at the gate, never at the exclusion. `Queue` holding the gate for seconds
  while a large `Run` waits at it: unchanged.
- Starvation of ordinary runs: bounded by the large run's length (hours). With K=5, one large run plus four blocked
  ordinary runs occupy every worker; NATS holds the rest (`MaxAckPending` 131,072; heartbeats keep the four alive).

**Waits, stop, cancel, lost lease (finding 13):**
- In a run, a wait error reaches `Run`'s `leaseError(gated, err)` (`runner.go:282`) and `runDocumentTask`'s return
  in `runTask` (`ingestion_service.go:943-957`): a lost run lease → `errLeaseLost` → "leaving for redelivery"
  (`:944-946`); a user stop → `context.Canceled` → "cancelled during pipeline", STOPPED (`:948-956`). Never a bare
  `context.Canceled` for a lost lease: the lock returns `context.Cause`, and `leaseError` converts again at `Run`.
- The exclusive wait runs under `gated`: a stop → context error; a lost gate lease → `errLeaseLost` (gate design
  R2-1).
- `Enrich`: a wait error returns through `Runner.Enrich` and the enrichment task's existing mapping
  (`fork_enrichment.go:126-165`). `VisualGraph` (finding 1): `run.Outcome` starts as `VisualGraphFailed`
  (`visualgraph.go:162`) and is classified only after the call (`:225-246`), so a wait error must go through the
  same classification before returning: lost lease (`LeaseLost(ctx, err)`) → `VisualGraphLeaseLost` with
  `errLeaseLost`; `ctx.Err() != nil` → `VisualGraphShutdown`; nothing else can end the wait. The sweep then writes
  `shutdown` or counts the lost lease (`fork_visual_graph.go:425-447`), never `failed`. Latent in the lab: the VG
  sweep is off (`visual_graph_sweep` absent from the live config, default false, `ingestor_config.go:115`).
- Backfill plan of a small document blocked at shared (finding 6): an ingestor stop ends the wait with the context
  error, `ResolveMarker`'s `ctx.Err() != nil` case gives `MarkerLeft`, not counted (`enrichment_marker.go:166-168`).
- Every wait in a run keeps the task RUNNING with its heartbeat (`ingestion_service.go:46-52`); progress does not
  move. Nothing on the DB side fails or stops a RUNNING `ingestion_task` by age: `internal/service/
  ingestion_task_service.go`, `internal/dao/ingestion_task.go` and the ingestor have no staleness sweep (grep for
  `update_time <`, `TIMESTAMPDIFF`, stale/orphan/reap/age names finds only write timeouts and the stale Redis
  cancel flag, `ingestion_service.go:927-935`); `ScheduleCreatedTasks` moves CREATED to SCHEDULED only (`:281`). A
  run blocked for hours therefore needs no refresh beyond the NATS heartbeat.
- Restart while exclusive is held: the lock dies with the process, the gate lapses after `LockTTL` 5 min
  (`fork_document.go:133`), the redelivered run retakes the gate and then exclusive; blocked runs are redelivered
  the same way (`:914, :950`).

**What the user sees:** one Info line when a spawn waits behind a large run, `fork profile: child waits for the
exclusive large run` with `doc_id`, `kind`, `large_doc_id`, and one at the end with the wait in seconds; one line
when the large run waits to drain, `fork profile: large run waits for N children to return` with `doc_id` and the
kinds; the gate's existing line (`large_source.go:54`) stays. The ingestion task's progress text is unchanged.
While ordinary runs are blocked they hold their run leases, so a user delete, re-parse or purge of those documents
is refused as busy for the duration (the recorded gap the gate design lists for a waiting large run, now for up
to four unrelated documents during a large run); a user stop still ends the wait.

## 3. No new hardwired number

`largeSource = 128 MiB` (`large_source.go:30`) stays exactly as it is: pre-existing; its move to a setting is part
of the later adaptive track (v2 A8). No wait bound, child count or size enters this design; the only new state is
the lock. The 16 GiB and 768 MiB measurement gates and the watchdog thresholds are harness numbers from the gate
design, reused as such.

## 4. Pins (one per cell) and mutants

Layer: `exclusion_test.go` pins the lock alone (E1); `sidecar_test.go` / `enrich_test.go` / `visualgraph_test.go`
pin the entries on a real `ProcessSidecar` with a stub `Command` (the existing stub-executable helpers, as
`TestProcessSidecarCanonicalPassesTheWorkdirOnACopyOfTheCommand`, `lookahead_test.go:690`); `runner_test.go` / `large_source_test.go` pin
`Run` with the recorded sidecar that implements `Exclusion()` (finding 2).

| Cell | Pin |
|---|---|
| E1 shared/shared | two shared holders overlap |
| E1 exclusive waits for holders | exclusive taken only after every shared holder released; the drain count logged |
| E1 writer preference | a shared take after a pending exclusive waits, even with other holders in flight |
| E1 pending exclusive cancelled | after its ctx is cancelled, a new shared take proceeds at once (finding 3) |
| E1 holder token | a shared take under the exclusive owner's token passes; a shared take with another or no token waits |
| E1 wait + stop | returns the context error; `LeaseLost` false |
| E1 wait + lapsed lease | returns an error with `errors.Is(err, errLeaseLost)` true and `errors.Is(err, context.Canceled)` false, from the lock itself |
| E2 nil lock | `ProcessSidecar{Exclusion: nil}`: every entry returns `errNoChildExclusion`, no child spawned; `Run` with a `Sidecar` lacking `Exclusion()` refuses a large document before `SourceBytes` |
| E2 each entry holds shared while its child runs | `Plan`, `Canonical`, `Index`, `Enrich`, `VisualGraph`: holder count ≥ 1 from before the spawn until after the child returns (stub child that blocks until released) |
| E2 shared before the leases | `Index`: an exclusive pending while the entry waits on the vision lease is impossible: the entry is blocked at shared, holds no lease (fake `VisionLock` records order); `Enrich`: same with the tenant lock |
| E2 deadlock cell | an ordinary `Index` already holding the vision lease while the large run waits exclusive completes; then the large run proceeds |
| E2 large run | exclusive taken after `holdLargeSource` and before `SourceBytes` (recorded store notes the order); released when `Run` returns, before the gate; on success and on failure |
| E2 large run's own children | plan, canonical and index pass under its exclusive (stub child; holder token on the context) |
| E2 ordinary arrives under exclusive | waits; the wait line logged with both ids; starts after `Run` returns |
| E2 large arrives during an in-flight child | waits; the drain line logged; starts right after that child returns |
| E2 ordinary wait + stop / lost run lease | `Run` returns the context error / `LeaseLost(parentCtx, err)` true and `errors.Is(err, context.Canceled)` false |
| E2 large wait + stop / lost gate lease | context error / `errLeaseLost` through `leaseError` |
| E2 backfill, large document | `Queue` with the gate held → `ErrLargeSourceBusy`, no plan child (existing pin); gate free → plan under shared only, no exclusive (the accepted exception, finding 7) |
| E2 backfill, small document | plan blocked behind a large run; ingestor stop → `ResolveMarker` returns `MarkerLeft`, `retry_count` unchanged (finding 6) |
| E2 VG wait + stop / lost lease | `Outcome` `VisualGraphShutdown` / `VisualGraphLeaseLost`, never `VisualGraphFailed`; no wipe (finding 1) |
| E2 look-ahead blocked, then preempted | returns preempted; slot and grant released |
| E2 run stopped while its look-ahead is blocked | the wait is on the pool-derived context (`start :261-263`), `ahead.stop()` (`:304-310`) returns; slot released |
| E2 two large runs | the second waits at the gate; the exclusion sees one owner |

Mutants (each must fail a named pin): take exclusive after `SourceBytes`; release exclusive after the gate, or before
`Run` returns; drop writer preference; keep the pending count after a cancelled exclusive (the "pending exclusive
cancelled" pin); take shared after the vision lease in `Index` (the "shared before the leases" pin); forget shared
in `VisualGraph` or `Enrich` (the holder-count pins); make a nil `Exclusion` a no-op (the nil-lock pin); wait with a
plain `sync.RWMutex` (the stop pin hangs); wait on a context that is not the caller's (the look-ahead stop pin
hangs); return `ctx.Err()` instead of `context.Cause(ctx)` from the wait (the lapsed-lease pin); return a VG wait
error before the classification (the VG pin reads `Failed`).

## 5. Procedure: the re-parses, one at a time

Deploy (the r35/WP9 recipe, ledger 2026-10-28 and 2026-11-11): build into a separate `GO_LAB_BUILD` root (lld 20,
builder image); `--api/--admin/--ingestor --help` inside `ragflow-go-lab-app:local`; preflight: 0 active
`ingestion_task` (CREATED/SCHEDULED/RUNNING/STOPPING), 0 `task` rows with a non-empty type and 0 ≤ progress < 1
excluding `visual_graph_due` (the two `visual_graph_due` rows are inert because the VG sweep is off in the lab: the
preflight relies on that, finding 11), 0 sidecar children, no `--fork-abstain` process; MySQL backup; previous
binary kept; copy the binary; recreate api, admin, ingestor (`--no-deps --pull never --force-recreate`); smoke one
retrieval per test dataset; log scan `byte drift|traceback|panic` = 0. No config change: K=5, B=5, C=1 stay.

`69f1d25c` (the measurement; byte-identical to `f9478b05`, same `content_hash`): fresh `OUTDIR` (r1 F1); M's
`sampler200.py`, `tmp1s.sh`, `gpu1s.sh`; `watchdog.sh` revised (finding 9): it takes the large document's id **and
its dataset id** per run (`a6b6a296` is in Psychology `119fa2d4…`; `StopParseDocuments` validates membership,
`document_parse.go:674`, so the TCM-hardcoded URL would stop nothing), an empty load set skips stage 1, and stage 2
(19.5 GiB non-reclaimable or 15 s of GPU above 23,500 MiB) posts the stop, checks the response for `"code":0`, and
retries every second until it succeeds, touching its marker only then; no keeper. Admit `POST /documents/ingest
{"doc_ids":[id],"run":1,"delete":true}` (its 3,318-chunk index is purged at admission; the content is held by
`f9478b05`); gate line within 60 s; no other child runs by construction, but a fork admission arriving meanwhile is
a blocked run holding its payload (section 2): the measurement is "alone" only if none arrives, otherwise the
blocked count and sizes are reported beside the peak. Wait for terminal. Read: non-reclaimable peak
(`memory.current − file`, and the composite beside it) against 16 GiB; `/tmp` max against 768 MiB; `oom_kill 0`;
COMPLETED; ledger rows = ranges (r1 F4), task-log steps = 2 × ranges; log scan 0; one retrieval smoke. Cross-check,
not a gate: chunk and token counts against `f9478b05`'s 25,395 / 617,129 (same bytes, same sidecar); a difference
is a finding to investigate. Prediction: about 8.5 GiB, 262 MiB, 9.6 h.

Sequencing (finding 11): each re-parse is followed by its own `artifact_enrichment` task (`f9478b05`: created
02:27Z, ended 03:55Z, "lane: capped"), an enrich child under shared only, outside the rule and unmeasured for a
25k-chunk document; the samplers stay on through it and its peak is reported; the next admission waits until that
row is terminal (the preflight's typed-row count is 0 again). Then `99569ec4` (198 MB), `c804462f` (227 MB),
`a6b6a296` (289 MB, Psychology, `fork-python-v1`, Docling; its 380-chunk index is purged at admission), each with the
same preflight, samplers, watchdog (dataset id per document) and reads. Failure state: a watchdog stage,
`oom_kill > 0`, or FAILED/STOPPED → stop the queue, record, back to the operator; a FAILED document has no index
until re-run. Ordinary uploads during a large run wait (RUNNING, no progress) and resume when it ends; a second large
upload waits at the gate.

## 6. Units

| Unit | Job | Input | Output | Failure state |
|---|---|---|---|---|
| E0 | the enumeration above, reviewed (done, r1) | code | section 1 | a spawn path missed → added before E1 |
| E1 | `ChildExclusion` in `forkrun/exclusion.go`: `Shared(ctx) (release, error)`, `Exclusive(ctx) (ctx with token, release, error)`, writer preference, cancel clears pending, `context.Cause` errors; `exclusion_test.go` with the seven E1 pins | — | the lock | a wait that ignores ctx fails the stop pin |
| E2 | wiring: `ProcessSidecar.Exclusion` (required, nil loud); shared at the top of the five entries with `defer` ordered after the lease releases; VG wait classified; `Run` takes exclusive after `holdLargeSource` through `Sidecar.(interface{ Exclusion() })`; the two log lines; pins of section 4 on the real `ProcessSidecar` with stub commands and on `Run` with the recorded sidecar; mutants killed | E1 | every row of section 1 covered | a `runProcess` caller in the ingestor without shared fails a holder-count pin |
| E3 | L26 text (the order above, the amended slot sentence), rebase prompt (`go_lab_rebase_prompt.md:1538-1541`), invariant verification entry | E2 | docs | — |
| E4 | sol review of the diff; one astra pass on E1+E2 only: lock order, cancel and writer-preference clearing | E1-E3 | SHIP | re-review capped at two rounds |
| E5 | deploy; `69f1d25c` with the reads above; its enrichment row to terminal | E4 | the measurement verdict | watchdog / OOM / FAILED → queue stops |
| E6 | `99569ec4`, `c804462f`, `a6b6a296`, each after the previous one and its enrichment are terminal | E5 PASS | four COMPLETED | as E5, per document |

## Impact checked

- `codegraph callers`: `runProcess`, `ProcessSidecar.{Plan,Canonical,Index,Enrich,VisualGraph}`, `CallAbstain`,
  `ChildBudget.{enter,tryAhead}`, `holdLargeSource` (Run, Queue), `Runner.Run` (runForkDocument), `canonicalRange`,
  `EnrichmentBackfill.Queue`, `ResolveMarker`; r1's `ProcessSidecar` literal sweep (`fork_document.go:91`,
  `forkeval/abstain/wire.go:123`) and method-value sites.
- Serena `find_referencing_symbols`: `Sidecar`, `canonicalFunc`; r2/r1: `EnrichSidecar`.
- Read: `caller.go`, `process_linux.go`, `runner.go:200-485`, `sidecar.go:68-340, 567-574`, `lookahead.go:20-310`,
  `budget.go`, `large_source.go`, `lease.go:55-66`, `enrichment.go:776-805`, `enrichment_marker.go:130-184`,
  `enrich.go:22-37, 262-286`, `visualgraph.go:150-250`, `fork_document.go:40-142`, `fork_enrichment.go:258-272`,
  `fork_visual_graph.go:20-37, 90-98, 420-450`, `cmd/fork_abstain.go:30-48`, `cmd/ragflow_server.go:278-286`,
  `document_parse.go:670-678`, `ingestion_service.go:195-434, 895-960`, `go_lab_rebase_prompt.md:1530-1545`, the
  ledger's deploy recipe, the live config (no `visual_graph_sweep` key), M's harness.
- Blast radius of the change (for the implementer's brief): `Runner.Run` (`runner.go:256-283`); the five
  `ProcessSidecar` entries; `newForkRunner` (one new field); the test fakes and literals of `ProcessSidecar`
  (`index_slots_test.go`, `slot_lock_test.go`, `sidecar_test.go`, `enrich_test.go`, `visualgraph_test.go`,
  `lookahead_test.go`) and the recorded `Sidecar` fakes of `runner_test.go`, `large_source_test.go`,
  `vision_test.go`, `budget_test.go`, `toc_test.go`, `admit_test.go` gain `Exclusion()`; the rebase prompt's L26
  text. No config, schema or wire change.

## Implementation and deploy (2026-11-11, main agent)

- Code: `lab/u2-exclusive` merged as `ca66971b3`. Commits:
  - `0aa9005f1` E1;
  - `f9c4a1596` E2;
  - `57a32a8a0` E3;
  - `8c04ccd14` E4 r1 fixes (astra: VisualGraph leaked a shared holder when the lease was lost after the take);
  - `db7d733ec` sol r2 Low.
  Reviews: `review_u2_exclusive_code_r1_{sol,astra}.md`, then `review_u2_exclusive_code_r2.md` (SHIP).
- Tests and mutants: 25 pins and 13 mutants, all killed. Full unit run: 166 ok.
- Design reconciliation: `ChildExclusion.wait` returns the bare `errLeaseLost` for a lost lease, and otherwise
  `ctx.Err()` wrapping the cause, so the look-ahead preempted classification (`lookahead.go:270-271`) holds. Sol r2
  verified every caller.
- Pre-existing, not this change: `TestIndexReturnsTheGatewayCacheRefusals` and
  `TestIndexChecksTheResultsTOCAgainstTheAdmittedPoint` fail only under `-race`, also on the base `ef377c8cc`
  (`flakyLock` never renews under a 1 s `LockTTL`).
- Deploy 18:10:07Z:
  - preflight: 0 active `ingestion_task`, 0 typed `task` rows, 0 sidecar children, no `--fork-abstain`;
  - build: build root `build-budget`, lld, binary `31c31c89d7c7e1bf`; help exits 1 with usage in every mode,
    including both `--fork-abstain` commands;
  - install: old binary `f3858e4e…` backed up as `backups/ragflow_server.pre-u2excl-*`; api, admin and ingestor
    recreated, 0 restarts;
  - smoke 4/4 (HTTP 200, 30 chunks); log scan 0.
  No config change, no `--migrate` (no entity change).
- Operator go (2026-11-11): the whole re-parse queue (E5 and E6), one at a time, gated per document.
