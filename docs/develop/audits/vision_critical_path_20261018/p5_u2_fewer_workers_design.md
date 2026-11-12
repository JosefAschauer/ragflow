# Design: U2, adaptive memory-derived admission of sidecar children (P5, 2026-11-12, v3.1)

v3.1 folds the sol r3 review of v3 (`review_u2_admission_design_r3.md`, SHIP WITH FIXES, F1-F8; disposition at the
end): no Nak on the no-progress state (F1), the enrich and VG mappings (F2), the corrected first overlap and floor
(F3), the real cold-child cost (F4), a size-aware estimate (F5), the process floor in R4 (F6), the OOM-underrun
effect (F7), the tmpfs copy in the reservation (F8). Design only; no code, no lab change, no commit by the designer.

v1 proposed a fixed K=2 beside a large document (sol r1, `review_u2_k2_design_r1.md`); the operator ruled out
hardwired caps. v2 derived an admission from the ingestor's cgroup (sol r2, `review_u2_admission_design_r2.md`,
DO NOT SHIP: F1-F5 change the mechanism, F6-F16 accounting, wording and measurement). Meanwhile the operator chose
"exclusive now, adaptive later": `p5_u2_exclusive_large_design.md` is deployed (binary `31c31c89`, merge
`ca66971b3`, 2026-11-11 18:10Z) and the re-parse queue runs under it (`69f1d25c` COMPLETED, `99569ec4` running).
v3 rewrites v2 on top of that deployed code: the adaptive rule generalises the exclusive rule, and every finding of
r2 is fixed, folded or recorded below ("Review findings, disposition"). Design only; no code, no lab change, no
config change. Lines cited are those of the tree at `ca87930e2`.

## Proposal in one paragraph

Every sidecar child of the ingestor is admitted against the cgroup it runs in: the limit `memory.max` minus the
live non-reclaimable use, against the cost of the child, where the cost is a **process-tree** peak this process has
observed for the same call kind: the smallest peak seen for a request no smaller than this one, never below the
largest peak seen for a request no larger (R3, section 3.2). A kind whose cost at this size
has not been observed is **cold** and runs **exclusive**, alone, exactly as the deployed `ChildExclusion` runs a
large document today; a kind whose cost is known runs **shared with a reservation**, and waits, FIFO, when the
reservation does not fit now. Nothing is refused on a prediction: the only permanent refusal is an observed cost
that cannot fit the cgroup alone. The run-level exclusive in `Runner.Run` and the `doc.Size > largeSource` test
that turns look-ahead off for large documents go; the large-source gate stays as the lab-wide serialisation of
large runs. The first admission the general rule allows is the overlap of range n+1's canonical with range n's
index inside one large run (section 4): 34,736 s → about 26,900 s for `69f1d25c`, bounded by the runner's
range-ordered index, which the admission does not change. **Size: days of implementation and about two weeks of
calendar with the measurement**; one astra pass on the admission code, none on this prose.

## 0. Hard facts verified this session (read-only probes under `timeout`, 2026-11-12)

| Fact | Evidence |
|---|---|
| The ingestor container is cgroup v2, mounted **read-only** (`ro,nsdelegate,memory_recursiveprot`), `cgroup.subtree_control` empty, root not writable, `cgroup.type domain`; `memory.max` 21474836480, `memory.high max`, `memory.swap.max 0` (r2), `memory.oom.group 0`, `pids.max 4096`; kernel 5.15.0-191 | `docker exec ragflow-go-app-ingestor-1` `mount`, `cat /sys/fs/cgroup/...`, `test -w` |
| `memory.stat` on this kernel carries `percpu` (1152 B) and no `vmalloc` line | the same probe |
| Every sidecar child is its own process group (`pgid == pid`, `Setpgid` at `process_linux.go:11`); its descendants inherit the group: the `multiprocessing.resource_tracker` grandchild was seen at the child's `pgid`; `/proc/<pid>/task/<pid>/children` and `smaps_rollup` are readable (uid 0) | `/proc/*/stat` fields 4-6 in the container |
| The Go process runs without `GOGC`/`GOMEMLIMIT`; its RSS was 1.58 GB with one ordinary run in flight | `/proc/1/environ`, `ps` |
| The index child spawns a **single-use render grandchild** per render call (`ProcessPoolExecutor(max_workers=1, mp_context=spawn)`), which receives the whole PDF (`binary`) | `vision_sidecar/vendor/rag/utils/pdf_render_isolated.py:118-128`; `canonical_bootstrap.py:24-30` allows subprocesses (Tesseract and others) |
| r1 `69f1d25c` (102 ranges): canonical steps 8,021 s (avg 78.6, max 120.4 incl. the plan and source read), index 26,715 s (avg 261.9, min 55, max 411.8); in every range the index step outlasts the next canonical (0 of 101 exceptions); cgroup composite max **9.121 GiB during a canonical step** (range 1188-1200) and **6.379 GiB during an index step** (range 684-696) with `n_other_py` max 2 (render worker + resource tracker, never sampled as children); `n_child` max 1 everywhere | `p5_u2_exclusive_runs/r1_69f1d25c/{steps.tsv,mem200.tsv,result.json}`, scratch script `u2v3_steps.py` (read-only over the folder) |
| M's sampler records RSS/HWM only for processes whose cmdline contains `/sidecar/canonical.py`; other python processes are counted in `n_other_py` | `p5_u2_exclusive_runs/scripts/sampler200.py:42-49` |
| Production: `MAX_CONCURRENT_TASKS = int(os.environ.get("MAX_CONCURRENT_TASKS", "5"))` | `ragflow_p1/rag/svr/task_executor_limiter.py:20` (read-only) |
| Settlement of a run that returns without a terminal status: the message is **Nacked** (a plain `Nak`: instant redelivery, no backoff) and redelivered at most `MaxDeliver` 16 times; no reaper reschedules a non-terminal task afterwards (`ScheduleCreatedTasks` moves CREATED only) | `ingestion_service.go:1066-1073`, `runTask` `:943-957`, `nats.go:483` (`Nak`), `:281` (`MaxDeliver 16`), `ingestion_task_service.go:991-998` (r3 F1, verified by the main agent) |
| Per-call parent copies: canonical `Call` clones the request (`caller.go:42`), `ValidateRequest` unmarshals it (`validate.go:133`), decodes the source and re-encodes it to compare (`:98-99`); `CallPlan`, `CallIndex`, `CallEnrich`, `CallVisualGraph` marshal the struct once (`plan.go:128`, `index.go:198`); a vision index request carries the whole source (`index.go:102`, `runner.go:733`) | the files |

The brief's numbers (34,736 s, 8.838 GiB non-reclaimable, 9.121 composite, 263.5 MiB `/tmp`, per-kind HWMs, GPU
17,470 MiB, prod 7,991 s) reproduce from `result.json` and the step analysis; no hard fact of the brief was found
wrong. Two nuances: (a) the brief's "canonical HWM" and "index HWM" are the child's own `VmHWM`; the index tree is
larger by the render grandchild, which the cgroup composite shows (6.38 GiB during index steps versus 3.39 GiB
child HWM plus the Go process); (b) the composite minimum of the window with no child (0.105 GiB) is a sampler
artefact at the window's start and is not a Go baseline; the Go process's own use is read live as part of U.

## 1. A0: every writer (reviewed before any code; r2 F8 folded)

