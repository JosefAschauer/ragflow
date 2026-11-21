# RC-237 (c): R2 fetches `symbol_maps` off the request — design r2 (2026-11-21)

Register: `production_bug_register.md` RC-237 (c), lab only, Low.

r2 folds in the sol r1 review (SHIP WITH FIXES). The review's findings file is
`/tmp/claude-1000/-home-jo-rf-ragflow-go/7c55627c-f6ef-4933-ba86-ac9547837069/scratchpad/rc237c_design_review_r1.md`.
Its conclusions are copied into `review_r1.md` beside this file.
- F1, F2, F4: pins added.
- F3: (b) adopted; (a) stated as an accepted delta.
- F5, F6: docs fixed.

## Hard facts (verified this session)

- R2 (`POST /datasets/:id/coverage`, `internal/handler/fork_eval.go:248-254`) calls `h.Maps.Get` on
  `context.WithTimeout(c.Request.Context(), 30 s)` and answers 102 `refuseNotReady` on every error.
- `SymbolMapsCache.Get` (`internal/forkquery/route/probe_cache.go:50`) passes its ctx down to
  `Probe.callGeneration` → `Pool.CallGeneration` → `process.call` (`internal/forkquery/worker/process.go:275`). In
  `process.call` the watchdog kills the worker process when ctx ends mid-exchange (`process.go:243`, `w.end` →
  `p.kill`). A ctx that ends while the request is still queued for a lease kills nothing (`pool.go` `run`,
  `case <-ctx.Done(): return contextFailure`). `symbol_maps` has no per-call timeout besides ctx.
- So a client that disconnects, or a 30 s deadline that expires during the exchange, kills the probe pool's only
  worker (`fork_sidecar.probe.workers ≤ 1`). Every running coverage or evaluation job then loses its worker.
- The other `Get` callers are not request-bound:
  - `jobs.Runner.gate` (`internal/forkeval/jobs/runner.go:476`) runs on the runner's server-lifetime ctx within the
    probe `startup_budget`.
  - `RefreshAsync` (`probe_cache.go:95`, RC-233) runs on `Lifetime` within `RefreshBudget`.
- Production wiring (`internal/server/api/fork_retrieval.go:228`):
  - `Lifetime` is cancelled before the probe pool stops.
  - `RefreshBudget` is `sidecar.Probe.StartupBudget` (default 120 s). It is > 0 whenever the probe pool exists,
    because the pool's config validation refuses `StartupBudget <= 0` (`pool.go:150`).
- In the handler, R2 is the only user of `ForkEvalMaps.Get`. R3 uses `Cached` and `RefreshAsync`.

## Change

### Cache: `Await`

1. Factor `RefreshAsync`'s body into `refresh() chan struct{}`, which runs under `c.mu`. It returns the in-flight
   flight's done channel, or starts a flight and returns its channel, so start-or-join is one locked step. When
   `RefreshBudget <= 0` it returns nil. `RefreshAsync()` becomes `c.refresh()` with the result discarded; its
   behaviour does not change.
2. Add `Await(ctx context.Context) (*SymbolMaps, error)`:
   - `Cached()` is non-nil → return it. No probe call.
   - `done := c.refresh()`.
     - `done == nil` (zero budget) → return `ErrMapsNotReady` at once. There is no inline `Get` fallback, which would
       be a second, request-bound path.
   - Wait on `select { <-done ; <-ctx.Done() }`.
     - ctx ends first → read `Cached()` once more and return it if it is non-nil. Something else, such as the job
       gate, may have filled the cache while the joined flight sleeps in a long backoff (F3b). Otherwise return
       `ctx.Err()`. The flight keeps running on `Lifetime` and fills the cache for the next caller.
     - `done` closes → read `Cached()` exactly once.
       - Non-nil → return it.
       - Nil (the flight failed, or the generation changed after it stored its answer) → `ErrMapsNotReady`.
     - There is no loop. A non-busy failure returns at once, so a loop would spin.
   - `ErrMapsNotReady` is a package sentinel (`errors.New`). R2 maps every error to the same refusal anyway.
3. ctx bounds only the caller's wait. The probe call never sees it.

### Handler

- `ForkEvalMaps` becomes `{ Await; Cached; RefreshAsync }`. `Get` is dropped from the handler interface;
  `jobs.MapsSource` keeps it for the gate.
- R2: `ctx, cancel := context.WithTimeout(c.Request.Context(), forkEvalMapsDeadline)`, then `h.Maps.Await(ctx)`.
  The refusal is unchanged (`refuseNotReady`). The `forkEvalMapsDeadline` comment changes to say that it bounds R2's
  **wait**, not the fetch.

### Behaviour deltas (stated, accepted)

- **The busy-retry bound moves.**
  - Before: R2's busy retries (1 s, 2 s, 4 s, …) ran inside the request, bounded by its 30 s.
  - After: they run in the detached flight, bounded by `RefreshBudget` (120 s). R2 still answers within 30 s, with
    not-ready if the flight has not ended.
  - A retried POST then joins the same flight, or finds the filled cache.
- **R2 can join an older flight.** That flight may be deep in its backoff. The backoff doubles without a cap, up to a 64 s sleep within the 120 s
  budget, so a worker that frees up can go unseen for up to about 57 s. (Astra F2, accepted: `ErrBusy` needs the
  2-deep probe queue full.)
  R2 can then answer not-ready where a fresh `Get` started at that moment would have caught a freed worker sooner.
  The flight rechecks the cache before every retry, and the next POST or R3 poll is served once the flight lands.
  This is the price of single flight.
