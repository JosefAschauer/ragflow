# Review — Gate Q1-e3 step 1 (working tree on HEAD 107637749, 2026-10-13)

Reviewer: codex gpt-6.1-sol (profile: default)

Every Codex finding was re-verified against the code; findings added by the in-model pass are marked [in-model].

Scope: `git diff` of vision_sidecar/harness/{q1e_driver,q1e_lab_window,q1e_prod_retrieval,q1e2_mutation_check,q1e2b_mutation_check}.py,
vision_sidecar/test_q1e_{driver,prod,window}.py, vision_sidecar/README.md, docs/develop/go_lab_rebase_prompt.md; untracked
q1e_data_gates.py, q1e3_mutation_check.py, test_q1e3.py, q1e3_implementation_report.md, evidence q1e3/ (spot-checked).
Contract: q1e3_plan.md -> v2 -> v2.1 -> v2.2 and review_q1e3_plan*.md. Host suites re-run here: OK; tree unchanged after Codex.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | vision_sidecar/harness/q1e_data_gates.py:7-11, 40, 161, 199-219, 462-466 | The universe "reachable" rule (every fork filter carries `must_not available_int<1`) is false for the S24 relation search (`search.py:663-674`: knowledge_graph_kwd=relation, visual_graph_kwd=vg1, important_kwd=visually_similar, from/to_entity_kwd, kb_ids; no available_int clause). S24 reads exactly the 314,126 TCM graph rows (all available_int 0) the rule calls unreachable. This also departs from the contract: v2.1 N5 and v2 major 6 define the set by doc_id alone (absent, empty or foreign), the *literal* set, and the narrowing to "reachable" is a step-0 decision (`step0.json summary.universe.decision`, report deviation 1 / open question 1) that no plan amendment has ratified. The report's premise (q1e3_implementation_report.md:84, "every retrieval filter … carries must_not available_int < 1") is false and must be corrected. | See detail 1. | VERIFIED |
| 2 | High | vision_sidecar/harness/q1e_driver.py:3244-3303 (authoritative_blocks 609-624) | `compare` evaluates only the cases that belong to a block; cases of `cases.json` with no block get no row at all, so gate summaries show 0 unexercised. | Emit an `unexercised` row (reason "no block") for every case without a block, put `coverage: {cases, compared, missing}` in summary.json, and make the full-matrix verdict require `missing == []` (smoke compare passes `--blocks` explicitly and is labelled partial). | VERIFIED |
| 3 | High | vision_sidecar/harness/q1e_data_gates.py:428-447; q1e_driver.py:1135-1149 | Plan gap, not an implementation defect: the code follows v2.2 R2 as written ("before against after each phase, per side, with no manifest target"), but R2 is insufficient and needs amending. Each phase boundary is checked only against its own `before`. The production side is anchored to the manifest, but the lab side (documents, counters, universe) and both universes have no fixed reference. A change in the gap between phases (P1 -> P2, between windows, between derive-lf and P4) passes if it is stable during the next phase. | Pass a fixed reference into `phase_snapshot`: the data-gates record (universe counts both sides, lab documents/counters as recounted) and the previous phase's `after`. Compare every `before` against that reference, and every `after` against its `before`. | VERIFIED |
| 4 | Medium | vision_sidecar/harness/q1e_data_gates.py:378-401, 451-466 | `lab_recount` iterates whatever rows the lab returned, so it passes when datasets or documents are missing: an empty `knowledgebase`/`document` answer gives `stop=[]`. `lab_snapshot` never checks the document set against the manifest selection. | Require the lab's document ids per kb and its kb ids to equal the manifest selection (and `kb_id` ownership) before recounting. Also compare lab `chunk_num`/`progress` against `snapshot_after.documents`, which R2's "the fields it holds" allows. | VERIFIED |
| 5 | Medium | vision_sidecar/harness/q1e_driver.py:1135-1149; q1e_data_gates.py:443 | `snapshotted` has no try/finally. A `DriverAbort` or other exception in `body()` (harness start-up, `prepare_prod`, a docker helper) skips the `after` snapshot. `phase_snapshot` catches only GateFailure/OSError/ValueError/KeyError/DriverAbort, so a `subprocess.TimeoutExpired` from `lab_sql`/`lab_qdrant`/`ro_exec` escapes after the phase ran, and `result.p1.json` is never written although L/M were. | Wrap `body()` in try/finally that always takes the `after` snapshot and records the original error. Catch `subprocess.SubprocessError` (or `Exception`) in `phase_snapshot` and turn it into a problem. | VERIFIED |
| 6 | Medium | vision_sidecar/harness/q1e_driver.py:3041-3044 | `fq16_row` returns `unexercised` when X is empty, before it looks at `lf_gate`. A failed P4 F gate on such a case therefore never reaches the F-Q-16 row, which contradicts the v2.2 table ("failed: … or the P4 LF gate failed"). The P4 gate rows themselves still fail, so the gate result is not hidden, but the deviation row is wrong. | Check `lf_gate` before the empty-X branch, or record `unexercised` with `lf_gate_failed`. Add a test and a mutant for empty X with a failed P4. | VERIFIED |
| 7 | Medium | vision_sidecar/harness/q1e_driver.py:3871 (cmd_blocks `os.path.abspath`), 578, 637; evidence q1e3/blocks.json `runs.*.rundir` | The block index stores an absolute `rundir` (`/home/jo/rf/ragflow_go/docs/...`), while stores resolve under the running checkout's `REPO/.runtime`. Run from another checkout or worktree (this review was launched from the `.runtime/q1e/q1e3` worktree), compare/acceptance/P3/derive-lf read phase evidence and `data_gates.json` from the original checkout but stores from their own, and mix the two silently. | Persist `rundir` relative to REPO; resolve and containment-check it in `block_of`; rewrite the committed blocks.json. | VERIFIED |
| 8 | Medium | vision_sidecar/harness/q1e3_mutation_check.py:25-306; q1e2_mutation_check.py:150-156 | Mutants that v2.1 requires are missing: "a mismatched runtime_model_name" (mirrored_extras / MODEL_EXTRA_KEYS) and "a pre-existing default instance" (the `lab_vllm_instances` guard, q1e_lab_window.py:698-701). There are none for `resolve_prod_rerank`'s landing check either. The tests exist (test_q1e_window.py:491-575) but nothing proves they pin the code. S1/S2 are only killable because the test adds an artificial `LF` kind: with the real STORE_KINDS no kind is a prefix of another, so neither the alias branch (q1e_driver.py:536) nor the length ordering (521) can change any real name. | Add mutants W-a (drop `runtime_model_name` from MODEL_EXTRA_KEYS), W-b (`existing = []`), W-c (landing check `if False`), W-d (fallback with 2 active). Keep S1/S2 but record them as structural guards, or replace them with a test that asserts STORE_KINDS is prefix-free. | VERIFIED (S1/S2: test_q1e3.py:129-132 injects `STORE_KINDS + ("LF",)`) |
| 9 | Medium | vision_sidecar/harness/q1e_driver.py:3686-3692, 3770-3775; evidence q1e3/criteria.json | [in-model] There is no defined amendment route. CRITERIA is a code constant, `criteria` refuses an existing file, and `compare --criteria` records the sha256 of whatever file it is given. Nothing checks that this file was registered before the run's first phase, and nothing links an amended file to the original. The gate rulings that actually decide outcomes live in code (`rulings`, gate_bc), not in the criteria file. An operator ruling on gate (b) exact-score ties therefore needs a code change, and compare cannot show which registered criteria it applied. | Add `criteria --amends <path> --ruling <ref>`, which writes `criteria_<n>.json` = {amends: sha256(prev), ruling, registered, changed keys}. compare takes the chain, verifies each `amends` hash and `registered` <= the block's first phase start (or carries an operator ruling id), and records all hashes. Gate code reads the tie rule from the criteria doc. | VERIFIED |
| 10 | Low | vision_sidecar/harness/q1e_driver.py:2182-2207, 2217, 3066 | [in-model] F records `derived_from` but nothing checks it. After `blocks relabel --phase p1`, P4 production replays an F derived from the old L while the lab replays the new L, and compare computes X from the new L. | In cmd_p4 and compare, require `F.derived_from == block_store(block, "L")`. | VERIFIED |
| 11 | Low | vision_sidecar/harness/q1e_driver.py:2985-2990, q1e3_mutation_check.py:170-173 | [in-model] `split_at_s25` (last S25, inclusive) has no boundary mutant: only Q5 (no split at all) exists. `entries[:last]` (S25 itself ungated) or first-S25 would survive. | Add mutants for `[:last]` and for `min` in place of `max`, with a test that differs in the S25 request body. | VERIFIED |
| 12 | Low | vision_sidecar/test_q1e_prod.py:240-244, 211-230, 714-716; vision_sidecar/test_q1e_window.py:923-926 | [in-model] Superseded fixtures remain. The rerank rewrite test uses the legacy row-98 shape (`"id": 98`, `jinaai/jina-reranker-m0___VLLM`); the provider-instance config has no `id` and the bare model name. `test_the_in_tree_statements_pass…` feeds a Psychology-only `JSON_LENGTH(kb_ids) = 1` dialog query that no code emits anymore (prod_dialogs uses `DIALOG_COLUMNS … WHERE id IN`). AGENTS.md: remove dead tests and obsolete fixtures. | Use the fork_rerank shape (no id, `jinaai/jina-reranker-m0`) in the rewrite test; drop the stale dialog statement (the `id IN` statement already covers the real one). | VERIFIED |
| 13 | Low | vision_sidecar/harness/q1e_lab_window.py:698-701 vs 786-812 | [in-model] The `default` guard runs only in `preconditions`; `db_change` inserts later without re-checking. | Re-read `lab_vllm_instances` immediately before the inserts in `s_db_change`. | VERIFIED |
| 14 | Low | vision_sidecar/harness/q1e_driver.py:637-639 | [in-model] `index_add_block` uses `setdefault` for the run entry, so a second block of the same run with a different `--proof-label` is accepted silently and keeps the first label. | Refuse a differing `proof_label` for an existing run. | VERIFIED |

