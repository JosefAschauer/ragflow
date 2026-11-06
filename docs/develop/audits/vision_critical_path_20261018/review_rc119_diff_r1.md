# RC-119 diff review r1 (d83b6f873..52afb6ff0, U1 78da919bc, U2 d09f7b2f4, U3 52afb6ff0)

Reviewer: codex gpt-6.1-sol (profile: default), TIER regular, read-only. Every finding below was checked against the code by the
invoking reviewer agent (Claude); the golden case diff, the shas and the mutation logs were checked independently.

## Impact checked

- CodeGraph CLI (index initialized). `DatasetParserConfigBlock` callers: `planForkDatasetConfig`
  (`internal/service/dataset/fork_routes.go:709`) <- `updateForkDatasetPass`; `goldenRunners` (`golden_test.go:494`);
  `runDatasetBlock` (`dataset_test.go:39`, new). `childChunkingEcho` callers: `DatasetParserConfigBlock` only (`dataset.go:267`).
  `pyEqual` is unchanged (`pyvalue.go:93`); `VisualGraphKeysChanged` also uses it and the diff does not touch that use.
- Python: REST update (`dataset_api.py:310`, `validate_and_parse_json_request(..., UpdateDatasetReq, exclude_unset=True)`)
  -> `update_dataset` -> `_merge_parser_config`. With `exclude_unset=True` a GET body's `parent_child` {use_parent_child, children_delimiter}
  survives validation with both keys, so the echo reaches the block as sent (`validation_utils.py:466-470,580-582`).
- Stored side: Go passes the stored fork profile, Python `kb.parser_config or {}`. Neither is mutated before the block.

## Q1 rule parity (design §1/§3): PASS

Go `childChunkingEcho` + off branch (`internal/forksettings/dataset.go:267-303`) and the vendored block
(`vision_sidecar/vendor/api/apps/services/dataset_api_service.py:735-749`) agree on:
- carried keys only (`if k in cfg` / `if v, ok := incoming[k]; ok`); absent stored key = None/nil.
- nested `==`: `pyEqual` recurses over maps (length + per-key) and lists; numbers via `pyNumber`, bool as 0/1, so `1 == 1.0`
  and `True == 1` match Python.
- the echo check runs before the non-object check on both sides (echo true: both skip; echo false with a truthy non-dict
  `parent_child`: Python AttributeError, Go ErrNotObject, as before this change).
- delimiter order request -> stored object -> "\n" with Python `or` truthiness (`truthy`: "", None, 0, [], {} falsy);
  stored non-dict `parent_child` treated as {} (`isinstance` / type assertion).
- off object `{use_parent_child: false, children_delimiter: D}`; Go deep-copies D, so it does not alias the stored map.
No divergence found.

## Q2 golden: PASS

Per-helper case diff (old d83b6f873 vs new): only `update_dataset parser_config block` changes. 11 added (six echo shapes, TCM x pc=stored,
ASTRO x page-off, own delimiter, stored non-object, stored empty delimiter), 0 removed, 16 changed outputs (no input change):
"parent_child off over stored on", "enable_children false without parent_child (the settings page's off)",
"enable_children true without parent_child", "production KB shape 01-12, 14 <- UI defaults save". These are exactly the cases the
design lists. Each changed output is the expected one: pc `{false, D}` instead of `{}` or a surviving `true`, and an untouched `"\n\n"`
for the ec-true echo. Header: only `extracted` (the parent_child block lines 725-744 -> 725-753, sha 0952fea5 -> 9d444f37; three later
blocks shift by 9 lines with unchanged shas) and `sources` (dataset_api_service.py 1ed9258b -> 829d7620) move. `golden_test.go:74`
= 9d444f37...e98f, which matches. Codex regenerated the golden in memory and got a byte-identical file.

## Q3 vendored-change record: PASS

`manifest.json` entry: bytes 241193 and sha 829d7620 match the file on disk; `lab_change.fork_sha256` 1ed9258b = the
d83b6f873 vendor bytes = `ragflow_p1/api/apps/services/dataset_api_service.py` today; keys = `LAB_CHANGE_KEYS`; plan path exists;
register ["RC-119"]. Same shape as the RC-49 records. `test_vendor.py` `LAB_CHANGES` gains the entry with the fork digest; the
lab-image `test_lab_changes_are_exactly_the_recorded_ones` passes (lab_golden.log).

## Q4 pins

Mutations confirmed from the logs: M1 (echo guard removed) fails TestDatasetBlockEchoLeavesChunkingKeys (OFF0, TCM, ASTRO, OFF5),
TestDatasetBlockParentChildEqualToStoredOverTCM, TestGoldenCases and the route pin TestUpdateForkDatasetEchoKeepsTCMOff
(fork_routes_test.go:340). M2 (`{}` restored) fails all six TestDatasetBlockOffStoresAFullParentChild cases and TestGoldenCases.
Design §3 pins 1-6 are all present.

### F1

- UNIT: U3 pins (and, for the Python side, U2 golden cases)
- VERDICT: FAIL (Low)
- REASON: Several bytes-only cells that §2 marks as changed have no assertion of their own: OFF0 x SDK pc = stored and
  OFF5 x SDK pc = stored (proposed untouched; today they gain `ec:false`), TCM x SDK off and ASTRO x SDK off (off object),
  and TCM x page-off with D'="\n" (TestDatasetBlockPageOnAndOffUnchanged checks only `cd`/`ec`, not the resulting `parent_child`).
  The runtime (`cd`) result of each is already correct and goes through the code paths the existing pins cover. So M1 and M2
  are killed, but a narrower mutation is not. Codex built one in memory on the extracted Python block: skip the echo for a
  pc-only body when the stored `enable_children` is absent. It survived every golden case, because the pc-only echo is pinned
  over TCM only.
- EVIDENCE: `internal/forksettings/dataset_test.go:70-76` (pc = stored over TCM only), `:85-111` (off object over ON, ON\n\n,
  ASTRO page-off, request "|", empty delimiter, non-object; no TCM or ASTRO x SDK off), `:118-131` (page-off asserts only cd/ec);
  `vision_sidecar/harness/gen_fork_settings_golden.py` RC-119 block (same coverage). Design §2 table rows OFF0, OFF5, TCM, ASTRO.
- SCOPE: tests only. Extend TestDatasetBlockParentChildEqualToStoredOverTCM to a table over OFF0, OFF5 and TCM (each untouched).
  Add TCM x SDK off and ASTRO x SDK off rows to TestDatasetBlockOffStoresAFullParentChild (both `{false,"\n"}`). Assert `parent_child`
  `{false,"\n"}` for TCM x page-off("\n"). Optionally add the same cells as golden cases, which moves no existing output.
  No production code change.

## Verified clean

- Go/Python rule parity (Q1), golden scope and sha (Q2), manifest/LAB_CHANGES (Q3), M1/M2 kills (Q4).
- The route pin uses a fake validator that echoes the body. The real `UpdateDatasetReq` dump (`exclude_unset=True`) keeps the
  echoed keys, so the pin's input shape is reachable in production.
- Not re-run by this review: the Go tests, the lab-image golden, pyright. Pre-existing `KeyError 'hosts'` failures in
  test_settings_prodbug_fixes.py are out of scope, as the invoker stated.

## Verdict

SHIP WITH FIXES (F1, tests only, Low).
