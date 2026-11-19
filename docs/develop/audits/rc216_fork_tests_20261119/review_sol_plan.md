# RC-216 plan review (TIER regular)

Reviewer: codex gpt-6.1-sol (profile: default), exit 0, plus an independent in-model pass. Codex raised F1 and F8; F1 matches the in-model finding. Every finding below was checked against the code. Codex left no tracked change, but its Serena call created an untracked `.serena/` in the worktree root (delete it or leave it ignored).

## Impact checked

- `vendor_tool.safe_name` / `EXACT` / `TEST_ROOTS` (vision_sidecar/vendor_tool.py:17-54): readers are `commit_tree`, `regular`, `plan_update` (path refusal), and pins `test_path_allowlist` / `test_test_data_allowlist` (test_vendor.py:336-362). CodeGraph `callers safe_name`: regular (vendor_tool.py:58), commit_tree (:110), plan_update (:966), test_test_data_allowlist (test_vendor.py:356,361), test_path_allowlist (:340,344,347). `callers plan_update`: update (:1058). `callers closure`: plan_update (:1016,1023), test_real_tree_closure_residue_is_exactly_the_recorded_one (test_vendor.py:267). No other reader.
- `plan_update` closure (vendor_tool.py:940-1053, `Closure.is_local` 607 uses `TOP = ROOTS | {"scripts"}` at 329): `test.*` imports are classified external, never checked.
- Dry run of `plan_update` on the 25 paths at 488e7379c, in memory, EXACT widened in-process (no vendor or manifest write; `git status` clean after): accepted; new 11, updated 14; closure introduced [] / resolved []; `dependencies.dynamic_import_files` gains `test/unit_test/_db_isolation.py`; tests_required 22.
- Direct static imports (and dotted string patch targets) of all 25 files at 488 vs manifest sha256 (scratch script): see F1/F2.
- Runners of the vendored unit tree: grep for `unit_test` / `vendor/test` outside vendor: `harness/forktest.sh`, `test_vendored_inv171.py`, `spikes/visioncontract/capture/python_oracle_trial.py` (runpy of `test_task_executor.py`, no pytest, no conftest), `run_tests.py` (repo-root `test/unit_test`, not the vendor), Go test comments, docs. `lab_imports.py` puts VENDOR on sys.path but imports no test module.
- Lab runtime has what `install()` imports unguarded or checks by attribute: `/home/jo/rf/ragflow_go/.runtime/vision/site-packages` carries pymysql 1.1.2, peewee 3.19.0, psycopg2 2.9.11 (`_connect` imported in `psycopg2/__init__.py:60`), mysql-connector 9.3.0 (`Connect = connect`, `mysql/connector/__init__.py:75`). So `install()` neither ImportErrors nor hits its `RuntimeError(... is gone)` branch.
- Monkeypatch targets of the 14 stale hunks exist in the vendored code (DocumentService.removal_failure_reason/reset_chunk_counts/get_by_ids/credit_task_chunks/increment_chunk_num, vision_pipeline.detect_symbol_domains, post_processor.DocMetadataService, task_handler.get_model_config_by_id, dataset_language._LANGUAGES, wiki_incremental._wiki_refine_page/_wiki_update_doc_page_source, file_commit_service module).

## Findings

### F1 — High — U2 file list (design.md:54-56)
- UNIT: U2 inclusion rule
- VERDICT: FAIL
- REASON: `test_grounding_unit_locator_inv231.py` at 488e7379c imports `from test.benchmark.eu_harness import checks` at module top (line 31). `test/benchmark/` is not allowlisted (RC-214 F1) and not vendored, and the closure check does not see it because `test` is not in `TOP`, so U2's "closure refuses -> stop" safety net does not fire. The file fails collection with ModuleNotFoundError.
- Failure scenario: the "after" full-tree run passes all 583 names to one `forktest.sh` call; its `--collect-only` step exits non-zero -> "collection failed", exit 4, before any test runs. No node-id diff is produced, and every later forktest that names this file fails the same way.
- EVIDENCE: `git -C ragflow_p1 show 488e7379c:test/unit_test/api/db/services/test_grounding_unit_locator_inv231.py` line 31; enumeration.txt:67-69 shows `not-at-488: -` (the rule skips non-allowlisted files); vendor_tool.py:329,607; forktest.sh collect step (`|| { ...; echo "collection failed"; exit 4; }`); dry-run `plan_update` accepted with introduced [].
- SCOPE: design.md U2 list (24 files, `PER_FILE_COMMITS` +24) and "Left out" (add unit_locator: imports the paid harness outside the allowlist). Optional: extend the enumeration rule to every static `test.*` import, not only touching commits.
- Status: import VERIFIED; the collection failure is inferred (nothing was run).
- Knock-on numbers in design.md to change: 25 -> 24 files (:48, :59), "9 inv-231 tests" -> 8 (:54), "583 files after" -> 567 (:79, see F8).

### F2 — Low — inclusion rule wording (design.md:54)
- UNIT: U2 rule statement
- VERDICT: NOTE
- REASON: "every touching fork commit's code is at 488" is not what makes a test runnable; its imports are. For the other 8 inv-231 tests every direct dependency is at the 488 blob (checked), except `test_grounding_admission_inv231.py`, which imports `rag/utils/vision_rag.py` (base) — only `VISION_REGION_CHUNK_ID_FIELD`, present at base (vendor vision_rag.py:42); c4ac83413's 26 added lines (section panel) are not used. Also `test_evidence_units`/`test_follow_up_units` load `test_section_span_evidence.py` by file path and `test_evidence_unit_stage2` imports `test_dialog_service_final_answer`/`test_grounding_route_inv231` via sys.path: all three vendored at 488 with matching sha256. These path loads are invisible to the closure.
- EVIDENCE: scratch import check output; manifest sha compare.
- SCOPE: design.md wording; record the import check as the inclusion evidence.
- Status: VERIFIED

