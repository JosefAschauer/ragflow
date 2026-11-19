# RC-216: the fork tests of code already at `488e7379c` move into the vendor (2026-11-19)

Design `design.md` (sol plan review `review_sol_plan.md`: SHIP WITH FIXES; F1, F2, F4, F5, F6, F7 and F8 folded).
Branch `lab/rc216-fork-tests`, worktree `/home/jo/rf/ragflow_go-rc216`. Rebase prompt L74.

## Change

- `vendor_tool.EXACT` gains `test/unit_test/_db_isolation.py` and `test/unit_test/test_db_isolation_rc166.py`.
- `update --path` of 24 files at `488e7379c` (`update_488e.json`: 14 updated, 10 new; closure: nothing introduced or
  resolved):
  - the 14 base tests whose only fork change is RC-166's isolation (`d68f3aa18`), both conftests among them;
  - `_db_isolation.py` and `test_db_isolation_rc166.py`;
  - 8 inv-231 tests.
- `test_vendor.py`:
  - `PER_FILE_COMMITS` gains 24 entries;
  - `test_unit_tree_isolation_allowlist`;
  - `test_unit_conftest_and_its_isolation_module_move_together`.
- Left out, with reasons (`design.md`): tests of code still at the base, `test_grounding_unit_locator_inv231.py`
  (it imports `test.benchmark.eu_harness`), the benchmark harness, and the RC-185 jina runtime test.

## Checks

| Check | Result | File |
| --- | --- | --- |
| Full vendored unit tree (`forktest.sh` default), before: 542 files | 182 failed, 7869 passed, 29 skipped, 5 errors | `forktest_tree_before.txt` |
| The same, after: 551 files (the 9 new runnable ones added) | 81 failed, 8181 passed, 29 skipped, 0 errors | `forktest_tree_after.txt` |
| Failing node ids, after vs before (unique ids: 186 before, 81 after) | 0 new, 105 fixed; 0 RC-166 refusals | `fail_*_ids.txt` |
| `forktest.sh --lab-services` on the RC-214/RC-135 set | before and after identical: 5 failed, 101 passed, no refusal | `forktest_labsvc_*.txt` |
| `verify` / `provenance` | pass; 1361 files, 64 at `488e7379c` | `verify_provenance.txt` |
| Host pytest `test_canonical.py test_vendor.py` | 104 passed, 8 skipped | `host_pytest.txt` |
| pyright, lab config | 0/0 | `pyright.txt` |
| Lab image `test_vendor`, `test_vendored_inv171` | 58 OK (4 skipped); OK, so no refusal | `sidecar_suite/` |
| Mutants (drop each `EXACT` name, widen to `test/unit_test/*.py`, split the conftest and isolation commits) | 4/4 killed | `mutation.txt` |

Notes:

- Both tree runs exclude the same 16 files:
  - 15 fail collection in the baseline (`collect_errors_before.txt`, mostly `KeyError: 'hosts'` when
    `api/apps/__init__.py` builds the doc-store pool at import);
  - 1 collects nothing (`collect_zero_before.txt`).
  - `forktest.sh` aborts the whole run on a collection error, and the first file to import `api.apps` takes the
    error, so the set was found by repeating the run.
  - The excluded files were not re-collected after the change. The reasons were read from the first baseline run's
    summary lines; no tracebacks are saved for them.
  - `test_ingest_prodbug_fixes.py`, one of the 14 updated files, is in the excluded set, so neither tree run executed
    it. Only `verify` and `provenance` cover its bytes (review F3).
- Most of the 105 fixed failures are in files this change did not touch (largest: `test_structure_task_anchor_inv230.py`
  19, `test_settle_additive_rc45.py` 10, `test_enrichment_decisions_cleanup_inv216.py` 10). The likely cause is the
  services conftest dunder fix in `d68f3aa18`: its stub no longer answers dunder lookups, which had replaced torch
  for every later test in the process. This is inferred from the fork's commit message, not traced test by test.
- The remaining 81 failures were all failing before (pre-existing, not part of this unit).
