# U3 end, Phase B: gate runs (2026-12-09, lead)

Plan: `u3_end_plan.md` rev 3, rows B0-B7. Logs: `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/end/` (round 2 at the
top level, round 1 under `r1/`). Scripts copied to `b/` here (`bcheck.sh` takes `T` from the environment, default T2).

## Result
**Phase B passes on T2 `01ed56d39b7334e0af01766ef542df646d8234e2`** (`refs/wp17/u3-end-code-2` = `dc649dae5`,
`u3-work/end/b0_2.txt`). B4 passes under the lead ruling below, not under the plan's literal criterion. Every unit
logged `bcheck OK` at its start and end (`git diff --quiet` rc 0, `??` lines only under `.codegraph/`/`.serena/`,
`write-tree` == T2).

| Unit | Round 2 on T2 | Evidence |
|---|---|---|
| B1 build | rc 0, 2 "built successfully" lines; `.comment`: `Linker: Ubuntu LLD 20.1.8`; sha256 `7247be24…1f5f` (same as round 1: only a test file changed) | `b1.log`, `b1.build.log` |
| B2 unit tier | rc 0; 0 `FAIL`/`[build failed]`/panic lines; 189 `ok` (the native step ran: `deepdoc/native`, `croptest`); row 15 `--- PASS`: `TestWikiCommitWire_ListGolden`, `TestWikiCommitWire_DetailGolden`, `TestWikiCommitWireDiff_FixtureIsWriterOutput`; `TestEnrichmentRulesDigest` PASS | `b2.log`, `b2.test.log` |
| B3 tagged compile | integration-go rc 0 (187 ok), manual rc 0 (190 ok), e2e rc 0 (188 ok); 0 FAIL/build-failed lines each | `b3.log`, `b3/*.log` |
| B4 MySQL tier | 186 packages (list == round 1; dropped: s3b probe, pdf `bench`, `pagespdfiumtest`, `table/parity`, `desktop`, `test/api`, `test/e2e/opengauss`); each has one result line (180 ok, 6 FAIL); 40 red tests, all environmental (below); 161 skips, each with its reason; cleanup "removed what the run created (database 1, user 1)"; preflight 0 active ingestion tasks (3 idle `visual_graph_due` markers at progress 0), env guard OK | `b4.log`, `b4/mysql.log`, `u3_end_b4_red_skip.tsv` |
| B5 help/compose | control `--help` rc 0 sets the expected code; all 11 cells (6 modes, standalone, 3 compose lines with the lab conf mounted) rc 0, usage printed, no panic, no "unknown"; negative control rc 1 with `unknown long flag '--bogus-flag'` | `b5.log`, `b5/out/` |
| B6 web | jest 15 suites / 32 tests failed, 2,552 passed; red set == `web_known_red_tag_v110.txt` (0 extra, 0 now green; suite›test from `--json`); tsc 69 error lines, new vs HEAD ∪ tag = 5 == the Q-4 set; `vite build` rc 0, bundle copy in `b6/src/web/dist` (631 js, raw API reference bundled); oxfmt on 983 files: only `instance-name-section.tsx`; `oxlint src` rc 0 | `b6.log`, `b6/` |
| B7 A4 on T2 | `doc_it.test` recompiled from T2 (rc 0); the three tests `--- PASS`; mutant not repeated (`git diff --quiet 90b2358 T2 -- vision_sidecar <test file>` rc 0) | `b7.log`, `b7/real.log` |

## Round 1 on T1 `8d12085b8` and the fix (freeze 2)
- B2 red: `TestEnrichmentRulesDigest` (`internal/ingestion/forkrun`). Cause: layer 5 r3e reworded the header comment
  of `forkindex/enrichment.go`, one of the digest's six inputs; that layer ran `forkrun` filtered (`no tests to run`).
  Fix: digest re-recorded at version 5, no raise, reason in the const comment; red before / PASS after
  (`fix2/digest_pin_before.log`, `fix2/digest_pin.log`). A3 re-run: one new row, explained (`u3_end_a3.md`
  "Freeze 2 addendum"). A5 carries (no web change). Freeze 2 as above; Phase B re-run in full.
- Round 1's other results (B1, B3, B5, B7 green; B4 the same 40 environmental reds plus the digest pin) are void as
  evidence for T2 and kept under `r1/`.
- B6 round 1 is also void on its own account: the lead edited `b6.sh` while it ran (a collation fix), and bash read a
  shifted fragment (`uild: command not found`). Round 2 ran the fixed script untouched.
- **For C1 / U15:** the digest pin hashes a `forkindex` file from a `forkrun` test; at the merge-back the digest must be
  recomputed from the merged files, not taken from either side.

## B4: lead ruling on the pass criterion
The plan's criterion ("the red set is only the `deepdoc/native` fixture") came from layer 4's three-package runs; this
is the first repository-wide MySQL-tier run. The 40 reds in 6 packages fall into three classes, all independent of the
merge's code:

| Class | Tests | Evidence |
|---|---|---|
| SERVICE-UNREACHABLE | 19 (`storage` 15 MinIO `localhost:9000`; `engine/infinity` 2, Infinity `localhost:23817`; `service/nlp` 1, Elasticsearch `localhost:1200`; `ingestion/pipeline` 1, MySQL `localhost:3306`) | tests dial a default localhost service with no skip guard; the runner joins only the lab's internal network |
| FIXTURE-ABSENT | 20 (`deepdoc/native` 13, `deepdoc/parser/pdf` 7) | `testdata/` is gitignored (`.gitignore:272,297`) and absent in the worktree; `TestInferenceConcurrencyMixedStress` discards the decode error and panics in `dlaGeom(nil)` (it ends the package run) |
| RUNNER-NO-FONT | 1 (`TestPipelineRun_TemplateOne_RealComponents_PDFDeepdocChunking`) | "no usable TTF font found" in the builder image |

All 8 test files exist at HEAD `72032afa8` and at the tag. The merge changed 6 of them (license headers, removed
`output_format` assertions, `InitLogger` without error return); no skip guard, service default or fixture path changed
(lead read of `git diff 72032afa8 T2` on each file). `parser_parallel_integration_test.go` and `minio_test.go` are
unchanged. The `RunDLA` nil path is unchanged (the merge changed only the session cache and NaN clamping in `dla.go`).

**Ruling (lead):** B4 passes. No red is a SUT defect of the merge. These are tier gaps that predate the merge (tests
without a skip guard for an absent service or fixture); they are not fixed in U3. They go to the bug register as one
pre-existing entry (test hygiene: skip guards for the MySQL tier) when the register is next written. Not verified: a
HEAD run of the same packages in this runner (it would need a HEAD build root; not run).
