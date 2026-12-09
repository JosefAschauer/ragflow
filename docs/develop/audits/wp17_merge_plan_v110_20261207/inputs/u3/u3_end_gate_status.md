# U3 gate status (read-only enumeration, 2026-12-08; revision 2, 2026-12-09; revision 3, 2026-12-09)

## Revision 5 (lead, 2026-12-09): U3 closed by the merge commit

- **Row 14 DONE:** round 2 (sol, the cap) gave ACCEPT-WITH-FIXES with 6 Low findings
  (`../../review_u3diff_fix_sol_r2.md`). The operator decided "fix all 6". Each fix was lead-verified: three pin
  tightenings, each with a mutant red and a T4-test control green, and three doc lines (review file, "Lead
  disposition"). Out-of-diff SUSPECTED item → RC-603 (C, provisional).
- **Every gated row re-run on T5 `848a38697`** (freeze 4, `refs/wp17/u3-end-code-4` = `abf2cff1a`): Phase B round 4
  passes as round 3 did (`u3_end_b.md` "Round 4"). Row 9: A3 on T5 is byte-identical to T4, with 0 class changes
  (`u3_end_a3.md` "Freeze 4 addendum"). Final snapshot `refs/wp17/u3-end-3` = `0635e64b1`.
- **Row 17 DONE:** merge commit `4d904b8ed` (tree T5, parents `72032afa8`, `43ee1ef65`); the symlink was removed
  first. Not pushed.

## Revision 4 (freeze 3, lead, 2026-12-09): status on the final tree T4

**Final tree T4 = `4578af07d64c7c17c610e2e4dc94dcfe2bb32252`**: T3 plus the U3 fix batch (F1-F7 and D,
`u3_fix_plan.md` r2 with its §3a; RC-602 from the lead check). Snapshots, both create-only with parents `72032afa8`
and `43ee1ef65`: `refs/wp17/u3-end-code-3` = `11afe29b2` (B0, `u3-work/end/b0_3.txt`) and `refs/wp17/u3-end-2` =
`88148c47e` (after Phase B, `u3-work/end/r3/final_snapshot.txt`). `refs/wp17/u3-end` stays on T3.

Rows 1, 2b, 3a, 3b, 4a-4d, 5, 7, 15 and 16 were re-run on T4 (Phase B round 3, `u3_end_b.md` "Round 3"; logs
`u3-work/end/r3/`). The results are the same as on T2/T3, except for B1's new binary sha256 `11047fe3…7a61`. Row 3b
passes under the same RC-583 ruling, and its red/skip table equals round 2's. Row 9 was re-run on T4 (`u3_end_a3.md`
"Freeze 3 addendum": 3,959 rows, 204 files, 0 unexplained, 0 NEEDS-FIX). Rows 8, 10 and 11 carry: the C45-init pin
passes in B2, and D's doc text is part of T4.

| Row | Status on T4 |
|---|---|
| 12, 13 | Closed by the round-1 diff review and its dispositions (`u3_diff_review_dispositions.md:93`; row 12 by `fae8c42b0`). Pin gaps P1, P3, P4, P5, P7 and P2's other mutant are recorded as binding on U14; P6 and P2's `n2-skip` mutant are fixed in F7 |
| 14 U3 diff review | Round 1 done; the fix batch is in T4. **Round 2 (the cap) is open:** sol on `git diff 3e38ece76 4578af07d`, brief `u3_fix_diff_r2_brief.md` |
| 17 merge commit | OPEN, after round 2 and the removal of the `web/node_modules` symlink (still present) |

## Revision 3 (C2, lead, 2026-12-09): status on the final tree T3