### Detail 1 — universe rule vs S24 graph rows (focus 3)
Evidence: `step0.json` `universe.*.graph_row_sample` shows relation rows with `available_int: 0`; data_gates.json gives TCM text literal
314,126 (lab) / 314,130 (prod), reachable 0/0; music text literal 0 (lab) / 38,753 (prod: 24,014 visual-graph + 14,739 GraphRAG),
reachable 0/0; `tcm_visual_graph_relations.txt` shows S24 issued in P1/P2.

Consequences:
- P3's `has_id` is unaffected. extract_stages promotes only `/points/query` bodies, which carry the available_int clause, so leaving
  the graph rows out of `has_id` is correct for (b)/(c).
- The data gate does not compare the S24 population on either side:
  - The lab side has no graph-row check at all: `lab_snapshot` has no `visual_graph_sources`, and `before_after` compares only the
    always-zero `reachable` count.
  - The production digest (`source_digest`, `visual_graph_filter`) covers only `(id, source_id)`. The fields S24 filters and returns
    (`from_entity_kwd`, `to_entity_kwd`, `important_kwd`, `weight_int`, `visual_graph_kwd`) are not covered.
  - A lab/prod divergence in relation rows reaches P2 only as a gate (a) S25 request difference (wrongly attributed) or not at all
    when it does not change the S25 ids. The F-Q-16 X set is then computed on an unverified base.
