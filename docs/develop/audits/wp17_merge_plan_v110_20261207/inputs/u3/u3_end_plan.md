# U3-end plan in units (2026-12-09, lead; revision 1, for codex sol review)

This plan turns the open rows of `u3_end_gate_status.md` (rev 2) and the U3 items of `u14_lsection_items.md` (rev 3)
into units, under the lead rulings in PLAN §8 "U3 lead rulings (2026-12-09)". It ends at a frozen, gated, documented
tree. The U3 diff review, the `web/node_modules` symlink removal and the merge commit come after it (handover 09c
items 3-4); they are not units here.

## 0. Hard facts (lead-verified 2026-12-09 unless marked)

- **Worktree:** `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, HEAD `72032afa8`, MERGE_HEAD `43ee1ef65`.
  The merge is uncommitted. `git write-tree` = `a8806fc13` = the tree of `refs/wp17/u3-c46d` (`cbe352275`).
  Untracked: `.codegraph/`, `.serena/` only. `web/node_modules` is the lead symlink.
- **Index danger (08m/08n):** edits outside the conflict hunks live only in the index. Never `merge --abort`, `reset`,
  `checkout`, `restore`, `stash` or `add -A`. Stage named paths only. Recover with `git read-tree <snapshot>`.
  Snapshot = `git commit-tree <tree> -p 72032afa8 -p 43ee1ef65`, then `git update-ref refs/wp17/<name> <sha> ""`.
- **Runner:** `inputs/u3/wp17run.sh {build|test|mysql} …`, root `build-wp17`, Go 1.27.4 toolchain from the shared
  module cache, every run under `flock build-wp17/.unit.lock`. The test runner is `--network none` at every tag.
- **Mutants:** read-only overlay of a scratch copy only (`BUILDER_EXTRA="--mount type=bind,src=<copy>,dst=/src/<path>,readonly"`).
  Never edit a worktree file to mutate it (layer 7 breach, 08n).
- **CodeGraph and Serena index the main checkout, not the worktree.** Impact queries run against the main tree and are
  re-read at the worktree; `codegraph init` in the worktree is allowed if a unit needs it.
- **Lab app:** the running containers (`compose.go-app.yml`: api, ingestor, admin) run the pre-merge binary. A merged
  binary refuses the lab DB until `--migrate` has run (U2 record), so nothing here talks to the live lab DB or API.
  `vision_sidecar/` in the main checkout is bind-mounted live into those containers; no unit here writes to it.
- **dropped_lines artefact:** `dropped_lines.py` takes `merge_state` from the live `git diff --diff-filter=U` set,
  which is empty after U2. So the layer 6 run's "149 clean" counts every file with drops, the formerly conflicted ones
  included (U1's run on the trial merge: 13 clean, 18 conflict, 4 FILE-GONE). The record copy also lacks the
  `split("\n")` fix and the `.full.tsv` output; both are in `u3-work/l5/r2/dropped_lines.py`.
- **C45-init:** `internal/service/nlp/query_builder.go:75-91` builds the global under `qbOnce`. Tests swap
  `globalQueryBuilder` directly (`raw_cosine_test.go:18-20`, `retrieval_score_test.go:80-82`, `retrieval_test.go:111`,
  `retrieval_integration_test.go:188-190`). Calling `InitQueryBuilder` inside the shared test process would fix the
  `sync.Once` for the whole package (layer 4a F3).
- **RV-4 (b):** `internal/service/document/fork_document_update_integration_test.go` (`//go:build integration`). Its
  three tests skip unless `FORK_VALIDATE_PYTHON` and `FORK_VALIDATE_SIDECAR` are set; the validator runs
  `<python> -B <sidecar>/canonical_validate.py`. The refusal under test is the worker's (PLAN §8 RV-4).
- **Web gate tools:** `web/package.json` `format:check` = `oxfmt --check src`, `lint` = `oxlint src`. The d2e4d21b2
  baselines (`l7/lead/oxfmt_base.log`, `lint_base.log`) covered the 936 changed files only, not `src`.
