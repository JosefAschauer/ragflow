# Handover 2026-12-09d (lab session): U3-end Phase A done and frozen; next is Phase B (gate runs)

Supersedes the "Next" section of 09c. The 09a/09b/09c facts and operator decisions still hold (U3 reviewer = sol plus
one astra pass; this line is the only lab writer; ragflow-go-88 is closed (operator, 2026-12-09); next free register
number RC-583).

## Operator instruction (2026-12-09, this session)
- "Continue when the review is back and merge." Read as: finish U3 through the merge commit on `wp17/merge-v110`.
  U15 (the merge-back into `spike/go-qdrant-rc1`) waits for U4, U10-U14 and the deploy, as PLAN §7 orders.
- "Keep the seam tight": the U3 diff review must check that every changed file in `internal/forkquery` and
  `internal/forksettings` justifies its lines (6 files, +10/−9 against `72032afa8`), and that `vision_sidecar/` is
  unchanged against `72032afa8` (0 files today). Recorded in the plan's §3 coverage table.

## The plan
`wp17_merge_plan_v110_20261207/inputs/u3/u3_end_plan.md`, **revision 3** (final; codex sol r1 REVISE → rev 2, r2
ACCEPT-WITH-FIXES → rev 3; cap reached). Reviews: `review_u3end_plan_sol_r1.md`, `_r2.md`. Read §0 (hard facts), §1
(order) and §2 (unit rows) before any step.

## Done this session (Phase A)
- **A0** preflight PASS (`u3-work/end/a0.log`).
- **A2** five comment/message edits staged (router, admin bootstrap + test, infinity metadata test). Record
  `inputs/u3/u3_end_a2.md`. `dao/stub.go` left byte-identical (CE stub).
- **A6** R36 web check: 0 GAP (`inputs/u3/u3_end_a6.md`).
- **A1** C45-init pin `internal/service/nlp/query_builder_init_lab_test.go` (child-process form), mutant killed.
- **A4** RV-4 (b) + two validator tests green for the first time, mutant killed (vendored file + matching manifest).
  **Recipe fix:** the sidecar must be mounted at exactly `/sidecar` (`canonical_bootstrap.py:294-297`). Record
  `inputs/u3/u3_end_a4.md`; runner `u3-work/end/a4/run.sh {real|mutant}`.
- **A5** oxfmt 4a (983-file scope, unformatted = the baseline's `instance-name-section.tsx` only) and `oxlint src` rc 0.
- **A3** every dropped line explained: 3,897 rows, 0 open (`inputs/u3/u3_end_a3.md`, `dropped_final_explained.tsv`,
  scripts `../dropped_lines.py`, `dropped_join.py`, `a3/finalize.py`). Lead overrides: G1's 9 CLI-flag NEEDS-FIX →
  UPSTREAM-SUPERSEDED (upstream v1.0.0 flags removed by v1.1.0). One real pin gap fixed: lab-only
  `internal/service/chunk/chunk_wiki_dirty_lab_test.go` (wiki marked dirty before the image removal; 2 mutants killed).
- **B0 freeze 1:** `refs/wp17/u3-end-code-1` = `d5b5969e9`, **T = `8d12085b893d90f163fcedd683a6069cff8fdb33`**
  (`u3-work/end/b0.txt`). T differs from `a8806fc13` by 6 files: 4 M (A2), 2 A (A1, A3 pin).
- Intermediate snapshots: `refs/wp17/u3-end-a2`, `refs/wp17/u3-end-a1`.

## Next, in order
1. **Phase B on T** (plan rows B1-B7). Every B unit re-checks at its start and end: `git diff --quiet`, `??` lines only
   under `.codegraph/`/`.serena/`, `write-tree` == T. Logs under `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/end/`.
   - B1 `wp17run.sh build --go` + `readelf -p .comment` (LLD 20.1.8).
   - B2 `wp17run.sh test ./... -v`: rc 0, no FAIL; quote row 15's three wire tests.
   - B3 `wp17run.sh build --test-integration-go|--test-manual|--test-e2e ./... -run '^$' -exec /bin/true`.
   - B4 MySQL tier (preflight: 0 RUNNING ingestion tasks, env guard; package list from build constraints minus
     `test/api`; grep `cleanup FAILED`).
   - B5 help/compose cells in `ragflow-go-lab-app:local` (`--chatter` included, `--help --bogus-flag` control).
   - B6 jest (suite›test vs `web_known_red_tag_v110.txt`), tsc set gate, vite build + bundle copy, A5's two commands.
   - B7 A4 on T: `u3-work/end/a4/run.sh real` after recompiling `doc_it.test` from T.
   - A failure: fix in Phase A, freeze again as `u3-end-code-2`, re-run Phase B in full.
2. **C1** rebase-doc text (implementer, opus; disposition list R01-R43; the A3 overrides and lost-pin notes, the
   wiki-dirty unpinned cells and the removed CLI flags go into the new L-section). Sol review, cap two. Carry =
   named doc paths only.
3. **C2** `refs/wp17/u3-end`; `u3_end_gate_status.md` revision 3.
4. **U3 diff review:** sol on `--remerge-diff`, one astra pass on the lock and transaction files, plus the seam check
   above.
5. **Remove the `web/node_modules` symlink**, then the merge commit.

## Not committed here
- `AGENTS.md` in the main checkout was already modified before these sessions; it is not ours.
