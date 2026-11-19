# RC-216 diff review (sol tier) — d4b65f485..5bc664fe7

Reviewer: codex gpt-6.1-sol (profile: default), exit 0, tree left untouched; every finding re-verified locally.

## Impact checked

- `EXACT` (codegraph impact): `safe_name`, `regular`, `commit_tree`, `plan_update`; tests `test_path_allowlist`,
  `test_test_data_allowlist`, `test_unit_tree_isolation_allowlist`.
- `safe_name` (codegraph callers): `plan_update`, `regular`, `commit_tree`, and the three allowlist tests.
- `PER_FILE_COMMITS`: CodeGraph does not index the class attribute. A direct read shows its only consumer is
  `test_per_file_commits_are_exactly_the_recorded_ones`.
- The vendored root `conftest.py` now installs a process-wide database refusal. Entry points that run pytest over
  `vendor/test/unit_test` (a literal sweep of `vision_sidecar`, `docker`, `tools` and `scripts`):
  `harness/forktest.sh` (both modes) and `test_vendored_inv171.py`. `probe_harness.py` only names the path in a
  comment. Host pytest of `test_canonical.py` and `test_vendor.py` does not load the vendored conftest. This matches
  the claim in L74.

## Q1: PER_FILE_COMMITS

Verified 24/24. For each entry, the recorded digest equals:
- the manifest `sha256`;
- the sha256 of `git -C ragflow_p1 show 488e7379c:<path>`;
- the sha256 of the vendored bytes at `5bc664fe7`.

Each manifest commit is `488e7379ca31…`. The manifest delta is exactly these 24 files (10 added, 14 changed,
0 removed), plus `_db_isolation.py` in `dependencies.dynamic_import_files`, which the tool wrote. Fork history
`22bb64331..488e7379c` touches each of the 14 updated files only in `d68f3aa18`. Fork test changes that are not at
`488e7379c` in the vendor all fall in the documented left-out categories:
- `c05eedf06`, `563608d33`, `1904b91e6`, `c4ac83413`;
- `test_grounding_unit_locator_inv231`;
- `test/benchmark` and `unit_test/benchmark`;
- the jina_runtime test;
- `test/testcases`, which is outside the roots.

`test_symbol_lexicon.py` is at `20f1a44f6`, which is its last fork change, so it is not stale.

## Q2: pins

Both pins are correct and minimal.
- `test_unit_tree_isolation_allowlist` admits exactly the two `EXACT` names. Its negative cases keep the rest of
  `unit_test/` and the benchmark/jina trees closed.
- `test_unit_conftest_and_its_isolation_module_move_together` asserts that the two manifest commits are equal. That
  is the right invariant, because `vendor_tool` cannot see the by-path load.
- `mutation.txt`: M1–M4 each fail a pin.
- The negative cases for benchmark/jina have no dedicated mutant. They are already closed by the general suffix and
  root rule, so this is not a gap.

## Findings

### F1
- **UNIT:** fixed-failure count
- **VERDICT:** FAIL
- **Severity:** Low (VERIFIED)
- **REASON:** "107 fixed" counts raw lines of `fail_*.txt`, not node ids, although README:27 labels the row "Failing
  node ids".
- **EVIDENCE:**
  - `fail_before.txt` has 189 lines:
    - 187 `FAILED`/`ERROR test/…` outcomes;
    - 2 captured log lines, including `fail_before.txt:2`, the "Fail to bind embedding model … 2003" log line, which
      appears only before.
  - `test_vision_retrieval_cache_lifecycle.py::test_negative_ttl_preserves_legacy_process_lifetime_cache` appears as
    both FAILED and ERROR.
  - Unique ids: 186 before and 81 after, so 0 new and **105 fixed**. 107 is the raw-line comm.
- **SCOPE:** "107" becomes "105 node ids" in:
  - README.md:27 and :43;
  - go_migration_execution.md:11;
  - production_bug_register.md (RC-216 lab status, about :4049).

### F2
- **UNIT:** collection-exclusion claims
- **VERDICT:** CLAIM EXCEEDS EVIDENCE
- **Severity:** Low (VERIFIED)
- **REASON:** Three claims go beyond the evidence:
  - Register (about :4053): "Pre-existing and unchanged: 15 files fail collection". The after run excluded these
    files, so "unchanged" was never observed.
  - go_migration_execution.md:11: "16 pre-existing collection failures". README and design give 15 collection
    failures plus 1 file that collects nothing.
  - README/register: "mostly `KeyError: 'hosts'`". `collect_errors_before.txt` holds paths only, no tracebacks.
    design.md:89 says "at least 10", but that is not retained.
- **EVIDENCE:**
  - `collect_errors_before.txt` (15 paths), `collect_zero_before.txt` (1).
  - There is no collection log after the change.
- **SCOPE:** Docs only. Either say "excluded in both runs; not re-collected after", or retain one after-collection log.
  Fix the 16/15+1 wording in the ledger.

### F3
- **UNIT:** coverage of the 14 updated files
- **VERDICT:** GAP (info)
- **Severity:** Low (VERIFIED)
- **REASON:** `test/unit_test/api/apps/services/test_ingest_prodbug_fixes.py` is one of the 14 updated files. It is
  also in `collect_errors_before.txt`, so neither tree run executed it. The README does not say so.
- **EVIDENCE:** `collect_errors_before.txt:8`; `enumeration.txt:109`.
- **SCOPE:** One README note that this file's update is exercised only by `verify`/`provenance`, not by a run.

## Verified clean

- Counts 182F/7869P/29S/5E and 81F/8181P/29S match the tails of `forktest_tree_*`.
- `fail_*` match the tree logs.
- There are no RC-166 refusal blocks in any run log.
- The `--lab-services` failure sets before and after are identical (5F/101P).
- `tree_after_run` minus `tree_before_run` is exactly the 9 new test files.
- `verify_provenance`: 1361 files, 64 at `488e7379c`.
- Host pytest: 104 passed, 8 skipped.
- pyright: 0/0.
- Lab image: `test_vendor` ran 58 tests, OK (skipped=4); `test_vendored_inv171` OK.
- The "inferred" torch/dunder cause matches the `d68f3aa18` commit message and the services conftest hunk, and the
  docs word it as inferred.
- "Most fixed in untouched files": 82 of 105 are outside the 24 touched files.

## Verdict

SHIP WITH FIXES (docs only: F1, F2; F3 optional).