One spawn point in the ingestor process: `runProcess` (`internal/visioncanonical/caller.go:66-102`). Every child
reaches it through the one `*forkrun.ProcessSidecar` built in `newForkRunner` (`service/fork_document.go:90-112`,
under `forkRunner()`'s `sync.Once`). Serena `find_referencing_symbols` on `visioncanonical.Command`: the only other
non-test literal is `forkeval/abstain/wire.go:123` (the standalone `--fork-abstain` process). The admission lives on
that object, so it reaches every in-process path:

| Kind | Entry (admission point) | Chain | Size `n` of the child (section 3.2: document-level, equal for every range of one document) |
|---|---|---|---|
| plan (parse) | `ProcessSidecar.Plan` `sidecar.go:170` | `Runner.run` `runner.go:322` | b64 source length (the request is that plus configs) |
| plan (backfill) | the same entry | `EnrichmentBackfill.queueSource` `enrichment.go:818` ← `Queue :754` (gate try-once `:786`) ← `ResolveMarker` `enrichment_marker.go:158` ← marker sweep | the same |
| canonical, head | `ProcessSidecar.Canonical` `sidecar.go:186` | `run :414` (closure `:389`) → `canonicalRange :458` | b64 source length (the request bytes, `:464-468`, are that plus the task) |
| canonical, look-ahead | the same entry | `lookahead.start :261-263` → the same closure; `fill :164-234` holds the budget grant (`:180`) and the slot (`:193`) across the try | the same |
| index | `ProcessSidecar.Index` `sidecar.go:204` (shared `:212`, vision lease `:222-231`, tenant lock `:253`, spawn `:281`) | `run :429` → `indexRange :701` | b64 source length (vision ranges carry it, `:733`) + `maxResult` (the chunk cap, `sidecar.go:37`) |
| enrich | `ProcessSidecar.Enrich` `forkrun/enrich.go:237` | `EnrichSidecar.Enrich :30` ← `Runner.Enrich` ← `runForkEnrichment` | the enrich request bytes (one call per document) |
| visual graph | `ProcessSidecar.VisualGraph` `forkrun/visualgraph.go:163` | VG sweep build `fork_visual_graph.go:347` (under `forkvg_<kb>`) | the VG request bytes (one call per dataset) |

Same cgroup, **other process**, seen by the admission only through U and never admitted by it (r2 F8): the
standalone `--fork-abstain=export/ab` commands (`cmd/fork_abstain.go:40`, `cmd/ragflow_server.go:282`, run in the
ingestor container per `wp9_u11_design.md:30`; their children via `forkrun/abstain.go:93` → `CallAbstain`), and
operator `docker exec` probes. Their memory moves U without any in-process event; section 3.3's wake clock covers
that. Not under the ingestor's cgroup at all (API container): the admission, validation, retrieval and answer pools
(`worker.NewPool` only under `internal/server/api`; `forkquery/worker/process.go:78` is their spawn point).

Descendants (r2 F5): the index child's render grandchild (section 0) and any program the sidecar starts
(`canonical_bootstrap.py:24-30`). They share the child's process group; the admission accounts for the group
(section 3.2). A descendant that leaves the group (`setsid`) is "another process in the cgroup": seen through U.

Fork-run writer: `Runner.Run` ← `runForkDocument` (`fork_document.go:248`) only. Budget writers: `ChildBudget.enter`
← `runner.go:399`; `tryAhead` ← `lookahead.fill :180`. `holdLargeSource` ← `Run :277`, `Queue :786`. Serena:
`Sidecar` (interface) is referenced only by `Runner.Sidecar` and the test fakes; `canonicalFunc` only by `lookahead`
and the budget tests. No callback writer beyond these.

## 2. Against the deployed code: what stays, changes, goes

| Piece (deployed) | v3 |
|---|---|
| `holdLargeSource` + the lab-wide gate for `Run` (`runner.go:277`, `LargeSourceWait`) and `Queue` (try-once, `enrichment.go:786`); `largeSource` 128 MiB | **stays, unchanged.** New reason written down: the gate bounds the concurrent *large Go payloads* (a run reads the source and its b64, 2.33 × source, before any child exists, `runner.go:305, 315`); no child admission sees that allocation, so the gate is not redundant (operator 2026-11-09, one large run at a time) |
| `ChildExclusion` (`exclusion.go`): shared/exclusive, writer preference, `context.Cause` waits, cancel clears pending | **changes into the admission** (`ChildAdmission`, same file family): a shared take gains a reservation and a fit condition; an exclusive take is what a **cold** child does, per child, at the entry; writer preference and the wait semantics stay as pinned (E1 pins carry over) |
| exclusive taken in `Runner.Run` around a large document (`runner.go:282-292`), the owner token on the context, `ChildExclusion()` on the `Sidecar` | **go.** A large run is no longer exclusive as a run; its children are admitted like any other (cold → alone, warm → reserved). `errNoChildExclusion` stays as "no admission configured" |
| shared at the top of the five entries, before any Kvrocks lease, released after the call | **stays** as the admission point; the take becomes `Admit(ctx, kind, n, parentBytes, tmpBytes)` |
| backfill `Queue` exception (a large backfill plan under shared only) | **goes**: with no run-level exclusive there is nothing to except; the plan is a child like any other (`TestBackfillPlansALargeSourceUnderSharedOnly` is replaced by the plan's own admission pin) |
| `lookahead.go:83` `doc.Size > largeSource` → no look-ahead | **goes**: the admission decides, per child, whether a look-ahead child fits; the other conditions of `:83` stay |
| `ChildBudget` B (GPU children), C slots, K, the vision lease, the tenant lock | **stay**: the cgroup sees no GPU and no other process; they bound what the signal cannot |
| the two Info lines (child waits for the large run; large run waits to drain) | **change** to the admission's lines (section 3.7) |
| rebase invariant L26 text (exclusive step) | **changes** (section 3.6) |

## 3. Mechanism

### 3.1 Signal (A1): the cgroup, read from inside

`memsignal` reads `/sys/fs/cgroup/` (read-only mount suffices): L = `memory.max`; U = the sum of the non-reclaimable
`memory.stat` keys **present on this kernel** from the set {`anon`, `shmem`, `kernel_stack`, `pagetables`, `percpu`,
`sock`, `slab_unreclaimable`, `vmalloc`} (r2 F13: `percpu` is present on 5.15, `vmalloc` is not; the reader sums
what it finds and logs the key set once at start). `shmem` carries the Docling `/tmp` copies, which
`memory.current − file` leaves out (M correction 4). Headroom H = L − U. `/tmp`: `statfs("/tmp")` available bytes.
Failure states: `memory.max == "max"` or any file unreadable or unparsable at startup → `newForkRunner` returns an
error naming the path ("the admission needs a cgroup memory limit"); the fork runner does not start; nothing
defaults to the host's `MemTotal` on a host that runs production too (r2 F13). Unreadable at an admission or on a
wake → the waiter **stays queued** and re-reads on the next tick of the wake clock (section 3.3; r2 F10 picks this
variant now that a clock exists); the line "fork admission: signal unreadable" names the path each time. A read
error never admits and never refuses.

### 3.2 Cost (A2): the process tree, observed; per kind; never extrapolated

- **Observation.** For every child, from `Started(pid)` to `Reaped` (section 3.4), a supervisor samples the child's
  process group: every `/proc/<p>` whose `stat` `pgid == pid`, summing `VmRSS` (live, for the reservation's
  remaining growth) and `VmHWM` (kernel-kept peak per member, for the observation). The tree peak is `max(rusage
  Maxrss of the child, max over samples of Σ VmHWM(members))`: the child's own peak is exact from `wait4`
  (`cmd.ProcessState.SysUsage()`), the descendants' from the samples (a zombie has no `VmRSS`, so the final read of
  the child comes from rusage; `ru_maxrss` folds reaped descendants as a max, not a sum, so it is a floor, r2 F5).
  Σ `VmRSS` over the group double-counts shared pages (CUDA, the interpreter) across members, so the sum errs high,
  never low, on that account. A member born and dead between two samples is missed: the only miss. Why the group
  and not a per-child cgroup: the cgroup mount is read-only with no delegation (section 0), so no cgroup can be
  created from inside; the group is what `Setpgid` already gives every child and what `cleanupProcess` kills.
- **Size `n`** per kind (the table of section 1): a **document-level** quantity, the same for every range of one
  document: plan and canonical `n` = the b64 source length; index `n` = the b64 source length + `maxResult` (the
  chunk cap every index request is bounded by, `sidecar.go:37`); enrich and VG the request bytes (one call per
  document or dataset). Structural, derived from the source and a pre-existing cap, never from a per-range count:
  a per-range `n` (chunk bytes, task JSON) would make every range whose request exceeds the earlier ones cold and
  serialise most of a document. The render grandchild holds the whole PDF (section 0), so bytes, not pages, size
  the index child (r2 F4 and F5 fold; v2's "index by pages" is withdrawn). The upper staircase absorbs the
  per-range variance of chunks and pages (every completed range raises it when it peaks higher); the underrun count
  (section 8) measures how well.
- **Record** per kind (r3 F5): the completed observations `(n, tree peak)` kept as two monotone staircases, each
  pruned by dominance so it holds only its steps: the **upper** staircase keeps an observation only if its peak
  exceeds every observation at a smaller `n` (so `upper(n)` = the largest peak seen at a request no larger than
  `n`), the **lower** staircase keeps an observation only if its peak is below every observation at a larger `n`
  (so `lower(n)` = the smallest peak seen at a request no smaller than `n`). Each step is a strictly larger `n` and
  a strictly larger (upper) or smaller (lower) peak; in practice tens of steps per kind, never one per range. Plus
  `n_max` (the largest completed observation), a count, an underrun count and the refusal observations of the OOM
  bullet below.
- **Estimate rule R3.** `est(kind, n)`:
  - no observation, or `n > n_max` → **cold**: no estimate; the child runs alone (section 3.3). Never an
    extrapolation, through the origin or affine (r2 F4): the first child of a kind at a new largest size is observed,
    not predicted. Cold happens once per kind per new largest `n` per record lifetime, so for parse runs only when a
    document larger than every earlier one arrives: its range 0 is cold for plan, canonical and index; every later
    range of that document, and every smaller document, is warm.
  - `n ≤ n_max` → `est = max(upper(n), lower(n))`: at least every peak seen at this size or below, and at least the
    cheapest request seen at this size or above. **Coupling, stated (r3 F5):** one large document's peak reaches
    only requests larger than every document observed below it (`lower(n)` for an ordinary `n` is bounded by the
    ordinary observations at or above `n`; `upper(n)` never includes a larger document), so after `69f1d25c` is
    observed an ordinary canonical at or below the largest ordinary size seen keeps its ordinary estimate; a
    document between the largest ordinary one and the large one is reserved at the large one's peak until a
    document of its own size completes. No monotonicity assumption beyond that bound (M's ordinary peaks, 2.7-4.1
    GiB, hardly track bytes): the upper staircase carries the small-document peaks upward, the lower staircase
    never below them.
- **Fits alone (R4)** (r3 F6): `est + parent(n) + floor ≤ L`, else `ErrChildTooLarge{kind, n, est, parent, floor,
  L}`: the one permanent refusal, decided at the entry before queuing and, for a run, before the purge (section
  3.5). `floor` is this process's irreducible use at the check, read from `runtime/metrics`: the runtime's classes
  other than live heap objects and released or free spans (stacks, metadata, GC structures), plus the payload the
  caller already holds for this call (a run's source and its b64, `2.33 × source`, `runner.go:305, 315`; an entry's
  request R). Other runs' payloads are contention, not floor. A cold kind passes. An observed child's tree peak and
  the parent bytes of its own call were resident together under L, so for the same kind and `n ≤ n_max` R4 fails
  only when L was lowered since (a legitimate permanent refusal), when a refusal observation exists (the OOM bullet),
  or when the observation was made within `parent(n) + floor` of L (a near-OOM of that kind, surfaced as such:
  section 3.5 on F12).
- **Record key and lifetime (r2 F14, r3 F4).** Recommended: **process-local**, keyed by kind, empty at every
  ingestor start. The real cost per restart (the cold child of each kind runs alone, section 3.3): the parse kinds
  about 5 minutes for the largest document seen (r1: plan + canonical 0 120 s, index 0 111 s); the **first
  enrichment** after a restart alone for its whole call (r1's row 58 min, `f9478b05`'s 1.5 h); the **first VG
  build** alone for its whole call (up to its 24 h budget; the sweep is off in the lab today). Not minutes for
  every kind: hours for enrich and VG. A persisted record (V8) would reduce this to once per sidecar version but
  needs an image fingerprint (the venv, the `/lab-hf` weights) that the manifest digest does not cover and the
  process cannot read from its own image (operator question Q2). No seed constant; the `max_rss_mib` code defaults
  (`fork_sidecar_config.go`) are not reused.
- **OOM backstop and the underrun's effect (r3 F7).** `memory.oom.group 0`: the kernel kills the largest process of
  the cgroup, which may be the Go process (1.6 GB plus the waiting runs' payloads) rather than the child. A child
  killed that way fails its call (`ErrProcess`) and its observation is a lower bound, so it is **not** entered as a
  warm estimate: the kind's `n_max` drops to the largest completed observation below the killed `n` (every step at
  or above it leaves both staircases), so that size is **cold again** and the next child there runs alone. A child
  killed while running alone has shown the kind cannot fit the cgroup at that size: its kill peak is kept as a
  **refusal observation** `(n_killed, peak)`, and R4 fails for every `n ≥ n_killed` with `ErrChildTooLarge`
  (observed, not predicted) until the record is reset or L grows. A warm child that completed above its estimate
  (an underrun without a kill) updates the staircases and is counted; the measurement reports the ratio. An
  ingestor killed by the OOM killer restarts with an empty record (every run redelivered, as today after a restart).
  Cold children carry the OOM risk exactly as the deployed exclusive run does; warm children only on an underrun.

### 3.3 Admission (A3): one queue, two take modes, a wake clock, a progress rule

`ChildAdmission.Admit(ctx, kind, n, parentBytes, tmpBytes, mode) (release func(), err)`; `mode` is `wait` (head
calls) or `tryOnce` (look-ahead calls, carried on the look-ahead's context by `lookahead.start`, read by every
entry, r2 F9). The in-flight set is **every reservation from `Admit` to `release`**, spawned or not (an admitted
index child waiting up to `VisionWait` for the lease holds its reservation, r2 F1).

- **Cold take (exclusive).** `est` undefined → the child takes exclusive, as the deployed `Exclusive` does: it is
  pending, new shared takes wait (writer preference), the in-flight reservations drain, it runs with no other child
  in flight, from `Admit` to `release`. A cancelled pending cold take clears the preference at once (E1 pin). Two
  cold children serialise in arrival order. **Priority rule, stated:** a cold take arriving behind queued warm
  takes runs **first** once the in-flight reservations drain (the deployed semantics, `exclusion.go:69`: a pending
  exclusive blocks every shared take, queued or new); the warm head keeps its position among the warm takes. Reason:
  a cold child is one call, bounded by its budget, and produces the observation that makes every later child of
  its kind warm; letting warm takes pass it would keep its whole kind cold. Starvation bound of the warm head: the
  cold children that arrive while it waits, each bounded by its call budget; in R-C that is the large run's three
  range-0 children (about 6 minutes in r1) passing four queued ordinary runs once. A cold head has no fit test: in
  the idle state it runs (progress rule below). A cold `tryOnce` call never waits: it misses (`errNoHeadroom`) and
  the range reruns as the head. **The cold child's real cost (r3 F4), stated:** exclusive is held from `Admit`,
  which precedes the vision-lease wait and the tenant-lock wait in `Index` (`sidecar.go:212` before `:222-223` and
  `:253`) and the tenant exclusive wait in `Enrich`, to `release` after the call. By the budgets a cold index can
  hold it for `VisionWait` 3 h + the tenant wait 3 h + the call 3 h, a cold canonical 81 min, a cold enrich 3 h +
  3 h, a cold VG its 24 h budget; in practice (one ingestor in the lab, slots free) the call alone: r1's index 0
  111 s, its enrichment 58 min. Taking exclusive **after** those leases is wrong by the lock order: with
  `vision_slots` 1 (the default) a warm index admitted and waiting for the slot that a pending cold index holds
  would wait for ever while the cold index waits for the warm one's reservation to drain (a cycle); so exclusive
  stays at `Admit`. For parse runs this is strictly less than the deployed whole-run exclusive (9.6 h for
  `69f1d25c`); for enrich and VG it is new and it is hours (operator question Q5).
- **Warm take (shared with a reservation).** Reservation `res = est + parentBytes + tmpBytes`; the fit condition,
  read under the queue's mutex with a fresh signal: `U + Σ_i max(0, res_i − tree_i − landed_i) + res ≤ L` and
  `tmp_avail − Σ_i (tmp_i − landed_i) ≥ tmpBytes`, where `tree_i` is in-flight child i's live group Σ `VmRSS` (0
  before it spawns), `tmp_i` its reserved `/tmp` bytes (r2 F7: a canonical child reserves its Docling copy, `0.75 ×
  b64 length`, from `Admit` until `release`) and `landed_i` the bytes of that copy already written, sampled with the
  group as the size of the call's Docling workdir (`FORK_CANONICAL_WORKDIR`, `/tmp/docling/<task id>`, which the
  entry knows). The copy is tmpfs: charged to the cgroup as `shmem`, in U once it lands and in no member's `VmRSS`,
  so it is reserved against L until it lands and against `/tmp` until the child is reaped (r3 F8). `parentBytes`
  (r2 F6) is structural per path, a multiple of **this call's request length** R
  (not of the document-level `n`): canonical `3.75 × R` (clone 1, unmarshalled b64 string 1, decoded source 0.75,
  re-encode 1; the request itself is already in U at the entry); plan, index, enrich, VG `1 × R` (the marshal inside
  the boundary call; for an index call the entry computes R from the b64 length and the chunks' bytes before the
  marshal). It is a floor of the Go-side cost of the call, counted as such.
