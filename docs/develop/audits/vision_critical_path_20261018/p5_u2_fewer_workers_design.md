# Design: U2, adaptive memory-derived admission of sidecar children (P5, 2026-11-11, v2)

v1 of this file proposed a fixed K=2 beside a large document (sol review r1: SHIP WITH FIXES, F1-F9). Operator
answers 2026-11-11: no hardwired caps (a fixed lowered K, a fixed child count or a size bound picked to make a number
pass are all caps); the measurement runs on the duplicate `69f1d25c` and runs to completion as its re-parse; "Das Rote
Buch" `a6b6a296` (289 MB, Psychology) is re-parsed too. Queue: `69f1d25c` (measurement), `99569ec4`, `c804462f`,
`a6b6a296`, one at a time. v2 replaces the K/B reasoning with an admission derived from the ingestor's own cgroup.
Design only; no code, no lab change. v1's hard-fact corrections stand (recorded at the end).

## Proposal in one paragraph

Every sidecar child of the ingestor is admitted against a structural signal: the cgroup's `memory.max` minus its
live non-reclaimable use, against the expected cost of the child, where the cost is the peak this process (or a
persisted record) has observed for the same call kind, scaled by the request's own size. A child that does not fit
waits, FIFO, process-local, woken by child exits and run ends; nothing lowers K. The large-source gate stays as the
serialisation of long runs; K, B, C and the slot counts stay as user-controlled settings for the resources the
cgroup cannot see (throughput, GPU, other processes); the one internal constant on this path, `largeSource = 128
MiB`, becomes a setting. **This is more than a moderate change** (new concurrency component, a hook across the
`visioncanonical` boundary, a lock-order step, new error mapping, persisted state, pins per cell, one astra pass):
days, not hours, and the re-parse queue waits on it.

## A0: every writer (reviewed before any code)

One spawn point exists: `runProcess` (`internal/visioncanonical/caller.go:66-102`, `exec.CommandContext` at `:72`,
`cmd.Run()` at `:84`). Its callers, by process (cgroup):

| Kind | Boundary call | Ingestor caller chain | Input that sizes the child |
|---|---|---|---|
| plan (parse) | `CallPlan` `visioncanonical/plan.go:128` | `ProcessSidecar.Plan` `forkrun/sidecar.go:161` ← `Runner.run` `runner.go:307` | source b64 (whole source) |
| plan (backfill) | same | `ProcessSidecar.Plan` ← `EnrichmentBackfill.Queue` `forkrun/enrichment.go:704` ← `ResolveMarker` `enrichment_marker.go:158` ← marker sweep `service/fork_enrichment.go:274` | source b64 |
| canonical, head | `Call` `caller.go:46` | `ProcessSidecar.Canonical` `sidecar.go:172` ← `Runner.canonicalRange` `runner.go:443` ← `run` `:378` (the `canonical` closure, `:376`) | source b64 + task |
| canonical, look-ahead | same | the same closure through `lookahead.start` ← `fill` `lookahead.go:164-234` (holds a lab-wide slot and a budget grant across the try, `:180-199`) | source b64 + task |
| index | `CallIndex` `index.go:198` | `ProcessSidecar.Index` `sidecar.go:184` (spawn at `:256`, after the vision lease `:197-206` and the tenant lock `:228`) ← `Runner.indexRange` `runner.go:414` | chunks + objects of one range |
| enrich | `CallEnrich` `enrich.go:135` | `ProcessSidecar.Enrich` `forkrun/enrich.go:235` ← the enrichment task (`EnrichSidecar`, `enrich.go:29`) | inventory of one document |
| visual graph | `CallVisualGraph` `visualgraph.go:165` | `ProcessSidecar.VisualGraph` `forkrun/visualgraph.go:161` ← VG sweep `service/fork_visual_graph.go:30` | dataset scope |
| abstain | `CallAbstain` `abstain.go:121` | `ProcessSidecar.callAbstain` `forkrun/abstain.go:93` | one request |

