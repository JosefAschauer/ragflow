# U2 adaptive child admission: code review, round 1 (sol tier)

Reviewer: codex gpt-6.1-sol (profile: default). Every Codex finding was re-verified in-model, and the findings
marked "in-model" were added. Scope: `git -C /home/jo/rf/ragflow_go-u2adm diff 623db25bc..b8160799d` (V1-V6).
No worktree file was edited. Codex's Serena attempt left an untracked `.serena/` cache dir in the worktree; it was
not removed. Mutants and the probe ran as scratch-file overlays (`docker/go-lab-test.sh`, `BUILDER_EXTRA`).

## Impact checked

- CodeGraph is initialized in the worktree.
  - In-model: `codegraph callers` for `ProcessSidecar.{Plan,Canonical,Index,Enrich,VisualGraph}`,
    `ChildAdmission.{Admit,Check,RunEnded}`, `runProcess`, `NewCgroupAdmission` and `ProcessSidecar.callAbstain`.
  - Codex: impact/callers/callees across all scoped symbols.
  - Serena was unavailable to Codex ("No language servers available"), so callbacks were covered by CodeGraph plus
    reading. Grep was used for literals only (`p.Command`, `visioncanonical.Command{`).
- Spawn writers: `runProcess` ← `Call`, `CallPlan`, `CallIndex`, `CallEnrich`, `CallVisualGraph`, `CallAbstain`.
  - The five in-process entries take `p.admit` (admission_entry.go:140) and pass `command.Supervise`.
  - `CallAbstain` ← `ProcessSidecar.callAbstain` ← `AbstainExport/AbstainAB` ← `forkeval/abstain/command.go`, which is
    the standalone `--fork-abstain` process with its own `ProcessSidecar` (wire.go:124), as in design section 1.
- `Check` ← `Runner.checkAdmission` (runner.go:500, 503). `RunEnded` ← `Runner.Run`: CodeGraph lists only the tests,
  and the production call was read in the diff. No production caller of the removed `ChildExclusion` remains.
