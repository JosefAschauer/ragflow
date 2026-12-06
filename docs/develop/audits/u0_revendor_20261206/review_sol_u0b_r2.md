# U0-B review, sol round 2 (cap)

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.174.0 app binary; findings verified in-model against the code.
Scope: `git diff 57ca88bd9 ab9f14455 -- docs/develop/audits/u0_revendor_20261206/u0_recipe.py docs/develop/audits/u0_revendor_20261206/u0b/` (HEAD ab9f14455, u0/revendor). Codex left the tree unchanged (`git status --short`: only untracked .codegraph/ .serena/).

## Impact checked

- CodeGraph CLI initialised in the worktree (no init gap).
- `ADAPT`: single consumer `cmd_merge` (u0_recipe.py:166-169), applied after the `--theirs` merge and before `ast.parse`, the decision (:171) and the residual (:179-189).
- `decisions()`: callers `cmd_plan` (:204) and `run_update` (:225), which serves `cmd_stage` (:261) and `cmd_apply` (:274).
- `write_out()`: callers `cmd_merge` (merged/, marked/, residual/, merge_report.json), `cmd_plan` (plan_report.json), `run_update` (<name>_argv.json before the child, <name>_refused.txt / <name>_result.json after it).
- `vendor_tool.py` `main`: `--re-port` split at the first `=` (:1195); `--re-port-records` must hold exactly one record per `--re-port` PATH (:1203); `--accept-closure` split at the last `=` (:1206), duplicate keys refused (:1210), positive counts (:996). The ACCEPT keys hold no `=`; the recipe's argv matches this parsing.

## Q1: round-1 closure

UNIT r1#1 (RC-267 stamp) - VERDICT PASS. EVIDENCE: u0_recipe.py:53-60 replaces exactly once (:167); residual hunk u0b/residual/test/unit_test/rag/svr/test_task_executor.py.diff:158 carries `"vision_generation": 0`; Codex replayed the replacement and applied the residual to the de13f98db blob, reproducing the committed merged bytes; u0b/stage_forktest_test_task_executor.txt: collected 94, 94 passed.

UNIT r1#2 (reviewed-bytes pin, symlink redirect) - VERDICT PASS. EVIDENCE: sha256 recomputed this round for every pinned file - all six equal `REVIEWED` (u0_recipe.py:63-70):

| File (u0b/) | sha256 |
|---|---|
| merged/api/apps/services/dataset_api_service.py | 841808c0...51d59e |
| merged/rag/llm/cv_model.py | 09fab162...9c5d |
| merged/rag/svr/task_executor.py | 6cf6af0b...2f88 |
| merged/rag/svr/task_executor_refactor/task_handler.py | b55e533d...3196 |
| merged/test/unit_test/rag/svr/test_task_executor.py | 4970a131...af5b |
| re_port_records.json | fb370062...93cb |

`decisions()` compares the full dict (keys and digests, :139), so an added, missing or altered re-port or record file is refused; Codex confirmed a mismatched digest is refused. `run_update` writes the checked bytes and the parsed records into a private TemporaryDirectory and runs the child inside the `with` block (:226-244), so the temp files live for the whole subprocess. `write_out` refuses a symlink at every component below u0b/ and at the leaf (:117-128).

## Q2: new defects

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | u0_recipe.py:256-258 | The `stage` guard excludes the u0 worktree and the main lab checkout but not the fork `/home/jo/rf/ragflow_p1`; a fresh path under the fork passes and `copytree` plus the CLI update write a vendor tree and manifest into the production checkout (Boundary rule). The stage run on record used the scratchpad (stage_argv.json), so no harm occurred. | Add `Path(FORK)` to the refused parents (and refuse `stage == Path(FORK)`), or require the stage dir under a temp/scratch root. | VERIFIED (code read; Codex probe reached copy and update for a path under the fork). Codex: Medium; downgraded because it needs an operator-supplied wrong argument. |
| 2 | Low | u0_recipe.py:243-249 | The symlink check for `<name>_result.json` / `<name>_refused.txt` runs after the child has written vendor/ and manifest.json; a planted symlink at u0b/update_result.json makes `apply` land the reviewed bytes, then exit "refused" without the result record, and a re-run is blocked by the dirty-sidecar guard (:270). No redirect is possible (write_out still refuses). | Check both output paths for symlinks (same component walk) before `subprocess.run`, e.g. factor the walk out of `write_out` into a `check_out(rel)` called for argv, result and refused paths up front. | VERIFIED (code read). Codex: Medium; downgraded: needs a planted link, fails closed with reviewed bytes, recovery is `git checkout -- vision_sidecar`. |

Checked clean: the temp-dir lifetime around the subprocess; the argv (all five `--re-port`, both `--accept-closure`, four retires plus the unmoved retire, `--re-port-records`), matched by u0b/stage_argv.json; the key-set compare in `decisions()`; `ADAPT` ordering before the decision and residual; stage_result.json (verified, 1452 files, source_head de13f98db, re_ported 5, retired 4) agrees with plan_report.json on the shared fields (Codex).

## Q3: test record

UNIT test record (test_task_executor.py) - VERDICT PASS. EVIDENCE: u0b/re_port_records.json, register `["RC-49", "RC-267"]`; reason names the RC-49 P2b pins and the helper's `vision_generation 0` stamp after RC-267. The residual is one hunk (`@@ -1189,5 +1189,296 @@`): the lab-added P2b test block, whose only RC-267-related line is :158. Accurate.

## Remaining risk

- #1 and #2 above: regressions introduced by this diff (new `stage` mode; result-path check order in `run_update`). Both Low, one-line fixes, neither lets unreviewed bytes land.
- RC-119 unlocked-read race (r1 #3, Low): pre-existing, outside this diff, unchanged.
- `apply` has not run; the live tests_required outcome beyond the staged test_task_executor.py run is unverified here.

## Verdict

APPROVE WITH CHANGES: fix #2 before `apply` (it touches the apply path); #1 before any further `stage` run. Round cap reached; no third round needed for one-line guard moves, the operator decides.