Not under the ingestor's cgroup, so not under this admission (the signal cannot see them and need not): the API's
admission worker (`Call` from `visioncanonical/admit.go:108`), the settings validator (`forksettings/validate/
validate.go:166`) and the fork query worker pool (`internal/forkquery/worker/process.go`, which already bounds a
worker by `/proc/<pid>/status` VmRSS at `:428-443` against a `max_rss_mib` setting). `reportProcess` is test-only
(`visioncanonical/failure_test.go:24`). Fork-run writer: `Runner.Run` (`runner.go:256`) has one non-test caller, `runForkDocument`
(`service/fork_document.go:248`, the ingestion task's fork path); the marker sweep starts no run, only a plan
(`Queue`). Budget writers today: `ChildBudget.enter` ← `runner.go:384` only; `tryAhead` ← `lookahead.fill` `:180`. The plan child spawns before `enter` (`:307` vs `:384`, review F5); with
admission at every spawn the plan child is covered like any other.

Serena `find_referencing_symbols`: `Sidecar` (interface) is referenced only by `Runner.Sidecar`; `canonicalFunc`
only by `lookahead` and the budget tests. No further callback writer.

## Mechanism

### Signal (A1): the cgroup, not the config

Read inside the container from `/sys/fs/cgroup/` (cgroup v2, verified readable in `ragflow-go-app-ingestor-1`:
`memory.max` 21474836480, `memory.current`, `memory.stat`, `memory.events`): limit L = `memory.max`; use U =
`anon + shmem + kernel_stack + pagetables + slab_unreclaimable + sock` from `memory.stat` (M's composite; `shmem`
carries the Docling `/tmp` copies, which `memory.current − file` leaves out, M correction 4). Headroom H = L − U.
`memory.max == "max"` (no cgroup limit): L = `MemTotal` of `/proc/meminfo`, named in the startup log. `/tmp` is a
second signal: `statfs("/tmp")` available bytes against the source size of a canonical child (its Docling copy),
replacing the 768 MiB harness number. Failure state: any file unreadable or unparsable at startup → `newForkRunner`
(`service/fork_document.go:54`) returns an error naming the path; the fork runner does not start; nothing defaults
silently. Unreadable later (a read error at an admission) means "cannot admit now", not a failure: the waiter stays
queued, re-reads on the next wake, and the termination rule below ends it with the reason when nothing can change.
No cached value is reused; a transient read error on the hundredth range of a nine-hour run loses nothing.

### Cost (A2): observed, per kind, scaled by the request

- Observation: after `cmd.Run()` in `runProcess` (`caller.go:84`), `cmd.ProcessState.SysUsage().(*syscall.Rusage)
  .Maxrss` (KiB on Linux) is the child's peak RSS; it includes its threads (Docling, the index's embed calls), not
  descendants of a process group (none known; the group kill at `process_linux.go:25-30` is a cleanup). The boundary
  reports it through a hook on `Command` (`Observe func(peak int64)`, nil in the API's callers); `forkrun` records
  `(kind, request bytes, peak)`. VmRSS over-counts shared CUDA pages per child (M: Σ VmRSS above the composite at the
  mixed control's peak), so estimates err high, never low, on that account.
- Request size per kind (the table above): plan and canonical by the source b64 length; index by the pages of its
  range (the render is what the index child holds; M's index peaks, 3.1-3.3 GiB large and 2.7-4.1 GiB ordinary, do
  not track chunk bytes, and a text-dense range scaled by chunk bytes would estimate far above any observation and
  wait until alone), already bounded by `task_page_size` and `MaxVisionRangePages`; enrich by the inventory; visual
  graph and abstain by the request bytes. Structural, no domain number. The index input is checkable before
  implementation from M's `children200.tsv` and `steps.tsv` (peak against pages and against chunk bytes).
- Estimate rule R1: `est(kind, n)` = the largest peak observed for the kind at a request size ≥ n; if none, the
  largest observed peak `p_max` at size `n_max` plus the excess scaled linearly, `p_max + (n − n_max) × p_max /
  n_max`. A canonical child adds its source size (the tmpfs copy, charged as `shmem`, not RSS). Checked against M's
  numbers (request ≈ 1.33 × source):

  | State | Estimate | Admitted alone under L = 20 GiB (own use about 3 GiB)? | Actual |
  |---|---|---|---|
  | cold, after a 97 MB child at 4.1 GiB; first 270 MB canonical | 4.1 + (360−129) × 4.1/129 = 11.4, +0.27 → 11.7 | yes (17 of headroom) | 5.5 |
  | after one 270 MB at 5.5; 289 MB | 5.5 + 25 × 5.5/360 = 5.9, +0.29 → 6.2 | yes | about 5.7 |
  | after 270 MB at 5.5; 512 MiB | 5.5 + 356 × 5.5/360 = 10.9, +0.54 → 11.5 | yes | unmeasured |

  R1 overshoots the first cold step (×2.1) and self-corrects on the next observation; it refuses nothing in the
  stored range. The named option R2 is an affine fit over the kind's observations (two points 97→4.1, 270→5.5 give
  7.5 GiB at 512 MiB); it needs two distinct sizes and a fallback to R1 before that. R1 first.
- Cold start, derived: the first child of a kind in a process whose record holds no observation runs when it is
  alone (H is everything the cgroup has). Observations persist through `forkindex.SQLStateStore` on
  `NewSystemSettingsDAO()` (the sidecar state precedent, `fork_document.go:97`), one row per kind (`max peak, its
  size, count`), keyed by `(kind, ManifestSHA256)` (the manifest digest `newForkRunner` already computes, `fork_document.go:77`),
  so a cold start happens once per kind per sidecar version, not per process, and a vendor, Docling or model bump
  never inherits an older, lower peak. No seed constant; the
  `max_rss_mib` precedent's code defaults (`fork_sidecar_config.go:146, 213, 251, 284, 334`) are exactly the class
  the operator rejected and are not reused.
- Own use of the Go process per large call (seen by U by construction, added by the pre-purge check below): the
  source (1), its b64 (4/3, `runner.go:300`), the per-range request JSON carrying the whole source (4/3,
  `:449-450`), the `bytes.Clone` in `Call` (4/3, `caller.go:42`) and the decoded copy `ValidateRequest` makes
  (1, `validate.go:140` → `binary` → `base64 … DecodeString`, `:98`): about 6 × source in all, structural; at
  the pre-purge check the first two are already in U and the per-call copies still to come are about 11/3 ×
  source.

### Admission (A3): a process-local FIFO queue

- `ChildAdmission` in `forkrun`: `Admit(ctx, kind, n) (release func(), err)`. Condition: `U + Σ_i max(0, est_i −
  rss_i) + est(kind, n) ≤ L` and, for canonical, `tmp_avail ≥ source`; `rss_i` is each in-flight child's live VmRSS
  (`/proc/<pid>/status`, the query worker's reader), so an in-flight child reserves only its remaining growth.
  Admitted children carry their reservation until `release` (the call returned, the child reaped).
- Waiting: FIFO by arrival (process-local, so FIFO costs nothing; the Kvrocks locks are not FIFO and can starve, L26
  review). Woken by every child exit and every run end (a run dropping its source shrinks U), never by polling.
  Termination without a constant: when nothing in flight can change the signal (no child in flight, no run holding
  a source other than the waiter's own) and the condition still fails, the wait ends with
  `ErrChildTooLarge{kind, est, L, U}` ("fork profile: a <kind> child of <n> bytes needs <est>, the cgroup holds
  <U> of <L>"). A stop during the wait returns the context error (STOPPED); a lost run lease returns through
  `leaseError` as redelivery; never a bare `context.Canceled` (gate design R2-1).
- Look-ahead children never wait (review constraint): `fill` holds a lab-wide slot and a budget grant across its try
  (`lookahead.go:180-199`), so a look-ahead admission is try-once; a miss releases slot and grant and counts as
  `noHeadroom` beside `noBudget`. A try-once admit succeeds only when no waiter is queued: otherwise a stream of
  look-aheads would take the headroom freed by every exit ahead of the queued head, and FIFO would never reach it.
  A preempted look-ahead (`budget.go:62-63`) leaves the queue on its cancel. Head calls wait.
- Reservation note: a canonical child's estimate carries its source (the tmpfs copy) while its `rss_i` never
  does, so after the copy lands in `shmem` (already in U) the reservation `est_i − rss_i` still holds the source
  once more. Conservative, not wrong; it lasts for the child's life.
- Run-end wake and the Go runtime: when `Run` returns, the source and its copies become garbage, but U drops only
  when the GC runs and the runtime returns pages to the OS, lazily. A waiter woken on run end re-reads U and, seeing
  no change, waits for the next event. `runtime/debug.FreeOSMemory()` after a large run is the named option, not
  chosen here.
- Lock order (L26 gains one step): run lease → large-source gate → **admission** → vision lease → tenant lock. A
  waiting child holds no lab-wide lease. Accepted trade-off: an admitted index child then waits up to `VisionWait`
  for the lease while holding its reservation (a reservation held during a Kvrocks wait); the alternative,
  admission after the lease, would hold a lab-wide lease during a memory wait, which blocks other processes. No
  cycle: admission waits only on process-local exits, and every child in flight holds locks it will release without
  waiting on admission.
- OOM backstop: `memory.events oom_kill` stays the kernel's last word. A child killed that way fails its call; the
  kind's record stores its Maxrss as a floor and flags the underrun; the measurement reports actual/estimate per
  kind.

### Wiring (A4)

- The six `ProcessSidecar` entries (Plan, Canonical, Index, Enrich, VisualGraph, callAbstain) call `Admit` first,
  before any lease; `release` after the boundary call returns. `EnrichmentBackfill.Queue` is covered through `Plan`.
- Pre-purge check in `Runner.run` at the position of `runOnlyChecks` (`runner.go:320`, before the purge at `:344`):
  `U_now + est(canonical, n) + 11/3 × source ≤ L` (U already holds the source and its b64, read at `:290` and
  encoded at `:300`; the per-call copies are the ones still to come) and `U_now + est(index, largest range) ≤ L`
  likewise, else `ErrChildTooLarge` before any fork output is touched (as G1's `ErrLargeSourceBusy`, no purge, no ledger, no child). A run that passes the check
  can still wait per child; it cannot be refused mid-run by size alone.
- Large-source gate: unchanged in function (operator 2026-11-09, one large run at a time; it serialises hours-long
  runs so two do not interleave their purges and ranges). It is no longer the memory guard. A gate holder waiting at
  admission holds the gate, as it holds it today while waiting for a vision lease.
- Run end wakes the queue (`Run` returns, `runner.go:281-282`).

### Settings: what stays, what is derived, and why

| Number | Today | After | Why |
|---|---|---|---|
| K `concurrent_workers` 5 | setting | setting, unchanged | throughput (NATS pull width); no longer a memory knob |
| B `canonical_lookahead_children` 5 | setting | setting | the GPU child bound (`budget.go:13-15`); the cgroup signal sees no GPU. "GPU-derived admission" is the analogous item, not designed |
| C `canonical_lookahead_slots` 1, `index_slots` 3, `vision_slots` 3 | settings | settings | lab-wide, cross-process locks; a process-local signal cannot see other processes |
| `largeSource` 128 MiB | internal constant `large_source.go:30` | setting `fork_sidecar.large_source_mib`, no code default; absent → `newForkRunner` fails closed at startup naming the key (a missing key must not silently drop the 2026-11-09 one-at-a-time decision); the lab config sets it | the one hardwired number on this path; the gate's job is serialisation, the user sets where it starts |
| 16 GiB gate, 768 MiB `/tmp`, 17/19.5 GiB watchdog | harness numbers | replaced by the invariant (every admission had `H ≥ est`), `oom_kill 0`, `/tmp` never short, and the per-kind underrun ratio; the watchdog stays as the harness's safety, not a product bound | |
| `PlanBudget`, `CanonicalBudget`, `IndexBudget`, `EnrichBudget` (timeouts), `MaxVisionRangePages` | constants | unchanged | same class, pre-existing; noted, not fixed here |

### Failure states, collected

| State | Behaviour | Surfaced as |
|---|---|---|
| child cannot fit even alone | refused before the purge (run) or at admission after the queue drains (any kind), stated reason | `ErrChildTooLarge` → task FAILED with the text; marker pass: **counted** toward `MaxEnrichmentRetries` (unlike `ErrLargeSourceBusy`, which is transient): too-large is permanent for this sidecar version and cgroup, and a marker left forever would be a silent loop; exhaustion names the reason |
| signal unreadable at start | fork runner does not start | `newForkRunner` error in the ingestor log and admin status |
| signal unreadable at an admission | that admission fails | the call's error names the file |
| wait | FIFO, woken by exits and run ends | Info log at wait start and end (kind, est, H, position), as the gate's line |
| stop / lost lease during a wait | context error / `leaseError` | STOPPED / redelivery, as G1 |
| look-ahead short of headroom | no child now, counted | run-end log `noHeadroom` |
| OOM kill despite admission | the call fails; floor recorded; underrun flagged | task FAILED, `memory.events`, the kind's record |
| plan-child transient (F5) | admitted like any child; its cost is its own observation (619 MiB at 270 MB) | none needed |

## Units (implementable one at a time)

| Unit | Job | Input | Output | Failure state |
|---|---|---|---|---|
| A0 | this enumeration, reviewed | code | the table above | a writer missed → the guard is narrowed or the writer added before A4 |
| A1 | `memsignal`: cgroup reader (L, U, `/tmp`), `MemTotal` fallback, startup check | `/sys/fs/cgroup`, `/proc/meminfo`, `statfs` | `Read() (L, U, tmpAvail, error)` | unreadable → error, no default; pins: each file missing, `max`, parse error |
| A2 | observation hook in `runProcess` + per-kind record, persisted | Maxrss, request bytes | `est(kind, n)` R1 | no observation → cold-start rule; pins: R1 table above, floor on OOM |
| A3 | `ChildAdmission` queue | A1, A2, in-flight pids | `Admit/release` | termination rule, cancel during wait, look-ahead try-once; pins per cell; mutants: drop the wake on run end, drop FIFO, let a look-ahead wait |
| A4 | wiring: six entries, pre-purge check, run-end wake, `ErrChildTooLarge` mapping in `runTask` and `ResolveMarker` | A3 | all writers covered | a writer bypassing A3 is a pin failure (every `runProcess` caller in the ingestor passes a hook) |
| A5 | L26 step, rebase prompt, invariant verification entry | A4 | docs | — |
| A6 | pins + mutants, sol review, one astra pass on A3+A4 (queue, cancel, lock order) | A1-A5 | SHIP | re-review capped at two rounds |
| A7 | measurement M-A below | deploy | verdict | per unit below |
| A8 | `largeSource` → setting, pins moved | config | — | absent setting = no gate, logged at start |

## Measurement M-A (after deploy; same discipline as M)

**Hypothesis**: with adaptive admission and K=5, B=5, C=1 unchanged, the ingestor's composite U never exceeds L
(`oom_kill 0`), every child is admitted (no `ErrChildTooLarge`, no refused run), the 270 MB source `69f1d25c`
completes beside a four-deep heavy load, and no child's actual peak exceeds its estimate (underrun ratio ≤ 1).
**Control**: the heavy load alone (DL1-DL4 copies of SRC1-SRC4, 97/71/62/37 MB, keeper depth 4): M's FAIL case
(18.2 GiB at K=5). It proves the heavy-control finding is addressed by the same mechanism (prediction: U stays
under L with children waiting; report the waits) and gives the throughput baseline. Written before any step runs.

**Numbers and what each proves**: peak U (control, window) → the invariant held; per-kind max actual/estimate → the
cost model's safety; wait seconds (total, max, which kind, queue depth) → the cost of safety; ordinary documents
completed per hour (control vs treatment) → throughput beside a large run; `est(canonical, 512 MiB)` printed by the
record after the run → the one extrapolation, the admission's own equation (no F8c; review F3); `/tmp` max; GPU max.

**Variants**: the load mix is heavy (review F6): this is an absolute feasibility test, not a single-variable
comparison with M's mixed treatment. Window: gate line to the end of the fourth large child, as M (≥ 330 s), then
the load kept four deep for one more hour, then stopped by hand; the large run continues alone to COMPLETED and is
its re-parse (operator). Fresh `OUTDIR` per run (review F1: a reused dir carries `stop`, `keeper_stop`,
`watchdog_stage1`); `run_m.sh` sha precheck recomputed; `LG=69f1d25c…`, `TCM` unchanged (same dataset, so the
watchdog's stage-2 stop URL is right); keeper target 4 before the admission and 5 after the gate line (review F2: a
worker is free at K=5); ledger rows = ranges, task-log steps = 2 × ranges (review F4); `analyze_u2m.py` takes the
document id and size as inputs. Watchdog stays at M's thresholds as the harness's safety net.

| Unit | Does | Proves | Fails when / then |
|---|---|---|---|
| B0 | preflight (0 active `ingestion_task`, 0 in-flight `task` rows excluding `visual_graph_due`, 0 children, no RUNNING ingestion anywhere in the lab), startup dump shows the signal line (L, source) and the admission on | the deploy is the one under test | missing line → stop |
| B1 | throwaway dataset from `ds_create.json`, DL1-DL4 re-downloaded and uploaded (≤ 97 MB, under the cap) | load exists | upload refused → stop |
| B2 | control: target 4, 1,500 s, fresh OUTDIR | peak U, waits, docs/h | `oom_kill > 0` or `ErrChildTooLarge` → FAIL, large not admitted; back to the design (estimate rule) |
| B3 | treatment: target 4, admit `69f1d25c` (`run 1, delete true`; its index is purged at admission, content held by `f9478b05`), gate line within 60 s, target 5; window as above | the hypothesis's numbers | `oom_kill > 0`, a refusal, or a watchdog stage → FAIL; stage 2 stops the large document, which then needs a re-run |
| B4 | load stopped after the hour; large alone to terminal | COMPLETED, chunks, ledger rows = ranges, `oom_kill 0`, log scan 0 | FAILED/STOPPED → record, back to the operator |
| B5 | analysis | the table of numbers | a sampler gap in the window → "not measured", rerun B2-B3 |
| B6 | cleanup (`cleanup.sh`): 0 everywhere | — | leftovers → delete by id, re-count |

Pass: `oom_kill 0` in both, no refusal, every admission with `H ≥ est`, underrun ≤ 1 for every admission that had
an estimate (a cold-start admission runs alone and has none; it produces the first observation), COMPLETED.
Then `99569ec4`, `c804462f`, `a6b6a296` one at a time with the same preflight, watchdog and verification; ordinary
uploads meanwhile are admitted by the same rule and wait when they must; a second large document waits at the gate.

## Recommendation on size

Adaptive admission is the right mechanism and it is not a moderate change: A1-A6 touch `visioncanonical` (hook),
`forkrun` (queue, records, six entries, pre-purge check, error mapping), `service` (wiring, marker case), `config`
(`large_source_mib`), the rebase invariants, plus persisted state and a measurement. The four re-parses wait on
A1-A7. No interim is proposed here; that is the operator's call.

## Hard facts corrected in v1 (still standing)

1. Five stored sources above 128 MiB, the largest `a6b6a296` at 289,326,861 bytes (Psychology, `fork-python-v1`,
   Docling, 380 chunks, 0 ledger rows), now in the queue.
2. `69f1d25c` is a byte-identical duplicate of `f9478b05` (same size and `content_hash` 45049c09…); it is the
   measurement's document and its run is its re-parse.
3. The API upload cap (`document_upload.go:451-453`, 128 MiB, `MAX_DOCUMENT_UPLOAD_SIZE` unset) blocks a 270 MB
   throwaway copy; moot now (review F7 gone). Review F8 (file-manager upload then link, cap 1 GiB) and F9 (the
   syncer bypasses the cap: `f9478b05`, `c804462f` are webdav) are operator notes: large sources can arrive by
   those paths, which is why the admission, not the cap, is the guard.
4. K also sizes the knowledge-compile consumer (`ingestion_service.go:237`); unchanged, since K no longer changes.
5. NATS: K is client-side only (`workerQueue` of K, one pull per idle worker, `ingestion_service.go:224, 351-405`;
   the durable consumer's config carries no K, `nats/nats.go:259-298`); kept for the record, no recreate is part of
   this design beyond the deploy.

## Impact checked

- `codegraph callers`: `runProcess` (CallPlan, Call, CallIndex, CallEnrich, CallVisualGraph, CallAbstain,
  reportProcess test-only), `Call`, `ProcessSidecar.{Plan,Canonical,Index,Enrich,VisualGraph}`, `CallAbstain`,
  `ChildBudget.{enter,tryAhead}`, `canonicalRange`, `EnrichmentBackfill.Queue`, `ResolveMarker`, `holdLargeSource`,
  `Runner.runOnlyChecks`, `GetMaxDocumentUploadBytes`; `codegraph explore` for the spawn and lookahead paths.
- Serena `find_referencing_symbols`: `Sidecar` (runner.go), `canonicalFunc` (lookahead.go).
- Read: `visioncanonical/caller.go`, `process_linux.go`, `forkrun/runner.go:200-485, 515-534`, `sidecar.go:68-261`,
  `lookahead.go:20-248`, `budget.go`, `large_source.go`, `abstain.go:80-99`, `enrich.go:22-37`,
  `service/fork_document.go:40-142`, `service/fork_visual_graph.go:20-37`, `forkquery/worker/process.go:415-443`,
  `fork_sidecar_config.go:28-59, 120-340`, `ingestion_service.go:195-434, 895-960`, `nats/nats.go:248-303,
  409-444`, `document_upload.go:440-468`, `common/http.go:47-80`, `docker/compose.go-app.yml`, the live config,
  M's scripts and raw samples.
- Lab probes, read-only under `timeout`: the ingestor's cgroup files from inside the container, `docker inspect`
  (ingestor, api), child count, MySQL counts and rows named above, `nvidia-smi`.
- Blast radius of the planned change (for the implementer's brief, not changed here): `runProcess` and its seven
  callers; the six `ProcessSidecar` entries; `Runner.run`; `runTask` and `ResolveMarker` error switches;
  `newForkRunner`; `largeSource` and its tests (`large_source_test.go`, `vision_test.go`, `document_reparse_test.go`).

## Review status (2026-11-11, main agent)

- r1 (sol, on v1 "K=2"): SHIP WITH FIXES, `review_u2_k2_design_r1.md`. The operator then ruled out fixed caps
  ("I do not think I want hardwired caps here"), which led to v2.
- r2 (sol, on v2, the last round): **DO NOT SHIP**, `review_u2_admission_design_r2.md`. Blocking design gaps:
  - F1: the queue can deadlock when every source holder is itself waiting;
  - F2: lazy Go GC leads to a false permanent refusal;
  - F3: the pre-purge check refuses under a transient crowd;
  - F4: R1 scales a baseline-dominated peak through zero, so a small first observation locks out large sources.
  Also:
  - F5: the vision index child has a render grandchild, so the estimate needs whole-process-tree accounting;
  - F6-F14: design gaps;
  - F15: pre-existing constants;
  - F16: measurement.
- Binding on the next step: no implementation of v2 as written. The operator chooses between a v3 (a third design
  round, not authorised by default) and another route.
