# U4 design r1 review (sol, regular tier)

2026-12-06. Reviewer: codex gpt-6.2-sol (profile: default, binary 0.174.0, read-only, serena MCP off), every
finding re-verified by the lead reviewer against the trial bytes in `/home/jo/rf/ragflow_go-prc267` at `d14ee68bd`.
Under review: `u4_design.md` r1, excluding §1.4. Codex left the tree untouched (`git status`: only this file is new).

## Impact checked

CodeGraph CLI from the worktree (`codegraph callers` / `impact`).

| Symbol | Callers found | vs design §0 |
|---|---|---|
| `forkTask` (runner.go:1127) | `run` :508 (index task), `canonicalRange` :578 (parse), `checkAdmission` :552 (size estimate), `PrepareEnrich` enrich.go:186; impact 17 | count matches; §0 is right, but D-U4-1/Q1 mis-describe the index caller (F7) |
| `planRequest` (runner.go:1118) | `run` :381, `queueSource` enrichment.go:951, `planInputs` (admission_entries_test.go:92; `supervisor_test.go:300` uses it through `planInputs`), `TestManualPlanThroughTheRealSidecar`; a separate test helper of the same name in visioncanonical/plan_test.go:13 | matches |
| `PlanRequest` | `planRequest`, `planTake` (admission_entry.go:210), `CallPlan`, `validatePlanResult`, `Sidecar.Plan` impl + test fake, `admit_integration_test.go:91` literal (sends 0 after U4: still valid) | matches (134) |
| `VisualGraphScope` / `visualGraphRequest` | `visualGraphRequest` visualgraph.go:296, `validVGRequest`, `TestVisualGraphWireFieldsMatchTheSidecar`; `visualGraphRequest` <- `Runner.VisualGraph` :180,:211 | matches |
| `FrameKB` / `frameKB` | `frameKB`, `FrameKBs` (<- `forkTurn` chat_fork.go:166), `RetrieveFrame`, `AnswerFrame`, `assertFrame`; `frameKB` <- `FrameKBs`, `route.retrieve` route.go:715 | matches |
| `validEnrichRequest` | `CallEnrich`, two tests | matches |
| `queueSource` | `EnrichmentBackfill.Queue` enrichment.go:927 | matches |

Python side (grep for literals, call paths read): every `task_vision_generation` / `get_vision_generation(s)` /
`get_vision_state` / `.vision_generation` / `vision_index_name(..., generation=)` site under `vision_sidecar/vendor`
was mapped to its enclosing function and to a canonical entry point or to "not reached".

## Findings

### F1 — must-fix — §4, §5 (Q8, Q10, Q12): "absent → refused by name" cannot happen with the existing closed-set check
- UNIT: U4 design §4/§5. VERDICT: must-fix.
- REASON: plan `REQUEST_FIELDS`, the vg scope and `KB_FIELDS` are checked by `fields()`, which raises the generic
  `BoundaryError("envelope_fields")` for any missing key before a per-field validator runs. §4 and PLAN §4 U4
  ("absent → refused by name") therefore do not hold as designed; Q8/Q10/Q12 would either fail or be loosened.
- EVIDENCE: `vision_sidecar/canonical.py:64-66`; `canonical_plan.py:58`; `canonical_vg.py:84`; `canonical_query.py:344`.
- SCOPE: the design states the order (an explicit `"vision_generation" not in ...` check before `fields()`), or states
  that absence is `envelope_fields` and records that as a deviation from the PLAN cell; the pins assert the exact code.

### F2 — must-fix — §4, §5, PLAN §4 U4 (Go side): Go has no "absent" refusal, and the `CallEnrich` refusal has no mechanism or pin
- UNIT: U4 design §4/§5 (Go). VERDICT: must-fix.
- REASON: `int32` fields (plan top level, vg scope, `FrameKB`) marshal an unset value as a valid 0, so "absent → refused
  by name (Go …)" is not reachable on the Go side; the actual guard is the decoy pins (Q1/Q6/Q7/Q9), which the design
  never names as the substitute. §4 also says `CallEnrich` refuses a negative value, but `EnrichRequest.Task` is
  `json.RawMessage` and `validEnrichRequest` never decodes it; D-U4-1 specifies no such check and no pin covers it
  (the index request has the same raw task and is not mentioned).
