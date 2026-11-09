# Mutation record: P5 range parallelism U1-U4 (2026-11-09)

Design: `p5_range_parallel_design.md` v3. Code: `internal/ingestion/forkrun/lookahead.go`, `runner.go`
(`canonicalRange`, `canonicalWorkdir`, the range loop), `sidecar.go` (`ProcessSidecar.Canonical`),
`internal/server/config/fork_sidecar_config.go`, `vision_sidecar/canonical_bootstrap.py` (`canonical_workdir`,
`isolate`, `write_inert_config`).

Method: each mutant changes one line group of committed source, runs only the named pins, and is reverted with
`git checkout`. Go: `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rangepar bash docker/go-lab-test.sh -run <pins>
<pkg>` (offline builder, `build.sh --test`). Python host: `python -B -m pytest test_canonical.py -k
CanonicalWorkdir`. Python lab: the lab app image (`ragflow-go-lab-app:local`), the ingestor's mounts replicated
with this worktree's `vision_sidecar` read-only at `/sidecar`, `--network none`, `--tmpfs /tmp`.

## Input shapes and pins

| Row | Input shape | Code path | Pin |
|---|---|---|---|
| R1 | K=3 C=2 and K=4 C=1, six ranges, slots free | look-ahead success: window, slot bound, order | `TestLookaheadIndexesInRangeOrderWithinTheWindowAndTheSlots` |
| R2 | every slot held elsewhere (C=1 base key; C=2 slotted with intent) | no free slot = today's loop | `TestLookaheadWithoutAFreeSlotRunsTodaysInterleaving` |
| R3 | no lock; K=1; C=0 | look-ahead off | `TestLookaheadOffRunsTodaysInterleaving` |
| R4 | nested, overlapping, equal start page, later pair overlapping | overlap = sequential | `TestOverlappingRangesRunTodaysInterleaving` |
| R5 | source above largeSource, look-ahead configured | gate = sequential | `TestGatedSourceRunsTodaysInterleaving` |
| R6 | index error, two look-aheads in flight | origin = index error; kill, reap, release | `TestIndexErrorKillsTheLookaheadAndIsReturned` |
| R7 | look-ahead canonical(2) error while index(0) runs, canonical(1) succeeded | origin = canonical; index uncancelled; no further index | `TestLookaheadErrorWaitsForTheRunningIndex` |
| R8 | head and look-ahead killed by the pool, a third look-ahead fails | pool cancellation never returned | `TestAPoolCancelledCanonicalIsNeverTheReturnedError` |
| R9 | every slot try errors (C=1, C=2) | try error = no look-ahead, logged | `TestASlotTryErrorRunsTodaysInterleaving` |
| R10 | slot lease lapses during the look-ahead child | lapse logged, call continues | `TestALapsedSlotDoesNotEndTheCall` |
| R11 | real child process: success, failure, kill (stop) | per-call directory reaches the child and is removed | `TestCanonicalWorkdirIsRemovedAfterTheChildOnEveryOutcome` |
| R12 | shared command Env with spare capacity | per-call copy of the command | `TestProcessSidecarCanonicalPassesTheWorkdirOnACopyOfTheCommand` |
| R13 | K, C defaults, values, bad values | config | `TestForkSidecarCanonicalLookahead` |
| R14 | workdir valid, absent, malformed; other modes | sidecar shape check | `CanonicalWorkdirTests` (host) |
| R15 | `isolate()` with and without the workdir, plan mode, bad shape | sidecar isolation | `CanonicalWorkdirTests.test_isolate_…` (lab image) |

Unchanged and green: `large_source_test.go:112-147`, `TestRunnerIndexesEachRangeAndFoldsMetadata`,
`TestFoldEqualsApplyingEachRangeInTurn`, `TestRunCarriesTheSettingsGeneration`, `test_q1e_prod.py`
`test_isolation_env_matches_canonical_bootstrap` (AST keyword pin).

## Mutants