- **Layer 7 SUT-DEFECT list:** empty (`report_layer7_r1.md:109`, Q-2: all 14 tag-red suites STALE-TEST).

## 1. Order

Phase A holds every unit that changes the tree or can force a change. Phase B freezes the tree and runs the gates on
it (the ruling's "tree that holds the last code or test change of U3"). Phase C writes doc-only text, which the
ruling's carry (`git diff --quiet <B tree> <final> -- ':!docs' ':!*.md'`) covers. A Phase A failure found during
Phase B reopens Phase B in full.

```
A0 ─┬─ A1 (C45-init pin)        ─┐
    ├─ A2 (non-md U3 edits)      ─┤
    ├─ A3 (dropped_lines)        ─┼─ B0 freeze ─ B1 build ─ B5 help/ld.lld/compose
    ├─ A4 (RV-4 b, sidecar)      ─┤            ├ B2 unit tier
    └─ A5 (oxfmt, oxlint)        ─┘            ├ B3 tagged compile
                                               ├ B4 MySQL tier
                                               └ B6 carries ─ C1 rebase-doc text ─ C2 final snapshot
```

A1-A5 read no other unit's output; they run in parallel except that every build or test run takes the flock. A3's
residual and A2 may each produce a code fix; such a fix is staged in Phase A. B1-B4 read B0's tree; B5 reads B1's
binary. C1 reads B0's tree, A2's table, A3's table and the rulings.

## 2. Units

| Unit | Job | Input | Output | Failure state |
|---|---|---|---|---|
| A0 | Preflight | §0 | `write-tree` == `a8806fc13` == `refs/wp17/u3-c46d^{tree}`; HEAD/MERGE_HEAD as §0; `git diff --quiet` rc 0 (index == worktree); symlink present. Logged in `u3-work/end/a0.log`. | Any mismatch: stop, no write. Diagnose against the snapshot refs before any `read-tree`. |
| A1 | C45-init pin | `query_builder.go:75-91`, layer 4a F3, 08e item 4 | A lab-only test file in `internal/service/nlp/` (absent at the tag, so no future conflict). The test re-runs its own binary as a child (`os.Args[0] -test.run '^<name>$'` with an env marker). The child calls `InitQueryBuilder("")` on a fresh `sync.Once` and asserts the global's `queryFields` contain `title_tks^10` and `title_sm_tks^5` (the DB divergence) and equal `NewQueryBuilder()`'s list. The parent never touches the global. Mutant C45-init (`title_tks^2` in `InitQueryBuilder`) by overlay: red. Mutant C45-new: the existing pin stays red. Record: U12 flips this pin with ^2/^2. | (a) The child cannot run in the runner (no `os.Args[0]` exec, or `InitQueryBuilder("")` errors offline): a source-shape pin that reads `InitQueryBuilder`'s composite literal (08e allows it), same mutant. (b) The mutant survives: strengthen, re-run. A third failed cycle stops and goes back with the output. |
| A2 | Non-markdown U3 edits | `u14_lsection_items.md` every TARGET that is not markdown; U1 sweep U3 items (`infinity/metadata.go:217-219` comment, `chunk.go` 5-argument `markWikiDirty`, the deleted stale-search test's property); R27/R43 `router.go:534` comment ("enterprise-only" needs the lab note) | Explorer table: item, path:line at `a8806fc13`, state (DONE in a layer / NEEDED / NOT-APPLICABLE), evidence. Lead verifies every row; lead makes the NEEDED comment-only edits and stages them by name. | An item needs a behaviour change (not a comment): it becomes its own fix with a pin and a mutant, advisor first; it stays in Phase A. |
| A3 | `dropped_lines` rerun, every row explained | `inputs/dropped_lines.py`, `u3-work/l5/r2/dropped_lines.py`, `inputs/hunks.tsv` (117 conflicted paths), existing explanations: `inputs/u1/u1_sweep.md` (35 rows), `report_layer5_r3_7.md` (128 lines), `report_layer6.md:122-125` (repo rows), `inputs/u2/` override table, `res_G*.md` | (1) The record copy gets the `split("\n")` fix, the `.full.tsv` output, and takes `merge_state` from `hunks.tsv`'s path set instead of the live `--diff-filter=U`. (2) Run on the A-final tree: `inputs/u3/dropped_final.tsv` + `.full.tsv`. (3) A join script (in code, not by judgment) gives each full row a class: **MOVED** (the line occurs at least HEAD-count times elsewhere in the merged tree, path named), **RECORDED** (an existing record explains the file and line, citation), **FILE-GONE-RULED** (the tag deleted or renamed the file, `git diff --name-status 72032afa8 43ee1ef65`, plus the ruling that took it), **RESIDUAL**. (4) RESIDUAL rows go to explorer agents by file group; each returns UPSTREAM-SUPERSEDED (the tag rewrote the code, cite both sides), RULED (C/D row), or NEEDS-FIX. The lead verifies every non-mechanical verdict. Output `inputs/u3/dropped_final_explained.tsv` with 0 rows unclassified, and a short count table. | A NEEDS-FIX row: a code fix with a pin and a mutant in Phase A (advisor first). If found after B0, Phase B re-runs in full. The script itself errs: fix the script, never hand-edit the TSV. |
| A4 | RV-4 (b) and layer 4's two validator tests, sidecar-backed, with a mutant | the test file in §0; memory `reference_go_lab_test_from_worktree` (sidecar-backed recipe) | (1) Read the worker's refusal site (`canonical_validate.py` path into the vendored validator) and name the mutant at the code. (2) Compile `-tags cgo,static,integration -c -o /build/tmp/doc_it.test ./internal/service/document` through `wp17run.sh test`. (3) Run it in `ragflow-go-lab-app:local`: `--network none --rm`, `--volumes-from ragflow-go-app-ingestor-1` for `/lab-python` only in effect; the worktree's `vision_sidecar` mounted read-only at `/wt-sidecar` (the tree under test, not the main checkout's live mount); the worktree source read-only for the goldens, `-w` at the package dir; `FORK_VALIDATE_PYTHON=/lab-python/bin/python FORK_VALIDATE_SIDECAR=/wt-sidecar`; `-test.v -test.run '^TestIntegrationFork(DocumentPatchGoldensWithTheRealValidator\|PatchWithTheRealValidator\|PatchRefusesAChunkMethodOutsideTheForkSet)$'`. (4) The same run with the mutant overlaid read-only on its `/wt-sidecar` path: RV-4 (b) red. (5) `python3 -B vision_sidecar/vendor_tool.py verify` on the worktree: rc 0. Log `u3-work/end/a4/`, quoting `=== RUN` / `--- PASS` lines. | (a) A test is red on the real tree: a U3 fix item, advisor first, stays in Phase A. (b) The mutant survives: strengthen the pin (a test change, Phase A). (c) The runtime cannot run it (image, volume, python path): stop and report; row 7 stays OPEN and blocks the merge commit. |
| A5 | Web oxfmt and oxlint over `src`, with a control | `web/package.json` scripts; the deps dir behind the symlink | `npx oxfmt --check src` and `npx oxlint src` in the worktree `web/`, and the same two commands on `git archive` exports of `web/` at `72032afa8` and `43ee1ef65` in the scratchpad, each with a `node_modules` symlink to the same deps dir (one tool version for all three). **Gate (amends the ruling's 4a/4d criterion, whose baseline covered 936 files only):** the final unformatted set ⊆ HEAD's ∪ the tag's; the final oxlint error set ⊆ HEAD's ∪ the tag's; warnings are not gated. Logs `u3-work/end/a5/`. | A lab-introduced unformatted file: `oxfmt` that file and stage it. A new lint error: fix it. Either is a web change: B6 re-runs jest, tsc and vite. A third failed cycle stops. |
| B0 | Freeze | A1-A5 done | `git diff --quiet` rc 0; snapshot `refs/wp17/u3-end-code` (recipe §0); tree id T recorded in `u3-work/end/b0.txt`. | A diff between index and worktree: stage named paths or stop. |
| B1 | Build (row 1) | T | `wp17run.sh build --go`: "built successfully"; `readelf -p .comment build-wp17/bin/ragflow_server` shows LLD 20.1.8; sha256 recorded. | Build fails: fix in a Phase A unit, re-freeze. |
| B2 | Full unit tier (row 2b; carries 2a and row 15) | T | Package list from `go list ./...` on T (not the l5 129-list); `wp17run.sh test <list> -v`. Pass: no `FAIL`. Row 15's three wire tests quoted by anchored `--- PASS` lines. | A FAIL: fix in Phase A, re-freeze, re-run B1-B4. |
| B3 | Tagged-tier compile (row 3a) | T | For `integration`, `manual`, `e2e`: `BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=<t>" wp17run.sh test ./... -run '^$' -exec /bin/true` (compiles every test binary, runs none, so no `TestMain` dials a service). Pass: no `FAIL`. Fallback if `-exec` does not pass through `build.sh`: the ruling's `-run '^$'` form, red set only the `deepdoc/native` fixture plus named `TestMain` environment reds (`test/api` login), each listed. | A compile error: fix in Phase A, re-freeze. |
| B4 | MySQL tier, repository-wide (row 3b) | T | `wp17run.sh mysql -v <go list -tags integration ./... minus test/api>`; `test/api` is excluded by name (it needs a live API server, not MySQL). Pass: red set only the `deepdoc/native` fixture; every skip listed by name with its reason (CREATE DATABASE, Qdrant, validator). Timeout per run 3600 s. | A red outside the fixture: fix in Phase A, re-freeze. A runner failure (container, network): report, row stays OPEN. |
| B5 | Help, `ld.lld`, compose commands in the app image (row 5) | B1's binary; `docker/compose.go-app.yml` | For each mode (`--api`, `--admin`, `--ingestor`, `--syncer`, `--migrate`, standalone) and for each compose service's full command line plus `--help`: `docker run --rm --network none --read-only --mount type=bind,src=<bin dir>,dst=/b,readonly --entrypoint /b/ragflow_server ragflow-go-lab-app:local … --help`. The compose lines (`compose.go-app.yml:82,150,182`: `--api|--ingestor|--admin -f /ragflow-go/lab-conf/service_conf.yaml`) run with the lab conf mounted read-only at that path. Never a command without `--help`; never `compose up`/`run` on the live project. Pass: usage printed, the expected help exit code, no panic, no "unknown flag". Log `u3-work/end/b5.log`. | Crash before `main`: check the linker, back to B1. A compose flag rejected: fix the compose file (a code change), back to Phase A. |
| B6 | Carries | T, `a8806fc13` | `git diff --quiet a8806fc13 T -- web` rc 0 carries rows 4b (jest), 4c (tsc) and 16 (bundle). If not rc 0 (A5 changed web): re-run the jest gate at suite›test level against `web_known_red_tag_v110.txt`, the tsc set gate, and `vite build` with the bundle copy. | jest/tsc/vite red: fix in Phase A, re-freeze. |
| C1 | Rebase-doc text (U3 share) | T; `u14_lsection_items.md` §1, §3, §4, §6, §7; PLAN §8 rulings; A2 and A3 tables | In the worktree `docs/develop/go_lab_rebase_prompt.md`: the new L-section "v1.1.0 merge decisions" (§1 decisions with their U3 rows, the seam one-liners of u14 §7, R31 (a)-(d) and G1-c deferred refusals, the row 11 pin removal, the D4/L34/D8/DK/IngestDocuments records of 08e "For U14"); amendments to L6, L18, L23, L24, L29 (U3 part), L32, L33, L34, L36, L37, L38, L42 (U3 part), L48, L51, L58, L100, L101, L104; `internal/migration/README.md:35` (R18); the known-red record text (R32). Every FACT is re-read at T before it is written; `rb:` lines cite the `a8806fc13` blob. Ruling checks carried as checks: L42's classify-before-model invariant at the other three owners; L101 names `setAssistantDisplay` and the compaction path; the L5 condition (if the M9 rewrite describes merged code, it joins U3). L5, L13, L21, L28 stay U14. Review: codex sol (regular) on the doc diff, cap two rounds. Then `git diff --quiet T <final> -- ':!docs' ':!*.md'` rc 0. | A FACT not found at the code: that item alone goes back (to the lead for a ruling, or to Phase A if code must change). Carry diff not rc 0: a non-doc file changed in C1; revert that hunk by Edit or reopen Phase B. |
| C2 | Final snapshot | C1 | `refs/wp17/u3-end` = commit-tree of the final tree; `u3_end_gate_status.md` revision 3 with every row's new status and evidence. | — |

**Writer and executor per unit.** A1: implementer (worktree brief with this plan's hard facts). A2 and A3 (4): explorer
for the sweeps, lead verifies. A0, A3 (1-3), A4, A5, B0-B6, C2: lead. C1: one implementer (opus) on a brief built from
u14 §1/§3/§6/§7 and the rulings; the lead re-reads every FACT it cites before staging. Every implementer and reviewer
brief opens with §0 and requires an "Impact checked" section (CodeGraph on the main tree, re-read at the worktree).

## 3. Coverage of every open row

| Source row | Unit or named deferral |
|---|---|
| Gate 1 build | B1 |
| Gate 2a package-scoped runs | subsumed by B2 (ruling) |
| Gate 2b full unit tier | B2 |
| Gate 3a tagged compile | B3 |
| Gate 3b MySQL tier | B4 |
| Gate 4a oxfmt | A5 (criterion amended, §2) |
| Gate 4b jest | carried by B6 (re-run if web changed) |
| Gate 4c tsc | carried by B6 |
| Gate 4d lint | A5 |
| Gate 5 help, `ld.lld`, compose | B1 (`ld.lld`), B5 |
| Gate 6a `f1-c` smoke, 6b admin listing | U13 (ruling) |
| Gate 7 RV-4 (b) + two validator tests | A4 |
| Gate 8 C45-init | A1 |
| Gate 9 `dropped_lines` | A3 |
| Gate 10 rebase-prompt updates | C1 (U3 share); L5, L13, L21, L28 U14 |
| Gate 11 batch partial-failure pin | C1, recorded removal (ruling) |
| Gate 12 bot-history store citation | U3 diff review (09c item 3) |
| Gate 13 Neon r2 gaps, 08e/08f questions, C46 N1-N3 | U3 diff review |
| Gate 14 diff review | after C2 (09c item 3) |
| Gate 15 Go wire tests | B2 (anchored) |
| Gate 16 bundle copy | carried by B6 |
| Gate 17 merge commit | after the diff review and the symlink removal (09c item 4) |
| u14 §2 RC-68, RC-129, seven post-merge register checks | U14 |
| u14 §2 carried U3 checks (API smoke / help / Neon gaps) | U13 / B5 / diff review |
| u14 §2 layer 7 SUT-DEFECT list | empty (`report_layer7_r1.md:109`); nothing to register |
| u14 §2 08g partial-failure / bot-history | gate 11 / gate 12 rows |
| u14 §1 R43 runtime proof of the Save path | U13 post-deploy smoke (ruling) |
| 08e item 6 RC-564 class | not U3 (08e: "not part of the merge commit"); stays a register decision |
| The U3 diff review's astra pass on lock and transaction files | 09c item 3 |

## 4. Impact checked

- A1 adds a test file only. `InitQueryBuilder`'s callers (`codegraph callers InitQueryBuilder` on the main tree,
  re-read at the worktree by `git grep`): `InitQueryBuilderFromTokenizer` (production caller
  `server/bootstrap/agent.go:63`) and two integration tests (`dataset/search_integration_test.go:144`,
  `service/opengauss_integration_test.go:328`). The pin covers the global that `bootstrap/agent.go:63` builds and
  that retrieval reads through `GetQueryBuilder()`. No production edit.
- A2 edits comments only, unless a row turns into a fix (then its own impact check).
- A3, A4, A5 and Phase B change nothing in the tree unless their failure state fires.
- C1 edits markdown only; the carry diff proves it.
