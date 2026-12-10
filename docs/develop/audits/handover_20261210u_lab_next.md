# Handover 2026-12-10u (lab session): U7 code merged; verifier and deploy next

This handover supersedes 10t. Every item in 10l's "Carried (binding)" section still holds, and so do 10t's open
caveats. The next free register number is **RC-639**.

- **Main checkout:** `spike/go-qdrant-rc1`. The tip is this file's commit.
  - Code: `a21c3efdb0` (U7). Register: `85e4c3ef59` (RC-638).
  - `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`.
- **`AGENTS.md`** is modified and belongs to the operator. Leave it unstaged.
- **Lab app is unchanged:** U7 is not deployed. Binary `68370bfe…`; web `dist-ffdf1d59b`.
- **Worktree `/home/jo/rf/ragflow_go-u7`** (branch `lab/u7-dingtalk` = `a21c3efdb0`) is kept for the deploy:
  - `web/node_modules` there is a symlink to `ragflow-go-lab/web/deps-e0aeecf4/node_modules`; the lockfile md5 matches.
  - Its untracked `.serena/` and the build mountpoints (`.cache`, `bin`, `deps/cl100k_base.tiktoken`,
    `internal/binding/cpp/cmake-build-release`) must not be staged.
  - Remove the symlink and the worktree after the deploy.

## Done this session

- **U7** (PLAN D7, DingTalk AI Table kept). Record: `audits/wp17_merge_plan_v110_20261207/inputs/u7/design_u7.md`
  r2 (§7 holds the diff-review dispositions). Evidence: `inputs/u7/res/summary.txt`.
  - **Reviews:** sol design r1 (`review_u7design_sol_r1.md`) and sol diff r1 (`review_u7diff_sol_r1.md`). Both were
    APPROVE WITH CHANGES; all findings are applied.
  - **Checks:**
    - unit tier: 189 ok, 0 FAIL;
    - web full suite: the red set equals the 32 known;
    - tsc: 69 errors, the same set as base `6df536d038` (the PLAN's 66 is older);
    - mutants: 4 Go and 4 web, all killed;
    - build: LLD 20.1.8, help OK.
  - **Rebase prompt:** the D7 DingTalk bullet and one seam line.
  - **PLAN U7 row:** "code merged", with the open items listed. The ledger has a top checkpoint.
- **RC-638** (C, Low): the restored connector forwards its token header on redirects and puts the uncapped error body
  in its error text. It is pre-existing in prod's copy. The prod session got a notice.

## Next, in order

1. **U7 verifier**, scoped to U7's diff: a U14-V-style check (`inputs/u14/brief_u14v_diffcheck.md`). So far only a
   cite check has run (design §7). This gates the deploy.
2. **U7 deploy.**
   - **Binary:** `ragflow-go-lab/build-wp17/bin-u7/ragflow_server`, sha256 `ac3469b51f997fe9…`.
     - It was built from the worktree, whose `internal cmd go.mod web/src` equal `a21c3efdb0`.
     - No `--migrate` is needed: no template or schema change.
     - Recipe: memory `reference_lab_go_binary_deploy`. Back up, `.new` + `mv -f`, then recreate api, ingestor and
       admin.
   - **Web bundle:** not built yet. The procedure is `inputs/u13/checklist.md` row F25 and `inputs/u15/record.md`
     step 5 (`web/current` → `dist-<sha>`, recreate `web`).
   - **Probes** (design §4):
     - the card shows under Business applications;
     - test-connection for `dingtalk_ai_table` with `table_id`/`operator_id` set and an empty token answers
       "DingTalk access_token is required", not "connector source is not implemented";
     - the retrieval smokes 30/30/30 pass, and the log scan is clean.
   - The sync path stays UNVERIFIED.
   - **Then:** update the PLAN U7 row to DONE, write the ledger, clean up the worktree.
3. **U8** (Timeline compile kind, `18a0b0b4f`, 29 files), then U9 (pipeline preview), per decision B.
4. **Operator items still open:** the corner gold set (C4), and the E24 write-path design.