- The "reachable universe unchanged" criterion (criteria.json `data_gates`) holds by construction (0 == 0), so it is vacuous.
- music: 24,014 production-only visual-graph rows. music's own `visual_graph_enabled` is false, so its single-dataset cases never issue
  S24. The all3 block (dataset_ids Psychology, TCM, music) takes `parser_configs[0]` (search.py:435-443) of the vision-enabled kbs in
  `KnowledgebaseService.get_by_ids` order (common_service.py:322-333, `WHERE id IN` with no ORDER BY). InnoDB's primary-key order
  would put Psychology (`119fa…`, visual graph off) first, so production probably issues no S24 on all3. The order is still not
  guaranteed, and the Go lab's choice was not checked. If either side picks TCM's config (neighbor_k 2), S24 runs over kb_ids incl.
  music and production can return music relations the lab lacks. SUSPECTED (low likelihood).

What the data gate should assert instead, per side and per visual-graph-reachable kb (TCM; music too if any all3 case can select a
visual-graph-enabled config):
- the count of `knowledge_graph_kwd=relation AND visual_graph_kwd=vg1 AND important_kwd=visually_similar AND kb_id=<kb>` equal on both
  sides and against the manifest;
- a digest over `(id, from_entity_kwd, to_entity_kwd, important_kwd, weight_int, source_id)` of those rows equal on both sides (the
  65 s TCM scroll cost is already accepted);