- Live lab ingestor, read-only probe: `pids.current` 18 = 15 Go threads + 1 zombie `tesseract` (PPid 1, an old
  child's pgid 1065263) + the probe's `sh` and `cat`.

## Findings (UNIT, VERDICT, REASON, EVIDENCE, SCOPE)

**F1 Critical (in-model). UNIT: V3 admission. VERDICT: FAIL (regression).**
- REASON: `Admit` handles a wait error with `drop(res)` (admission.go:346-349), which clears `waiters` and `pending`
  only (:673-676). The take can be admitted by another goroutine's `decide` (:582-585) after its context ended but
  before the waiter takes `mu` back (`wait`'s deferred Lock, :700). The waiter then returns the context error with no
  grant, and the reservation stays in `inflight` until restart.
  - Cold leak: `coldInFlight` blocks every take.
  - Warm leak: `inflight` never empties, so no pending cold take (:411) and no progress rule (:432) ever runs again.
  - Either leak: the reservation's supervisor never starts, so `fitsWithin` charges its full `reserved()` against
    every later fit.
  - Trigger: a stop or lost lease of a queued take whose `ctx.Done` wakes it, racing any release, run-end or clock
    `decide` for `mu`. A parked waiter whose `changed` closes first is not affected: the first probe ordering gave
    0/200.
- EVIDENCE: an overlay probe (admission_test.go plus one test) cancels the waiter's ctx while the test holds `mu`, then
  calls `remove(hold)` and `decide()`. Result: `admission_test.go:1246: 200 of 200 cancelled waiters left their
  admitted reservation in flight`.
- SCOPE: the `Admit` wait-error branch: `remove(res)` when `res.admitted`, or hand back the grant. Add one pin.

**F2 High. UNIT: V2 supervisor, V3 `reaped`. VERDICT: FAIL.**
- REASON: a kill is a rise in `memory.events` `oom_kill` (supervisor.go:115). That counter counts kills by any OOM
  killer, global OOM included (kernel cgroup-v2 doc).
  - Consequence: a cold child killed by a global OOM while it was alone becomes a durable `ErrChildTooLarge`
    (admission.go:617-626): FAILED, `EnrichmentRefused`, or VG `failed`. The 2026-11-12 10:06 incident (cgroup at
    7/20 GiB) is exactly that case.
  - This violates V6: "a refusal must rest on evidence ..., not on transient host pressure".
  - The binding-3 term `U − tree ≤ floor` is not checked.
- EVIDENCE: supervisor.go:115 and admission.go:617. Today the lab's zombie (F3) hides this.
- SCOPE: the refusal predicate. Require cgroup-local exhaustion: a rise in `memory.events` `oom`/`max`, or U near L at
  the last live sample. Restore the binding term. Pin a global-OOM cell and a cell where the bytes contradict a
  refusal.

**F3 High (in-model). UNIT: V3 progress rule, V2 supervisor. VERDICT: FAIL.**
- REASON: foreign detection compares `pids.current` with own threads (admission.go:477; supervisor.go:183 adds the
  group's threads). Zombies count in `pids.current`.
  - The lab ingestor already holds an unreaped zombie (see F13), so `foreign > 0` always holds there.
  - Effect: the progress rule's no-foreign "runs cold" branch can never run, which brings back the R2-1 absorbing
    wait: the head waits for good, with a Warn per minute and the task RUNNING. The kill refusal is dead too.
  - Deviation (a) is rejected.
- EVIDENCE: the live probe above (pids.current 18 = 15 + zombie + 2 probe tasks).
- SCOPE: use the design's byte test (`U − live` above sampling noise), or count only non-zombie tasks outside this
  process and the child's group. The fix must not depend on zombies being reaped.

**F4 High. UNIT: V4 wiring (pre-purge). VERDICT: FAIL.**
- REASON: `checkAdmission` checks index at `holder.bytes + maxResult` (runner.go:503). A non-vision Index presents
  `n = maxResult`, because `request.Source` is nil (sidecar.go:247-255, runner.go:785-790).
  - For text documents the pre-purge check never meets the entries' evidence, so a refusal arrives mid-run, after the
    purge.
  - All text documents share one index `n`, so a single refusal at `maxResult` refuses every text index until
    restart.
- EVIDENCE: the code lines above. TestPrePurgeR4 (admission_entries_test.go:695) seeds a canonical refusal only.
- SCOPE: one `n` contract shared by the entry and the pre-purge check. Decide deliberately what `n` a text index uses.
  Pin the index cell.

**F5 Medium (in-model). UNIT: V3 release step and V4 payload closures. VERDICT: FAIL.**
- REASON: `Payload.Release` runs on the head's goroutine with `mu` released (admission.go:454-460).
  - In that window a clock, run-end or other `decide` can admit the youngest waiter, which runs `Restore`
    (:356-367).
  - The late `drop` then sets `request = nil` or `BytesB64 = ""` after the refill, and the child spawns without its
    source.
  - It is also an unsynchronised write to another goroutine's local `request` (sidecar.go:205).
- EVIDENCE: read, not run.
- SCOPE: call `Release` with `a.mu` held (the holder's mutex never takes `a.mu`), or make `Restore` re-check. Pin it.

**F6 Medium. UNIT: V3. VERDICT: FAIL.**
- REASON: `without` (admission.go:684-690) and front reslicing (`waiters[1:]`, `pending[1:]`; :413, :491) keep removed
  reservations reachable through the backing arrays.
  - Each reservation's `Payload` closures hold the run's `sourceHolder` (base64) and the request.
  - So up to one source per slice stays resident after its run ended. It counts in `live` (floor) and in U, while
    `known` excludes it.
- EVIDENCE: read. Codex rated it High; it is Medium here, because it is bounded at one entry per slice.
- SCOPE: nil out the vacated slots and copy instead of reslicing from the front.

**F7 Medium. UNIT: V3 classify/decide. VERDICT: FAIL.**
- REASON: with the signal unreadable, `classify` returns before the evidence check (admission.go:255-258), so even a
  refusal observation at exactly `n` is skipped. A cold take is then admitted from `pending` without any reading
  (:410-415).
  - Design 3.1 and V6 say an unreadable signal "stays queued".
- EVIDENCE: read. Both unreadable-signal pins seed warm takes only (admission_test.go:896, :1147).
- SCOPE: check `refusals[n]` without the reading, and hold a cold take while the signal is unreadable. Add pins.

**F8 Medium. UNIT: V2 supervisor. VERDICT: FAIL.**
- REASON: `Reaped` samples after `Wait` (supervisor.go:112), and that sample overwrites `tree`, `used` and `foreign`
  from the last live sample. The refusal predicate therefore reads post-exit state.
  - Example: a foreign process that left between the last tick and the reap turns a kill under contention into a
    refusal.
- EVIDENCE: read. supervisor_test.go:106 keeps the fake child present during `Reaped`.
- SCOPE: keep the last live sample separate from the final rusage and `oom_kill` read.

**F9 Medium (in-model). UNIT: V3 R4 evidence. VERDICT: FAIL.**
- REASON: the "completed peak no longer fits" refusal (admission.go:260-265) uses `floor = live − known`.
  - `live` includes unswept heap garbage (`/memory/classes/heap/objects`) and request copies that `known` omits.
  - No GC step runs before this durable refusal, against r2 F2 ("no refusal from lag").
- EVIDENCE: read.
- SCOPE: run `gcStep` and re-evaluate before returning `ErrChildTooLarge` on the peaks branch.

**F10 Medium (in-model). UNIT: V3/V4 pins. VERDICT: FAIL.**
- REASON 1: the "canonical 3.75 × R" pin is tautological: it compares the logged parent against
  `canonicalParentBytes(...)` itself (admission_entries_test.go:444).
- REASON 2: the schedule pins (TestALargeRunsChildrenAreAdmittedPerChild and others) run on `admittingPipe`
  (:148-220). It re-implements the entries' takes and has already drifted: its index parent omits the chunks
  (:210 vs sidecar.go:251-254).
  - Codex adds: no real Canonical or Index restore pin (only Plan, :1219), no changed-source restore cell.
- EVIDENCE: mutant A (`canonicalParentBytes = request`) SURVIVED the whole
  `Admission|Entries|Canonical|PrePurge|Large|Lookahead|Payload` set (`ok forkrun 6.0s`).
- SCOPE: tests only. Pin literal multiples; drive the schedule pins through the real entries or one shared take
  builder.

**F11 Low (in-model). UNIT: V4/V5. VERDICT: FAIL.**
- REASON: the wake clock is a literal `time.Minute` (service/fork_document.go:72), not `LockRenewEvery`, yet the
  rebase prompt and the register row say it reuses `LockRenewEvery`.
- EVIDENCE: fork_document.go:72 vs :121.
- SCOPE: pass the runner's `LockRenewEvery`.

**F12 Low (in-model). UNIT: V2. VERDICT: FAIL.**
- REASON: if `Started`'s signal read fails, `oomAtStart` stays 0 (supervisor.go:81-83). The cgroup's historical
  `oom_kill` count then reads as this child's kill: rollback, and a refusal if the child was cold and alone with a
  non-zero exit.
- EVIDENCE: read.
- SCOPE: no kill without a baseline.

**F13 Medium. UNIT: lab runtime (not U2). VERDICT: FAIL, pre-existing.**
- REASON: the Go server is PID 1 in the ingestor container and never reaps reparented orphans. Every killed child's
  grandchildren (tesseract, the render worker) stay as zombies.
  - Effect: `pids.max` is 4096, so over a long uptime fork eventually fails.
  - This zombie is also why F3 is live today.
- EVIDENCE: the probe: `1066255 (tesseract) Z`, PPid 1.
- SCOPE: the bug register (an init or `tini`, or a subreaper that reaps). Not the U2 fix loop.

## Verified clean

- All five entries `defer grant.Release()` right after a successful `admit`. VG's switch returns before the defer
  only on error.
- `reaped` runs synchronously inside `runProcess` (Reaped is called before `Call` returns), so the `grant.Refusal()`
  read after the call is ordered.
- `Started` and `Reaped` are skipped when `Start` fails; release still runs. A restore failure at admission uses
  `remove` (admission.go:362-366).
- Mappings:
  - `ErrChildTooLarge` → `EnrichmentRefused` before the `setup:` fallback, with `leaseLost` checked first via
    `runForkEnrichment` (enrich.go:423).
  - VG → `failed` (visualgraph.go:179), and stop or lost lease keep `shutdown` / `lease_lost`.
  - `ResolveMarker` counts it in the generic attempts path; it is not special-cased like `ErrLargeSourceBusy`.
- Config: the parse refuses a non-positive `child_sample_interval`; `newForkRunner` refuses a missing one; the signal
  fails closed on `max` or an unreadable file at start. The ledger names the deploy prerequisite.
- Record: the staircase insert and pruning are correct for the design's example. `killed` drops steps and peaks at
  `n ≥ n_killed` and recomputes `n_max` from the retained steps.
- `tryOnce` misses when cold, pending, cold in flight, a waiter queued, or no fit. `lookahead.start` classifies
  `errNoHeadroom` beside `preempted`, and `take` reruns the range as the head.
- Deviations accepted:
  - (c) base64-only payload: `source` is dead after the holder is built.
  - (d) enrich and VG take no payload.
  - (f) the interval is required at `newForkRunner`.
  - (g) Canonical fails closed without its size; the runner is its only production caller.
  - (h) 1-3 misses, with R-A's "exactly 1" made conditional.
- Deviations rejected: (a) by F3; (b) and (e) by F2.

## Tests touched (none in the tree; scratch overlays only)

- Mutant A, parent bytes 1×: SURVIVED (F10).
- Mutant C, refusal ignores `obs.Foreign`: KILLED by TestAdmissionKillIsARefusalOnlyWhenTheChildWasTheCgroup.
- Mutant D, supervisor foreign ignores the group's threads: KILLED by TestSupervisorReadsAnOOMKillFromTheEventsDelta.
- F1 probe: FAIL 200/200.
- Not run: a clean full `./internal/ingestion/forkrun/` pass on the unmodified tree, `-race`, the two known
  pre-existing `-race` Index failures, the service and config packages. The mutant runs do not establish a green
  baseline.

## Docs

- Rebase prompt L26: matches the mechanism, but "Pins (mutation-checked)" is overstated (F10) and the
  `LockRenewEvery` claim is wrong (F11).
- Ledger: says "units V1-V5", while the commits call the host signal V6, which is the review unit in the design. It
  claims v3.2 implemented despite F2-F4.
- Register row: accurate apart from F11.

## Verdict

DO NOT SHIP. F1-F4 are required. F5-F12 are fix-round material. F13 goes to the register.
- Remaining risk: the astra pass on admission.go's wait and progress rule is still outstanding. F1 and F5 are both
  regressions this diff introduces.
- Round 2 is the cap.