**Final tree T3 = `3e38ece769197c678821e66a28105d976cd41188`**, snapshot `refs/wp17/u3-end` = `e18f828b2`
(parents `72032afa8`, `43ee1ef65`; create-only). T3 = T2 `01ed56d39` (the Phase B tree) plus the two C1 doc paths
(`docs/develop/go_lab_rebase_prompt.md`, `internal/migration/README.md`); `git diff --quiet 01ed56d39 T3 -- ':!docs'
':!*.md'` rc 0. B0's two conditions re-checked on T3 (`bcheck OK`: `git diff --quiet` rc 0, `??` lines only under
`.codegraph/`/`.serena/`, `write-tree` == T3). Log: `build-wp17/u3-work/end/c2.log`. Plan: `u3_end_plan.md` rev 3.
Phase B record: `u3_end_b.md`.

**Lead item for the operator report: row 3b passes under a lead ruling that deviates from the plan's criterion
(RC-583, C).** The repository-wide MySQL tier had 40 reds in 6 packages, all an absent service, fixture or font, with
the same guards as at HEAD (checked mechanically, `u3_end_b.md` "B4: lead ruling"). The plan asked for the
`deepdoc/native` fixture as the only red. The merged `deepdoc/native` code is not exercised by any gate here (U13
post-deploy PDF smoke), and three moved lab MySQL lock pins skip in this tier as at HEAD (fact for the astra pass).