| Mutant | Change | Killed by |
|---|---|---|
| M1 | window `j < len(ranges)` instead of `n+K` | R1 |
| M2 | look-ahead starts without a slot | R1, R2 |
| M3 | overlap check removed | R4 |
| M4 | gate check removed | R5 |
| M5 | K/C check removed | R3 |
| M6 | index (and the loop) under the pool context | R7 (first run survived; R7 now records any cancellation of the index context with `context.AfterFunc`) |
| M7 | last error wins the origin | R8 |
| M8 | `stop` does not wait for the children | R6 |
| M9 | look-ahead child under the slot's held context | R10 |
| M10 | slot try error becomes the origin | R9 |
| M11 | per-call directory removed on success only | R11 |
| M12 | workdir appended to the shared command's Env | R12 |
| M13 | workdir never passed to the child | R11 |
| M14 | head not under the pool context | R8 |
| M15 | slot never released | R1, R6 |
| M16 | `take` ignores a recorded origin | R7 |
| M17 | `canonical_lookahead_slots` 0 rejected | R13 |
| M18 | `canonical_parallel` defaults to 0 | R13 |
| M19 | `canonical_parallel` 0 accepted | R13 |
| P1 | workdir honoured in every mode | R14 (`test_other_modes_keep_the_shared_directory`) |
| P2 | workdir shape `[0-9a-f]+` | R14 (`test_canonical_mode_takes_the_per_call_directory_of_exactly_the_go_shape`) |
| P3 | `DOCLING_OUTPUT_DIR` left at `/tmp/docling` | R15 (lab image) |
| P4 | inert config outside the per-call directory | R15 (lab image) |
| P5 | per-call directory not created | R15 (lab image) |

All 24 mutants killed.

## Review round 1 (astra A1-A4, sol S1-S2; 2026-11-09)

New rows:

| Row | Input shape | Code path | Pin |
|---|---|---|---|
| R16 | canonical(n) succeeds, n+1 fails while take(n) waits / between take(n) and index(n) | admission (A1) | `TestNoIndexStartsAfterAnOriginRecordedBeforeItsAdmission` |
| R17 | look-ahead error, its slot release slow, index error meanwhile | origin before release (A2) | `TestACanonicalErrorIsTheOriginBeforeItsSlotIsReleased` |
| R18 | slot try blocks, head fails | try outside a.mu; cancelled try is no try error (A3) | `TestASlowSlotTryNeverDelaysTheOrigin` |
| R19 | a delayed try takes a slot after the head started the range | started re-check, release (A3) | `TestASlotTakenAfterTheHeadStartedTheRangeIsReleased` |
| R20 | run lease lost while a look-ahead holds a slot | lapse log only with a live pool (A4) | `TestALostRunLeaseIsNotLoggedAsASlotLapse` |
| R21 | `canonical_lookahead_slots` 8 and 9 | start-up bound (S2) | `TestForkRunnerRefusesMoreLookaheadSlotsThanTheLockHas` (service) |

| Mutant | Change | Killed by |
|---|---|---|
| N1 | admission check before the index removed | R16 ("between take and the index") |
| N2 | take returns a successful call despite an origin (post-wait re-check removed) | survives alone: the admission check covers it; N1+N2 together killed by R16 (both subtests) |
| N3 | error recorded after the slot release | R17 |
| N4 | slot try under a.mu | R18 (2 s instead of < 1 s) |
| N5 | no unstarted re-check after the try | R19 (first run survived: the delayed try ended after the run; R19 now holds the head until the try resumed) |
| N6 | a try cancelled by the origin counted and logged as a try error | R18 |
| N7 | lapse logged for a lost run lease | R20 |
| N8 | C above MaxSlots accepted at start-up | R21 |

Re-run on the restructured `fill`/`take`/`start`: M1, M2, M5-M10, M14, M15 killed again. M16 (origin check at the
top of `take` removed) now survives and is equivalent: once an origin is recorded, every window range up to the
failing one has started (the window fills lowest first), so `take` waits on a started call and its post-wait
re-check returns the origin; the result is the same.