- **Waiting.** FIFO by arrival among `wait` takes; a `tryOnce` take succeeds only when it fits **and no `wait` take
  is queued** (otherwise a stream of look-aheads would take every freed byte ahead of the head). Wake events: a
  child's `release`, a reservation dropped by cancel, a run's end (`Run` returns: the source and its copies are
  garbage; when a `wait` take is queued, and only then, `Run` calls `runtime.GC()` then `debug.FreeOSMemory()`
  before the wake so the re-read sees the drop, r2 F2; an empty queue pays nothing per run end), and the **wake
  clock**: while any `wait` take is queued, the queue re-reads the signal every
  `LockRenewEvery` (the runner's existing periodic clock, one minute in the lab, `fork_document.go:112`; no new
  constant). The clock is what makes memory freed by another process in the cgroup (abstain, probes, r2 F8) and
  heap returned by the Go runtime reachable without an event.
- **Progress rule (r2 F1, replaces v2's termination rule).** On any wake with **nothing in flight** (no reservation,
  spawned or not): a pending cold take runs (it needs nothing but the idle state); else `runtime.GC()` +
  `FreeOSMemory()` once, re-read; if the warm head fits, admit it; else admit the
  **first later `wait` take that fits** (skip-ahead; it is allowed only in this idle state, so a head is never
  starved while something is in flight; its run ends, drops its payload, and wakes the head); else nothing in this
  process can shrink U (U is the Go heap of the queued runs and other processes): the head **keeps waiting on the
  clock** (r3 F1), with a Warn line per tick, `fork admission: no progress` with `kind`, `n`, `res`, `U`, `L` and
  the queued runs with their payloads, until a tick sees U drop (a foreign process ends, a later waiter that fits
  is admitted and its run ends) or the wait is ended from outside: a user stop (STOPPED), a lost run lease
  (redelivery), the ingestor's shutdown. No error is returned for this state and nothing is Nacked: a Nak here would
  redeliver instantly (`nats.go:483`), the run would re-read its source and reach the same state, and after
  `MaxDeliver` 16 the task would stay RUNNING for ever with no reaper (section 0; the pre-existing lab defect row of
  section 5). The waiting run holds its run lease and its NATS worker with the heartbeat, as any blocked run does
  today; the operator's stop is the named way out. Never `ErrChildTooLarge`. Reachability in the lab: it needs U of
  pure Go heap and foreign processes above about `L − res` ≈ 12 GiB; a correctness backstop, counted by the
  measurement as "no-progress ticks" (expected 0).