- the lab side's `visual_graph_sources` digest equal to the manifest's;
- the literal out-of-universe counts, split as graph and plain, in the before/after comparison (both sides), not only `reachable`;
- the docstring/`universe_rule` reworded: "reachable by the chunk-retrieval filters (available_int clause); S24 reads graph rows and
  is covered by the graph-row gate".

## Verified clean
- `derive_filtered` (q1e_driver.py:2124-2172) matches gateway.go:355-371 (filters only 200 `_vision/points` answers; a non-string
  doc_id refuses, i.e. the whole case fails) and checkPoints shapes.go:843-849 (kb_id string and delegated). Non-200, S17
  (`/collections/<text>/points`), scrolls and non-document_ids cases are copied as `dict(e)`, unchanged. F is valid only for a
  refusal-free P1 case.
- `split_at_s25`: no S25 on either side leaves everything gated. An S25 on one side only fails gate (a) (closed, not vacuous). Fork
  search is serial (no gather), so sequence order is deterministic.
- P4 production replays F (p4_modes 1804); preflight requires F to exist before P4. The Pstartup fallback follows the P relabel.
- Store names: STORE_KINDS is prefix-free, so `<kind><LABEL>.<run>` cannot alias. `F` cannot equal an L+label name.
- `resolve_prod_rerank` reproduces `resolve_model_id` / `_resolve_instance_for_model` (tenant_model_service.py:492-512, 678-703),
  including the single-active `default` fallback (recorded). `mirrored_extras`/`served_rerank` match buildConfig
  (route/models.go:149-190) for max_tokens/runtime_model_name/profile. l1_db undo covers the inserts and the reused provider's
  before-row.
- has_id (add_has_id/case_stages) is appended before keying, never replaces must_not, and recurses into nested prefetch. Empty
  in practice.
- Docs in scope: the README.md and go_lab_rebase_prompt.md diffs describe the window's new rows, the guard, the landing check and
  `test_q1e3`/`q1e3_mutation_check` consistently with the code. q1e3_implementation_report.md reports the mutation counts
  (65/148/71) and flags the universe narrowing as deviation 1. Its line 84 premise is wrong (finding 1).
- Evidence secrets: spot-checked env_mirror.json, harness_conf_record.json, d_before.json, secret_scan.json: names only, no values.

## Tests touched
test_q1e_driver.py, test_q1e_prod.py, test_q1e_window.py (modified); test_q1e3.py (new). Host run here:
`python3 -B -m unittest test_q1e_servers test_q1e_driver test_q1e_window test_q1e_prod test_q1e3` -> OK. Mutation runners not re-run.

## Observation (not a code defect)
Smoke TCM document_ids S24 returned 0 relations in P1 and P2, so X was empty and F-Q-16 was unexercised. With the
chunk-count subset rule, the full matrix may leave F-Q-16 unexercised too, and the F path then has no live proof. Consider recording
per subset whether S24/S25 yields neighbours (from P1) before freezing the matrix.

## Verdict
REWORK. Findings 1-3 must be fixed before the full matrix: they are the data-gate and coverage soundness gaps. 4-9 are
fix-with-rework; 10-14 are minor.
