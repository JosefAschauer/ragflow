# RC-214 diff review (commit 1f4437833)

Reviewer: codex gpt-6.1-sol (profile: default), findings verified in-model by the codex-code-reviewer agent.
Scope: `git show 1f4437833 -- vision_sidecar/vendor_tool.py vision_sidecar/test_vendor.py vision_sidecar/README.md docs/develop/go_lab_rebase_prompt.md docs/develop/production_bug_register.md` (manifest.json / vendor blobs used only as evidence).

## Impact checked
- CodeGraph is initialized in the worktree.
- `safe_name` (codegraph callers/impact): callers `regular`, `commit_tree`, `plan_update`, `test_path_allowlist`, `test_test_data_allowlist`; impact 14 symbols (verify, provenance, audit, update paths). All go through the same predicate, so the new JSON rule reaches update, verify and audit consistently.
- `EXACT`, `TEST_DATA_ROOTS` (codegraph callers): referenced only by `safe_name`.
- `test_test_data_allowlist`: no static callers (unittest discovery); impact confined to itself.
- `PER_FILE_COMMITS`: not resolved by CodeGraph; consumer `test_per_file_commits_are_exactly_the_recorded_ones` confirmed by reading test_vendor.py.

## Verified clean
- Rule order: FORBIDDEN and sandbox exclusions run before EXACT and the new `.json` rule (vendor_tool.py:37-54); `test/fixtures/secrets/a.json` is rejected (pinned).
- Boundaries: `name.startswith(p + "/")` with TEST_ROOTS = `test/unit_test/<root>`; `test/unit_test/a.json`, `test/unit_test_x/a.json`, `test/fixtures_x/a.json`, `test/x.json`, `test/benchmark/*.json` rejected (pinned).
- EXACT: exactly the four names of the design; `docker/jina_runtime/other.py` and `server.py.bak` rejected (pinned).
- Fork JSON set under TEST_DATA_ROOTS: 2 files at 22bb64331, 3 at 488e7379c (read-only ls-tree); all 3 are in the manifest. Manifest adds exactly 7 entries (2 fixtures, golden, 3 scripts, server.py).
- PER_FILE_COMMITS: golden at RC144_COMMIT with digest c8c3c8...93490; Codex checked the blob against the fork read-only; the focused test passes.
- Claims vs runs: readers 22 -> 10 failed (forktest_readers_before/after.txt); remaining 10 = 6 purge_undeclared_metadata (config) + 3 metadata_write_path (RedisDistributedLock) + 1 mineru (RC-215); --lab-services: 4 failed / 19 passed (1 purge subprocess + 3 Redis), so "5 of 6 pass" holds. mutation.txt: 9/9 KILLED.

## Findings
| # | UNIT | VERDICT | Severity | REASON | EVIDENCE | SCOPE | Status |
|---|------|---------|----------|--------|----------|-------|--------|
| 1 | register RC-215 | claim unsupported by retained evidence | Low | "Run alone, the file passes 41/41" has no run output in the audit dir; the only retained mineru runs are combined runs (collected 41, 1 failed). | production_bug_register.md RC-215 bullet; no "41 passed" in audits/rc214_vendor_test_data_20261119/ | add the isolated run output to the audit dir, or narrow the claim | VERIFIED (absence) |
| 2 | test_vendor.py PER_FILE_COMMITS | unintended edit | Low | The `test_dialog_service_final_answer.py` entry lost its space after the comma (`RC144_COMMIT,"94a3..."`); no behaviour change, but it is an accidental hunk in a pinned table. | test_vendor.py, hunk at @@ -177 | revert the whitespace on that line | VERIFIED |

## Verdict
SHIP (both findings Low and non-blocking; #1 is an evidence-record gap, not a code defect).
