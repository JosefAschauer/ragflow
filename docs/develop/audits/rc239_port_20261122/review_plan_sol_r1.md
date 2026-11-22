# RC-239 lab port plan: review r1 (2026-11-22)

Scope: `plan.md` in this directory (read-only plan review). Tier regular (gpt-6.2-sol).
Reviewer: codex gpt-6.2-sol (profile: default; Codex app 0.171.0, exit 0, tree untouched except an untracked .serena/ tool dir), each finding re-verified in-model; F1-F8 in-model, C3/C4/C5 Codex-only additions.

## Impact checked (in-model)

- `DatasetChunkMethodBlock` (codegraph callers): `planForkDatasetConfig` fork_routes.go:778, `goldenRunners` golden_test.go:505.
- `visionParserConfigKeys` (codegraph: 0 callers, a variable; literal grep for reads): dataset.go:196 (VisionKeysChanged), :421 (block), :451 (visionSettingsWanted), apply_dataset.go:53/:59 (ApplyKB), golden_test.go:509. Plan leaves it unchanged: correct.
- Readers of the block output (`work["parser_config"]` -> `next`, fork_routes.go:548-575): `verifyForkVisionSelection`, `PlanVisionStoreSteps`, `decideForkVision`/`VisionKeysChanged` (vision keys only, unchanged), `VisualGraphKeysChanged` fork_routes.go:570 (codegraph callers: that site + visual_graph_keys_test.go) -> `dao.MarkVisualGraphDue`. The last one changes behaviour (finding F2).
- Consumers of the vendored file bytes: manifest + test_vendor.py LAB_CHANGES; gen_fork_settings_golden.py header sources (:2034); gen_embedding_check_golden.py + test_fork_embedding_check.py:86-87 (`source_sha256` == whole-file sha) (finding F1).

- Serena find_referencing_symbols: not run (neither in-model nor by Codex). Gap closed by a repo-wide literal grep for `DatasetChunkMethodBlock` (*.go): only dataset.go (def + comment :19), fork_routes.go:778, golden_test.go:505; no method-value use.
- Closure check of the U1 `update` (Q1 order): the new prod test reads `METHOD_INDEPENDENT_FORK_KEYS` as an attribute of `_load_dataset_api_service_module(...)`'s result, not of an imported module name, so rule r4 should not flag it before the hand edit. SUSPECTED (not executed).

## Findings (in-model, verified)

F1 UNIT U2/Verification, VERDICT FAIL (High), REASON: embedding_check_golden.json pins the whole-file sha256 of the vendored dataset_api_service.py; the plan neither regenerates it nor runs its test, so test_fork_embedding_check.py goes red. EVIDENCE: vision_sidecar/test_fork_embedding_check.py:86-87; vision_sidecar/testdata/embedding_check_golden.json:1047 (`829d7620…` = current file sha); harness/gen_embedding_check_golden.py:8. SCOPE: U2 regenerates embedding_check_golden.json (lab runtime or numpy host, `-B`), diff limited to source_sha256; run test_fork_embedding_check.py where numpy is available (lab runtime, as the sidecar suite does; F4), 6/6 as in go_migration_execution.md:1619-1623 (the same stale-hash failure followed the RC-119 edit).

