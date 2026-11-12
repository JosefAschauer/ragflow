# U2 adaptive child admission: code review, round 2 (last), sol tier

Reviewer: codex gpt-6.1-sol (profile: default). Every finding below was re-verified in-model against the code, and
three mutants were run in-model.

- Scope: fix diff `b8160799d..d97a8b1f3` in `/home/jo/rf/ragflow_go-u2adm` (914443102 code, d97a8b1f3 docs).
- Round-1 inputs: `review_u2_admission_code_r1_sol.md` (F1-F13) and `review_u2_admission_code_r1_astra.md` (F1-F5).
- Codex: read-only and static. Its `git status` showed only the untracked `.codegraph/` and `.serena/`, so the tree
  is unchanged.

## Impact checked

CodeGraph was initialized in the worktree. Codex used the CodeGraph CLI (impact, callers, callees, explore) and
Serena references for payload callbacks and the supervisor `reaped` callback.

| Symbols | Callers, writers and readers |
|---|---|
| `Admit`, `classify`, `Check`, `wait` | Five sidecar entries reach `Admit` through `ProcessSidecar.admit` (Plan, Canonical, Index, Enrich, VisualGraph). `Runner.checkAdmission` (pre-purge) calls `Check`. |
| `grant` / `ChildGrant.Release`, `remove`, `drop` | Every entry defers grant release: a `sync.OnceFunc` that runs remove + decide under `a.mu`. Cancellation and restore failure also call remove. |
| `decide`, `progressRule`, `admitIdle` | Writers: `Admit`, grant release, the wake clock goroutine, `RunEnded`. |
| `memSnapshot`, `read`, `fits`, `fitsCgroup`, `fitsWithin` | `read` is called from `tryOnce`, `decide`, `admitIdle` and `progressRule`. It takes `supervisor.live()` (`a.mu` then `s.mu`) before `signal.Read`. |
| `without`, `popFront` | Called from `drop`, `remove`, `admitIdle`, `decide` and `progressRule`. Every `popFront` call site is guarded against an empty list. |
| `childSupervisor.Started`/`sample`/`live`/`Reaped`, `ChildAdmission.reaped` | `runProcess` drives the lifecycle. `Reaped` calls the admission callback after it releases `s.mu`, so the lock order `s.mu` then `a.mu` never occurs. |
| `foreignProcesses`, `processGroup` | The supervisor sampler (with the child's group excluded) and the admission's `foreign` (group 0, used only in `progressRule`). |
| `sourceHolder.src`/`resident`/`restore`/`restoreLocked`/`release`/`payload` | `Runner.canonicalRange` (non-look-ahead path calls `src`, look-ahead calls `resident`) and the payload callbacks in Plan, Canonical and Index (Serena). |
| `planTake`, `canonicalTake`, `indexTake`, `indexSize`, `requestTake`, `Durable` | All five entries and the test pipe `admittingPipe` use them. `indexSize` also feeds `checkAdmission`. `Durable` is read only by the kill-refusal predicate. |
| `costRecord.refused` | `classify` only. |

Lock order checked in-model: `a.mu` then `h.mu` (Release under `a.mu`), `a.mu` then `s.mu` (`read`). No reverse
nesting exists: holder Restore/refill takes no `a.mu`, and the supervisor calls `reaped` outside `s.mu`.

## Findings (UNIT, VERDICT, REASON, EVIDENCE, SCOPE)

**R2-1 High. UNIT: V3 refusal predicate (`ChildAdmission.reaped`). VERDICT: FAIL (unresolved part of sol F2; deviation b).**
- REASON: `alone` never tests the binding term `U − tree ≤ floor` at the last live sample, which is design
  p5_u2_fewer_workers_design.md:215-218 (R2-3).
  - The cgroup `oom` counter shows *where* memory ran out (this cgroup, not the host). It does not show *what* was
    resident.
- Failure scenario:
  1. Non-reclaimable charge without a live process sits in the cgroup: tmpfs files under `/tmp` from an earlier
     workdir or other shmem.
  2. A cold, durable child runs alone, with `known == 0` and no live foreign process.
  3. The cgroup hits its limit and both `oom` and `oom_kill` rise.
  4. The kill becomes a refusal observation at that document's n. Every later attempt gets `ErrChildTooLarge`, a
     durable FAILED, until restart.
- EVIDENCE: admission.go:683 `alone := res.cold && res.take.Durable && obs.CgroupOOM && a.known(res) == 0 && !obs.Foreign`.
  `obs.Used` and `obs.Tree` are only logged (:689-690).
- SCOPE: the `alone` predicate in `reaped`, plus one pin where Used − Tree > floor with CgroupOOM set and the expected
  outcome is no refusal.
  - If the plain byte term is too noisy because file-backed page cache is in U, subtract `memory.stat` `file`, or
    give a stated margin. Do not drop the term.
  - The operator may instead accept this as a recorded gap (see Deviations).

**R2-2 Medium. UNIT: V3/V4 text-index evidence (`classify` peaks branch, `checkAdmission`). VERDICT: FAIL (sol F4 partially open; the pre-purge half is a regression of this diff).**
- REASON: every text index takes n = `maxResult`, and `Durable:false` acknowledges that this n identifies no
  document. But `record.evidence` still treats a completed peak at that n as refusal evidence, and `Durable` guards
  only the kill branch.
  - Before the fix, the pre-purge check keyed text documents at `n + maxResult` with n = the source size, so it never
    met the entries' key.
  - Now it does: one heavy text index refuses every text document before its purge whenever
    `peak + parent + floor > L` after the GC step.
- Failure scenario:
  1. Text document A completes an index with an 8 GiB peak.
  2. Later the floor reaches 3 GiB under a 10 GiB limit.
  3. Small text document B is refused pre-purge (ErrChildTooLarge, FAILED) on A's evidence and never runs.
- EVIDENCE:
  - admission_entry.go:223-226 (`indexTake`, `Durable: b64 > 0`) and runner.go:503-510 (`indexSize(0, …)` for a
    text plan).
  - admission.go:274-285 and record.go:202: the peaks branch has no `Durable` gate.
  - The new pin `TestPrePurgeR4ChecksTheTextIndexAtTheEntrysSize` (admission_entries_test.go:1306-1319) seeds exactly
    this shared peak and *expects* the refusal. It pins the defect.
- SCOPE:
  - `classify`: completed-peak refusal only for durable takes, which needs `Durable` passed in or the kind/n rule
    restated. `Check` needs the same information.
  - The pin inverts: a text index is estimated, never refused, from a shared n.

**R2-3 Medium. UNIT: V2 supervisor (`sample` / `Reaped`). VERDICT: FAIL (residual sol F8; reaches refusals only through `Foreign`).**
- REASON: the fix removed the explicit post-Wait `sample()`, but a ticker sample can still run after the child died
  and before `Reaped` closes `stop`.
  - `sample` publishes `tree` and `members` whenever `processGroup` succeeds (`processGroup` succeeds with 0 members
    when the pid is gone).
  - It also publishes `foreign` whenever err == nil.
  - Nothing checks that the group was still live.
- Failure scenario:
  1. The last live sample sees the child and a live foreign process (`Foreign=true`).
  2. The child is OOM-killed and the foreign process exits.
  3. Before `Reaped` stops the sampler, a tick sees an empty group and no foreign process, and sets `Foreign=false`.
  4. The kill under contention becomes a refusal (given R2-1, nothing else stops it).
- EVIDENCE: supervisor.go:196-205 (unconditional `s.tree`/`s.used` writes and `s.foreign = foreign > 0`).
  `Reaped` (:116-125) stops the sampler only after `Wait` returned.
  - `TestSupervisorReadsTheOOMCountersAndForeignProcesses` uses a long interval and keeps the fake child present, so
    it cannot see this.
  - VERIFIED by reading. The window is one sample interval; it was not reproduced.
- SCOPE: `sample` publishes tree, used and foreign only from a sample that saw a live (non-zombie) group member.
  Add a pin with a tick after the child left.

**R2-4 Low. UNIT: V3 release step under `a.mu` (astra F2 fix). VERDICT: FAIL (regression, liveness only; in-model finding).**
- REASON: `Payload.Release` now runs under `a.mu` and takes `h.mu`. `sourceHolder.src` (non-look-ahead
  `canonicalRange`, before `Admit`) holds `h.mu` across `restoreLocked`, which is a `Store.SourceBytes` read.
  - So the progress rule can hold `a.mu` for a whole store read. This happens when it releases a waiter that shares a
    holder with a range goroutine of the same run that is restoring that holder.
  - During that read every admission operation blocks: grant releases, `reaped`, cancelled waiters taking the lock
    back, clock ticks, `Check`.
  - This is not a deadlock: the restore path takes no `a.mu`.
- EVIDENCE: admission.go:497 (Release under `a.mu`), admission_entry.go:83-93 and 119-133 (I/O under `h.mu`),
  runner.go:535-537 (non-look-ahead `src`).
  - The comment at admission.go:494-496 says the release "does no I/O". That is true of the release itself, but it can
    block waiting on another goroutine's I/O.
- SCOPE: `restoreLocked` may do the store read without `h.mu` and publish under it, re-checking `b64`. Or accept it as
  a recorded latency gap.

## Round-1 closure (each original scenario re-run against the new code)

| Finding | Status | Evidence |
|---|---|---|
| sol F1 / astra F1 | Closed | The wait-error branch removes an admitted reservation from `inflight` (admission.go:367-377). The `wait` deferred relock is taken before the check. Mutant M1 (`drop` only) **killed** `TestAdmissionACancelledTakeAdmittedBeforeRelockLeavesInFlight` (in-flight 1 after return). |
| sol F2 | Partial | A pure global OOM no longer refuses (`CgroupOOM`). Mutant M2 (predicate without `obs.CgroupOOM`) **killed** `TestAdmissionKillIsARefusalOnlyWhenTheChildWasTheCgroup` at admission_test.go:1060. The binding byte term is still missing: R2-1. |
| sol F3 | Closed | Zombies and dead processes are excluded by the `stat` state. Live lab probe (read-only, ragflow-go-app-ingestor-1): PID 1, the zombie `tesseract` and the probe's own `sh`. In steady state the foreign count is 0. |
| sol F4 | Partial | The entry and pre-purge keys now match, and text kills are never refusals. Completed-peak aliasing remains, and the new pin encodes it: R2-2. |
| sol F5 / astra F2 | Closed | `released=true` and the whole `Release` run under `a.mu`. A release needs `inflight` empty, checked under the same continuous hold (admitIdle, then release, with no unlock between). An admitted take can no longer be released before its Restore. New cost: R2-4. |
| sol F6 | Closed | `without` shifts and clears the tail slot. `popFront` goes through it. No caller iterates and mutates beyond `admitIdle`, which returns right after the removal. |
| sol F7 | Closed | A refusal at exactly n is checked before the read (admission.go:263). `decide` admits nothing without a reading, and the clock keeps running while either queue is non-empty (`stopClock` only when both are empty), so every tick retries. A transient read failure costs at most one clock period; a permanent one blocks all children (intended, design 3.1). Mutant M3 (admit pending before the read) **killed** `TestAdmissionUnreadableSignalStillRefusesAndHoldsColdTakes` (an unreadable line missing, because the cold take was admitted). |
| sol F8 | Partial | The explicit post-reap sample is gone and counters are read separately. The ticker variant remains: R2-3. |
| sol F9 | Closed | GC step, re-read and re-evaluated floor before the peaks refusal. Pin `TestAdmissionRunsTheGCStepBeforeADurablePeakRefusal`. |
| sol F10 | Closed (one cell open) | The literal `request*15/4` assertion (admission_entries_test.go:444). `admittingPipe` now builds with `planTake`/`canonicalTake`/`indexTake`. Real Canonical and Index restore pins exist. No pin covers a source that changed during a restore. |
| sol F11 | Closed | One `lockRenewEvery` constant feeds both the admission clock and `LockRenewEvery` (fork_document.go:72, 122, 144). |
| sol F12 | Closed | `baseline=false` blocks both `OOMKilled` and `CgroupOOM`. Side effect: a real kill without a baseline also skips the rollback (rare, transient read error; accepted). |
| sol F13 | Pre-existing, not U2 | A lab defect row was added to the design table, with `init: true` as the fix direction. The admission no longer depends on it. |
| astra F3 | Closed | `read()` samples the supervisors before `signal.Read`. Takes admitted later in the same decide pass are absent from the map and get no credit, which is the conservative direction. |
| astra F4 | Closed | `src` restores and reads under one `h.mu` hold. Pin `TestSourceHolderReadsUnderOneHold`. |
| astra F5a | Closed | `progressRule` defers `broadcast`. |
| astra F5b | Closed for the look-ahead | A look-ahead uses `resident()` and misses. The non-look-ahead `src` still restores a released holder before `Admit` (pre-existing design; see remaining risk). |

Mutants: three were run in-model, all in the scratch tree as read-only overlays through `BUILDER_EXTRA`, and the
worktree was not touched. Command:
`go-lab-test.sh ./internal/ingestion/forkrun/ -run 'Admission|Entries|PrePurge|Supervisor|Canonical|Lookahead|Payload|Large|Source'`.
All three were killed.

## Deviations

| Deviation | Decision | Reason |
|---|---|---|
| (a) foreign = live non-zombie processes outside this pid and the child's group | **Accept** | Removes the zombie wedge (F3). The lab steady state is 0. Caveats: transient `docker exec` or healthcheck processes count for one tick (benign delay). A live orphan grandchild of a killed child counts until it exits; that is real memory, but the wait can become absorbing again if such an orphan never exits. Descendants that `setsid` count as foreign while the child runs (conservative: no refusal). |
| (b) `U − tree ≤ floor` logged, not tested; the cgroup `oom` counter is the refusal evidence | **Reject** (R2-1) | `oom` is necessary but not sufficient. If the byte term is too noisy, refine it (file-backed pages, margin) rather than drop it. Alternatively, the operator records it as a gap binding on the measurement step. |
| (c) global-OOM kills roll back, refuse nothing | **Accept** | Matches the verified counter semantics (`oom 0 / oom_kill 1` after the 10:06 global OOM) and V6. |
| (d) R2-5 take(1) race open (fits-one regime) | **Accept as a recorded gap** | Both outcomes stay serialized. It affects miss/overlap expectations, not memory safety. Not re-reviewed here. |

## Verified clean

- The `memSnapshot` ordering and the lock order (`a.mu` → `s.mu`, `a.mu` → `h.mu`, no reverse).
- `without` / `popFront`.
- The clock re-wake on unreadable reads.
- `/proc` races in `foreignProcesses`: an exited pid is skipped on read error, the state and pgid come from one
  `stat` read, and `LastIndexByte(')')` handles parentheses in comm.
- `refused()` at exact n with no reading.
- The `Durable` assignments: plan, canonical, enrich and VG are true; index is `b64 > 0`.
- The F11 constant.
- The F12 baseline.
- The F10 shared builders.

## Tests touched

None in the tree. Three mutant runs in scratch, through `docker/go-lab-test.sh` with `GO_LAB_BUILD=build-p5conc`,
one at a time.

## Verdict

**SHIP WITH FIXES.** All concurrency findings close (astra F1, F2, F4, F5 and F3 for its original case), with no new
lock inversion. The open items are on durable refusal safety:

| Item | Status | Fix scope |
|---|---|---|
| R2-1 | Pre-existing gap | Small, local: the `alone` predicate plus one pin |
| R2-2 | Regression in the pre-purge path; the pin encodes it | Small, local: gate the peaks refusal on durable, invert the pin |
| R2-3 | Residual | Small, local: publish only live samples, plus one pin |
| R2-4 | Low regression, liveness only | Fix or record |

Codex's own verdict was DO NOT SHIP, on R2-1 to R2-3. The in-model view differs because each is a narrow local fix,
none affects the fits/admission path, and each only makes the tool refuse more than it should. Run the fixes without
another review round; their pins prove them.

Remaining risk after this round:
- (pre-existing) A non-look-ahead `canonicalRange` reads a released holder back before `Admit`, which undoes the
  release step for parallel ranges of the same run.
- (pre-existing) A permanently unreadable signal stops every child, with a Warn per minute.
- (pre-existing, F13) PID 1 never reaps zombies.
- (deviation a) A long-lived live orphan makes the progress rule wait.
- (deviation d) The take(1) race.
