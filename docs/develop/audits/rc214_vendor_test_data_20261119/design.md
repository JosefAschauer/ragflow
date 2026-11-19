# RC-214 design: the vendor tool carries the fork's test data and the scripts its tests read

Register RC-214. Lab only (vendor tooling), not a production defect.

## Hard facts (verified 2026-11-19)

- `vision_sidecar/vendor_tool.py` `safe_name` (L33–48) admits:
  - `.py` under `ROOTS` and `TEST_ROOTS` (`test/unit_test/<root>` and `test/unit_test/wiring`);
  - the fixed `EXACT` set, which includes 9 `scripts/*.py`;
  - prompt `.md`/`.jinja*` under `rag/prompts/` and `.json` under `rag/res/symbol_maps/`.
- Impact (codegraph callers of `safe_name`):
  - `regular` (L52, used by `verify` on every manifest entry at every sidecar start);
  - `commit_tree` (L104), which `plan_update` (`--all` takes every allowlisted blob of the tree) and `provenance` use;
  - `plan_update` (L960, `--path` admission);
  - `test_vendor.py` `test_path_allowlist` (L318–336).
- `verify` hashes every entry and recomputes `dependencies(root, names)` (the static closure over vendored `.py`).
  A `.py` addition changes the recorded `dependencies`, and `plan_update` refuses a new closure violation.
- `committed_blob` refuses mode `100755`. All 7 targets are `100644` in the fork.
- The vendored files are live-mounted into api, ingestor and admin, and the ingestor caches the manifest sha256 per
  process. A manifest change needs api, ingestor and admin recreated, with no task RUNNING
  (memory `vendor-change-needs-recreate`).
- Missing files seen in `audits/rc144_lab_port_20261118/forktest_default_port.txt`. The fork has all seven at
  both commits:

| File | Bytes at `22bb64331` / `488e7379c` | Read by (vendored commit) |
|---|---|---|
| `test/unit_test/api/db/services/inv231_stub_turn_golden.json` | absent / 5868 | `test_dialog_service_final_answer.py` (`488e7379c`) |
| `test/fixtures/term_weight_oov.json` | 629 / same blob | `rag/nlp/test_term_weight_oov.py` (base) |
| `test/fixtures/mineru/bmw_page_chrome_content_list.json` | 832 / same | `deepdoc/parser/test_mineru_parser.py` (base) |
| `scripts/audit_vision_image_refs.py` | 5992 / same | `test_reparse_stops_additive_inv219.py` (base) |
| `scripts/purge_undeclared_metadata.py` | 8844 / same | `rag/svr/test_purge_undeclared_metadata.py`, `test_metadata_write_path.py` (base) |
| `scripts/backfill_text_provenance.py` | 7032 / same | the same two (base) |
| `docker/jina_runtime/server.py` | 19008 / 19762 (differs) | `test_task_service_reuse.py`, `deepdoc/test_text_provenance.py`, `rag/nlp/test_cross_modal_rerank.py` (all base) |

- At `488e7379c`, the only non-`.py` file under `test/unit_test` is the golden, and `test/fixtures/` holds exactly
  the two JSONs above.

## Change

1. `safe_name`. Test data by rule, code by name:
   - Add a rule: `.json` under a `TEST_ROOTS` entry or under `test/fixtures/`. Data is read, not executed, and
     does not enter the import closure.
     - A rule, unlike `EXACT`, carries future fork fixtures without a tool edit.
     - The only `--all` effect today is the 3 JSONs above.
     - Other suffixes (`.pdf`, `.txt`, `.png`) stay out until a test needs one.
   - Add to `EXACT`: the 3 scripts and `docker/jina_runtime/server.py`. These are code that the closure check
     parses, so they are admitted one by one, like the 9 existing scripts. `docker/` stays closed otherwise.
2. Vendor at each consumer's commit. `vendor_tool update --path` runs twice, from a worktree:
   - at `22bb64331` (the base): the 2 fixtures, the 3 scripts and `server.py`. These are the blobs the base tests
     read. `server.py` at `488e7379c` differs, and its three readers sit at the base.
   - at `488e7379c`: the golden, matching its reader.
   - The tool computes and records the manifest's `dependencies`; nothing is hand-edited. If either update refuses
     on a closure violation, stop and report it; no workaround.
3. Pins in `test_vendor.py`:
   - `test_path_allowlist`, positive: the 7 names, `<root>/x.json` for every `TEST_ROOTS` entry (review F3), and
     `test/fixtures/a/b.json`.
   - `test_path_allowlist`, negative: `test/fixtures/a.pdf`, `test/unit_test/rag/a.txt`, `test/x.json` (outside the
     roots), `test/unit_test_x/a.json` (a prefix but not a root), `rag/a.json`, `docker/x.py`,
     `docker/jina_runtime/other.py`, and `docker/jina_runtime/server.py.bak`.
     - Added by review F1: `test/unit_test/a.json`, `test/unit_test/unlisted/a.json`, `test/fixtures_x/a.json` and
       `test/benchmark/eval_floors.json` (a real fork path that `--all` must keep out).
     - Added by review F2: `test/fixtures/secrets/a.json`. The JSON rule runs after the FORBIDDEN check.
   - `PER_FILE_COMMITS`: the golden at `RC144_COMMIT` with its digest. The six base files are plain base entries.
   - Mutation check. Each mutant must fail a pin:
     - drop the JSON rule;
     - drop `test/fixtures/` from it;
     - drop one `EXACT` name;
     - widen the rule to any suffix;
     - (review F1) A: `startswith("test/unit_test/")` instead of the `TEST_ROOTS` entries;
     - (review F1) B: `test/fixtures` without the `/`;
     - (review F2) move the rule above the FORBIDDEN check.
4. Docs, in the same commit:
   - the README "Source and reproducibility" paragraph, which says fixture data outside the allowlist is not copied;
   - a rebase-prompt line under L71 (or L72): the test data rule and the 7 files with their commits;
   - the register RC-214 status;
   - the ledger.

## Verification

- `python3 -B vision_sidecar/vendor_tool.py verify`, host pytest `test_vendor.py`, and pyright (lab config), all in
  the worktree.
- `harness/forktest.sh <worktree>/vision_sidecar` on the 9 reader files, before and after.
  - Expected: the 9 `FileNotFoundError` failures are gone.
  - Any remaining failure in those files is listed with its cause. A failure that needs MySQL is the known
    no-network class.
- The sidecar lab suite (`run_sidecar_wt.sh`), at least `test_vendor` and `test_lab_imports` (if present).
- Deploy:
  - preflight: 0 active `ingestion_task`, 0 running fork `task` rows, the stub idle;
  - merge, then recreate api, ingestor and admin back to back;
  - check that `verify` passes and the fork workers start in api, ingestor and admin (review F4: every canonical
    loader runs `activate` → `verify`);
  - scan the logs for `byte drift|traceback|panic`.
  - The runtime path does not import the new files, so no ingest re-run is needed. The 2026-11-19 ingest check
    stands for the runtime modules.

## Failure states

- Either update refuses (closure, provenance or mode): stop and record the refusal. Neither the allowlist nor the
  manifest is changed by hand.
- A reader still fails for a reason other than the missing file: record it in the register as a separate entry.
  It is not part of this fix.
- The deploy `verify` fails in a container: recreate again. If it still fails, revert the merge and recreate.
