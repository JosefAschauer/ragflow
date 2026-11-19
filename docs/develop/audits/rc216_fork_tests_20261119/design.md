# RC-216 design: the fork tests of code already at `488e7379c` move into the vendor

Register RC-216 (lab vendor coverage). Branch `lab/rc216-fork-tests`, worktree `/home/jo/rf/ragflow_go-rc216`.
Enumeration: `enumeration.txt` (this folder) and `../rc134_136_pins_20261119/stale_test_enumeration.txt`.

## Hard facts

- The vendor sits at base `22bb64331`. 42 entries sit ahead of it (`PER_FILE_COMMITS`): 40 at `488e7379c`
  (RC-144, RC-214, RC-134/136), and 2 at `20f1a44f6` (RC-135, byte-identical at `488e7379c`).
- `vendor_tool.safe_name` admits `.py` under `TEST_ROOTS` (`test/unit_test/{api,rag,deepdoc,common,agent,memory,
  admin,wiring}`) and the names in `EXACT`, which includes `test/unit_test/conftest.py`. `test/unit_test/` itself,
  `test/unit_test/benchmark/`, `test/unit_test/jina_runtime/` and `test/benchmark/` are not admitted.
- Fork `d68f3aa18` (RC-166, invariant 237) installs a two-layer database refusal for the whole unit tree:
  - `test/unit_test/conftest.py` loads `test/unit_test/_db_isolation.py` at import;
  - an autouse fixture fails any test that reached a database, and `pytest_sessionfinish` fails the run on any
    refusal.
  - The same commit ports 19 test files off database reads and fixes a dunder leak in
    `test/unit_test/api/db/services/conftest.py`. It also changes `docker/jina_runtime/server.py` (RC-185), which is
    unrelated to the isolation.
  - `_db_isolation.py` imports only `importlib`, `re`, `sys` and `peewee`.
- Of `d68f3aa18`'s test files, 6 are already in the vendor at `488e7379c`, and 14 (both conftests among them) are
  at the base. The rest are not vendored. No lab-changed file (`LAB_CHANGES`) is among them.
- Who runs the vendored unit tree (the reach of the new guard), from a search for `unit_test` outside
  `vision_sidecar/vendor/`:
  - `vision_sidecar/harness/forktest.sh`, default mode: the config names an unreachable MySQL, so a database read
    already fails today. Under the isolation it is refused explicitly, and a refusal swallowed by application code
    now fails the test too.
  - `forktest.sh --lab-services`: creates a throwaway MySQL database and the fork schema before pytest, outside the
    pytest process (unaffected). Inside pytest the isolation would refuse that MySQL, but the fork's tree runs with
    0 refusals, and the documented need for `--lab-services` is Qdrant and `init_settings`. Predicted: no refusal.
    A refusal there blocks the unit (review F7).
  - `vision_sidecar/test_vendored_inv171.py`: runs pytest over 2 vendored files. Predicted unchanged: 29 passed and
    no refusal (review F4).
  - `spikes/visioncontract/capture/python_oracle_trial.py` loads one test file with runpy, outside pytest, so the
    conftest does not run there (review).
  - No runtime path: the sidecar processes never import the test tree. `vendor_tool verify` only hashes it, and
    the closure check parses it statically.

## Change

### U1: allowlist

- Inputs: none.
- Change: `EXACT` gains `test/unit_test/_db_isolation.py` and `test/unit_test/test_db_isolation_rc166.py`, the pins
  of the isolation. They are named one by one, like `conftest.py`; `test/unit_test/` as a whole stays closed.
- Pins in `test_vendor.py`:
  - positive: both names;
  - negative: `test/unit_test/other.py`, `test/unit_test/benchmark/test_x.py`, `test/unit_test/jina_runtime/test_x.py`.
- Mutation check: drop either name, which must fail a pin; widening to `test/unit_test/*.py` must fail the
  negative pin.
- Failure state: a pin fails, so U2 does not run.

### U2: `vendor_tool update --path` at `488e7379c`, 24 files

