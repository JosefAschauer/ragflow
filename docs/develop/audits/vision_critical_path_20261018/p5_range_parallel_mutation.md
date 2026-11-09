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
| M17 | `fork_canonical_lookahead_slots` 0 rejected | R13 |
| M18 | `fork_canonical_parallel` defaults to 0 | R13 |
| M19 | `fork_canonical_parallel` 0 accepted | R13 |
| P1 | workdir honoured in every mode | R14 (`test_other_modes_keep_the_shared_directory`) |
| P2 | workdir shape `[0-9a-f]+` | R14 (`test_canonical_mode_takes_the_per_call_directory_of_exactly_the_go_shape`) |
| P3 | `DOCLING_OUTPUT_DIR` left at `/tmp/docling` | R15 (lab image) |
| P4 | inert config outside the per-call directory | R15 (lab image) |
| P5 | per-call directory not created | R15 (lab image) |

All 24 mutants killed.
