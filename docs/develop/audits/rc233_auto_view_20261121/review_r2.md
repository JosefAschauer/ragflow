# RC-233 design review r2 (sol, gpt-6.2-sol; checked by the reviewer agent and by the main session); final round

Verdict: SHIP WITH FIXES. r1 resolves r1 findings 2-7. Applied in design r2:

| # | Sev | Finding | Handling in design r2 |
|---|---|---|---|
| 1 | High (regression of r1) | The 2 s R3 `Maps.Get` claim is false. A miss is admitted to the probe queue (queue 2, `fork_sidecar_config.go:155`; `pool.go:353-386`) and waits for the worker instead of getting an immediate busy answer. When the deadline ends it returns a deadline error, which is not retried. It can take the worker between two job calls, and it kills the only worker when it expires mid-call (`process.go:243-300`). There is no single-flight. | R3 never calls the probe. It reads `Cached()`; on a miss, one detached, single-flight `RefreshAsync()` runs and R3 answers `auto_ready:false`. Pins G6, G6b, G6c; astra pass on the diff. Verified by the main session: `pool.go:201` admit = workers+queue, `:353-386` waits on idle. |
| 2 | Medium | Switching back to Auto only flips `poll`, so nothing refetches and the view can be stale. | `auto.refetch()` on the switch to `''`; W8. |
| 3 | Low | W7 is overstated: no named key is active after an Auto start. A start during the very first GET can reuse that GET (`query.ts:397`). | W7 split into W7a and W7b; the reuse race is accepted and documented (the next poll or refetch corrects it). |
| 4 | Low | The pool being off is permanent (`h.Maps` and `h.Jobs` are nil together), so `auto_ready:false` would poll forever. | Pool off answers `refuseProbe` with no `auto_ready`; G5. |
| 5 | Low | Pin gaps: G3-G5 need a stored run to kill the fallback mutant; G6 needs a stateful fake; the deadline was unpinned; W5 counted GETs. | Stored runs added; stateful fake; G6b "never calls Get" replaces the deadline pin; W5/W6 assert observer state. |

Pre-existing, for the register: R2's 30 s `Maps.Get` runs in the request context, so a cancelled start can kill the
probe worker the same way.

Remaining risk after the cap:
- The `RefreshAsync` lifetime and single-flight design is unreviewed in code. It gets one narrow astra pass on the
  diff. This is new code, not a regression of existing behaviour.
- The accepted first-GET reuse race (F3): the next poll corrects it.

Impact checked (r2): `GetCoverage` and `StartCoverage` each have one live route. `SymbolMapsCache.Get` has readers R2
and `Runner.gate`. R3 adds `Cached()` and `RefreshAsync()` as new readers; `Get` gets no new caller.