| Row | Status on T3 | Evidence (logs under `build-wp17/u3-work/end/` unless a path says otherwise) |
|---|---|---|
| 1 build | PASS (B1 on T2, carried: T2..T3 is doc-only) | `b1.log`, `b1.build.log`: rc 0, LLD 20.1.8, sha256 `7247be24…1f5f` |
| 2a package-scoped runs | subsumed by 2b (ruling, plan §3) | — |
| 2b full unit tier | PASS (B2 on T2, carried) | `b2.log`, `b2.test.log`: rc 0, 189 `ok`, 0 FAIL/build-failed; native step ran |
| 3a tagged compile | PASS (B3 on T2, carried) | `b3.log`, `b3/*.log`: integration-go 187 ok, manual 190 ok, e2e 188 ok, rc 0 each |
| **3b MySQL tier** | **PASS under lead ruling, deviates from the plan criterion (RC-583, C)** | `b4.log`, `b4/mysql.log`, `inputs/u3/u3_end_b4_red_skip.tsv`; 186 packages, 180 ok / 6 FAIL, 40 environmental reds, 161 skips with reasons, cleanup OK |
| 4a oxfmt | PASS (A5 on `90b235854`, again in B6 on T2) | `a5/oxfmt.log` (983-file scope `a5/scope.txt`), `b6.log`: unformatted = `instance-name-section.tsx` only (the baseline) |
| 4b jest | PASS as ruled (B6 on T2) | `b6.log`, `b6/`: red set == `web_known_red_tag_v110.txt` (32), 0 extra, 0 now green |
| 4c tsc set gate | PASS (B6 on T2) | `b6.log`: new vs HEAD ∪ tag = the 5 Q-4 lines |
| 4d oxlint | PASS (A5, again in B6) | `a5/oxlint.log`, `b6.log`: `oxlint src` rc 0 (warnings only) |
| 5 help / `ld.lld` / compose | PASS (B1 + B5 on T2's binary) | `b5.log`, `b5/out/`: 11 cells rc 0, standalone-command cells rc 0, negative control rc 1 `unknown long flag '--bogus-flag'` |
| 6a `f1-c` smoke, 6b admin listing | moved to U13 (ruling, plan §3) | U13 post-deploy smoke |
| 7 RV-4 (b) + two validator tests | PASS (A4 on `90b235854` with mutant killed; B7 on T2) | `inputs/u3/u3_end_a4.md`; `a4/real2.log`, `a4/mutant.log` (RV-4 (b) FAIL `chunk_method refusal =`), `a4/vendor_verify.log`; `b7.log`, `b7/real.log` (3 PASS; mutant not repeated, validator and test unchanged `90b2358`..T2) |
| 8 C45-init pin | PASS (A1; carried by B2) | `internal/service/nlp/query_builder_init_lab_test.go` (child-process form); `a1/run_anchored.log` `--- PASS: TestInitQueryBuilderGlobalQueryFields`; `a1/mut_c45-init.log` FAIL `lack "title_tks^10"`. U12 flips the pin with ^2/^2 (L108 E-h) |
| 9 `dropped_lines` | PASS (A3, re-run at freeze 2) | `inputs/u3/u3_end_a3.md` + "Freeze 2 addendum": 3,898 rows, 202 files, 0 unexplained, 0 NEEDS-FIX (`dropped_final_explained.tsv`) |
| 10 rebase-prompt updates | DONE (C1, U3 share); L5, L13, L21, L28 stay U14 | worktree `docs/develop/go_lab_rebase_prompt.md` L108 (`:4767`) and the 18 amended sections, `internal/migration/README.md`; `inputs/u3/u3_end_c1_dispositions.md` (R01-R43: 39 WRITTEN, 2 U14, 1 U4, 1 EXCLUDED; E-a..E-h written); reviews `../../review_u3end_c1_sol_r1.md`, `_r2.md` (cap reached); handover 09f |
| 11 batch partial-failure pin | DONE as a recorded removal (ruling) | worktree `go_lab_rebase_prompt.md:4930-4939` (L108 "Gate row 11") |
| 12 bot-history store citation | OPEN → U3 diff review | — |
| 13 Neon r2 gaps, 08e/08f questions, C46 N1-N3 | OPEN → U3 diff review | — |
| 14 U3 diff review | OPEN (next: sol on `--remerge-diff`, one astra pass on lock/transaction files, seam check) | — |
| 15 Go wire tests | PASS (B2 on T2, anchored) | `b2.test.log`: `--- PASS` for `TestWikiCommitWire_ListGolden`, `_DetailGolden`, `TestWikiCommitWireDiff_FixtureIsWriterOutput` |
| 16 bundle copy | PASS (B6 on T2) | `b6/src/web/dist` (vite rc 0) |
| 17 merge commit | OPEN (after row 14 and the `web/node_modules` symlink removal) | symlink still present (`test -L` true at C2) |

Carried gaps (pre-existing, not merge-caused): no RUNNING-orphan reaper; the chunk image and edit locks are
per-process (whether the lab runs more than one API process is not established).

The revision 2 enumeration below is kept as the record of the pre-Phase-A state; its statuses are superseded by the
table above.

## Revision 2 enumeration (superseded statuses)

Revision 2 applies the codex sol r1 review (`../../review_u3end_enum_sol_r1.md`, findings 1-5, 11, 12; each verified by the lead).

Final tree: `a8806fc13` (`refs/wp17/u3-c46d` = `cbe352275`), per handovers 08v/08y and `l7/c46d_lead/tree.txt`. I did not re-run `write-tree` (not allowed). Non-web changes from 99d12454f to a8806fc13 are 7 Go wire-test files only (`internal/handler/file_commit_wire_test.go`, `internal/handler/testdata/wiki_commit_wire/*`, `internal/service/file/file_commit_wire_diff_test.go`), all added in C46 round 1. Per the lead's hard facts, the other 24 changed paths are web.

Summary: NO item is closed on the final tree except jest (known-red set), the tsc set gate, the Go wire tests (row 15) and the U3-end bundle copy (row 16). Build, full unit tier, tagged tiers, help/ld.lld, RV-4 (b), C45-init, batch pin, bot-history citation, rebase-prompt updates and the diff review are open or on earlier trees.

Format: ITEM | STATUS | EVIDENCE | NOTE

1. `bash build.sh --go` on merged tree | DONE-on-earlier-tree (layer 5 round 3a, log time 07:48) | `u3-work/l5/r3a/g3_build_go.log` ("Go server server built successfully"); `build-wp17/bin/ragflow_server` mtime 07:48:52 | No build after 07:48. Layers 5 r3b-e, 6, 7 landed after it. OPEN on final tree. Lead's earlier build failure (`file_commit.go:48` undefined `dao.FileCommitDAO`) is in `inputs/u3/lead_log.md:7-8`, since fixed.

2a. Package-scoped `--test` in U2 layer order | DONE-on-earlier-tree (per layer) | `u3-work/l6/gate_r4/unit_cmd.log` and `l6/lead/g3_cmd_r4.log` (`./cmd/...` ok, tree bdfb96c07); `u3-work/l5/r3e/g4_after_fix.log` (ok=5) and `g5_final.log` (ok=4, tree 5083d9d7a line); `l5/r3c/lead_unit.log`, `l5/r3b/lead_unit.log`, `l5/r3d/lead_unit.log` (ok=5 each) | Layers 6 and 7 touched cmd/server/migration/syncer and handler/service/file (wire tests). No package-scoped run on a8806fc13. OPEN.

2b. Full unit tier | OPEN (only run is on an early tree, with 2 FAILs since fixed) | `u3-work/l5/t1_unit.log` (06:08, 129 packages from `l5/test_pkgs.txt`: 127 ok, FAIL `internal/ingestion/task` and `tools/buildguard`) | Ingestion/task fixed at r3d (`inputs/u3/report_layer5_r3d.md:9,13`); buildguard fixed at r3e (`l5/r3e/g3_buildguard.log` FAIL=0). No full-tier run on any later tree. `l6/lead/f2_unit.log` and `g2_unit.log` cover 13 packages only.

3a. Tagged tiers compile (`-run '^$' ./...`, L38) | OPEN (never run repository-wide on any tree; per-package compiles only: layer 4 `./internal/service/...`, layer 6 cmd/server/migration) | `u3-work/l4/lead_final_tag_e2e.log` (16 ok, 0 FAIL, 05:52:59: 14 `internal/service/*` packages plus `deepdoc/native{,/croptest}`; `report_layer4b_r6.md:85-87` "Compile-only `./internal/service/...`"); `l4/lead_final_tag_manual.log` (15 ok, 1 FAIL `deepdoc/native` fixture, 05:52:50); `l4/lead_final_tag_integration.log` (15 ok, 1 FAIL `deepdoc/native`, 05:52:40); `l6/gate_r4` (cmd, server x6, migration under integration/manual/e2e: all ok, only deepdoc/native FAIL) | `deepdoc/native` is a known gitignored-fixture red (08e:113; 08n). Layers 5 and 7 added compile checks only for narrow packages (`l5/r3e/g2_integration.log` forkquery route; `l7/r1/…` entity). OPEN on final tree.

3b. MySQL tier | OPEN (per-package results only, layer 4: `service/document`, `service/file`, `service/dataset`; `report_layer4b_r6.md:80-83,88-89`) | `u3-work/l4/lead_r6_mysql.log` (ok=3, FAIL=1 `deepdoc/native`, 05:48:43); `l4/lead_final_mysql_dataset.log` (ok=2, FAIL=1 `deepdoc/native`) | Known tier gap: MySQL pins that need CREATE DATABASE skip here (dao, service user-delete) (08e:115-116). Not reported as DONE in any record. OPEN on final tree.

4a. Web oxfmt | PARTIAL (changed files only, final-tree scope is 1 file) | `u3-work/l7/c46d/oxfmt.log` (1 file, rc 0, 15:31); `l7/c46c/oxfmt_final.log` (3 files); `l7/r2b/oxfmt_check_final.log` (16 files); full-scope baseline `l7/lead/oxfmt_base.log` (936 changed files, d2e4d21b2, 1 unformatted: `instance-name-section.tsx`) | No full 936-file oxfmt run on a8806fc13. OPEN.

4b. Web jest | DONE-on-final-tree | `u3-work/l7/c46d_lead/jest_full.log` (15 failed suites, 32 failed tests, 2552 passed; 15:34); `c46d_lead/rc_jest.txt` (rc=1); `c46d_lead/red_full.txt` == `c46d_lead/known.txt` == `inputs/u3/web_known_red_tag_v110.txt` (32 lines each, `diff` empty); `c46d/red_extra.txt` and `known_now_green.txt` empty | The gate is red by design: 32 tag-stale tests (operator gap, 08n:68-69). Go to U14. The HEAD baseline was 237/237 green (08n:68).

4c. Web tsc set gate | DONE-on-final-tree (set gate, not "baseline 66") | `u3-work/l7/c46d/tsc_new.txt` (5 lines, root A `TS2322` Pluggable, the tag's own remark); `c46d_lead/tsc.log` (69 error lines in total = HEAD ∪ tag (08n:21-22) plus the 5 Q-4 lines of `tsc_new.txt`; checked by set difference against `l7/lead/control/tsc_head.norm` ∪ `tsc_tag.norm`); `inputs/u3/report_c46.md` (tsc lines = root A's 5) | "baseline 66" superseded by the set gate (08n:31-33). Q-4 ruling accepted.

4d. Web lint | OPEN (final-tree run is scoped to one file) | `u3-work/l7/c46d/oxlint.log` (1 file, rc 0); full-scope baseline `l7/lead/lint_base.log` (d2e4d21b2, warnings only, rc 0); `l7/r2c/oxlint_src.log` (src, earlier) | No full-set oxlint on a8806fc13. OPEN.

5. Binary `--help` per mode, `ld.lld` check, each compose command, in the app image | OPEN (never run) | Carried: `inputs/u3/report_layer6.md:154-156`; `report_layer5_r3a.md:117,149`; `report_layer5_r3b.md:68`; `report_layer5_r3c.md:60,81`; 08h:54-55; the U13a row (PLAN.md:343) repeats it | `l5/c4_desktop.log` has no help output. Layer 6 notes the compose parse runs before the help return (`report_layer6.md:155`), so the compose commands must be run too.

6a. API smoke: agent-tool retrieval of a fork dataset (`f1-c`; 3b Q-TT (ii)) | OPEN, unit unruled (U3 end vs U13; the source says "U3 end checks … through the deployed API binary", `report_layer5_r3a.md:139-141`; no record says it ran) | `inputs/u3/report_layer5_r3a.md:139`, `report_layer5_r3b.md:86`, `report_layer6.md:130-131` (names it "the U3-end `f1-c` smoke"); `handover_20261208w_lab_next.md:32-34` (the running lab API is pre-merge; checks on changed endpoints wait for U13); PLAN.md:342 (U13 deploy) and PLAN.md §6 step 6-7 ("smoke one retrieval per test dataset") | The 08y browser smoke also deferred the VLM picker and datasets total to the U13 post-deploy smoke (`handover_20261208y_lab_next.md:27-29`). Note the conflict: layer 6 calls `f1-c` a U3-end item, the lab running binary is pre-merge. Needs an operator/lead ruling on where it lands.

6b. Real admin listing api and ingestor (heartbeat wire) | OPEN, unit unruled (INFERRED U13 from "after the deploy"; lead ruling with 6a) | `inputs/u3/report_layer6.md:151-153` ("the real admin lists api and ingestor after the deploy; pin (a) uses a fake admin"); PLAN.md §6 step 7 ("the admin Service Status page shows api and ingestor (D7)"); 08m:43-44 | No live wire check yet.

7. Sidecar-backed run of RV-4 (b) and layer 4's two fork-validator tests | OPEN (never run) | RV-4 (b) test `TestIntegrationForkPatchRefusesAChunkMethodOutsideTheForkSet` is present on the final tree at `internal/service/document/fork_document_update_integration_test.go` (git grep); `handover_20261208l_lab_next.md:41-42` ("never run"); `handover_20261208f_lab_next.md:64-66` ("has never been green or red", no mutant); `inputs/u3/report_layer4b_r6.md:59,82` (the 2 fork-validator tests skip: they need the lab Python runtime) | The sidecar run needs the lab Python runtime. Not on any tree. Closing condition: green on a8806fc13 AND red under a mutant of the refusal (no mutant has ever been run, 08f:64-66).

8. C45-init pin | OPEN (no pin) | `inputs/u3/report_layer4a.md:35,64` (mutant C45-init survived, F3); `handover_20261208e_lab_next.md:69-71,97`; git grep on a8806fc13: `InitQueryBuilder` is called in tests only at `internal/service/dataset/search_integration_test.go:144` and `internal/service/opengauss_integration_test.go:328`, neither asserts boosts; `internal/service/nlp/query_builder_test.go:33,386` does assert `title_tks^10`, but only through `NewQueryBuilder` (there is no `internal/nlp` directory) | Unchanged since layer 4a. Not closed by layer 4b-7 reports (grep `C45` in `inputs/u3/*.md`: only layers 4a, 4 r1, 5 r1 mention it).

9. `dropped_lines.py` rerun with the `splitlines` fix, every row explained | PARTIAL: fix in the scratch copy only; per-row explanation not complete; no run on a8806fc13 | Fixed copy `u3-work/l5/r2/dropped_lines.py:42` (comment on the split fix, 06:47); the record copy `inputs/dropped_lines.py:30,41` still calls `splitlines` (unfixed, 08f:69-70 says it gets the fix in the rest of U3); live run on layer 6 tree `u3-work/l6/lead/dropped_now.tsv` (09:43; 171 rows: 149 clean, 21 FILE-GONE, 1 header) and `dropped_now.tsv.full.tsv`; repo-level rows explained at `report_layer6.md:122-125` (AGENTS.md, build.sh, docker/entrypoint.sh, launch_backend_service.sh); Go pattern-only rows explained at `report_layer5_r3_7.md:10,104,230-233` (128 lines read, none unexplained) | The 21 FILE-GONE rows and the 149 clean rows have no per-row explanation I could find; "every row explained" is not evidenced for the final tree. The `bot_completion_history` citation is still open (item 12).

10. `go_lab_rebase_prompt.md` updates (stale `--init-superuser`, removed `enrichment_verdicts.go`, U14 L-section) | OPEN (not done) | `/home/jo/rf/ragflow_go-wp17/docs/develop/go_lab_rebase_prompt.md:2480`, `:2511` (`--init-superuser`), `:3821` (`cmd/enrichment_verdicts.go`) still present; `git diff --quiet 72032afa8 a8806fc13 -- docs/develop/go_lab_rebase_prompt.md` rc 0 (no change, and `git status` for the file is clean); no "v1.1.0 merge decisions" L-section (no match) | Confirmed: no other record says it was done. 08v:30-33, 08y:46-48 and `report_layer6.md:86-87` list it as not done. Note the C8 compose change (`docker/compose.go-app.yml`) is in layer 6; the doc lines are the leftover.

11. Partial-failure batch status check (08g) | OPEN (needs lead ruling) | HEAD `72032afa8:internal/service/document/document_dataset_update_test.go:514` `TestBatchUpdateDocumentStatusRetainsPartialFailure` (removed by the merge: `report_layer5_r3_7.md:147,162,217`); tag `43ee1ef65` has only `TestBatchUpdateDocumentStatusReturnsPermissionErrorWhenAllDenied` (`document_dataset_update_test.go:480`) for this function; final tree a8806fc13 has no partial-failure test for `BatchUpdateDocumentStatus` (git grep) | The tag's partial-failure pins are for agent tools only (`internal/agent/component/tool_component_test.go:519`, `internal/agent/tool/anysearch_test.go:498`, `internal/agentic_rag/locate_search_concurrent_test.go:253`), not this path. 08g:67-69: a behaviour with no pin left goes to the lead for a ruling. No ruling recorded (`report_layer5_r3_7.md:217-220` "Open item").

12. Bot-history store move citation | OPEN | `inputs/u3/report_layer5_r3_7.md:174-179` (the store move is `entity.API4Conversation` to `entity.ChatSession` in `bot_completion_history_test`; "the citation is open"); `r3_7:234`; `handover_20261208g_lab_next.md:70-71` (the U3 diff review names the upstream commit) | Not closed by any later record. Assigned to the diff review (item 14).

13. Layer 6 Neon r2 gaps and 08e named questions, carried to the diff review | OPEN (carried, not reviewed) | Layer 6 r2 Low gaps: `inputs/u3/report_layer6.md:115-121` (5 items: `mentionsIdent` any `err`; statements before `Migrate` in the guard body; heartbeat position vs shutdown wait; `topLevelCalls` on the right of `&&`/`||`; pre-guard `--migrate` return check); G1-c pin not Neon-reviewed (`report_layer6.md:53`). 08e named question: the Q3 ruling keeping `document_dataset_update_test.go:156` in the lab form (`handover_20261208e_lab_next.md:75-77`). 08f astra questions: `fork_document.go:298` (C17) and the done-gate event lock (`handover_20261208f_lab_next.md:67-68`). C46 pins: `review_c46_diff_neon_r2.md` binding for N1-N3 (`handover_20261208v_lab_next.md:11-13`, closed test-only by unit d) | None of these has been reviewed on the merged diff.

14. U3 diff review (Neon on `git show --remerge-diff` + one astra pass on lock/transaction files) | OPEN (not started) | No review file for the merged diff in `docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/` (the C46 reviews `review_c46_diff_neon_r1/r2.md` and the layer reviews are not the merged-diff review); `handover_20261208y_lab_next.md:48-50` (Neon out of quota until about 2026-12-12 23:00Z; Codex sol is prod's fallback; the lab reviewer is the operator's call); astra pass not run | Per the hard facts: the diff must be re-taken on the final tree after all rest-of-U3 fixes.

15. Go wire tests (C46 round 1) | DONE, carried to the final tree | `u3-work/l7/c46/go_wire.log` (3 PASS: `TestWikiCommitWire_ListGolden`, `_DetailGolden`, `TestWikiCommitWireDiff_FixtureIsWriterOutput`; tree 60f338632); `git diff --quiet 60f338632 a8806fc13 -- ':!web'` rc 0 (lead re-ran 2026-12-09) | Re-run with the full unit tier (2b) anyway.

16. U3-end bundle copy (08v item 3) | DONE-on-final-tree | `u3-work/l7/smoke/tree.txt` = a8806fc13; `vite_build.log` rc 0 (15:41); handover 09a "Done" | —

17. The merge commit (PLAN:332, U3 row) | OPEN (pending all rows above) | — | Last step of U3, after the `web/node_modules` symlink removal.

Extra items found while checking (not in the checklist):
- Layer 5 reach checks 08v item 2 (`chat_api.py:543-547`, `dialog_service.py:5422`): closed by lead (`u3-work/l7/lead/notes.md`, "08n item 4 closed"), not a merge regression.
- The `web/node_modules` symlink is still in the worktree (`test -L` true): 08v:34-35 says remove before the merge commit.
- `l7/r2c/` (163 MB of logs) is kept as evidence (lead, handover 09a); the 1.7 GB mutant trees were removed in 08t. Closed.
- Lab smoke dirs: `u3-work/l7/smoke_browser/` and `smoke_wiki/` (C46 browser smoke, 08y:13-16) are done on the final bundle (`report_c46.md`, "Browser smoke").

Method: the grep tool is not available in this session, so I used `/usr/bin/grep` and `/usr/bin/git` (git grep, diff, log, show only). No write, checkout or build. Each "DONE" row cites a log whose mtime and tree I checked, except 4b and 4c, which I read directly from `c46d_lead`.