F2 UNIT U3, VERDICT FAIL (Medium), REASON: VisualGraphKeysChanged (fork_routes.go:570) compares stored vs next; today a switch on a VG-configured dataset drops the visual_graph_* keys and marks the VG due; after the port it carries them and writes no marker. Plausibly correct (VG inputs unchanged; prod's dataset_api_service.py has no VG-due marker: grep for MarkVisualGraphDue/visual_graph_due/mark_due returns nothing) but the plan neither names this reader nor pins the new outcome. EVIDENCE: internal/service/dataset/fork_routes.go:565-574; internal/forksettings/dataset.go:231-243. SCOPE: plan states the decision; extend TestUpdateForkDatasetChunkMethodSwitch (fork_routes_test.go:357) with a stored non-vision A key (symbol_domain, visual_graph_enabled false/true) asserting it is carried and no VG-due marker is written; update its doc comment (it says only vision keys are carried).

F3 UNIT Verification, VERDICT FAIL (Medium), REASON: "forktest.sh, the RC-233 file list plus nothing new" does not contain test_dataset_api_service.py, so the four new RC-239 pins would not run; the list must be this update's `tests_required`. EVIDENCE: docs/develop/audits/rc233_vendor_20261122/{tests_required.txt,tests_run_after.txt} hold no test_dataset_api_service entry; README.md:55 (lists = tests_required minus collection failures); plan.md:70-71. SCOPE: plan's verification row; record the update report's tests_required.

F4 UNIT Verification, VERDICT FAIL (Medium), REASON: the RC-233 record also ran the lab-runtime sidecar suite (41 modules), which includes the golden generator tests; the plan drops it, and test_fork_embedding_check.py's generator test needs numpy (lab runtime). EVIDENCE: rc233_vendor_20261122/README.md:50; test_fork_embedding_check.py:106-109. SCOPE: add the sidecar suite run (worktree runner) with RC-230/233 baseline compare.

F5 UNIT U2, VERDICT CHANGE (Medium, merged with C3), REASON: the golden diff whitelist omits header.sources["api/apps/services/dataset_api_service.py"], which is the manifest sha and must move; the failure state as written trips on a correct regeneration. EVIDENCE: harness/gen_fork_settings_golden.py:2034; test_fork_settings_golden.py:76-84. SCOPE: plan.md:54-56 wording.

F6 WITHDRAWN on verification: prod's pin spreads `extra` into the request (`{"parser_id": "book", **extra}`, extra in `[{}, {"parser_config": None}]`), so its two shapes are absent and null, which plan cells 1 and 2 seed. A raw `{}` never reaches the Go block through the validator (`normalize_empty_parser_config`, vendor validation_utils.py:910-912); an optional block-level `{}` cell is cheap but not required.

F7 UNIT U3, VERDICT CHANGE (Low), REASON: mutants (a)/(b) leave untested a value filter (carry only truthy values: kills the stored `false`/null shapes) and a shared-reference carry (no deepCopy). The first is killed by cell 1 and should be listed; aliasing is not observable through the golden and needs no cell. EVIDENCE: plan.md:61-62; dataset.go:420-423. SCOPE: add mutant (c) truthy filter.

F8 UNIT U1, VERDICT CHANGE (Low), REASON: `lab_change.plan` is a single string; setting it to this plan drops the RC-119 design pointer (rc119_parent_child_design.md), and the reason must keep RC-119's text, not only RC-239's. Also order matters: `update` runs `verify` first (vendor_tool.py:950), so the test-file update must precede the hand edit of dataset_api_service.py. EVIDENCE: manifest.json files[dataset_api_service.py].lab_change; vendor_tool.py:950, :1073-1094. SCOPE: U1 wording (reason names both RCs and the RC-119 design path).

Q1 answer: VERIFIED sound. test_vendor.py:323-332 requires every lab change at `commit == BASE_COMMIT` with its original fork_sha256; record_lab_changes keeps the original fork digest (:1086). Re-basing onto 540a3fffb needs --retire-lab-change (drops RC-119) and drags c05eedf06's release_document_file call. The chosen route breaks no invariant.

## Codex (gpt-6.2-sol) additions, verified

C3 UNIT U2, VERDICT FAIL (Medium), REASON: beyond F5, the header `extracted[*].lines` of every dataset_api_service.py piece below the new constant shifts (+36 lines; Codex counted 15 ranges), and Codex's in-memory regeneration changed nine existing kb_shapes switch outputs; the plan already permits listed changed cells holding an A key (plan.md:54-55); the gap is the source digest and the `lines` ranges. Codex's nine changed existing cells sit uneasily with plan.md:48 ('no current cell seeds an A key'); SUSPECTED, the implementer lists them. EVIDENCE: harness/gen_fork_settings_golden.py:140-142 (record stores lines); testdata/fork_settings_golden.json:285-289 (`_DATASET_EXT_FIELDS` lines 305). SCOPE: plan.md:54-56. (Nine-cell count SUSPECTED: Codex simulation, not rerun here.)

C4 UNIT U2/U3, VERDICT CHANGE (Low), REASON: `vision_patch_snap` is the one RC-239 key no existing or planned cell presents to the branch; seed it (true) so a per-key skip in the block is caught, not only a set deletion. EVIDENCE: grep finds no `vision_patch_snap` in harness/gen_fork_settings_golden.py or the golden; plan.md:49-51. SCOPE: cell 1. Better: seed all 25 keys in cell 1 (one cell per key class is cheap).

C5 UNIT Verification/Deploy, VERDICT CHANGE (Medium; merges with F2/F6), REASON: the validator turns HTTP `{}`/null into present `parser_config: null` and leaves an omitted field absent; the block-level golden does not exercise that, and the live GET cannot observe the VG-due marker. The unit route test (fork_routes_test.go) feeds a fake validator (`updateAnswer`), so the {}->null normalisation is pinnable only in the integration tier with the real validator (fork_routes_integration_test.go); the unit route pin covers absent/null as the validator dumps them, the persisted profile, and the VG marker before/after the switch (no marker on a carry-only switch; an explicit build-relevant VG change still marks). EVIDENCE: vendor api/utils/validation_utils.py:910-912 (verified: {} -> None); dataset.go:312-315 (PlanVisionGuard acts only on a map parser_config); fork_routes.go:570; internal/dao/visual_graph_ledger.go:164-176. SCOPE: fork_routes_test.go route pin and the live check (plan.md:80-82).

## Q answers

- Q1: route correct (see above); no manifest or test_vendor invariant broken, provided the update precedes the hand edit and the record keeps RC-119's reason and design pointer (F8).
- Q2: cells cover present/None/false/nested/reset/no-defaults/null; missing: `vision_patch_snap` (C4); request `{}` is unreachable through the validator (F6 withdrawn); stored-config-None already exists.
- Q3: mutants (a)/(b) not sufficient alone: add the truthy-filter mutant (F7) and a per-key skip (C4). One other Go reader changes outcome: VisualGraphKeysChanged at fork_routes.go:570 no longer marks the VG due on a switch (F2); VisionKeysChanged, PlanVisionStoreSteps, verifyForkVisionSelection, ApplyKB and propagation are vision-key only and unaffected.
- Q4: embedding golden (F1), forktest list (F3; forktest.sh:139 collects exactly the given files, so the pin file must be named), sidecar suite (F4), golden diff whitelist (F5/C3), VG marker in the live check (C5).

## Verdict

APPROVE WITH CHANGES (F1 High; F2, F3, F4, F5/C3, C5 Medium; F7, F8, C4 Low; F6 withdrawn). No change to the route choice.
