Reviewer: codex gpt-6.2-sol (profile: default) — findings verified and extended in-model against the source

# RC-237 (c) design r1 review — docs/develop/audits/rc237c_r2_maps_detach_20261121/design.md

## Impact checked
- `SymbolMapsCache`: `codegraph impact` (Codex and I both ran it; the index is initialized). It reaches probe_cache.go (Get:50, Cached:80, RefreshAsync:95, sleep:124), probe_cache_test.go (7 pins plus the `inFlight`/`mapsCache` helpers), handler fork_eval.go (the ForkEvalMaps interface :46-50, StartCoverage:223, autoCoverageMap:363), jobs runner.go (MapsSource :56, gate:475), and server/api fork_retrieval.go:228 (wiring) and fork_eval.go:99,102 (Deps.Maps, h.Maps).
- `Get` callers in production: handler fork_eval.go:249 (R2, request-bound) and runner.go:478 (gate, on r.ctx plus StartupBudget; called from the job goroutine at runner.go:507 and :645, never from the request). probe_cache.go:120 is the RefreshAsync flight.
- `RefreshAsync`: handler fork_eval.go:369 (R3 Auto) plus route tests.
- `Cached`: handler fork_eval.go:367 plus RefreshAsync tests.
- `Probe.symbolMaps` / `SymbolMaps` (probe.go:199,205): the only non-test caller is the cache's Get. The exported `SymbolMaps` has no production caller.
- Method values and implementers (grep for literals): the ForkEvalMaps implementers are SymbolMapsCache, fakeEvalMaps (fork_eval_test.go:68) and countingMaps (:92). jobs `mapsFake` keeps Get.
- `h.Detect` (server/api/fork_eval.go:89 → symbols.Detect over KB rows and metadata) makes no probe-pool call.
- Conclusion for Q2: after the change no request-bound path reaches process.call for symbol_maps. R2's other steps (Detect, Jobs.StartCoverage → runner.start) make no probe call on the request; the gate runs in the job goroutine.

## Q1 (Await concurrency): sound
`refresh()` captures `done` under c.mu, and the flight's defer clears `c.refreshing` before it closes `done`, so a joiner that holds `done` is always released. A caller that arrives in the clear-to-close gap starts a new flight; it is not stranded. There are no nested locks: Cached takes Generation() outside the lock and then takes c.mu briefly, and Get stores under c.mu only. The wait is bounded by the caller's ctx and the flight's RefreshBudget ctx. pool.run selects on ctx.Done (pool.go ~374), so it cannot wait forever. The re-read goes through Cached's generation check, so Await never returns maps tagged with a non-current generation as of that read.

