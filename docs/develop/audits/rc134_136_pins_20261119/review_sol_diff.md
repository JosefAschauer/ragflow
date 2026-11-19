# Review: RC-134/RC-136 stale pins (git diff bf192b950 0e43f57ab)

Reviewer: codex gpt-6.1-sol (profile: default). Codex verdict SHIP WITH FIXES (1 finding, = F1). F2-F4 and
the dependency/evidence checks below are in-model additions, verified against the fork and the worktree.

## Impact checked
- `VendorTests.PER_FILE_COMMITS` (vision_sidecar/test_vendor.py:131): CodeGraph has no symbol node for the class
  attribute (codegraph callers: "not found"); readers by literal: test_vendor.py:234-235
  (`test_per_file_commits_are_exactly_the_recorded_ones`, test_vendor.py:229, 0 callers = pytest entry). It
  asserts set(manifest non-base entries) == set(PER_FILE_COMMITS) and per-entry commit+sha256.
- manifest.json consumers: vendor_tool verify/provenance (tool-written; verify_provenance.txt verify=0,
  provenance=0, 1351 files, 40 at 488e7379c, 2 at 20f1a44f6).
- No runtime code changed: the 5 files are vendored tests only.

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Medium | README.md:30-31, go_lab_rebase_prompt.md L73 (~3931-3935), ledger, register | Scope rule applied inconsistently: the two dialog tests carry d68f3aa18 (its code, docker/jina_runtime/server.py, is at base) and are admitted by a hunk-level argument; the 14 d68f3aa18-only files are excluded by a commit-level argument whose cited reason (_db_isolation.py, server.py) does not apply to their hunks. Only test/unit_test/conftest.py needs _db_isolation.py; the other hunks are self-contained monkeypatches of symbols present in the vendor (sampled: detect_symbol_domains, credit_task_chunks, dataset_language._LANGUAGES, get_model_config_by_id). | State the rule at hunk level; record the RC-166-only files as a separate follow-up unit (move + run), or give the correct reason for keeping them. | VERIFIED (reason does not apply); SUSPECTED (that they would pass at 488e7379c) |
| F2 | Low | go_lab_rebase_prompt.md L73 "It moved only the tests that failed, so passing base tests ... stayed behind" | Both dialog tests failed at base in forktest_before.txt (19 failures, all MySQL 2003 / Errno 111 connection refused) yet stayed behind; claim stronger than the evidence. | Reword: RC-144's closure did not enumerate base tests whose blob differs. | VERIFIED |
| F3 | Low | README.md:23, L73, ledger "all their code at 488e7379c" | test_normalize_markdown_structure's code includes rag/utils/symbol_lexicon.py at 20f1a44f6 (bytes identical to 488e7379c). | Say "at 488e7379c or byte-identical". | VERIFIED |
| F4 | Low (pre-existing, rule hole) | L73 rule sentence | The rule covers only stale base tests; fork tests added between base and 488e7379c that exercise moved code (e.g. test_evidence_units_inv231.py, test_grounding_*_inv231.py, test_follow_up_units_inv231.py) are not vendored. Does not affect the 5. | Register/follow-up; extend the rule to added tests. | VERIFIED (not vendored); relevance per file SUSPECTED |

## Verified clean
- Digests: the 5 vendored files == `git show 488e7379c:<path> | sha256sum` == manifest == PER_FILE_COMMITS.
- Fork commit lists of the 5 match the enumeration; none changes after 488e7379c on fork HEAD.
- 17 stale base tests remain (independent recount); 22 - 5 consistent.
- 20f1a44f6 is an ancestor of 488e7379c; normalize test blob 7ff8ba39 at both.
- Counts: before 12+91+13+12+9+76 = 213 = 194+19; after 22+92+13+12+9+76 = 224.
- tests_required in update_488e.json = the 5 files; closure introduced/resolved empty.
- test_citation_attribution.py at 488e7379c, 4 `test_one_label_*` tests.
- Live summary: chat 966f337e, 5 stub requests (one with 7 images), glued input split in both modes.