- EVIDENCE: `internal/visioncanonical/enrich.go:45,170-175`; `internal/visioncanonical/index.go:94`; `plan.go:21-31`;
  design §4 line 220-221 vs D-U4-1 and §5.
- SCOPE: design §4/§5 text: either specify the Go check (decode the task's key in `validEnrichRequest`/index, with a
  pin) or drop the `CallEnrich` claim; state that Go-side "absent" is covered by the N≠0 decoy pins, as a recorded
  deviation from the PLAN cell.

### F3 — should-fix — §2 S-ENR, §5 Q4: the stale-GROUP GC site is not in the table and Q4 does not assert write/GC names
- UNIT: U4 design §2/Q4. VERDICT: should-fix.
- REASON: `_run_artifact_enrichment` passes the task stamp to `gc_stale_group_points` (`vision_generation=vision_stamp`),
  which names `vision_index_name(..., generation=vision_generation)`; the table lists only :766/:769 and
  `artifact_enrichment.py:1778`. Q4 says "as Q3" plus the check callback, but does not name the collections of the
  vision GROUP write and of the GC, so a pin can pass while either targets g0.
- EVIDENCE: `vendor/rag/svr/task_executor_refactor/task_handler.py:910,918-920`;
  `vendor/rag/svr/task_executor_refactor/artifact_enrichment.py:1778,1868,1900`.
- Severity reasoning (Codex: must-fix): Q4 is not vacuous for the lab slot itself (the key, its refusal and the
  callback value are pinned by Q1/Q3/Q4), because the names are derived by vendored code from that key; but PLAN's
  "present → used" is shown only for the reader, not for the writer and GC uses. Kept at should-fix.
- SCOPE: add the GC row to §2; Q4 asserts the gN name on the vision GROUP write and on the GC delete.