Codex #1 (a sampled generation in Cached races a late gate store) is killed. Reading Generation() under c.mu does not close the window: the pool can move to generation N+1 an instant after any read returns. The same race exists today for every Cached and Get caller. It is not a defect of this design.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Medium | internal/handler/fork_eval_test.go:476, :589 (countingMaps :92-115) | The R3 "no fetch" pins count `gets`. Once Get leaves the handler interface, G6b `gets==0` (:476) is vacuous, and the refusal-path pin (:589, sum of every maps call == 0) does not count Await. A mutation that makes R3 (or a refusal path) call `Await` survives. | Add an `awaits` counter to countingMaps. Assert `awaits==0` at :476 and include it in the :589 sum. Give fakeEvalMaps an Await that returns its err (the :344/:598 R2 not-ready pins). List these edits in the design's Pins. | VERIFIED |
| F2 | Medium | design.md:53, :84-85; fork_eval.go:248 | No pin asserts R2's 30 s wait cap. Mutation `h.Maps.Await(c.Request.Context())` survives: H1 cancels explicitly, H2 checks the flight deadline, and P4 is cache-level. A POST from a client that never disconnects then waits the full RefreshBudget (120 s). That is the R-i failure "R2 hangs past the request deadline" (wp9_design.md:478). | Add a handler pin with a fake ForkEvalMaps that records `ctx.Deadline()` in Await and asserts ≈ forkEvalMapsDeadline. | VERIFIED |
| F3 | Low-Medium | design.md:39-45, :59-67; wp9_design.md:194-195 | Two unstated deltas against "worker_busy transient … never answering not ready because of it" until R2's own deadline. (a) R2 joins an older flight that runs out of its RefreshBudget on busy a few seconds later. Await returns not-ready at once although most of R2's 30 s remain. (b) (Codex #2) R2 joins a flight in a long backoff sleep (32 s or 64 s), and the job gate's Get fills the cache meanwhile. R2 refuses at its 30 s deadline while a valid cache exists; the old in-request Get could have rechecked it. | (b): on ctx.Done, read Cached() once more and return it when non-nil (cheap; no loop). (a): either restart a flight when the joined flight ended with busy and ctx is still live (record the flight's last error; non-busy failures stay one-shot, so no spin), or state (a) explicitly as an accepted delta. Pin the chosen behaviour. | VERIFIED (code paths) |
| F4 | Low | design.md:81, probe_cache_test.go:287 | (Codex #5) No pin shows that R2's Await and R3's RefreshAsync share one flight. A mutation with separate flight slots for Await and RefreshAsync passes P6 (two Awaits) and the existing RefreshAsync pins. P6 can also pass through a late second caller's cache hit unless the test proves both callers joined before the release. | P6b: hold a RefreshAsync flight, start an Await, confirm that it joined (inFlight unchanged and no second `entered`), release, assert 1 probe call. In P6, synchronize both Awaits before the release. | VERIFIED |
| F5 | Low | design.md:99-104 | (Codex #3) The remaining-risk text says a kill needs "an exchange that stalls about 2 minutes". It does not: the flight's deadline also spans lease wait and busy backoff, so a lease taken just before expiry is killed mid-exchange by the watchdog (process.go:243 → end → kill) even for a millisecond frame. The exposure exists today for R3 (RC-233) and the gate, and was larger for R2 before the change (30 s). It is not a regression, but the statement is wrong. | Reword the risk: kill at deadline when a lease lands near expiry. File it as pre-existing (register) if it is kept out of scope. | VERIFIED (watchdog), SUSPECTED (likelihood) |
| F6 | Low | design.md:90-95; wp9_design.md:479 (R-j row), :176, :194-195 | The docs list misses the wp9 acceptance row R-j ("with an empty cache, worker_busy retried until 30 s"), which becomes false: the retries now run in the detached flight under startup_budget. | Add the R-j row (and R-i's "past the request deadline" wording if F2 changes it) to the doc edits. | VERIFIED |

## Verified clean
- Q2: R2 is the only request-bound Get/process.call path. The gate (runner.go:475, called at :507 and :645) runs in the job goroutine on r.ctx. Detect makes no probe call. RefreshAsync is already detached.
- RefreshBudget > 0 in production: fork_retrieval.go:228-229 sets it from sidecar.Probe.StartupBudget. The pool refuses StartupBudget <= 0 (pool.go:150, per the hard facts). P7 (zero budget) is therefore a test-only cell, consistent with dropping an inline Get fallback.
- Fork order (maps → detection → name check → running key) is unchanged. With a valid cache, P1 or the first half of H2 keeps the second-POST running answer free of probe calls.
- Lifetime cancellation at stop ends flights at once, so Await answers not-ready quickly during shutdown. Acceptable.
- H2: the existing first half (two POSTs, 1 probe call) needs RefreshBudget set or Await refuses. The design says so.
- A production pool is a GenerationCaller. A test pool that is not one gets generation 0 and is never cached, so Await always refuses. Test fakes must report a generation; the existing probeCaller and blockingCaller do.

## Tests touched (by the design, once implemented)
probe_cache_test.go (P1-P8 plus F4's P6b), fork_eval_test.go (H1, H2, the F1 countingMaps/fakeEvalMaps edits, the F2 deadline pin), and the server/api wiring test (fork_retrieval_wiring_test.go:89 builds `&route.SymbolMapsCache{}`; it compiles unchanged).

## Verdict
SHIP WITH FIXES. The Await mechanism is race-free and Q2 is fully covered. Fix the pin gaps F1 and F2 (mutations survive today), decide and pin F3, and fold F4-F6 into the design before implementation.

## Fixed-shape records
- UNIT pins/handler-fakes | VERDICT FAIL (F1) | REASON the R3 no-fetch pins do not count Await | EVIDENCE fork_eval_test.go:476, :589 | SCOPE the countingMaps and fakeEvalMaps test fakes and the design's Pins table
- UNIT pins/R2-wait-cap | VERDICT FAIL (F2) | REASON a request-ctx mutation survives | EVIDENCE fork_eval.go:248; design.md:84-85 | SCOPE one new handler pin
- UNIT cache/Await semantics | VERDICT PASS on races; FAIL on deltas (F3) | REASON busy-at-flight-end and fill-during-backoff are unstated | EVIDENCE probe_cache.go:50-76, :95-122; wp9_design.md:194-195 | SCOPE Await's ctx.Done branch (re-read Cached) and optionally busy-only re-join; the design deltas section
- UNIT pins/shared flight | VERDICT FAIL (F4) | REASON Await and RefreshAsync sharing one flight is unpinned | EVIDENCE probe_cache_test.go:287 | SCOPE route tests
- UNIT docs | VERDICT FAIL (F5, F6) | REASON the remaining-risk text is wrong and the R-j row is missing | EVIDENCE process.go:243; wp9_design.md:479 | SCOPE design.md and the wp9 edit list
- UNIT Q2 reachability | VERDICT PASS | EVIDENCE runner.go:475/507/645; server/api/fork_eval.go:89; probe.go:199-206