- **Stop, lost lease.** As deployed: a wait ends with the caller's context; a lost lease is `errLeaseLost` alone,
  any other end keeps the context error with its cause (a preempted look-ahead reads as cancelled and preempted).
- **Lock order** (section 3.6): the admission is taken where shared is taken today, before every Kvrocks lease; a
  queued take holds no Kvrocks lease of its own. Accepted (unchanged from v2): an admitted index child holds its
  reservation while it waits up to `VisionWait` for the lease; the alternative (admit after the lease) would hold a
  lab-wide lease during a memory wait.

### 3.4 Boundary hooks (A2, r2 F9)

`visioncanonical.Command` gains one optional field, `Supervise Supervisor` (`interface{ Started(pid int);
Reaped(state *os.ProcessState) }`, nil for the API's and the abstain process's callers). `runProcess` splits
`cmd.Run()` into `Start`/`Wait` (same semantics: `Wait` always reaps after a successful `Start`), calls `Started`
after `Start` and `Reaped` after `Wait`, before `cleanupProcess`. `forkrun`'s supervisor is per call: `Started`
begins the group sampler on the admission's clock for in-flight children (`child_sample_interval`, section 5: the
one number v3 adds, a measurement cadence, not a bound; the render worker lives tens of seconds per range, so a
one-minute cadence would miss it); `Reaped` reads rusage, stops the sampler, records the observation and releases
the reservation. The reservation belongs to the child, not to the budget grant: adopting a look-ahead call
(`budget.adopt`) hands over nothing (r2 F9).

### 3.5 Wiring (A4)

- The five entries call `Admit` where they take shared today (`sidecar.go:171, 187, 212`, `enrich.go:241`,
  `visualgraph.go:174`), with the kind, `n`, `parentBytes`, `tmpBytes` and the mode from the context; `release`
  deferred first so it runs last (after the leases), as today. A `VisualGraph` wait error goes through the outcome
  classification as today (exclusive design finding 1).
- `Runner.Run`: the exclusive block (`runner.go:282-292`) is removed; the gate stays. `Run` runs the GC step and
  wakes the queue when it returns (`:296-297`).
- **Pre-purge check** in `Runner.run` at `runOnlyChecks` (`:335`, before the purge at `:360`): R4 for the run's
  kinds at the document's `n` (section 3.2: canonical `b64`, index `b64 + maxResult`), which is exactly the `n`
  every range's child will present; `parent(n)` for the check is the canonical path's `3.75 × (b64 + the largest
  task)` and the index path's `1 × (b64 + maxResult)`; cold passes; a failure is `ErrChildTooLarge` before any fork
  output is touched (no purge, no ledger, no child). "Fits now" is never checked here: contention means waiting at
  the child, never refusing (r2 F3). Mid-run (r2 F12): every later canonical and index child presents the same
  `n`, so R4 can fail mid-run only after an observation **during this run** placed the kind's estimate at this `n`
  within `parent(n) + floor` of L (a near-OOM of that kind), or a refusal observation was recorded (r3 F7). That case is logged as "fork admission: a <kind> child of this run
  peaked within <parent> of the limit" and fails the run as `ErrChildTooLarge` after the purge, leaving the
  partial range set a lost lease leaves today; pinned as the only mid-run permanent refusal.
- `lookahead.go:83`: `doc.Size > largeSource` removed; `start` marks the look-ahead context `tryOnce`; a miss
  (the unexported `errNoHeadroom` from `Admit` in `tryOnce` mode, the only place it is returned) is classified
  beside `preempted` (`:270-271`): no origin, counted as `noHeadroom` in the run-end line, the range reruns as the
  head. `fill`'s grant and slot are released on the miss as on a preemption.
- Error mapping (r3 F1, F2): the admission returns exactly two errors to callers, `ErrChildTooLarge` (permanent)
  and the caller's context error (stop, lost lease); a wait is a wait, never an error.
  - run: `ErrChildTooLarge` → `runTask` FAILED with the text (as any error, `:970-975`); `ResolveMarker` counts it
    toward `MaxEnrichmentRetries` (permanent for this record and L; a marker left forever would be a silent loop;
    exhaustion names the reason). A wait ended by stop or lost lease: as deployed.
  - enrich (`ClassifyEnrichment`, `enrich.go:409-440`): `ErrChildTooLarge` as `setupErr` → a new case before the
    `setup:` fallback, `failed("admission: …", EnrichmentRefused)`: the terminal class of a gateway refusal
    (`:427`), which the sweep never re-queues, so no retry budget is burnt on a permanent refusal. A wait ended by
    stop or lost lease → `leaseLost` true in `runForkEnrichment` (`fork_enrichment.go:167-169`) → `nil` terminal,
    the row is left, `retry_count` unchanged (the deployed path). No other admission error reaches the classifier.
  - VG (`visualgraph.go:174-185`): a new case `errors.Is(err, ErrChildTooLarge)` → `run.Outcome =
    VisualGraphFailed` with the error, so the sweep writes `failed` with the reason (`fork_visual_graph.go:425-447`)
    instead of `shutdown`; stop and lost lease keep `VisualGraphShutdown` / `VisualGraphLeaseLost`.
- `newForkRunner`: builds `memsignal` (fails closed), `ChildAdmission`, the supervisor; passes `Supervise` on the
  `Command`.

### 3.6 Lock order (rebase invariant L26) and the deadlock check (r2 F11)

Run lease (`Run`; the enrichment row's held lease for `Enrich`, `fork_enrichment.go:126-165`; the `forkvg_<kb>`
build lease for `VisualGraph`, `fork_visual_graph.go:347`; the gate held by try-once for a backfill `Queue`,
`enrichment.go:786`) → large-source gate (`Run`, `Queue`, a document above `largeSource`) → [for a look-ahead call:
budget grant, then look-ahead slot] → **child admission (cold: exclusive; warm: reservation; a queued take holds
none of the leases below)** → vision lease → tenant lock. A waiting take does hold the leases above it: the
document's run lease, an enrichment row, a VG build key, each per document or per KB; the VG sweep's one goroutine
and the marker sweep's one goroutine block for the whole wait (as the deployed shared take does today). No cross-
process cycle: the admission waits only on process-local releases and the wake clock; every in-flight reservation
holds Kvrocks leases it releases without waiting on the admission; a cold pending take waits for in-flight
reservations, which are bounded by the call budgets (the deployed drain bound: minutes in practice, hours only with
an enrich or VG in flight). Within one run: the head's cold index for range 0 waits for the look-ahead canonical of
range 1 if that is in flight (bounded by `CanonicalBudget`), never the reverse (a look-ahead is `tryOnce`). The
head never waits on its own look-ahead's admission. Starvation of the head by look-aheads: impossible while a
`wait` take is queued (section 3.3).

### 3.7 Failure states, collected (r2 F10: one behaviour each)

