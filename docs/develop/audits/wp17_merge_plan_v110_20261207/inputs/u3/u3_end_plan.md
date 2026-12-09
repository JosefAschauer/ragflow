# U3-end plan in units (2026-12-09, lead; revision 3)

Revision 3 applies the codex sol r2 review (`../../review_u3end_plan_sol_r2.md`, ACCEPT-WITH-FIXES: N1-N7, F3 and F7
residuals), lead-verified at the code (§6). The review cap is reached; no further round. Revision 2 applied the codex sol r1 review (`../../review_u3end_plan_sol_r1.md`, REVISE: F1-F3 BLOCKER, F4-F11 CHANGE,
F12 NIT). The lead checked every finding at the code before applying it (§5).

This plan turns the open rows of `u3_end_gate_status.md` (rev 2) and the U3 items of `u14_lsection_items.md` (rev 3)
into units, under the lead rulings in PLAN §8 "U3 lead rulings (2026-12-09)". It ends at a frozen, gated, documented
tree. The U3 diff review, the `web/node_modules` symlink removal and the merge commit come after it (handover 09c
items 3-4); they are not units here.

## 0. Hard facts (lead-verified 2026-12-09 unless marked)

- **Worktree:** `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, HEAD `72032afa8`, MERGE_HEAD `43ee1ef65`.
  The merge is uncommitted. `git write-tree` = `a8806fc13` = the tree of `refs/wp17/u3-c46d` (`cbe352275`).
  Untracked: `.codegraph/`, `.serena/` only. `web/node_modules` is the lead symlink (gitignored).
- **Index danger (08m/08n):** edits outside the conflict hunks live only in the index. Never `merge --abort`, `reset`,
  `checkout`, `restore`, `stash` or `add -A`. Stage named paths only. Recover with `git read-tree <snapshot>`.
  Snapshot = `git commit-tree <tree> -p 72032afa8 -p 43ee1ef65`, then `git update-ref refs/wp17/<name> <sha> ""`
  (create-only, so every freeze gets a new name: `u3-end-code-1`, `-2`, …).
- **Runners mount the worktree files, not the index** (`wp17run.sh:26`, `go-lab-test.sh:25`). A gate result belongs
  to a tree only if the worktree equals that tree, untracked non-ignored files included (B0).
- **`wp17run.sh test`** → `go-lab-test.sh` (`--network none` at every tag) → `build.sh --test`, which runs
  `go test <args>` and then always `run_native_tests` (`build.sh:2254-2275`, without the forwarded args).
  `build.sh --test-integration-go|--test-manual|--test-e2e` dispatch to `run_go_tests_tagged` alone
  (`build.sh:2341,2553-2589`), which forwards the args and runs no native step.
- **`wp17run.sh mysql`** → `go-lab-mysql-it.sh`: it is **not** `--network none`. It runs root DDL in the live lab
  container `ragflow-go-stack-mysql-go-1` (CREATE and DROP of a throwaway database and user, with grants), joins the
  internal lab network, and exits 3 if cleanup leaves the database or user behind (`go-lab-mysql-it.sh:20-73`). The lab
  stack is in scope for writes (project CLAUDE.md "Boundary"). Integration tests that dial Qdrant, kvrocks or the
  validator skip when `QDRANT_CONFORMANCE_*`, `RAGFLOW_TEST_KVROCKS_ADDR` or `FORK_VALIDATE_*` are unset (reviewer
  VERIFIED for 5 files; the other integration dirs are not swept).
- **Mutants:** read-only overlay of a scratch copy only (`BUILDER_EXTRA="--mount type=bind,src=<copy>,dst=/src/<path>,readonly"`).
  Never edit a worktree file to mutate it (layer 7 breach, 08n).
- **CodeGraph and Serena index the main checkout, not the worktree.** Impact queries run against the main tree and are
  re-read at the worktree.
- **Lab app:** the running containers (`compose.go-app.yml`: api, ingestor, admin) run the pre-merge binary. A merged
  binary refuses the lab DB until `--migrate` has run (U2 record). No unit talks to the live lab API or the lab app
  DB. `vision_sidecar/` in the main checkout is bind-mounted live into those containers; no unit writes to it. The
  ingestor's mounts include the writable `/ragflow-go/eval-store` and `/run/secrets/*`, so no unit uses
  `--volumes-from` on it.
- **Sidecar validator:** `canonical_validate.py` calls `lab_imports.activate(resource_base="/lab-assets")`, which runs
  `vendor_tool.verify` against `manifest.json` at startup (`lab_imports.py:36-47`). The RV-4 refusal lives in vendored,
  manifest-verified code, so a file-only mutant dies of drift, not of the refusal.
- **dropped_lines artefact:** `dropped_lines.py` takes `merge_state` from the live `git diff --diff-filter=U` set,
  which is empty after U2. So the layer 6 run's "149 clean" counts every file with drops, the formerly conflicted ones
  included (U1's run on the trial merge: 13 clean, 18 conflict, 4 FILE-GONE). The record copy also lacks the
  `split("\n")` fix and the `.full.tsv` output; both are in `u3-work/l5/r2/dropped_lines.py`.
- **C45-init:** `internal/service/nlp/query_builder.go:75-91` builds the global under `qbOnce`. Tests swap
  `globalQueryBuilder` directly (`raw_cosine_test.go:18-20`, `retrieval_score_test.go:80-82`, `retrieval_test.go:111`,
  `retrieval_integration_test.go:188-190`). Calling `InitQueryBuilder` inside the shared test process would fix the
  `sync.Once` for the whole package (layer 4a F3).
- **RV-4 (b):** `internal/service/document/fork_document_update_integration_test.go` (`//go:build integration`). Its
  three tests skip unless `FORK_VALIDATE_PYTHON` and `FORK_VALIDATE_SIDECAR` are set; RV-4 (b) asserts with the
  message `chunk_method refusal =` (`:89-99`).
- **Web gates (ruled, PLAN §8):** 4a = oxfmt unformatted set ⊆ the d2e4d21b2 baseline (`instance-name-section.tsx`);
  that baseline's scope was the 936 web files the merge changed against HEAD (`l7/lead/notes.md:9`,
  `oxfmt_base.log`). 4d = `oxlint src` rc 0 (reached before: `l7/r2c/oxlint_src.log`, `oxlint rc=0`). Web jest reads
  paths under `internal/` (Go goldens and pipeline templates; 12 references, reviewer F8; `l7/lead/notes.md` controls).
- **Layer 7 SUT-DEFECT list:** empty (`report_layer7_r1.md:109`, Q-2: all 14 tag-red suites STALE-TEST).

## 1. Order

Phase A holds every unit that changes the tree or can force a change. Phase B freezes the tree and runs every gate on
it (the ruling's "tree that holds the last code or test change of U3"). Phase C writes doc-only text; its carry is a
named-path check (C1). A change to any non-doc path after B0 reopens Phase B in full, with a new freeze name.

```
A0 ─┬─ A1 (C45-init pin)     ─┐
    ├─ A2 (non-md U3 edits)   ─┤
    ├─ A4 (RV-4 b, sidecar)   ─┼─ A5 (oxfmt, oxlint) ─ A3 (dropped_lines) ─ B0 freeze ─┬─ B1 build ─ B5 help/compose
    └─ A6 (R36 web check)     ─┘                                                       ├─ B2 unit tier
                                                                                       ├─ B3 tagged compile
                                                                                       ├─ B4 MySQL tier
                                                                                       ├─ B6 web gates
                                                                                       └─ B7 A4 on T
                                                                       C1 rebase-doc text ─ C2 final snapshot
```

A1, A2, A4 and A6 read no other unit's output and run in parallel (every build or test run takes the flock). A5 runs
after them, because A1/A2/A6 may change files it formats. A3 runs last in Phase A, because its counts read the
worktree files that every earlier unit may change. A fix found in A3 or A5 restarts A5 and A3 once for that fix.
B1-B4 and B6 read B0's tree; B5 reads B1's binary. C1 reads B0's tree, A2's, A3's and A6's tables and the rulings.

## 2. Units

| Unit | Job | Input | Output | Failure state |
|---|---|---|---|---|
| A0 | Preflight | §0 | `write-tree` == `a8806fc13` == `refs/wp17/u3-c46d^{tree}`; HEAD/MERGE_HEAD as §0; `git diff --quiet` rc 0; the `??` lines of `git status --porcelain --untracked-files=all` are only under `.codegraph/` and `.serena/` (the staged merge entries are not `??` lines); symlink present. Logged in `u3-work/end/a0.log`. | Any mismatch: stop, no write. Diagnose against the snapshot refs before any `read-tree`. |
| A1 | C45-init pin | `query_builder.go:75-91`, layer 4a F3, 08e item 4 | A lab-only test file in `internal/service/nlp/` (absent at the tag), **staged by name**. The test re-runs its own binary as a child (`os.Args[0] -test.run '^<name>$'` with an env marker). The child calls `InitQueryBuilder("")` on a fresh `sync.Once` and asserts the global's `queryFields` contain `title_tks^10` and `title_sm_tks^5` (the DB divergence) and equal `NewQueryBuilder()`'s list. The parent never touches the global. Run with `-v` and the anchored name; quote `=== RUN`/`--- PASS`. Mutant C45-init (`title_tks^2` in `InitQueryBuilder`) by overlay: red, with the assertion message in the log. Record which form landed (child or source-shape), and that U12 flips this pin with ^2/^2. | (a) The child cannot run in the runner (no `os.Args[0]` exec, or `InitQueryBuilder("")` errors offline): a source-shape pin over `InitQueryBuilder`'s composite literal (08e allows it; it does not see a runtime override, recorded), same mutant. (b) The mutant survives: strengthen, re-run. A third failed cycle stops and goes back with the output. |
| A2 | Non-markdown U3 edits | every `u14_lsection_items.md` TARGET that is not markdown; U1 sweep U3 items (`infinity/metadata.go:217-219` comment, `chunk.go` 5-argument `markWikiDirty`, the deleted stale-search test's property); R27/R43 `router.go:534` comment ("enterprise-only" needs the lab note) | Explorer table: item, path:line at `a8806fc13`, state (DONE in a layer / NEEDED / NOT-APPLICABLE), evidence. Lead verifies every row; lead makes the NEEDED comment-only edits and stages them by name. Table in `inputs/u3/u3_end_a2.md`. | An item needs a behaviour change (not a comment): it becomes its own fix with a pin and a mutant, advisor first; it stays in Phase A. |
| A3 | `dropped_lines` rerun, every row explained | `inputs/dropped_lines.py`, `u3-work/l5/r2/dropped_lines.py`, `inputs/hunks.tsv` (117 conflicted paths; U2's rerun reproduced it exactly, PLAN §8 "U2 done"), existing explanations: `inputs/u1/u1_sweep.md` (35 rows), `report_layer5_r3_7.md` (128 lines), `report_layer6.md:122-125` (repo rows), `inputs/u2/` override table, `res_G*.md` | (1) The record copy gets the `split("\n")` fix, the `.full.tsv` output, and takes `merge_state` from `hunks.tsv`'s path set (named in the TSV header) instead of the live `--diff-filter=U`. (2) Run on the A-final worktree (== index, checked first): `inputs/u3/dropped_final.tsv` + `.full.tsv`. (3) A join script (in code, not by judgment) gives each full row a class: **MOVED** only if the gaining files, each counted against both parents as `merged_f − max(HEAD_f, tag_f)` (only positive gains), together cover the row's drop (`HEAD − merged` in the dropping file), and those files are named; otherwise the row is RESIDUAL (a common line such as `if err != nil {` gains nothing net of both parents); **RECORDED** (an existing record names the file and the line, citation); **FILE-GONE-RULED** (the tag deleted or renamed the file, `git diff --name-status 72032afa8 43ee1ef65`, plus the ruling that took it); **RESIDUAL**. (4) RESIDUAL rows go to explorer agents by file group; each returns UPSTREAM-SUPERSEDED (the tag rewrote the code, cite both sides), RULED (C/D row), or NEEDS-FIX. The lead verifies every non-mechanical verdict. Output `inputs/u3/dropped_final_explained.tsv` with 0 rows unclassified, and a count table. | A NEEDS-FIX row: a code fix with a pin and a mutant in Phase A (advisor first), then A5 and A3 once more. If found after B0, Phase B re-runs in full. The script itself errs: fix the script, never hand-edit the TSV. |
| A4 | RV-4 (b) and layer 4's two validator tests, sidecar-backed, with a mutant | the test file and the validator facts in §0; memory `reference_go_lab_test_from_worktree` (sidecar-backed recipe) | (1) Read the vendored refusal site and name the mutant at the code. (2) Compile `-tags cgo,static,integration -c -o /build/tmp/doc_it.test ./internal/service/document` through `wp17run.sh test` (lands in `build-wp17/tmp/`). (3) Run it in `ragflow-go-lab-app:local` with `--rm --network none --read-only --user 0:1000`, **no `--volumes-from`**; explicit read-only binds of `.runtime/vision/{python,site-packages,assets,rag-res,nltk-data,hf-cache}` at the `/lab-*` targets the ingestor uses (`compose.go-app.yml:154-175`), the worktree's `vision_sidecar` at `/sidecar` (exactly that path: `canonical_bootstrap.py:294-297` refuses any other; corrected in execution, `u3_end_a4.md`) and its `vendor/conf`, `vendor/rag/prompts` at the `/lab-assets` targets, the worktree source for the goldens with `-w` at the package dir, and `build-wp17/tmp/doc_it.test` read-only as `--entrypoint`; env `FORK_VALIDATE_PYTHON=/lab-python/bin/python FORK_VALIDATE_SIDECAR=/sidecar`; args `-test.v -test.run '^TestIntegrationFork(DocumentPatchGoldensWithTheRealValidator\|PatchWithTheRealValidator\|PatchRefusesAChunkMethodOutsideTheForkSet)$'`. Pass: three `--- PASS` lines quoted. (4) The mutant run: a scratch copy of the vendored file (`vendor/api/utils/validation_utils.py:728`, `"general"` added to `valid_chunk_method`; imports unchanged, so the dependency closure is unchanged) **and** a scratch `manifest.json` with that file's `sha256` **and** `bytes` updated (`vendor_tool.py:259` checks both), both overlaid read-only. Kill criterion: the worker starts (no drift error), the two sibling tests PASS, and RV-4 (b) FAILs with `chunk_method refusal =`. (5) `python3 -B vision_sidecar/vendor_tool.py verify` on the worktree: rc 0. Logs in `u3-work/end/a4/`. | (a) A test is red on the real tree: a U3 fix item, advisor first, stays in Phase A. (b) The mutant survives, or kills by drift: fix the mutant or strengthen the pin (a test change, Phase A). (c) The runtime cannot run it (image, mounts, python path): stop and report; row 7 stays OPEN and blocks the merge commit. |
| A5 | Web oxfmt (4a) and oxlint (4d), as ruled | the A-final worktree; `web/package.json` scripts | 4a: scope = `git diff --name-only --diff-filter=AMR --relative=web/ 72032afa8 <tree> -- web/src`, filtered to `.ts`/`.tsx` (this selector gives exactly the baseline's 936 files on `d2e4d21b2`, lead-checked; 983 on `a8806fc13`), with `<tree>` = `git write-tree` of the A-final index (== worktree); `npx oxfmt --check <scope>` in `web/`. Pass: the unformatted set ⊆ {`instance-name-section.tsx`}. 4d: `npx oxlint src`. Pass: rc 0. Logs in `u3-work/end/a5/`. | A lab-introduced unformatted file: `oxfmt` that file, stage it, re-run A5 and then A3. A lint error: fix and stage it, same. A third failed cycle stops. |
| A6 | R36 web-addition check | `u14` R36; `inputs/u3/c46_web_design_draft.md:92-94,120-123`; `report_c46.md` "Deviations"; `git log 72032afa8..753c8f94e^ -- web` | Explorer table: every web addition between HEAD and `753c8f94e^`, with CARRIED (path at `a8806fc13`), NOT-CARRIED-RULED (ruling cited: `b305b6561` numbering, `0976cf30e` source-read hook) or GAP. Lead verifies. Table in `inputs/u3/u3_end_a6.md`; it feeds C1's R36 text. | A GAP: the lead rules it (carry as a Phase A web change with jest coverage, or record as not carried). |
| B0 | Freeze | A0-A6 done | `git diff --quiet` rc 0 **and** the `??` lines of `git status --porcelain --untracked-files=all` are only under `.codegraph/`, `.serena/` (every new file is staged). Snapshot `refs/wp17/u3-end-code-<n>` (recipe §0, a new `n` per freeze); tree id T in `u3-work/end/b0.txt`. Every B unit re-checks both conditions and T at its start and end, and logs them. | A diff or an untracked non-ignored file: stage it by name or remove it, then freeze again. A mismatch during a B run voids that run. |
| B1 | Build (row 1) | T | `wp17run.sh build --go`: rc 0, "built successfully"; `readelf -p .comment build-wp17/bin/ragflow_server` shows LLD 20.1.8; sha256 recorded. | Build fails: fix in Phase A, freeze again (new `n`). |
| B2 | Full unit tier (row 2b; carries 2a and row 15) | T | `wp17run.sh test ./... -v`. Pass: rc 0, no `FAIL` or `[build failed]` line, the `ok` package count logged. Row 15's three wire tests quoted by anchored `--- PASS` lines. | A FAIL: fix in Phase A, freeze again, re-run B1-B6. |
| B3 | Tagged-tier compile (row 3a) | T | For each of `--test-integration-go`, `--test-manual`, `--test-e2e`: `wp17run.sh build <flag> ./... -run '^$' -exec /bin/true` (dispatches to `run_go_tests_tagged` alone: every test binary compiles, none runs, no native step, no `TestMain`). Pass: rc 0 and no `FAIL`/`[build failed]` line per tier. | A compile error: fix in Phase A, freeze again. |
| B4 | MySQL tier, repository-wide (row 3b) | T | **Preflight:** 0 RUNNING ingestion tasks in the lab (read-only count); `BUILDER_EXTRA` carries none of `QDRANT_CONFORMANCE_*`, `RAGFLOW_TEST_KVROCKS_ADDR`, `FORK_VALIDATE_*`. **Package list:** a script over `git ls-files '*_test.go'` at T keeps each directory in which at least one `_test.go` file's `//go:build` line is absent or evaluates true under `{integration, cgo, static, linux, amd64, unix}` (so `manual`-only, `e2e`-only and other-tag dirs such as `table/parity`, `test/e2e/opengauss` and the docs `s3b` probe drop out), minus `test/api` (its `TestMain` logs in to a live API server, `test/api/main_test.go:27-38`; it is not a MySQL test). Per-package check: every listed package has exactly one result line (`ok`, `FAIL` or `no test files`) in the log. `wp17run.sh mysql -v <list>`, timeout 3600 s. Pass: the red set is only the `deepdoc/native` fixture (`TestDLA*`); every skip is listed by name with its reason (CREATE DATABASE, Qdrant, kvrocks, validator). Reach: one throwaway database and user in `ragflow-go-stack-mysql-go-1`, nothing else written. | A red outside the fixture: fix in Phase A, freeze again. A `cleanup FAILED` line in the log (the runner sets rc 3 only when the tests passed, `go-lab-mysql-it.sh:44-45`, and the fixture red keeps rc ≠ 0): drop the named database and user in the lab MySQL, report, and re-run. A runner failure (container, network): report; row 3b stays OPEN and blocks the merge commit. |
| B5 | Help, `ld.lld`, compose commands in the app image (row 5) | B1's binary; `docker/compose.go-app.yml` | Each call is `timeout 60 docker run --rm --network none --read-only --mount type=bind,src=<bin dir>,dst=/b,readonly --entrypoint /b/ragflow_server ragflow-go-lab-app:local …`. Cells: each mode (`--api`, `--admin`, `--ingestor`, `--syncer`, `--chatter`, `--migrate`, standalone) with `--help`; each compose line (`compose.go-app.yml:82,150,182`: `--api\|--ingestor\|--admin -f /ragflow-go/lab-conf/service_conf.yaml`) with `--help` and the lab conf mounted read-only at that path. The expected help exit code is taken first from one control call and stated in the log. Negative control: `<compose line> --help --bogus-flag` must exit non-zero with an "unknown" flag error (the parse runs, `cmd/ragflow_server.go:126`, and the server never starts). Never a call without `--help`; never `compose up`/`run` on the live project. Pass: usage printed, the stated exit code in every cell, no panic, no "unknown flag" outside the control. Log `u3-work/end/b5.log`. | Crash before `main`: check the linker, back to B1. A compose flag rejected: fix the compose file (a non-doc change), back to Phase A. The negative control passes the flag: the cell proves nothing; report it and add a stricter control. |
| B6 | Web gates on T (rows 4b, 4c, 16; and 4a/4d again) | T | Run unconditionally (jest reads `internal/` paths, so no carry diff is used): the jest gate at suite›test level against `web_known_red_tag_v110.txt` (red set == the 32 lines), the tsc set gate against `l7/lead/control/tsc_{head,tag}.norm` (only the 5 Q-4 lines new), `vite build` rc 0 with the bundle copy in `u3-work/end/b6/`, and A5's two commands. | Any red: fix in Phase A, freeze again. |
| B7 | A4 carried to T (row 7) | T; A4's recipe | A4 steps (2)-(3) and (5) on T: recompile `doc_it.test` from T, the three tests PASS (quoted). The mutant (A4 step 4) is not repeated unless the vendored validator or the test file changed between A4's tree and T (`git diff --quiet <A4 tree> T -- vision_sidecar internal/service/document/fork_document_update_integration_test.go`). | As A4 (a)-(c). |
| C1 | Rebase-doc text (U3 share) | T; `u14_lsection_items.md` §1, §3, §4, §6, §7; PLAN §8 rulings; A2, A3, A6 tables | In the worktree `docs/develop/go_lab_rebase_prompt.md`: the new L-section "v1.1.0 merge decisions" (§1 decisions with their U3 rows, the seam one-liners of u14 §7, R31 (a)-(d) and G1-c deferred refusals, the row 11 pin removal, the D4/L34/D8/DK/IngestDocuments records of 08e "For U14", R36 from A6); amendments to L6, L18, L23, L24, L29 (U3 part), L32, L33, L34, L36, L37, L38, L42 (U3 part), L48, L51, L58, L100, L101, L104; `internal/migration/README.md:35` (R18); the known-red record text (R32). **A disposition list R01-R43** in `inputs/u3/u3_end_c1_dispositions.md`: each item WRITTEN (doc and line), U14, U4, EXCLUDED (R37) or BACK (reason); none blank. Every FACT is re-read at T before it is written; `rb:` lines cite the `a8806fc13` blob. Ruling checks carried as checks: L42's classify-before-model invariant at the other three owners; L101 names `setAssistantDisplay` and the compaction path; the L5 condition (if the M9 rewrite describes merged code, it joins U3). L5, L13, L21, L28 stay U14. Review: codex sol (regular) on the doc diff, cap two rounds. **Carry:** `git diff --name-only T <final>` ⊆ the named doc paths (`docs/develop/go_lab_rebase_prompt.md`, `internal/migration/README.md`, and R32's named file); B0's two conditions hold on the final tree. | A FACT not found at the code: that item alone goes back (to the lead for a ruling, or to Phase A if code must change). A path outside the named list changed: revert that hunk by Edit, or reopen Phase B. |
| C2 | Final snapshot | C1 | `refs/wp17/u3-end` = commit-tree of the final tree, with B0's two conditions re-checked; `u3_end_gate_status.md` revision 3 with every row's new status and evidence. | `update-ref` refuses (the ref exists) or a condition fails: stop and diagnose; never force-move a snapshot ref. |

**Writer and executor per unit.** A1: implementer (worktree brief with this plan's §0). A2, A3 (4) and A6: explorer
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
| Gate 4a oxfmt | A5, again in B6 (ruled criterion) |
| Gate 4b jest | B6 |
| Gate 4c tsc | B6 |
| Gate 4d lint | A5, again in B6 (ruled criterion) |
| Gate 5 help, `ld.lld`, compose | B1 (`ld.lld`), B5 |
| Gate 6a `f1-c` smoke, 6b admin listing | U13 (ruling) |
| Gate 7 RV-4 (b) + two validator tests | A4, carried to T by B7 |
| Gate 8 C45-init | A1 |
| Gate 9 `dropped_lines` | A3 |
| Gate 10 rebase-prompt updates | C1 (U3 share); L5, L13, L21, L28 U14 |
| Gate 11 batch partial-failure pin | C1, recorded removal (ruling) |
| Gate 12 bot-history store citation | U3 diff review (09c item 3) |
| Gate 13 Neon r2 gaps, 08e/08f questions, C46 N1-N3 | U3 diff review |
| Gate 14 diff review | after C2 (09c item 3) |
| Gate 15 Go wire tests | B2 (anchored) |
| Gate 16 bundle copy | B6 |
| Gate 17 merge commit | after the diff review and the symlink removal (09c item 4) |
| u14 §1 R01-R43 | C1 disposition list (each item named) |
| u14 §1 R36 web-addition check | A6, then C1 |
| u14 §2 RC-68, RC-129, seven post-merge register checks | U14 |
| u14 §2 carried U3 checks (API smoke / help / Neon gaps) | U13 / B5 / diff review |
| u14 §2 layer 7 SUT-DEFECT list | empty (`report_layer7_r1.md:109`); nothing to register |
| u14 §2 08g partial-failure / bot-history | gate 11 / gate 12 rows |
| u14 §1 R43 runtime proof of the Save path | U13 post-deploy smoke (ruling) |
| 08e item 6 RC-564 class | not U3 (08e: "not part of the merge commit"); stays a register decision |
| The U3 diff review's astra pass on lock and transaction files | 09c item 3 |
| Seam check (operator, 2026-12-09) | U3 diff review: each changed file in `internal/forkquery`, `internal/forksettings` justifies its lines; `vision_sidecar/` unchanged against HEAD (lead count: 0 files; forkquery/forksettings 6 files, +10/−9) |

## 4. Impact checked

- A1 adds a test file only. `InitQueryBuilder`'s callers (`codegraph callers InitQueryBuilder` on the main tree,
  re-read at the worktree by `git grep`): `InitQueryBuilderFromTokenizer` (production caller
  `server/bootstrap/agent.go:63`) and two integration tests (`dataset/search_integration_test.go:144`,
  `service/opengauss_integration_test.go:328`). The pin covers the global that `bootstrap/agent.go:63` builds and
  that retrieval reads through `GetQueryBuilder()`. No production edit.
- A2 edits comments only, unless a row turns into a fix (then its own impact check).
- A3, A4, A6 and Phase B change nothing in the tree unless their failure state fires. A5 changes formatting only.
- B4 writes one throwaway database and user in the lab MySQL (§0).
- C1 edits the named doc paths only; its carry proves it.

## 5. Review r1 disposition (lead, 2026-12-09)

| Finding | Lead check | Applied |
|---|---|---|
| F1 B3 native step | `build.sh:2254-2275` read: `run_native_tests` follows every `--test` run | B3 uses the tagged dispatch flags |
| F2 A5 vs ruling | `l7/r2c/oxlint_src.log` ends `oxlint rc=0`; `notes.md:9` gives the 936-file scope | A5 keeps the ruled 4a/4d criteria, scope recomputed by the baseline's definition |
| F3 freeze binding | `wp17run.sh:26` mounts the worktree | B0 checks untracked files; A5 then A3 run last; freeze names numbered; B6 re-runs oxfmt/oxlint |
| F4 MySQL reach | `go-lab-mysql-it.sh:20-73` read | §0 corrected; B4 preflight, env guard, rc 3 state |
| F5 A4 mounts | ingestor mounts listed by `docker inspect` (eval-store rw, secrets, `/lab-assets`) | explicit read-only binds, test binary as entrypoint |
| F6 A4 drift mutant | `lab_imports.py:36-38` verifies the manifest at `activate` | mutant overlays the file and a matching manifest; kill criterion names the message and the sibling PASSes |
| F7 A3 MOVED | the example holds for any common line | MOVED requires tree-wide count conservation and named gaining files |
| F8 B6/C1/C2 carries | 12 `internal/` references in web tests (reviewer); `.md` fixtures exist | B6 runs unconditionally; C1 carry is a named-path list; C2 failure state |
| F9 `go list` | no runner mode for it | B2 uses `./...`; B4 lists dirs from `git ls-files`, length checked against B2 |
| F10 B5 | `--chatter` mode exists (`server/chatter`) | `--chatter`, `timeout 60`, control-derived exit code, negative control |
| F11 R36, R-list | `u14` R36 UNIT U3 with an open check | A6; C1 disposition list |
| F12 NITs | — | `hunks.tsv` source in the TSV header; A1 records the landed form |

## 6. Review r2 disposition (lead, 2026-12-09; cap reached)

| Finding | Lead check | Applied |
|---|---|---|
| N1 A0/B0 status allowlist | the staged merge entries are listed by `--porcelain`; A0's log already filtered `??` lines | allowlist on `??` lines only |
| N2 A5 scope | `--relative=web/ … -- web/src` ts/tsx: 936 at `d2e4d21b2`, 983 at `a8806fc13` | selector fixed |
| N3 A4 manifest | `vendor_tool.py:259` checks `bytes` and `sha256` | both updated in the scratch manifest; imports unchanged |
| N4 B4 cleanup rc | `go-lab-mysql-it.sh:44-45` | grep `cleanup FAILED` |
| N5 B4 list | `table/parity` is `manual`, `test/e2e/opengauss` is `e2e` | build-constraint-evaluated list, per-package result check |
| N6 / F7 A3 MOVED | the reviewer's count (18237 → 20307 for `if err != nil {`) | gain counted against both parents |
| N7 B5 control | `cmd/ragflow_server.go:126` parses before the help return | control is `--help --bogus-flag` |
| F3 residual (A4 carry) | A4's run tree can predate T | B7 |
