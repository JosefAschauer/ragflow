# U2 child admission: concurrency review r1 (astra)

Reviewer: codex gpt-6-astra (profile: default). The findings below were verified against the code by the invoking Claude reviewer, who also added F5.
Scope: `git -C /home/jo/rf/ragflow_go-u2adm diff 623db25bc..b8160799d -- internal/ingestion/forkrun/{admission.go,admission_entry.go,lookahead.go,runner.go,sidecar.go}` (1430-line patch).
Question: deadlock or livelock, over-admission, reservation or payload leaks, FIFO and cold ordering. Error mapping and pins belong to the sol review and are not covered here.
Raw Codex output: /tmp/ragflow-go-codex-review-u2adm.out. After the run the worktree showed only the untracked `.codegraph/` and `.serena/` (Serena's own directory); no tracked file changed.

## Impact checked
- Codex used the worktree's CodeGraph CLI (`callers`/`callees`/`impact`/`explore`; the index is initialized) and Serena `find_referencing_symbols` for the payload callbacks and `canonicalFunc`. Covered symbols: `NewChildAdmission`/`NewCgroupAdmission`, then `newForkRunner`. `Check`, called by `checkAdmission`. `Admit`, called by `ProcessSidecar.admit`, which the five entries (Plan, Canonical, Index, Enrich, VisualGraph) call. `decide`, called by Admit, the grant release, the clock and `RunEnded`. `progressRule`, `admitIdle` and `youngestUnreleased`, called from Admit. The fit helpers. `admit`/`reaped`, where the supervisor callback reaches `reaped`. `RunEnded`/`Dump`, called by `Runner.Run`. The `sourceHolder.{src,release,restore,payload}` methods, called by the runner, look-ahead `start`/`fill` and the entries. `lookahead.{take,fill,start}`.
- The invoking reviewer re-ran `codegraph callers Admit` in the worktree. Results: `ProcessSidecar.admit` (admission_entry.go:142) plus tests. `admit.go:42 Admitter.Admit` is a different type and matches by name only. The lock sites are enrich.go:284 (tenant lock after admit), sidecar.go:270 (vision lease), sidecar.go:414-427 (holdTenant), lookahead.go:204 (look-ahead slot, before a tryOnce take) and large_source.go:58 (gate).
- `-race` run: `go-lab-test.sh ./internal/ingestion/forkrun/ -race -count=1` produced no DATA RACE. The only failures were the 2 known Index failures (`TestIndexReturnsTheGatewayCacheRefusals`, `TestIndexChecksTheResultsTOCAgainstTheAdmittedPoint`). No test covers the interleavings below.
- Read-only lab probe of `ragflow-go-app-ingestor-1`: `pids.current` 18, PID 1 `ragflow_server` with 15 threads, and the remaining entries were the probe's own `sh`/`cat`. No foreign process stays resident, so the progress rule's cold branch can be reached. The container may run an image built before this diff.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Critical | admission.go:334-350 (346-348), 673-676 | A wait that ends with ctx after another goroutine has already admitted the take calls `drop` (queues only). The reservation stays in `inflight` with no grant and no child. | After `wait` returns an error, re-check `res.admitted`: either treat it as admitted (grant, then Release) or `remove(res)` and `decide()`. | VERIFIED |
| F2 | High | admission.go:454-460; admission_entry.go:116-131; sidecar.go:172, 205-207, 257 | The release step sets `released` and drops mu before it calls `Payload.Release`. The waiter can be admitted and restored in that gap, and the late Release then clears the restored request and holder. | Call `Payload.Release` under a.mu (it takes only h.mu and does no I/O). Alternatively, mark "releasing" and have the restore in Admit wait for it. | VERIFIED |
| F3 | Medium | admission.go:422/379 + 557-567; supervisor.go:140-143 | `fits` subtracts the supervisor's latest tree/landed bytes from a signal reading taken earlier. Memory sampled after the reading is credited but is missing from U. | Read the supervisor's values before the signal, or credit a sample only when it predates the reading. | VERIFIED by construction (narrow window) |
| F4 | Medium | admission_entry.go:79-86 | `src` restores and reads `b64` in separate critical sections, so a release can land between them. A look-ahead then builds a request with an empty `BytesB64`. | Do the restore and the read under one h.mu hold. | VERIFIED |
| F5 | Medium | admission.go:497-513 (admitIdle to admit, no broadcast); lookahead.go:300 + runner.go:517 | (a) A later waiter admitted by `admitIdle` is not woken until the next clock tick. That widens F1's window to a whole clock period. (b) A look-ahead `fill` started while this run's waiter is released calls `holder.src`, which reads the source back and undoes the release step. | (a) Broadcast after an admitIdle admission. (b) Do not restore inside a look-ahead before its tryOnce: build the request after tryOnce, or skip fill while one of the run's takes is released. | (a) VERIFIED, (b) SUSPECTED (needs fill to coincide) |

### F1 (UNIT `ChildAdmission.Admit` cancellation)
- VERDICT: fail.
- REASON: `Admit` checks `!res.admitted` only before `wait`. When `wait` returns a ctx error, Admit calls `drop` (waiters/pending only) and returns an error without a grant. If another goroutine admitted the take meanwhile, it stays in `inflight` permanently.
- EVIDENCE:
  1. G1 queues a cold take; it is in `pending` while A's child is in flight, and it reaches `wait` at :346.
  2. G1's ctx is cancelled (stop or lost lease). The `select` at :701-713 takes `ctx.Done`, and G1 blocks on the deferred `mu.Lock` at :700.
  3. G2 runs A's `grant.Release` (:391-396). `remove` makes `inflight` empty, and `decide` at :410-414 admits G1's pending reservation, setting `admitted=true` and appending it to `inflight` (:582-585).
  4. G1 takes mu, then `drop(res)` (no effect on inflight), `decide`, and returns the error.
  - The reservation is never released and no child exists to reap it. Because it is cold, `coldInFlight()` stays true: every later `decide` returns at :407, every tryOnce misses, and every wait take in the process hangs until the ingestor restarts.
  - A warm leak instead pins `remaining` at its full reservation, and the progress rule never runs again (it needs `len(inflight)==0`). Pending cold takes are never admitted.
  - The same race occurs when both select cases are ready (Go picks at random), and over a whole clock period through F5(a).
- SCOPE: `Admit` lines 346-350 only.

### F2 (UNIT `progressRule` release step)
- VERDICT: fail.
- REASON: the transition from released to restored is not atomic with respect to the Release callback.
- EVIDENCE:
  1. H runs `progressRule`. It sets `Y.released=true` (:454), logs, and unlocks (:458) before `Payload.Release()` (:459).
  2. The clock goroutine (:739-742), or `RunEnded` of another run, takes mu. `decide` (:427-430) admits H and then Y, because memory came free, and broadcasts.
  3. Y's goroutine wakes and sees `released && !restored` (:356). `Restore`, through `h.restore`, finds `b64` still set (admission_entry.go:99-100), runs `refill`/`rebuild` and sets `restored=true` (:367). The child call starts.
  4. H now calls `Release`: `drop()` sets `request = nil` (sidecar.go:205), or `request.Source.BytesB64 = ""` for Plan and Index, and `h.release()` clears `b64`.
  - Y's child is spawned with a nil or empty request, or the clear races the marshal (a data race). The range fails spuriously.
- SCOPE: `progressRule` release step; optionally a releasing flag read by `Admit` at :356.

### F3 (UNIT `fitsWithin` snapshot)
- VERDICT: fail (narrow).
- REASON: the reading U is taken at t0 and `supervisor.live()` returns a sample that can be from after t0, so the in-flight credit includes bytes U does not contain.
- EVIDENCE: L=1000, U=400, A in flight with reservation 600, B asking for 400.
  1. `decide` reads U=400 at :422.
  2. A's child grows to 400, so the actual U is 800, and the sampler publishes tree=400 (supervisor.go:147-175, not under a.mu).
  3. `fitsWithin` computes (600-400)+400 = 600 <= 600 and admits B.
  4. The true commitment is 800 + 200 + 400 = 1400 > L.
  - The window lasts from `signal.Read` to the `live()` call, plus the decide loop that reuses one reading across waiters. It is short but unbounded in magnitude.
- SCOPE: `fitsWithin` and `supervisor.live` ordering.

### F4 (UNIT `sourceHolder.src`)
- VERDICT: fail.
- REASON: there is a time-of-check to time-of-use gap between `restore` (:80) and the read (:83-85).
- EVIDENCE:
  1. Run R's look-ahead goroutine is in `canonicalRange` (runner.go:517). `restore` returns nil because `b64` is set.
  2. Another run's head is in `progressRule`, which picks R's queued index or canonical waiter as the youngest and calls `Release`, setting `h.b64=""`.
  3. The look-ahead reads an empty `BytesB64`, builds the request (runner.go:521), and its tryOnce later succeeds once the queue drains.
  - Result: a canonical child with an empty source fails, which becomes a range error and the run fails. This holds even with F2 fixed.
- SCOPE: `sourceHolder.src`/`restore`.

### F5 (UNIT `admitIdle` wake / look-ahead restore)
- VERDICT: (a) fail, latency, plus it widens F1; (b) suspected inefficiency that defeats the release step.
- REASON for (a): `admit` does not broadcast. `progressRule` returns to the head's loop, which `continue`s into `wait`, so the admitted later waiter Y sleeps until the next `decide` (normally the clock tick). During that time Y's reservation is in flight without a child, and a ctx cancel in that period triggers F1.
- REASON for (b): a look-ahead `start` goroutine (lookahead.go:300 fill, then canonicalRange at runner.go:517) calls `holder.src`, which reads a released holder back from the Store before the tryOnce that will then miss. The bytes the release step freed come back, and the released reservation still counts its payload (`reserved()` :574-576). The head therefore sees less headroom, and the next steps release more payloads or run cold.
- SCOPE: (a) admission.go `admitIdle`/`progressRule` broadcast; (b) lookahead/runner ordering of `holder.src` vs tryOnce.

## Verified clean
- Lock order: the large-source gate (runner.go Run), then Admit (each entry), then the vision lease (sidecar.go:270), then holdTenant (sidecar.go:411-430). Enrich takes Admit before the tenant lock (enrich.go:284) and VisualGraph takes it before the build lease.
  - Nothing that holds a Kvrocks lease or the gate waits on admission. A look-ahead takes its slot lease (lookahead.go:204) before a tryOnce take, which never waits.
  - Grant release is deferred first, so it runs after lease and lock release.
  - With vision_slots 1 or 3, a cold child in flight waiting on the vision lease serialises the process for at most VisionWait. Nothing in admission waits on the lease, so there is no cycle, either within a process or across processes (admission is process-local, and the leases are bounded waits).
- Mutexes: a.mu then s.mu only (`fitsWithin` calls `supervisor.live`). `Reaped` releases s.mu before `s.reaped` (supervisor.go:124-128). h.mu never nests a.mu: restore runs in Admit with a.mu released, and the progress-rule Release runs without a.mu.
- No lost wakeup: `wait` captures `a.changed` under mu (:698), and `broadcast` closes and replaces it under mu (:717-720), which every `decide` defers.
- Cold exclusion: a pending cold take is admitted FIFO only when `inflight` is empty (:410-414). The progress-rule cold branch also requires `pending` empty (admitIdle :498 is checked right before it, with no unlock in between when the release loop breaks). tryOnce misses on cold, pending or waiters (:375). Writer preference over queued warm takes is by design.
- Warm FIFO: `decide` admits from `waiters[0]` only. A later waiter skips ahead only in the idle progress rule (admitIdle), which is by design.
- Over-admission, apart from F3: every admission happens under a.mu, and the decide loop appends each admitted take to `inflight` before the next `fits`. A released take's reservation includes its payload until `restored` is set under mu.
- Releases: `sync.OnceFunc` makes repeated Release idempotent, and a restore failure removes the in-flight reservation (:362-366). A released waiter that ends with ctx needs no restore because the run ends. `restore` is idempotent under h.mu.
- Clock: it starts on the first queued take and stops in `decide` once both queues are empty. A clock left over after progressRule removes the last head stops on the next tick.

## Tests touched
None (read-only). The `-race` run is listed under Impact checked.

## Remaining risk (not findings)
- Low: while idle-blocked, every wake (arrival, tick, RunEnded) puts the head through the progress rule, which costs a full `runtime.GC` and `FreeOSMemory`. This is bounded by events, not a livelock.
- Low: an unreadable signal in the idle state (`decide` :422-425, `admitIdle` :501-503) admits nothing until the signal is readable again. The constructor fails closed, so only transient read failures stall.
- `foreign = pids.current - ownTasks` compares two reads taken at different moments, so a thread spawn in between gives a transient false "foreign" and one more clock tick of waiting.

## Verdict
DO NOT SHIP until F1 and F2 are fixed. F1 can permanently wedge every child admission in the ingestor process. F3 and F4 are cheap fixes that should land in the same round, and F5(a) is a one-line broadcast. Each fix stays inside the listed SCOPE, and each needs an interleaving pin (a hook to block G1 before relock, and a hook to block Release after unlock).