### F4 — should-fix — §2 S-Q: answer-time reaches of `_vision_collection_names` are missing
- UNIT: U4 design §2. VERDICT: should-fix.
- REASON: answer also reaches the bulk read outside `search.py` retrieval: `_hydrate_group_members` and
  `_fetch_page_frames` in `vision_pipeline.py`, called from `dialog_service.py`. The class-level adapter of D-U4-5
  covers them, so this is an inventory gap, not a design gap; Q12's mixed-generation case should include the answer
  path (or U5's three-mode pin must name it).
- EVIDENCE: `vendor/api/db/services/dialog_service.py:2065,2399`; `vendor/api/db/services/vision_pipeline.py:3040,5748`.
- SCOPE: §2 table rows; Q12 or a cross-reference to U5's cell.

### F5 — should-fix — D-U4-1, Q1; D-U4-4 placement: two wiring statements describe the wrong code point
- UNIT: U4 design D-U4-1/Q1, D-U4-4. VERDICT: should-fix.
- REASON: (a) "`canonicalRange` feeds both parse and the vision index" is wrong: the index task is a separate
  `forkTask` call in `run` (:508) passed to `indexRange`; Q1 names only `canonicalRange` and `PrepareEnrich`, so a
  0 at :508 is caught only if the `go_vision_index_request.json` / `go_toc_index_request.json` goldens (written
  through the real runner) run at N≠0 with a KB decoy. (b) "installed only when the run is not a dry run, as the others
  are" is false: `run.install(...)` runs before the `vlm_dry_run` branch, for both kinds of run.
- EVIDENCE: `internal/ingestion/forkrun/runner.go:508-509,573-578,982-1001`; `forkrun/vision_test.go:152-180`;
  `vision_sidecar/canonical_enrich.py:975-990`.
- SCOPE: D-U4-1 value bullet and Q1 name `run`'s index call; D-U4-4 installs the adapter in `EnrichRun.install`
  like the others (a dry run reaches no generation read) or states the guard.

### F6 — should-fix — §3: the site list cannot be completed from §1.4, and three known sites are missing
- UNIT: U4 design §3. VERDICT: should-fix.
- REASON: §3 says "the §1.4 trial-only failures give the final list", but §1.4 runs before any U4 code, so it cannot
  show the breaks U4's own closed-set keys cause. Known, verified examples not in §3:
  - `figure_verdict_cases.json` and `extras_verdict_cases.json` embed `plan_request` objects fed straight to
    `read_plan_request` (generators `gen_figure_verdict.py`, `gen_extras_verdict.py`; Codex cited
    `plan_enrichment_golden.json`, which holds no request — corrected here);
  - `gen_retrieval_goldens.py` has no `KnowledgebaseService.get_vision_generations` fixture (only `get_by_ids`,
    `get_by_id`, `list_documents_by_ids`), so the vendored `_vision_collection_names` call goes to `Unmapped`
    (its KB rows come from `model_defaults(db_models.Knowledgebase)` over the vendored model (`gen_retrieval_goldens.py:616,840`;
    `db_models.py:1322` is inside `class Knowledgebase` at :1266), so they carry `vision_generation`, so only the bulk-read fixture is missing — Codex's "row lacks the attribute" not confirmed);
  - the request/frame builders of `test_canonical_plan.py`, `test_canonical_vg.py`, `test_canonical_query.py`,
    `test_canonical_answer.py`, `test_w2a_step0.py`/`harness/w2a_step0.py` (`kbs` rows, `w2a_step0.py:221`); the exact
    per-file list is SUSPECTED until each builder is read.
- EVIDENCE: `vision_sidecar/test_canonical_plan.py:775-782`; `testdata/figure_verdict_cases.json`,
  `testdata/extras_verdict_cases.json` (`"plan_request"`); `harness/gen_retrieval_goldens.py:801-806,913-918`;
  `vendor/rag/nlp/search.py:294`.
- SCOPE: §3 enumerates the closed-set consumers (plan request, vg scope, frame rows, index/enrich task) as its own
  list; §6's "no new failure" stays the backstop.

### F7 — should-fix — §3 + §1.2: `fork_settings_golden.json` cannot be regenerated on the trial
- UNIT: U4 design §3/§1.2. VERDICT: should-fix.
- REASON: §3 prescribes regeneration by the generator, but `gen_fork_settings_golden.py` extracts
  `_vision_schema_settings` and `_apply_vision_store_changes` and exits when a definition is absent; the trial's
  `dataset_api_service.py` replaces them (`_vision_save_decision`, the locked update). This golden records the
  settings route, which is U7/U8's (Go-owned) behaviour, not a U4 slot.
- EVIDENCE: `vision_sidecar/harness/gen_fork_settings_golden.py:150-155,341-343`; trial
  `vendor/api/apps/services/dataset_api_service.py:455` vs HEAD `:365,:424`.
- SCOPE: §3 classes this golden as (b) (trial/R2 or U7/U8) with the reason, or names the source it records.

### F8 — nit — §2 "not reached" list: accurate, incomplete, one wrong reason
- UNIT: U4 design §2. VERDICT: nit.
- (Checked and dropped: `restitch_group_displays` is called by prod's `scripts/restitch_group_displays.py:48` at
  `55f918263`, which is not vendored, so "operator scripts only" is right.)
- Not listed although they read a generation and are unreached (queue consumer or Go-owned): `receive_generation_fence`
  / `TaskService.receive_generation_state` (`task_executor.py:327,411`), `get_task`'s `_structure_task_kb_rows` /
  `_task_view_rows` (`task_service.py:228-336`, from `task_executor.py:401,414`), `_sync_progress` →
  `_settle_done_gate` and `_maybe_queue_artifact_enrichment` (`document_service.py:1793-2200`),
  `vision_quantization_converge.py:58-111`, `document_api_service.py:237`, `chunk_api.py`.
- SCOPE: §2 list only.

### F9 — nit — §1.1: "R1's files stay out" is not what the trial does
- UNIT: U4 design §1.1. VERDICT: nit.
- The trial lands RC-410 (an R1 item per `revendor_enum_20261205/ENUMERATION.md:127-153`): `chunk_service.py`,
  `sections.py`, `test_rc410_chunk_order.py` at the fork blob, and the RC-410 hunks inside `task_executor.py` /
  `vision_rag.py`. Only component P stays at lab bytes. This does not hurt U4 (no slot touches parsing; held
  `rag/nlp/__init__.py` differs from the pin only in RC-389/394 parser helpers, 19 diff lines), but the sentence
  should say "component P stays out; RC-410 lands".

### F10 — nit — §2 G1: the closure is same-module only
- UNIT: U4 design §2 G1. VERDICT: nit.
- The abstain export and A/B also call `artifact_gold_service.build_candidate_record`,
  `element_grouping.grouping_effective_parser_config` and `abstain_eval_service` (`canonical_abstain.py:306-350`). A grep
  of the vendor finds no generation read in those modules, so the conclusion stands; the record should say so.

## Answers to the four questions

1. Slot table: the listed rows are right; the misses are the enrich GC (F3) and the answer-time `vision_pipeline`
   reaches (F4). No missed reach in parse, `chunk_builder`, TOC, vg beyond `_load_vision_points`, or abstain. The
   "not reached" claims hold (F8 completeness only).
2. D-U4-1..5 hold against the bytes: parse/index/enrich task readers are open sets (`canonical.py:150-185`,
   `canonical_index.py:233-239`, `canonical_enrich.py:284-300`); admit takes no task. Plan's `Scope` is shared and
   closed, so the top-level field (D-U4-2) is the sound reading of PLAN D3/C1. `get_kb` is dead at the pin
   (`task_service.py` reaches `KnowledgebaseService` only at :807 and :1038). `_queue_tasks` stamps every row before
   `bulk_insert_into_db` (:854-857) and the recorder deep-copies whole rows (`canonical_plan.py:199-205`), so the
   plan_record stamp check is observable. `visual_graph.py:1922` imports inside the function, so a class patch works.
   D-U4-4's dropped scope field is sound: every enrich read (`vision_generation_check`, GROUP writer, GC) is answered
   by the task stamp, and a scope field would duplicate it. Defects are F1, F2, F5.
3. Pins: C1 (run + backfill) and C4 (four goldens, four readers) are covered; gaps are F1/F2 (refusal by name, Go
   absent), F3 (Q4 proves the reader, not the GROUP write/GC names: partially vacuous for "used"), F5(a) (Q1 misses
   the index caller; Q2 covers it only at N≠0). Q11 alone would pass with the frame at 0, but D-U4-5 says so and U5
   owns the SELECT. Q15's sidecar half is meaningful only if each shape goes through the real reader
   (`read_plan_request`, `read_vg_request`, `read_index_request`/`read_enrich_request`, `read_kbs`), not a byte
   compare against a literal; the design should say so. Admit was read: `canonical_admit.py` has its own scope/doc
   field sets (:31-32), never calls `queue_tasks` (:9), and is unaffected; `FrameKB` is the only Go struct written
   into `kbs` (`route/frame.go:77`, `forkanswer/contract.go:77`).
4. Trial width: coherent for U4's slot pins (148 paths = `split_all` minus 17 component-P paths; no slot reader
   depends on a held file). It hides the settings-golden generator break (F7) and mislabels RC-410 (F9).

## Verdict

APPROVE WITH CHANGES. F1 and F2 change §4/§5 text (refusal codes, the Go-side substitute, the enrich claim) before
coding; F3-F7 are inventory and pin corrections; F8-F10 are wording. No decision D-U4-1..5 needs to change.
(Codex's own verdict was REVISE on the same findings; its F4/F5 were narrowed and F8 re-attributed after verification.)