### F3 — Low — stale files with base-level dependencies (design.md:51)
- UNIT: U2 stale set
- VERDICT: PASS with note
- REASON: The 14 stale files change only by d68f3aa18's isolation hunks; their other dependencies at base (document_service, file_commit_service, task_handler, task_executor, document_api_service, file_api_service) were already their base context. Every new patch target exists in the vendored code. No inclusion error; the 3 left-out STALE entries (c05eedf06, 1904b91e6) are correctly excluded. The allowlisted-but-unvendored set at 488 is exactly the 14 ADDED allow=True files of enumeration.txt; no other vendored test file differs from 488 except the 17 STALE and 4 lab-changed ones.
- EVIDENCE: `git diff 22bb64331 488e7379c` over the 14 files; grep of patch targets; commit_tree vs manifest set difference (14 files).
- SCOPE: none.
- Status: VERIFIED

### F4 — Low — guard reach prediction for test_vendored_inv171 (design.md:30)
- UNIT: guard reach
- VERDICT: PASS with note
- REASON: The runner list is complete (forktest default, --lab-services, test_vendored_inv171; the spike oracle runs `test_task_executor.py` via runpy without pytest, so no conftest; run_tests.py targets the repo-root tree). The design gives no predicted effect for test_vendored_inv171: it pins `29 passed` and no `error`, so any refusal in those 2 files (lab vendor code at base, not the fork's 0-refusal state) turns it red. Add the prediction ("unchanged, 29 passed, no refusal") so a change is a finding, not a surprise.
- EVIDENCE: test_vendored_inv171.py EXPECTED_PASSED=29 and summary regex; forktest.sh body.
- SCOPE: design.md Hard facts bullet.
- Status: VERIFIED

### F5 — Low — pins (design.md:41-45)
- UNIT: U1 pins/mutants
- VERDICT: PASS with suggestion
- REASON: The allowlist change is minimal (two EXACT names) and the negative pins catch a `test/unit_test/*.py` widening and benchmark/jina_runtime roots. One gap: conftest.py loads `_db_isolation.py` by file path (spec_from_file_location), invisible to the closure and `dependencies`; nothing ties the two entries together. A later update moving one without the other is caught only at pytest time. Optional pin: if the vendored conftest names `_db_isolation.py`, the manifest carries it at the same commit. Also expect the `dependencies.dynamic_import_files` change (tool-written, unpinned).
- EVIDENCE: fork conftest hunk (RC-166 block); dry-run deps diff.
- SCOPE: test_vendor.py only.
- Status: VERIFIED

### F6 — Medium — before baseline must collect (design.md:78-81)
- UNIT: Verification
- VERDICT: RISK
- REASON: forktest aborts the whole run on any collection error. The method "diff of failing node ids" needs both runs to get past `--collect-only`. forktest_tree_before.txt is empty at review time, so whether the 558-file baseline collects is unknown.
- EVIDENCE: forktest.sh collect step; `forktest_tree_before.txt` 0 bytes.
- SCOPE: verification step: state what happens if a run aborts at collection (fix list, re-run), before reading any diff.
- Status: SUSPECTED (baseline in progress)

### F7 — Medium — `--lab-services` prediction (design.md:28-29, 82-86)
- UNIT: guard reach, `--lab-services`
- VERDICT: RISK
- REASON: The design predicts that "a test that needed the throwaway MySQL is now refused, as in the fork" and treats that as a harness follow-up. The fork's full tree ran with 0 refusals (d68f3aa18 message), so "as in the fork" means no refusal. The documented reason for `--lab-services` in the RC-135/RC-214 runs is `api.apps` import -> `settings.init_settings()` -> doc-store (Qdrant) construction (README:310-313; ledger:1392-1396), not SQL in the pytest process. `api/apps/__init__.py` reaches `UserService.query`/`APIToken.query` only inside request handlers (:135, :179-222). So the likely outcome is no change. Under the 488 conftest, though, any refusal (including one at collection) fails the test and `pytest_sessionfinish` fails the run. If one of these already-deployed gate files does issue SQL, the gate turns red. That is a regression of a recorded gate, not a harness follow-up.
- EVIDENCE: forktest.sh (schema creation runs outside pytest; pytest runs after `install()` via conftest); README.md:310-313; go_migration_execution.md:1392-1396; vendor api/apps/__init__.py:135-222.
- SCOPE: design.md:85-86: predict "no refusal expected; any refusal is a finding to root-cause, and a red gate blocks the unit".
- Status: SUSPECTED (not run; the SQL paths of the four RC-135 files and the RC-214 set were not traced test by test).

### F8 — Low — after-tree count (design.md:79)
- UNIT: Verification
- VERDICT: FAIL (number)
- REASON: The 558 files in `tree_before_files.txt` are all `test_*.py`. The 14 updates add no file, and of the 11 additions `_db_isolation.py` is not a test file. The after-tree is 558 + 10 = 568 test files, or 567 with F1 applied, not 583.
- EVIDENCE: `grep -vc '/test_[^/]*\.py$' tree_before_files.txt` = 0; design.md:79.
- SCOPE: design.md:79.
- Status: VERIFIED (Codex finding 2)

## Verdict
SHIP WITH FIXES — drop `test_grounding_unit_locator_inv231.py` from U2 (24 files) and list it under "Left out" (F1); fix the after-tree count to 567 (F8); restate the `--lab-services` prediction (F7); F2-F6 are wording and prediction additions.