- Input: U1.
- Stale base files: the 14 touched only by `d68f3aa18` (`enumeration.txt`, STALE), among them both conftests.
- Added files:
  - `_db_isolation.py` and `test_db_isolation_rc166.py`;
  - 8 inv-231 tests whose every touching fork commit's code is at `488e7379c` and whose imports are all vendored at
    matching bytes (review F2: the import check is the inclusion evidence; the closure check does not see `test.*`
    imports):
    `test_evidence_units_inv231.py`, `test_evidence_unit_stage2_inv231.py`, `test_follow_up_units_inv231.py`,
    `test_grounding_{admission,fragments,packing,waves}_inv231.py` and `test_llm_call_kind_inv231.py`.
  - `test_evidence_unit_stage2_inv231.py` is also touched by `d68f3aa18`; per hunk, that is its isolation fixture,
    not `server.py`.
- `PER_FILE_COMMITS` gains 24 entries at `RC144_COMMIT`. The tool records `dependencies`; nothing is hand-edited.
- Failure state: if the closure check refuses, stop and report. No workaround.

### Left out, each with its reason (recorded in RC-216)

- Code still at the base. These move with that code, in a unit of its own:
  - `c05eedf06` (RC-146/147): `test_linked_files_rc146.py`, `test_delete_datasets.py`,
    `test_file_service_upload_document.py`;
  - `563608d33` (RC-149/156): `test_file_commit_authz_rc149.py`, `test_file_manager_container_rc156.py`;
  - `1904b91e6` (inv-224/232): `test_reset_retry_rc120_inv232.py`, `test_patch_backfill_skip_inv224.py`;
  - `c4ac83413`: `test_section_panel_setting_inv231.py`. Its `chat_api.py` and `vision_rag.py` are at the base.
- `test_grounding_unit_locator_inv231.py` (review F1): line 31 imports `test.benchmark.eu_harness.checks`, which is
  outside the allowlist. It would fail collection.
- Outside the allowlist on purpose:
  - `test/benchmark/eu_harness/` and `test/unit_test/benchmark/` are the fork's paid evaluation harness;
    `test/benchmark/` was ruled out in RC-214 F1.
  - `test/unit_test/jina_runtime/test_dtype_restore_rc185.py` tests `docker/jina_runtime/server.py` at
    `d68f3aa18`. `server.py` stays at the base by L72, because its 3 readers are base entries.

## Verification

- Full vendored unit tree through `forktest.sh` default mode, before and after (558 test files before, 567 after):
  - `forktest.sh` aborts on any collection error (review F6), so files that fail collection or collect nothing are
    excluded and listed (`collect_errors_before.txt`: 15; at least 10 are `KeyError: 'hosts'` from the doc-store pool at
    `api/apps/__init__.py` import (RC-142's shape), 2 are `FileNotFoundError`; `collect_zero_before.txt`: 1). The excluded set is
    found by repeating the run, because the first importer of `api.apps` takes the error.
  - Before: 542 files, 182 failed, 7869 passed, 29 skipped, 5 errors (`forktest_tree_before.txt`).
  - After: the same exclusions plus any new collection error, each explained. The 9 new runnable files are added.
  - `forktest_tree_before.txt`, `forktest_tree_after.txt`;
  - the diff of failing node ids is the result. Every new failure needs a cause, and so does every new RC-166
    refusal.
- `forktest.sh --lab-services` on the RC-214 config set and the RC-135 set (`test_structure_rows_excluded_inv229.py`,
  `test_cross_modal_rerank.py`, `test_llm_setting_penalties_round3.py`, `test_sse_producer_liveness.py`), before and
  after.
  - Expected: a test that needed the throwaway MySQL is now refused, as in the fork.
  - If that leaves the MySQL half of `--lab-services` without a user, record a harness follow-up. It is not part
    of this unit.
- `test_vendored_inv171` in the lab image, `test_vendor` in the lab image, host pytest
  (`test_canonical.py test_vendor.py`), pyright, `verify` and `provenance`.
- Deploy: the manifest changes, so the same routine as RC-214 and RC-134 applies:
  - preflight;
  - merge, then recreate api, ingestor and admin together;
  - `verify` and the manifest digest in all 3 containers;
  - retrieval smoke 3/3 and the log scan.
- Pin (review F5): `conftest.py` and `_db_isolation.py` sit at the same commit (the conftest loads it by path).
- Docs in the same commit: rebase prompt L74, register RC-216 status, ledger and the handover.