| State | Behaviour | Surfaced as |
|---|---|---|
| observed cost cannot fit alone (R4) | refused before the purge (run) or at the entry (any kind) | `ErrChildTooLarge` → FAILED with the text; marker: counted toward `MaxEnrichmentRetries` |
| cost unknown at this size | cold: runs alone after the in-flight reservations drain | Info `fork admission: cold <kind> child runs alone` with `doc_id`, `n`, the drain count; the observation line at reap |
| cost known, does not fit now | waits FIFO; woken by releases, run ends and the clock | Info at wait start and end (`kind`, `n`, `res`, `H`, position, seconds) |
| nothing in flight and nothing fits, after the GC step | the head keeps waiting on the clock; no error, no Nak (r3 F1) | Warn `fork admission: no progress` per tick with `U`, `L`, the queued runs and their payloads; the task stays RUNNING with its heartbeat; ends by a drop in U, a user stop, a lost lease or shutdown |
| observed cost cannot fit alone, enrich / VG (r3 F2) | enrich: `EnrichmentRefused` terminal, not re-queued; VG: `VisualGraphFailed` with the reason | the enrichment row's terminal message `admission: …`; the VG sweep's `failed` row |
| wait ended by stop or lost lease, enrich / VG | enrich: `nil` terminal, row left, `retry_count` unchanged; VG: `Shutdown` / `LeaseLost` | as deployed |
| look-ahead short of headroom or behind a queued waiter | no child now, counted | run-end line `noHeadroom` |
| signal unreadable at start, or no cgroup limit | fork runner does not start | `newForkRunner` error, ingestor log and admin status |
| signal unreadable at an admission or wake | stays queued, re-read on the next tick | Warn line naming the path |
| stop / lost lease during a wait | context error / `errLeaseLost` | STOPPED / redelivery, as deployed |
| OOM kill despite admission | the call fails; the size is cold again (killed warm) or a refusal observation (killed alone), r3 F7 | FAILED, `memory.events`, the record line naming which |
| mid-run R4 failure (near-OOM observation) | run fails after the purge | `ErrChildTooLarge`, the named line; partial range set as after a lost lease |

## 4. Variant: overlap within one large run (a consequence of the rule, not a case)

With the run-level exclusive and `lookahead.go:83` gone, a large document gets today's look-ahead (K =
`canonical_parallel` 2, C = 1, B = 5, unchanged): range n+1's canonical starts when range n's canonical returned
(`fill`), while range n's index runs. The admission decides per child: range 0's plan, canonical and index are cold
(a new largest `n` for each kind) and run alone, one after another; from range 1 every canonical and index is warm
(`n` is document-level, section 3.2, so it is equal for every range), so the look-ahead canonical of range n+1 is
admitted beside the index of range n when `U + res_index_remaining + res_canonical ≤ L`.

**Expected gain (from r1, section 0; r3 F3).** Serial wall = Σ canonical + Σ index = 8,021 + 26,715 = 34,736 s.
The cold start costs two serial canonicals, not one: `take(0)` starts the head canonical 0 and `fill` tries the
look-ahead canonical 1 at once (`lookahead.go:117-125`, `wanted` = `next+1`), both cold; canonical 1 is a cold
`tryOnce` and misses. When canonical 0 ends, `fill` (from `start`, `:287`) tries canonical 1 again, now warm, in a
race with index 0's cold `Admit`: either canonical 1 is admitted first and index 0 waits for it, or index 0 is
pending first and canonical 1 misses and reruns as the head after index 0. In both orders canonical 1 is serial.
From `take(1)` on, canonical n+1 runs beside index n. Cold-start one-ahead wall = c₀ + i₀ + c₁ + Σ_{n≥1}
max(index_n, canonical_{n+1}) = **26,917 s** (0.775 of serial, −7,819 s, 2.2 h; `u2v31_floor.py` over `steps.tsv`:
c₀ 120.4, i₀ 110.5, c₁ 81.3), equal to Σ index + c₀ + c₁ because every index step outlasts the next canonical (0
exceptions for n ≥ 1). The first overlap is **canonical 2 beside index 1**.

**Expected memory.** The composite peaked at 9.12 GiB during canonical steps and 6.38 GiB during index steps
(whole cgroup, render grandchild included, one child at a time). The overlap adds one index tree to a canonical
step: predicted composite peak about **12.5-14 GiB** (9.12 + the index tree, which is 6.38 minus the Go process's
share of it, 1.6-3 GiB), under the 16 GiB harness gate and the 20 GiB limit. `/tmp`: one Docling copy (263.5 MiB)
plus nothing from the index child (M and r1 saw one entry). GPU: two children of one document (Docling + jina), as
M's controls ran five; the budget B bounds it, the signal does not see it.

