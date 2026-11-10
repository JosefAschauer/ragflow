Reviewer: codex gpt-6.1-sol (profile: default). Codex verdict: SHIP WITH FIXES. Step-4 verification against M's samples.tsv added finding 1 (BLOCK), which Codex did not test. Verdict: BLOCK.

## Impact checked
CodeGraph CLI is initialized; both Codex and I ran it. Serena was used by Codex.
- lookahead.fill: called by take (lookahead.go:112, runs synchronously in the index loop via runner.go:394), by start's completion goroutine (:221), and by TestOneFillTriesAtATimeAcrossAnUnwantedSlotsRelease (lookahead_test.go:988). It reads and writes trying, retry, started and the counters.
- lookahead.start: called by take (heads) and fill (look-ahead calls). a.canon is a closure (runner.go:372), which CodeGraph misses; the source and Serena confirm it.
- SlotLock.Shared: called by fill, holdLargeSource, ProcessSidecar.Index and holdTenant. The guard belongs in fill, not in Shared.
- newForkRunner: called by forkRunner and fork_lookahead_config_test.go:28.
- Runner.lookahead (:73-80): copies Runner fields into the lookahead; the probe and R must be copied too. stop() reads the counters, so gpu_short reaches it.
- Runner literals without the new field: runner_test.go:365, visualgraph_test.go:997, fork_enrichment_test.go:59/277, fork_redelivery_test.go:205, record_manual_test.go:212.
- Config: the slot loop in fork_sidecar_config.go:290-302 (configInt with low) is where the new key fits.
- Tree unchanged after the Codex run (git status).

## Findings
(unchanged; see final report)
F1 BLOCK/High (own, from M's samples.tsv): a free-memory snapshot when the slot is taken cannot see a child's GPU burst, which comes 43-48 s after the child spawns.
 - s3 (the OOM run): children rose from 5 to 7 at 23:55:10 with used=15,773 (8,344 MiB free). The first GPU allocation came at 23:55:58, OOM at 23:56:09-15 (24,002 used, 24,018 at the 1 s maximum).
 - s6: 51 spawn rows; GPU used at those rows was at most 20,592, and only 1 of 51 had free < 4,096. Peak 23,980 at 01:08:38, about 48 s after spawns made at baseline.
 - s5: every spawn at 15,773.
 - Free >= 4,096 MiB in 97% (s4), 98% (s6) and 92% (s3) of the 1 s-maximum samples. Median used is 15,773 (the baseline) in every loaded state.
 => With R <= 8,344 the check passes at nearly every start (s3: at both spawn rows) and would not have prevented s3's OOM or s6's near-OOM. With R > 8,344 it always fails, which equals C=0. R has no working value.
F2 Med (Codex, verified): take calls fill synchronously, so the probe (5 s timeout) can delay the next index step even when its result is ready.
F3 Med (Codex): U1 has no probe-level pins (parser, several rows and the minimum, empty or malformed output, exit, timeout, cancellation, R equality).
F4 Med (Codex): no pins for a finish, a head takeover or an origin during the probe; no pin for a denial without retry.
F5 Med (own): the denial branch must not `continue` like the unwanted-release branch (hot loop of nvidia-smi); not specified and not mutated.
F6 Low-Med (own): a nil LookaheadGPUFree is undefined; existing Runner literals have it nil.
F7 Low (own): the probe runs before the wanted check, so a range taken by its head still costs a probe while the single slot is held lab-wide.
F8 Med (own+Codex): M2's gate "<= 23,600 at 1 s sampling" cannot fail on a short spike (M anomaly 5: the 1 s watchdog missed 23,980); M2 records no admission-time free memory.
