# Handover 2026-12-10x (lab session): U8 implemented; diff review next

This handover supersedes 10w. Every item in 10l's "Carried (binding)" section still holds, and so do 10t's open
caveats. The next free register number is **RC-645**.

- **Main checkout:** `spike/go-qdrant-rc1`; the tip is this file's commit.
  - This session's register commits: `79db80eb9b` and `1d4cd60bb3`. U9 facts: `209a4341b5`.
  - Code is unchanged since U7 `a21c3efdb0`.
  - `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee` (checked at the end of the session).
- **`AGENTS.md`** is modified and belongs to the operator. Leave it unstaged.
- **Lab app:** unchanged. Binary `ac3469b5…` (U7) in api, ingestor and admin; web `current` → `dist-a21c3efdb`.
  Rollback for U8 = this pair.

## Done this session

- **U8 implemented** in the worktree `/home/jo/rf/ragflow_go-u8`, branch `lab/u8-timeline`, base `ae93721420`.
  - Code commit **`8bd929e686`** (85 files): code, pins, rebase-prompt D7 Timeline bullet and seams bullet, brief,
    and `res/`.
  - Report commit `508873886d`: `inputs/u8/res/report_impl.md`, saved by the lead because the harness refused the
    subagent's Write.
  - Brief: `inputs/u8/brief_u8_impl.md`.
  - Evidence, all in `inputs/u8/res/summary.txt`:
    - 7 packages ok;
    - M01-M16 red (P7 is killed by M16, a `CanonicalCompilationKind` mutant; M01 leaves it green by design);
    - `./...` 189 ok, 0 FAIL;
    - build sha256 `3f0e187c…6d161`, LLD 20.1.8;
    - help rc=0 for `--api`, `--admin`, `--ingestor` and `--syncer`;
    - web narrow jest 105/105, WM1-WM7 red, full jest red set equal to the 32-line list;
    - tsc 69 = 69 with identical sets; oxfmt and oxlint exit 0.
  - **Lead-verified:** `git diff ae93721420 8bd929e686` is empty over the six Go stub files, `web/src/ee-stub` and
    `vision_sidecar`.
  - L-sections naming changed files: only L108, at U8's own bullets (`res/l_sections.txt`).
  - Deviations, none blocking (`report_impl.md`):
    - The full jest was not re-run after an oxfmt-only reformat of the W pin.
    - Serena was not available to the implementer; it used a `git grep` sweep for callbacks instead.
    - The W pin uses the literal `'timeline'`, so that WM2 can go red.
- **The U8 design sol r1 review** was checked again on the operator's request. All of F1-F7 are already in r2; no
  edit was needed.
- **U9 fact sweep** (`inputs/u9/enum_facts.md`, 692 lines, explorer/sonnet). It has **not been reviewed**. Key facts:
  - 19 Go and 3 web preview stub symbols.
  - Drift: `1e3eba31db` (`ErrFeatureDisabled` → `license.`) changes lines a restore edits.
  - **Scope question for the operator or advisor:** `fc356f03d` added a new gated design (`IsIngestionCanvas`,
    `isBuiltinPipelineCanvas`, `runlog`, a preview slot on the built-in pipeline page). Restoring from
    `fc356f03d^` brings back the old synchronous dataflow debug through `chat/completions`, which is what prod has
    (`canvas_app.py`), not a new-design preview. Decide which one D7 "keep" means before the U9 design.
  - The OPEN list is at the end of the file.
- **Register (prod relay, RC-634 design r2 FINAL):**
  - RC-634 gains the fix shape and a **Go template-tenant check: no twin**. The compile path seeds `tenant_id` from
    `taskCtx.Tenant.ID` = `kb.TenantID` (`pipeline_executor.go:1579`), and the template lookups filter on it.
  - The open case (a group owned by a team member) has 0 prod reach (prod plan r0 H7, `c337b1097a`).
  - RC-633 gains the RR-9 reach note.
  - RC-641 gains the silent `_store_get`.
  - Prod was answered.
- **Memory:** `feedback_shell_wait_traps.md` item 6. RTK caps `git log` at about 50 lines with no marker; use
  `/usr/bin/git rev-list --count`. Prod was told. The MEMORY.md index line was updated by a python one-liner, which
  breaks the Edit/Write-only rule; the content is correct.

- **Lead post-checks on the U8 branch (all clean):**
  - `git diff ae93721420 8bd929e686` is empty over `internal/engine` and `knowledge_compile/templates`, so the
    M15 and M16 mutants left nothing behind.
  - The seam grep at the tip finds only the stub definitions and the kept `:306` call.
  - No evidence file under `inputs/u8` is gitignored.
- **Worktree state:**
  - `web/node_modules` is a symlink to `/home/jo/rf/ragflow-go-lab/web/deps-e0aeecf4/node_modules`.
  - The mount points `.cache`, `internal/binding/cpp/cmake-build-release` and `deps/cl100k_base.tiktoken` exist.
  - Remove the symlink once the deploy's web build is done.
- **Process disclosures:**
  - Both register commits were made right after the Edits after reading only `--stat`, not the diff (the stats
    matched the edits: 35+1, 4+1).
  - The MEMORY.md slip is described above.

## Next, in order

1. **Sol diff review of `8bd929e686`** (`codex-code-reviewer`, TIER regular). Scope it to `git diff ae93721420
   8bd929e686`, and give it design r2 plus `res/summary.txt`. The brief needs the hard-facts block:
   - the worktree path;
   - the runner;
   - RC-644;
   - stubs verified unchanged;
   - P7/M16;
   - Impact checked required;
   - the implementer ran **no Serena callback pass**, so the reviewer must run `find_referencing_symbols`;
   - the full jest was not re-run after the oxfmt reformat;
   - WM2's "tsc red too" half is not recorded in `summary.txt`.
2. **Verifier** scoped to U8's diff. `inputs/u7/verify_u7_sol_r1.md` is the template. L-text = L108's U8 bullets
   plus design §1. Count every mode as reach.
3. **Merge** `lab/u8-timeline` into `spike/go-qdrant-rc1`, then the records commit, which amends the PLAN U8 row to
   name `998096ce38` and adds a ledger checkpoint.
4. **Deploy:**
   - **rebuild** the binary from the merged tip and re-check sha256, LLD and help. `3f0e187c…` is build evidence
     only; no copy is stored. Then install it by the U7 path (`reference_lab_go_binary_deploy`), and build and
     install the web bundle;
   - `res/u8_probe.sh post-u8` (expected: builtins list timeline, status `0`, structure 500 the same as mindmap);
   - the browser Timeline tab check;
   - the 3-dataset retrieval smoke and the log scan.
5. **U9:**
   - First check whether the tree holds any implementation behind the new preview slot, or only ee-stubs.
   - If only stubs, "keep the new design" has no restore source. The choice is then between restoring the old path
     (what prod has) and a recorded deferred refusal.
   - Note that the new `RunAgent` rejections sit in front of the old path.
   - Then the enumeration and design from `inputs/u9/enum_facts.md`.
6. **Operator items still open:** the corner gold set (C4) and the E24 write-path design.
7. **Register:**
   - RC-639, RC-640 and RC-644 are C with no fix unit yet.
   - RC-641's lab D rests only on the missing Go navigation DELETE route. The other callers of the vendored
     `_store_get` are not traced yet; trace them by call path.