- **A late joiner can answer not-ready on busy before its 30 s are up (F3a, accepted).** This happens when the
  joined flight had already been retrying busy for most of `RefreshBudget` and runs out of it after R2 joins. A
  re-join would need the flight's outcome stored and a `Lifetime` guard: at shutdown `sleep` fails at once and a
  flight ends "busy", so an unguarded re-join spins. The case needs the only worker held for the whole 120 s
  budget, and the job gate refuses in that state as well. The next POST starts a fresh flight.
- **Error detail is lost on R2.** This is harmless, because R2 already answered `refuseNotReady` for every error.
- **The fork's order is unchanged:** maps → detection → name check → running key. With a valid cache, a second POST
  for a running key still answers that job's progress at once, with no probe call.

## Pins (one per cell)

| # | Cell | Setup | Expect |
|---|------|-------|--------|
| P1 | cache hit | cached, current generation | maps returned, 0 probe calls, no flight started |
| P2 | miss → flight succeeds | empty cache, probe answers | maps returned, 1 probe call, cache filled |
| P3 | caller cancelled mid-flight | probe call blocks; cancel the Await ctx | Await returns ctx error; **the probe call's ctx is not cancelled**; release the call → cache filled. Mutation: pass the request ctx into the flight → P3 fails |
| P4 | caller deadline expires, flight continues | short Await deadline, blocking probe | Await returns `DeadlineExceeded`; the flight completes later and fills the cache |
| P5 | flight fails | probe answers a non-busy error | `ErrMapsNotReady`, cache empty; the next Await starts a new flight (2 probe calls in total) |
| P6 | single flight | two concurrent Awaits on a miss, blocking probe; release only after both waiters have joined (both blocked in the select) | 1 probe call; both get the maps |
| P6b | Await joins RefreshAsync's flight (F4) | hold a `RefreshAsync` flight in the probe; start an Await; prove no second probe entry; release | 1 probe call; Await gets the maps. Mutation: give Await its own flight slot → fails |
| P9 | ctx ends, cache filled meanwhile (F3b) | joined flight blocked; cache filled by a direct `Get` under the same generation; Await ctx cancelled | Await returns the maps, not the ctx error |
| P7 | zero budget | `RefreshBudget` 0 | `ErrMapsNotReady` at once, 0 probe calls |
| P8 | generation changed after the store | flight stores under gen 1, `Generation()` now 2 | `ErrMapsNotReady`, no loop (1 probe call) |
| H1 | R2 handler, request cancelled | handler test with a blocking cache probe; cancel the request | 102 not-ready; the probe ctx is still live (same mutation as P3) |
| H3 | R2 wait cap (F2) | fake `Await` records `ctx.Deadline()` | deadline ≈ `forkEvalMapsDeadline` (29–30 s). Mutation: `Await(c.Request.Context())` → fails |
| H4 | R3 and refusal paths never wait on the probe (F1) | `countingMaps` gains an `awaits` counter: asserted 0 in the G6b R3 pin (`fork_eval_test.go:476`) and added to the refusal-path sum (`:589`); `fakeEvalMaps.Await` returns its `err` (R2 not-ready pins `:344`, `:598`) | green; mutation: R3 Auto calls `Await` → fails |
| H2 | R2 existing pins | `TestStartCoverageProbeCache` sets `RefreshBudget`; its busy-retry half now asserts the retries ran under the flight's budget deadline (≈ `RefreshBudget`), not under 30 s | green |

The existing R3/RC-233 pins (`TestSymbolMapsCacheRefreshAsync`, `…RefreshAfterFailure`, the R3 Auto pins) stay
green unchanged. They are the regression guard for the `refresh()` factoring.

## Docs in the same change

- `wp9_design.md` §3.3a:
  - In the R2 bullet and the "Bounds" sentence, R2 waits up to 30 s on the shared background fetch.
  - The fetch is bounded by the probe `startup_budget` and detached from the request.
  - Line 176 ("R2's synchronous `symbol_maps` call") changes to the detached fetch.
  - Acceptance row R-j (l. 479): with an empty cache, `worker_busy` is retried in the detached fetch within
    `startup_budget`, and R2 waits up to 30 s for it.
  - Acceptance row R-i (l. 478): the failure column keeps "R2 hangs past the request deadline", now pinned by H3.
- `probe_cache.go` type comment: `Await` joins the background refresh.
- Register RC-237 (c): lab status → fixed (commit), with the pins.

## Remaining risk (pre-existing, out of (c))

- The detached flight and the job gate still run under a deadline (`startup_budget`, 120 s). That deadline also
  covers the lease wait and the busy backoff (F5).
- So a lease taken just before the deadline gets its exchange killed, even for a millisecond `symbol_maps` frame.
  That kills the worker (`process.go:243`).
- This is not a regression: R3's flight and the gate are already exposed. R2 was more exposed before, at 30 s and
  on a user's disconnect.
- Out of (c). Filed in the register as a note under RC-237: a deadline that bounds the queue wait should not also
  bound an exchange already leased.

## Verification

- `bash build.sh --test ./internal/forkquery/route/... ./internal/handler/...`
- `bash build.sh --test ./internal/forkeval/...` and `./internal/server/api/...` (the wiring test builds the cache).
- Mutation for P3/H1 as stated.
- Full build, then `--api --help`.
- Lab deploy and a live R2 smoke are a separate step, after review.