**The honest ceiling.** Production parses the same book in 7,991 s with up to five ranges in flight
(`MAX_CONCURRENT_TASKS` 5). The runner indexes **strictly in range order** (`runner.go:395-398`, p5 range-parallel
design: the ledger, the counts, the fold and the Steps follow it), so one run has at most one index child at a
time and its floor is Σ index = 26,715 s, 3.3 × production. Adaptive admission removes the *memory* reason for
serialising; it does not change the runner. Prod-like wall for one document needs index parallelism within a run
(about 3.3 index calls in flight: vision lease slots, GPU, the fold) — a runner design of its own, not v3 (operator
question Q7). What v3 does give beyond the 23 %: ordinary documents run **beside** a large run when they fit (today
every ordinary run blocks for the large run's whole life, 9.6 h), which is the queue's throughput, not the one
document's.

**How a measurement proves it** (section 8, run R-A): the same document re-parsed under v3, alone; claims: wall ≤
0.80 × r1 = 27,800 s (prediction 26,917 s for `69f1d25c`; the margin is the overlap's own CPU and GPU contention,
which the serial step times do not contain), `noHeadroom` = exactly 1 (canonical 1's cold miss) or 2 (the race
lost once more at canonical 0's end), and 0 after range 1, composite peak ≤ 14 GiB, `oom_kill 0`, every warm
admission's actual tree peak ≤ its `est`, chunk and token counts equal to r1's (29,712 / 697,807: same bytes, same
sidecar; a difference is a finding).

## 5. Settings and constants

| Number | Today | After | Why |
|---|---|---|---|
| K `concurrent_workers` 5, B `canonical_lookahead_children` 5, C `canonical_lookahead_slots` 1, `canonical_parallel` 2, `index_slots` 3, `vision_slots` 3 | settings | unchanged | throughput, GPU and cross-process bounds the cgroup cannot see |
| `child_sample_interval` | — | **new setting** `fork_sidecar.child_sample_interval`, required (no code default, as the operator's stance on numbers in code), the lab config sets 200 ms (M's cadence, which caught every child HWM at 5 samples/s) | the observation's resolution: a measurement cadence, not a cap; the only number v3 adds (operator question Q1) |
| wake clock | — | `LockRenewEvery` (existing, 1 min) | reused, not new |
| `largeSource` 128 MiB (`large_source.go:30`) | internal constant | unchanged | the gate's threshold; pre-existing; v2's A8 (a setting, fail closed when absent) is dropped from v3 to keep scope (r2 F10 b resolved by not touching it) |
| 16 GiB gate, 768 MiB `/tmp`, watchdog 17/19.5 GiB | harness numbers | harness numbers, unchanged | the harness's safety, not product bounds |
| **pre-existing lab defect (lab Go code, not a production-register entry; r3 F1)**: the lost-lease path's settlement Nacks with a plain `Nak` (`nats.go:483`: instant redelivery, no backoff), the consumer's `MaxDeliver` is 16 (`:281`), and no reaper reschedules a task whose deliveries are exhausted while its row is non-terminal (`ScheduleCreatedTasks` moves CREATED only, `ingestion_task_service.go:991-998`): a run that loses its lease 16 times in a row stays RUNNING for ever | constants and settlement | unchanged; v3.1 adds no trigger to it (nothing in the admission Naks) | one lab defect row, with this evidence; a fix (a `NakWithDelay`, a non-terminal reaper) is its own unit |
| **pre-existing, same class, for the bug register (r2 F15), not fixed here**: `LargeSourceWait` 48 h (`large_source.go:26`), `VisionWait` = `IndexBudget` (`sidecar.go:87`), `WaitDelay` 200 ms (`caller.go:76`), `MaxSlots` 8 (`slot_lock.go:16`), `maxSource` 512 MiB (`sidecar.go:34`), `PlanBudget`/`CanonicalBudget`/`IndexBudget`/`VisualGraphBudget`/`EnrichBudget`, `MaxVisionRangePages` (`visiongateway.go:30`), `LockTTL` 5 min / `LockRenewEvery` 1 min / `StopTimeout` 150 s (`fork_document.go:111, 133`) | constants | unchanged | one register row: "fork sidecar path: hardwired waits, budgets and caps", with this list |

## 6. Units (one job, input, output, failure state)

| Unit | Job | Input | Output | Failure state |
|---|---|---|---|---|
| V0 | this enumeration (section 1) and the stays/changes/goes table (section 2), reviewed before any code | code | sections 1-2 | a writer or a deployed piece missed → added before V4 |
| V1 | `memsignal`: L, U (present keys), `/tmp`, startup check | `/sys/fs/cgroup`, `statfs` | `Read() (L, U, tmpAvail, error)` | unreadable, `max`, parse error → error; no default |
| V2 | boundary hooks (`Supervise`, `Start`/`Wait` split) and the group supervisor + record (R3, R4) | pid, rusage, `/proc` | `est`, observation lines | hooks nil → behaviour unchanged for the API callers (pin); sampler loses `/proc` access → the observation is the rusage floor, flagged |
| V3 | `ChildAdmission`: cold/warm takes, FIFO, `tryOnce`, wake clock, GC step, progress rule, reservations (parent, tmp), `context.Cause` waits | V1, V2 | `Admit/release` | the pins of section 7; mutants listed there |
| V4 | wiring: five entries, `Run`'s exclusive removed, run-end wake, pre-purge R4, `lookahead.go:83` and `tryOnce` classification, `ErrChildTooLarge` mapping in `runTask`, `ResolveMarker`, `ClassifyEnrichment` and the VG outcome switch, `newForkRunner` | V3 | every row of section 1 covered | a `runProcess` caller in the ingestor without `Admit` fails a holder-count pin |
| V5 | L26 text (section 3.6), rebase prompt (`go_lab_rebase_prompt.md:1538-1541`), invariant verification entry, the register row of section 5 | V4 | docs | — |
| V6 | sol review of the diff; **one astra pass on V3 + V4 only**: the progress rule, cold/warm interplay with writer preference, `tryOnce` classification, cancel paths, lock order | V1-V5 | SHIP | re-review capped at two rounds; round two records remaining risk |
| V7 | measurement M-B (section 8) | deploy | verdict | per run below |
| V8 | (later, optional) persisted record with an image fingerprint | V7 evidence that restarts cost too much | — | — |

## 7. Pins (one per cell: input shape × code path) and mutants

Layers: `admission_test.go` pins the queue alone (the E1 pins of the exclusive design carry over: shared/shared,
exclusive waits for holders, writer preference, pending cancelled, wait + stop, wait + lapsed lease; the owner-token
pin goes); `sidecar_test.go`/`enrich_test.go`/`visualgraph_test.go` pin the entries on a real `ProcessSidecar`
with stub children and a fake signal; `runner_test.go`/`lookahead_test.go` pin `Run` and the look-ahead with the
recorded sidecar; `caller_test.go` pins the hooks.

| Cell | Pin |
|---|---|
| signal: each file missing, `max`, parse error, a key absent (`vmalloc`) | V1 errors name the path; the present-key set is summed; `max` → startup error |
| record: no observation / `n ≤ n_max` / `n > n_max` | cold / `max(upper(n), lower(n))` / cold; a smaller `n` after a larger observation is warm (the F4 order) |
| staircases (r3 F5) | observations (37 MB, 4.1), (97 MB, 4.1), (270 MB, 6.5): est(37) = est(97) = 4.1, est(150) = 6.5, est(300) cold; a later (50 MB, 6.0) raises est(50..97) to 6.0 and leaves est(37) at 4.1; dominance pruning keeps only the steps (mutant: `est = p_max` → est(37) = 6.5) |
| R4: `est + parent + floor > L` (r3 F6) | `ErrChildTooLarge` at the entry and pre-purge; cold passes; a run's floor carries its source + b64 (mutant: drop the floor → the pre-purge pin admits a child the fake runtime metrics show cannot fit) |
| OOM underrun (r3 F7) | a warm child killed → that size cold again, the next child there runs alone; a child killed alone → refusal observation, R4 fails for `n ≥ n_killed`; a completed underrun updates the staircases (mutant: enter the kill peak as warm) |
| cold take | runs with no reservation in flight; a warm take arriving meanwhile waits (writer preference); two cold takes serialise |
| cold behind queued warm takes | the cold take runs first once in flight drains; the warm head keeps its position among the warm takes; the warm head is admitted after the cold child's release when it fits (mutant: let the warm head pass the pending cold take) |
| per-range `n` | every range of one document presents the same `n` for plan, canonical and index (a request with more chunks or a longer task is still warm; mutant: size by request bytes → range 1 is cold) |
| warm fit / no fit | admitted at once / queued; woken by a release, by a run end (after the GC step), by the clock |
| reservation of an admitted-not-spawned child | counts as in flight: a cold take waits for it; the progress rule does not fire |
| `tree_i` | an in-flight child's live group RSS reduces its reservation to the remaining growth; a member outside the group is not summed |
| parent bytes per path | canonical 3.75 × R, others 1 × R (a stub signal records the request) |
| `/tmp` reservation (r2 F7, r3 F8) | two canonical takes before either copy lands reserve both sources against L and `/tmp`; a third waits when `tmp_avail` is short; a stub child writing into its workdir reduces its L reservation by what landed and its `/tmp` reservation not at all until reap (mutant: drop `tmpBytes` from `res`) |
| `tryOnce` fit, no waiter / fit, waiter queued / no fit | admitted / `errNoHeadroom` / `errNoHeadroom`; never waits; `fill` releases grant and slot; counted `noHeadroom`; the range reruns as the head |
| progress rule: idle, head fits after GC / later waiter fits / nothing fits (r3 F1) | head admitted / the later one admitted, the head stays first / the head stays queued, one Warn per tick, no error, no Nak; a stop ends it with the context error; a foreign drop in U on a later tick admits it; never while something is in flight (mutant: return an error from the idle state → the "stays queued" pin fails) |
| run end wake | `Run` returning wakes a queued take (mutant: drop the wake → the pin hangs) |
| wake clock | a foreign drop in U (fake signal) admits the head within one tick with nothing in flight and no event |
| hooks | `Started` is called with the live pid before `Reaped`; a nil `Supervise` runs as today; `Reaped` carries rusage; a child killed by the timeout still reaches `Reaped` |
| `Run` of a large document (r3 F3) | no exclusive taken; its range 0 children are cold in turn; the look-ahead canonical 1 tried at `take(0)` misses (cold `tryOnce`); after canonical 0 either canonical 1 is admitted warm and index 0 waits for it, or index 0 is pending and canonical 1 reruns as the head (both orders pinned with a scripted fake signal); canonical 2 is admitted beside index 1 when it fits |
| `lookahead` for a large document | not nil any more; `overlapping`, K, C, locks still disable it |
| pre-purge R4 | fails before the purge with no ledger and no child; passes cold; the mid-run near-OOM case fails after the purge with the named line |
| backfill plan, large document | gate held → `ErrLargeSourceBusy` (existing); gate free → the plan is admitted like any child (cold alone, warm reserved); no exception path |
| `ErrChildTooLarge` mapping, run and marker | FAILED with the text; `ResolveMarker` counts it |
| `ErrChildTooLarge` mapping, enrich (r3 F2) | `ClassifyEnrichment` → `EnrichmentRefused` terminal with `admission:` in the message; the sweep does not re-queue it; `retry_count` unchanged (mutant: fall through to `setup:` retryable → re-queued) |
| enrich wait ended by stop / lost lease | `nil` terminal, row left, `retry_count` unchanged |
| VG wait error (r3 F2) | stop / lost lease → `VisualGraphShutdown` / `VisualGraphLeaseLost`; `ErrChildTooLarge` → `VisualGraphFailed` with the reason, the sweep writes `failed` (mutant: leave the default case → `shutdown`) |
| stop / lost lease in every wait state (queued warm, pending cold) | context error / `errLeaseLost` alone |
| API caller | `visioncanonical.Call` with a nil `Supervise` and no admission: unchanged (the API pools are outside the cgroup) |

Mutants (each must fail a named pin): extrapolate `est` beyond `n_max` (the F4 order pin admits warm instead of
cold); refuse on "fits now" pre-purge (the pre-purge pin); drop the run-end wake; drop the GC step before the
progress rule (the fake signal reports the drop only after `FreeOSMemory`); let the progress rule fire with a
reservation in flight; let a `tryOnce` take pass a queued waiter; let a `tryOnce` take wait; drop the `/tmp`
reservation; sum members outside the group; make `Reaped` skip rusage; keep the exclusive in `Run` (the overlap pin
sees no second child); keep `lookahead.go:83`; Nak or return an error from the idle no-progress state; map
`ErrChildTooLarge` to `EnrichmentRetryable` or to `VisualGraphShutdown`; enter an OOM kill peak as a warm estimate;
estimate with `p_max` instead of the staircases; drop the floor from R4; return `ctx.Err()` instead of
`context.Cause` (the lapsed-lease pin); wait with a plain `sync.RWMutex` (the stop pin hangs).

## 8. Measurement M-B (after deploy; the same discipline as M)

Record state is part of every run's preflight: the record is process-local, so B0 reads the admission's startup
line (empty record) and the recreate time, and before every run the admission's record dump line (per kind:
`n_max`, both staircases, refusal observations) is captured, since R-B's warm pass and R-C run on a record the
earlier runs filled (r3 F5: R-C's ordinary kinds are warm from R-B's documents, its large document cold; the
coupling of section 3.2 is read off the dump, not assumed); no smoke document runs before a cold measurement (r2
F16 a). Every child
logs one admission line (`kind`, `n`, mode, `est`, `res`, `pid`, position, wait seconds) and one reap line (tree
peak, rusage, members seen, `actual/est`), so the harness no longer assigns kinds from the task log and the sampler's
`cmdline` selection is a cross-check only (r2 F16 c). Fresh `OUTDIR` per run; the watchdog of the exclusive design
(document and dataset id per run, stage 2 posts the stop) stays as the harness's safety.

| Run | State / control | Does | Claim each number proves | Fails when |
|---|---|---|---|---|
| R-A overlap, alone | control: r1 `69f1d25c` serial under the exclusive binary (34,736 s, 9.12 GiB composite, 29,712 chunks); record empty | re-parse the same document alone under v3 (`run 1, delete true`) | wall ≤ 27,800 s (0.80 × r1; prediction 26,917 = Σ index + c₀ + c₁, r3 F3); `noHeadroom` 1 or 2 and 0 after range 1, no look-ahead wait after range 1 (the admission allowed every overlap from canonical 2 on); composite peak ≤ 14 GiB (the overlap's cost, versus 9.12 alone); `oom_kill 0`; `actual/est ≤ 1` for every warm admission (the cost model is safe); counts equal to r1 (same output) | `oom_kill > 0`, a permanent refusal, a watchdog stage, counts differ |
| R-B admission under heavy load | control: M's heavy control (DL1-DL4, 97/71/62/37 MB, K=5, no admission: 18.20 GiB non-reclaimable, `memory.current` 19.58 of 20 GiB) | the same four documents, keeper depth 4, 1,500 s, first cold then warm (two passes; the cold pass is reported, the warm pass is the measurement) | composite peak < L with waits (the rule holds where K=5 alone did not); waits (total, max, kind, depth) = the cost of safety; docs/h versus M's mixed control (throughput beside the rule); no-progress ticks (expected 0) | `oom_kill > 0`, a permanent refusal |
| R-C large beside load | control: M on `f9478b05` (17.41 GiB at 330 s, watchdog stage 1, load stopped) | R-B's load at depth 4, then `99569ec4` or `c804462f` admitted (gate line within 60 s, target 5) and run to COMPLETED with the load kept four deep for one hour, then alone | composite peak < 16 GiB for the whole window (M failed at 17.41); ordinary documents completed during the large run (today 0 in 9.6 h); the large run's wall beside load versus R-A; waits per kind; `/tmp` max; GPU max | as R-B; stage 2 stops the large document, which then needs a re-run |
| R-D cleanup | — | `cleanup.sh`: 0 everywhere | — | leftovers → delete by id, re-count |

Pass: `oom_kill 0` in every run, no `ErrChildTooLarge`, no-progress ticks 0, `actual/est ≤ 1` for every warm
admission (a cold admission has no estimate and produces the first observation), R-A's wall and counts, R-C's
composite under 16 GiB. The remaining queue (`c804462f`, `a6b6a296`) then runs under v3 with the same preflight.
R-A re-parses a document already parsed under the exclusive binary; the operator decides whether that duplicate
parse is acceptable as the control (Q6) or whether `a6b6a296`, not yet parsed, is R-A with r1 as a same-class, not
same-document, control.

## 9. Size and review

Implementation: V1 one day; V2 two to three days (the boundary split, the group supervisor, the record, pins with
stub children); V3 two to three days (the queue with two modes, the clock, the progress rule, the reservations,
pins and mutants); V4 two days (entries, `Run`, look-ahead classification, error mapping, the pre-purge check);
V5 half a day; V6 one to two days (sol, one astra pass, at most two rounds). Measurement: R-A about 7.5 h of wall
plus its enrichment row; R-B two passes of 1,500 s plus setup; R-C about 8-10 h; analysis a day. **About two weeks
of calendar**, the re-parse queue (`c804462f`, `a6b6a296`) either waiting on it or finishing under the exclusive
binary first (Q8). Astra reviews the V3 + V4 diff with one question: "can the progress rule, the cold-before-warm priority with
writer preference, and the `tryOnce` classification deadlock, starve the warm head beyond the stated bound, or
admit two cold children at once under any cancel order?" Sol reviews everything else. No strong reviewer on this document.

## 10. Operator questions

- Q1 `child_sample_interval`: a required setting with the lab at 200 ms, or a code default? (v3: required.)
- Q2 process-local record versus persisted with an image fingerprint (V8 later)? The real per-restart cost of
  process-local (r3 F4): about 5 min of cold parse children for the largest document, plus the first enrichment
  after the restart alone for its whole call (about 1-1.5 h), plus the first VG build alone (its whole call, when
  the sweep is on). (v3.1: process-local first, with that cost stated.)
- Q3 refuse to start without a cgroup memory limit (`memory.max == "max"`) rather than fall back to the host total?
  (v3: refuse.)
- Q4 the idle no-progress state keeps the run waiting on the clock (RUNNING, heartbeat, Warn per tick, ended by
  stop or a drop in U), with no Nak and no error (r3 F1)? The alternative, a Nak, ends in exhausted deliveries with
  the task RUNNING for ever (the lab defect row). (v3.1: wait.)
- Q5 cold = exclusive from `Admit` to release, which for an index spans its lease waits and for enrich and VG the
  whole call: hours for the first enrich or VG after every restart (r3 F4). Accept, or exclude enrich and VG from
  the cold rule at the price of no bound on their first run (not recommended: unbounded is what M measured)?
- Q6 R-A's control: re-parse `69f1d25c` a second time, or use `a6b6a296` with r1 as a same-class control?
- Q7 the throughput ceiling after v3 is the runner's range-ordered index (Σ index, 3.3 × production for this book):
  scope the index-parallelism design now, or after M-B?
- Q8 the queue (`c804462f`, `a6b6a296`): finish under the exclusive binary, or wait for v3?

## Review findings (r2), disposition

| F | Verdict in v3 | Where |
|---|---|---|
| F1 deadlock when every source holder waits | FIXED | 3.3 progress rule: in-flight includes admitted-not-spawned reservations; idle → GC step → head, else skip-ahead, else the head keeps waiting on the clock with a Warn per tick (r3 F1: no Nak, no error) |
| F2 Go heap lag → false refusal | FIXED | 3.3: `runtime.GC` + `FreeOSMemory` at run end before the wake and before any idle decision; the wake clock; no refusal from lag |
| F3 pre-purge refuses under contention | FIXED | 3.5: R4 "fits alone" only; cold passes; contention waits at the child |
| F4 origin extrapolation lock-out | FIXED | 3.2 R3: no extrapolation; `n > n_max` → cold, run alone, observe; `n ≤ n_max` → `max(upper(n), lower(n))` (r3 F5) |
| F5 descendants (render grandchild) | FIXED | 3.2: process-group sum via `/proc` (`pgid == pid`), rusage as the floor; per-child cgroups impossible (ro mount, no delegation, section 0); index sized by bytes |
| F6 unreserved parent allocations | FOLDED | 3.3 `parentBytes`: canonical 3.75 × R, others 1 × R (R = the call's request length), counted as a floor; the vision index request's source is in `n` and R |
| F7 `/tmp` promised twice | FOLDED | 3.3: Docling bytes reserved from `Admit` to `release` |
| F8 abstain in the container | FOLDED | 1: "same cgroup, other process", seen through U; 3.3 wake clock gives the re-read path |
| F9 pid hook, look-ahead/head inconsistency | FOLDED | 3.4 `Supervise` (`Started`/`Reaped`); `tryOnce` on the look-ahead context read by every entry; reservation per child, no handoff on adopt; a preempted look-ahead never waited |
| F10 contradictions (read error; `large_source_mib`) | FOLDED | 3.1/3.7: stays queued, re-read on the clock (one behaviour); `largeSource` untouched in v3 (A8 dropped), so no absent-setting case |
| F11 "a waiting child holds no lab-wide lease" | FOLDED | 3.6 names the run lease, the enrichment row, `forkvg_<kb>`, the backfill's gate; the two sweeps block for the wait |
| F12 mid-run refusal by size | FOLDED | 3.5: the pre-purge check uses the run's largest `n` per kind; the only mid-run permanent refusal is the near-OOM observation case, named and pinned |
| F13 composite not exhaustive; `MemTotal` fallback | FOLDED | 3.1: present keys incl. `percpu` (and `vmalloc` where present); no fallback, refuse to start |
| F14 record key misses the image | FOLDED | 3.2: process-local record (recommended), persistence with a fingerprint as V8 (Q2) |
| F15 constants on the path | PRE-EXISTING | 5: one register row listing them; not fixed here |
| F16 M-A | FOLDED | 8: record state in preflight, cold pass before the measured pass, admission and reap lines per child (no tautological criterion), M's controls named per claim, the cold stall named in R-A/R-C |

## Review findings (r3, on v3), disposition in v3.1

| F | Verdict in v3.1 | Where |
|---|---|---|
| F1 no-progress Nak → exhausted deliveries, task RUNNING for ever | FIXED | 3.3 progress rule: the head keeps waiting on the clock (Warn per tick; ended by a drop in U, stop, lost lease, shutdown); no error, no Nak; 3.7 row; Q4; the pre-existing instant-Nak / `MaxDeliver` 16 / no-reaper property recorded as a lab defect row in section 5 (lab Go code, not the production register) |
| F2 enrich and VG mappings | FIXED | 3.5 error mapping: `ClassifyEnrichment` gets `ErrChildTooLarge` → `EnrichmentRefused` (terminal, never re-queued); stop / lost lease → `nil` terminal, no retry burn; VG switch gets `ErrChildTooLarge` → `VisualGraphFailed`, stop / lost lease unchanged; 3.7 rows; pins in 7 |
| F3 first overlap, floor, pin, R-A criterion | FIXED | 4: canonical 1 is serial in both orders of the `fill` / index-0 race; first overlap canonical 2 beside index 1; floor recomputed from `steps.tsv` as 26,917 s (c₀ 120.4 + i₀ 110.5 + c₁ 81.3 + Σ max), 0.775; pin in 7; R-A: wall ≤ 27,800 s, `noHeadroom` 1 or 2 and 0 after range 1 |
| F4 cold cost understated | FIXED | 3.3 cold take: exclusive from `Admit`, before the vision-lease and tenant waits (`sidecar.go:212` before `:222-223`, `:253`): up to 9 h for an index by the budgets, the call alone in practice; "after the leases" rejected (a cycle with `vision_slots` 1); 3.2 restart cost restated (5 min parse, 1-1.5 h enrich, a whole VG build); Q2, Q5 reframed |
| F5 `est = p_max` couples every ordinary child to the large peak | FIXED | 3.2 record as two dominance-pruned staircases; `est = max(upper(n), lower(n))`; the coupling stated (reaches only requests larger than every document observed below the large one); the proposal paragraph aligned; 8: the record dump captured before every run |
| F6 R4 omits the process floor | FIXED | 3.2 R4: `est + parent + floor ≤ L`, floor = the runtime's non-object classes from `runtime/metrics` + the payload this call already holds (a run's source + b64, an entry's request) |
| F7 OOM underrun flag without effect | FIXED | 3.2 OOM bullet: a killed warm child makes its size cold again; a child killed alone becomes a refusal observation, R4 fails for `n ≥ n_killed`; a completed underrun updates the staircases; 3.7 row; pin |
| F8 tmpfs copy unreserved against L | FIXED | 3.3 warm take: `res` includes `tmpBytes` until the copy lands (the workdir's size sampled with the group), against `/tmp` until reap; pin |

## Impact checked

- `codegraph callers` (CLI, this session): `ChildExclusion.Shared` (the five entries + tests), `ChildExclusion.
  Exclusive` (`Runner.Run` through `ChildExclusion()` and tests; CodeGraph also lists `updateForkDatasetVision`
  `fork_vision_settings.go:255`, which was read: it calls `forkSettingsLock(...).Exclusive(ctx)`, the slotted lock's
  one-argument method, a name match only), `Runner.Run` (forkrun: `runForkDocument` + tests), `holdLargeSource`
  (`Run :277`, `Queue :786`), `runProcess` (`CallPlan`, `Call`, `CallIndex`, `CallEnrich`, `CallVisualGraph`,
  `CallAbstain`, `reportProcess` test-only), `ProcessSidecar.{Plan,Canonical,Index,Enrich,VisualGraph}`,
  `EnrichmentBackfill.Queue` (`ResolveMarker` + tests), `ChildBudget.{enter,tryAhead}`, `lookahead.fill` (`take`,
  `start`, tests), `Runner.{lookahead,canonicalRange,indexRange}` (`run` only).
- `codegraph impact`: `ChildExclusion` 196 symbols (exclusion.go, `exclusion_entries_test.go`, `exclusion_test.go`,
  the entries); `runProcess` 29; `ProcessSidecar` 201 (every forkrun test fake and literal); `Runner.Run` 85.
- Serena `find_referencing_symbols`: `Sidecar` (`Runner.Sidecar`, `noExclusionSidecar` test), `canonicalFunc`
  (`lookahead`, `budgetLookahead`, `countingCanon`), `visioncanonical.Command` (every literal: `newForkRunner`,
  `forkeval/abstain/wire.go:123`, the test helpers of forkrun, visioncanonical, abstain).
- Read: `exclusion.go`, `caller.go:22-102`, `process_linux.go`, `runner.go:240-470, 700-750`, `sidecar.go:25-285`,
  `lookahead.go:60-317`, `budget.go`, `large_source.go`, `lease.go:40-70`, `enrichment.go:750-830`,
  `enrichment_marker.go:130-184`, `validate.go` (copy sites), `index.go:95-230`, `plan.go:115-135`,
  `fork_document.go:40-142`, `forkquery/worker/process.go:410-445`, `slot_lock.go:10-20`,
  `fork_sidecar_config.go:28-82`, `ingestion_service.go:351-410, 655-690, 895-990, 1066-1100`,
  `docker/compose.go-app.yml` (ingestor `mem_limit 20g`, `pids_limit 4096`), `pdf_render_isolated.py:110-140`,
  `canonical_bootstrap.py:20-30`, `vision_sidecar/README.md:95-110`, `task_executor_limiter.py:15-25` (prod,
  read-only), the r1 evidence folder (read-only), M's sampler.
- Lab probes, read-only under `timeout`, inside `ragflow-go-app-ingestor-1`: mounts, the cgroup root listing,
  `cgroup.controllers`, `subtree_control`, `cgroup.type`, `memory.{max,high,stat,events}`, `pids.{max,current}`,
  `/proc/*/stat` (pgid, sid), `/proc/1/environ`, `smaps_rollup` and `task/<pid>/children` of the live child.
- Blast radius for the implementer's brief: `caller.go` (`Command`, `runProcess`); `exclusion.go` → the admission;
  the five entries; `Runner.Run`/`run` (`runner.go:277-297, 335`); `lookahead.go:83, 164-234, 257-290`;
  `enrichment_marker.go:171-174`; `ingestion_service.go:943-946`; `newForkRunner`; `fork_sidecar_config.go` (one
  setting); every `ProcessSidecar` literal and `Sidecar` fake in the tests listed by `codegraph impact`;
  `exclusion_entries_test.go` (owner-token and run-exclusive pins replaced); the L26 text.

## Hard facts corrected in v1/v2 (still standing)

1. Five stored sources above 128 MiB, the largest `a6b6a296` at 289,326,861 bytes (Psychology, Docling).
2. `69f1d25c` is a byte-identical duplicate of `f9478b05`; r1 re-parsed it under the exclusive binary (29,712
   chunks / 697,807 tokens versus `f9478b05`'s 25,395 / 617,129 under the earlier binary: the exclusive run's
   cross-check already differs; noted in `result.json`, to investigate separately).
3. The API upload cap (128 MiB) does not bound sources that arrive by the file manager or the syncer; the admission,
   not the cap, is the guard.
4. K also sizes the knowledge-compile consumer; unchanged. NATS: K is client-side only.
5. TCM parses with Docling: the `/tmp` copy is live (M correction 1); a child's kind is not on its command line (M
   correction 2; the admission lines of section 8 replace the task-log method).

## Review status

- r1 (sol, v1 "K=2"): SHIP WITH FIXES; the operator ruled out fixed caps.
- r2 (sol, v2): DO NOT SHIP, F1-F16; disposition above.
- r3 (sol, v3 at `27e70f6b7`): SHIP WITH FIXES, F1-F8 (`review_u2_admission_design_r3.md`, `04dc3f0e2`);
  disposition above.
- v3.1 (this file, 2026-11-12, designer agent): r3 F1-F8 folded; the amended 3.2/3.3/3.5/3.7 are the sections r3
  asked to be checked once more. Binding: no implementation before that check and the operator's answers to Q1-Q8;
  the astra pass is for the V3 + V4 diff only.
