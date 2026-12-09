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

## Round 4 on T5 (freeze 4, after the review round-2 fixes) and the merge commit
**Phase B passes on T5 `848a3869724dee357f5dbb63d5d66e0a52028ba0`.** T5 is T4 plus sol r2 findings 1-6 (three test
files' pins tightened, three doc lines; operator: "fix all 6"; `../../review_u3diff_fix_sol_r2.md` "Lead
disposition"). `refs/wp17/u3-end-code-4` = `abf2cff1a` (`u3-work/end/b0_4.txt`); final snapshot `refs/wp17/u3-end-3` =
`0635e64b1`. Logs in `u3-work/end/r4/`, scripts in `b/r3/` (T and paths substituted, `r4/`). Every unit logged
`bcheck OK` at its start and end.
- B1: rc 0, LLD 20.1.8. sha256 `11047fe3…7a61` equals T4's, as expected: only test files and docs changed.
- B2: rc 0, 189 ok, 0 FAIL/build-failed/panic lines. The three tightened pins pass, anchored.
- B3: 187/190/188 ok, rc 0.
- B4: 186 packages (== round 2), 180 ok / 6 FAIL. The red/skip table (kind, package, test, reason) == round 2's;
  cleanup clean. The four gate and two dedup MySQL pins PASS.
- B5: all cells as in round 3.
- B6: identical to round 3.
- B7: the three tests PASS.

**Merge commit `4d904b8edce6917aa88a8e8712270edeeaa6f69d`** on `wp17/merge-v110` (lead, 2026-12-09): the
`web/node_modules` symlink was removed first (`bcheck OK` after it). `HEAD^{tree}` == T5, parents `72032afa8` and
`43ee1ef65`, no MERGE_HEAD, clean status. Not pushed. Not merged back to the lab main line (`integrate/…`).

## Round 3 on T4 (freeze 3, after the U3 fix batch)
**Phase B passes on T4 `4578af07d64c7c17c610e2e4dc94dcfe2bb32252`** (`refs/wp17/u3-end-code-3` = `11afe29b2`,
`u3-work/end/b0_3.txt`; final snapshot `refs/wp17/u3-end-2` = `88148c47e`). Logs in `u3-work/end/r3/` (driver
`r3/chain.sh`, scripts with T4 fixed; round 2's top-level logs are untouched). Every unit logged `bcheck OK` at its
start and end. B4 passes under the same RC-583 ruling as round 2.

| Unit | Round 3 on T4 | Evidence (`u3-work/end/r3/`) |
|---|---|---|
| B1 build | rc 0, 2 "built successfully" lines; `Linker: Ubuntu LLD 20.1.8`; sha256 `11047fe3…7a61` (new: production code changed) | `b1.log`, `b1.build.log` |
| B2 unit tier | rc 0; 189 `ok`; 0 `FAIL`/`[build failed]`/panic lines; anchored `--- PASS` for every unit-tier pin the fix report names (F1 `TestAsyncChatToolStreamRoutesReasoningAcrossDeltas`, F2 `TestMismatch*`, F3 `TestGate*`/`TestStampedRunRecordsThePersistedStatus`, F4 `TestUpdateChunkRemovesTheReplacedObjectOnlyWhenItsNameDiffers`, F5 `TestDatasetFolderWritersSelectFoldersOnly`/`TestMergeDuplicateFoldersRefusesANonFolder`/`TestInitSkillsFolderMergesFoldersOnly`, F6 `TestSyncSkipProceedsOnlyOnItsOwnContent`, F7 `TestRunServer*`, RC-602 `TestMismatchFailsTheTaskOnce`) | `b2.log`, `b2.test.log` |
| B3 tagged compile | integration-go rc 0 (187 ok), manual rc 0 (190 ok), e2e rc 0 (188 ok); 0 FAIL/build-failed lines | `b3.log`, `b3/*.log` |
| B4 MySQL tier | package list == round 2 (186); each has one result line (180 ok, 6 FAIL); the red/skip table (kind, package, test, reason) == round 2's `u3_end_b4_red_skip.tsv` (201 rows); cleanup removed database 1, user 1, 0 `cleanup FAILED`; preflight 0 active ingestion tasks, env guard OK. The F3 MySQL gate tests (all four in `ingestion_task_gate_mysql_integration_test.go`) and the F5 dedup pins `TestDedupAgainstACommitLockOrderOnMySQL`, `TestDedupAndFolderMoveSerialiseOnTheRootOnMySQL` ran and `--- PASS` | `b4.log`, `b4/mysql.log`, `b4/red_skip.tsv` |
| B5 help/compose | control rc 0; 11 cells and the 2 standalone-command cells rc 0, usage printed, no panic, no "unknown"; negative control rc 1 with an unknown-flag error | `b5.log`, `b5/out/` |
| B6 web (and A5 on T4) | jest 15 suites / 32 tests failed, 2,552 passed; red set == `web_known_red_tag_v110.txt` (0 extra, 0 now green); S4-1 suite `version-history/index.test.tsx` passed 14/14; tsc new vs HEAD ∪ tag = the 5 Q-4 lines; `vite build` rc 0 (631 js); oxfmt on 983 files: only `instance-name-section.tsx`; `oxlint src` rc 0 | `b6.log`, `b6/` |
| B7 A4 on T4 | `doc_it.test` compiled from T4; the three tests `--- PASS`; mutant not repeated (`git diff --quiet 90b2358 T4 -- vision_sidecar <test file>` rc 0) | `b7.log`, `b7/real.log` |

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

Mechanical checks (lead, 2026-12-09, after the advisor's review of this ruling):
- **Fixtures:** `git ls-tree -r --name-only <rev> -- internal/deepdoc/native/testdata internal/deepdoc/parser/pdf/testdata`
  gives 0 paths at HEAD `72032afa8`, at the tag `43ee1ef65` and at T2: the absence is a property of every checkout.
- **Guards:** the red tests live in 14 files (`git grep 'func <Test>('` at T2; list in `u3-work/end/b4/red_files.txt`).
  `git diff 72032afa8 T2 -- <14 files>`, filtered to changed lines matching `Skip|Getenv|LookupEnv|testing.Short|
  localhost|testdata|font`: no line. The merge changed license headers, removed `output_format` assertions and made
  `InitLogger` calls ignore the return value.
- **Configured endpoints:** `conf/service_conf.yaml` HEAD..T2 adds `mysql.tls: ''`, opengauss and deepdoc blocks and
  admin/ingestor ports, and edits comments; the MySQL, MinIO, ES and Infinity hosts and ports are unchanged.
- The `RunDLA` nil path is unchanged (`dla.go` HEAD..T2: license header, session cache, `ModelInput`, NaN clamping).

**Ruling (lead):** B4 passes, deviating from the plan's literal criterion. None of the 40 red tests reached merged
code: each stops at an absent service, fixture or font, with the same guards as at HEAD. That also means the merged
`deepdoc/native` code (`dla.go` session cache, `ModelInput`) is not exercised by this tier; that check belongs to the
U13 post-deploy smoke (a PDF parse through the deployed ingestor). Registered as **RC-583 (C)** in
`production_bug_register.md`. Not run: the same packages at HEAD in this runner (it would need a HEAD build root).

**Skips checked (advisor item):** the 19 skips naming `RAGFLOW_TEST_MYSQL_DSN` or CREATE DATABASE are upstream tests
on upstream's own variable, plus three lab lock pins that the merge moved: `TestAddColumnAcceptsAColumnAddedAfterItsCheckOnMySQL`
(HEAD `internal/dao/migrate_lock_mysql_integration_test.go`), `TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL`
and `TestConcurrentUserDeletesRetryAGapDeadlockOnMySQL` (HEAD `internal/admin/user_delete_mysql_integration_test.go`).
At HEAD they skip with the same message ("needs CREATE DATABASE …"): the known tier gap of 08e:115-116, carried. These
three lock pins did not run on T2. **The U3 diff review's astra pass on the lock files must take this as a fact:**
their only runtime evidence is from before the merge.

**B5 addendum:** the plan's "standalone" cell is the same call as the control (`--help`). The lab's standalone
commands were added as cells on the same binary: `--fork-abstain export --help` and `--repair-linked-files --help`,
each rc 0 with its own usage, no panic, no "unknown" (`b5.log`, "B5 addendum").
