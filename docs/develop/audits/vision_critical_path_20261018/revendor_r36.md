# Re-vendor r36 (fork invariants 209-230, prodbug round 4): implementation evidence

Status: 2026-11-05, steps 2-9 done except gate 8 (main agent); not reviewed, not merged, not deployed (`revendor_r36_enumeration.md` v2). Branch `revendor/r36`, worktree
`/home/jo/rf/ragflow_go-revendor-r36` (from `002430983`). Target fork `22bb643314478d4399b6a19b410c611ae38dfbf5`.
Operator decisions O1-O7 as recommended (enumeration §6). Raw outputs: `revendor_r36/`.

## 1. Impact checked

- CodeGraph (`codegraph callers|impact` in the worktree) before each edit:
  - `checkMustNot` (1 caller: `checkFilter`); `checkFilter` (5: `checkScroll`, `checkVisionSparse`, `checkDenseOnly`,
    `checkHybrid`, `checkMaxSim`); `leafSpec` instances (7 leaves); `textSearchLeaf` (`checkDenseOnly`, `checkHybrid`),
    `documentScrollLeaf` (`checkScroll`), `visionSearchLeaf` (`checkVisionSparse`, `checkMaxSim`).
  - `textFilterIndexes` (1: `checkPayloadIndex`, reached only through the `routes` table).
  - `PlanDocumentPatch` (7: `UpdateForkDocument` in `service/document/fork_document_update.go:134` and 6 tests);
    `planDocumentPatch` (1); `StepEnrichmentTrigger` (`planDocumentPatch`, `DocumentPlan.Execute`).
  - `ChatService.UpdateChat`/`PatchChat` → `updateChatREST`; `normalizeVisionModelPairs` (2: `Create`,
    `updateChatREST`), `validateChatLLMSetting` (2: `Create`, `updateChatREST`), `mergeJSONMap` (PATCH only).
  - `entity.Knowledgebase` (1,968 dependents, additive field; `json:"-"` so no response, golden or TS type changes),
    `labdata.mapKnowledgebase`, `clearParseResults` (RC-65: `StartParseDocuments`, `clearDocumentParseResults`).
- Serena is not exposed to this agent; method values and callbacks were checked by grep instead: the changed Go
  symbols (`normalizeVisionModelPairs`, `PlanDocumentPatch`, the leaves) have only direct call sites (no method
  values). Python callbacks: `bounded_adjudicator` is installed once (`canonical_enrich.py` `EnrichRun.install`) and
  called by the fork's `adjudicate_abstain_candidates` with six positional arguments; the tests call it directly.
- Writers a guard can fail: the new forkquery clause check reaches only the two text leaves (all reads); the RC-40
  index set is admission-only (`checkPayloadIndex`); RC-67 removes a step, it adds no refusal.

## 2. Commits

| commit | step |
|---|---|
| `a4750ba1f` | V: `vendor_tool.py update --commit 22bb64331… --allow-lab-change`, 116 `--path` (107 delta + 2 backfill scripts after adding both to `EXACT`, O4 + 7 untouched lab files); 1,331 files, missing local imports 2 |
| `ae7b9b49b` | M: 7 lab files restored; `task_handler.py` `git merge-file` (clean, only the vision-gate hunk differs from the fork); `task_executor.py` merged by hand; 9 `lab_change` records re-recorded (`record_lab_changes`); `LAB_CHANGES` 2 digests; rebase prompt RC-49 threading line |
| `19b9e93bc` | S: reduced `bounded_adjudicator` (O3) + tests; `canonical_validate` `update_document` digest bump (B3) |
| `ed9cce805` | G+goldens: RC-67 Go port + cells; generator `reparse_needed` threading + RC-59 cut + 3 cases; settings golden, q1 golden, embedding golden regenerated; `portedPieces` hash |
| `b03eeb747` | G: forkquery leaf flag + cells + re-recorded `recorded_requests.json`; forkindex RC-40; labdata drop; `Knowledgebase.StructurePublished`; chat PUT merge (RC-37) + cells; `test_canonical_query` shape inventory |
| `66f6fcf2d` | W: RC-36 nullish keys + per-key cells; RC-37 PUT body (`withRemovedLlmSettingKeys`) replacing `mergeChatLlmSetting` |
| `5a0952e1c` | pins: answer-mode `structure_published` cells A1/A2 |
| `37ab2393d` | pins: RC-65 observation; whole-pair replacement cell (kills cm6) |
| `ef184b193` | goldens: `plan_enrichment_golden.json` source digest of `common/constants.py` (gate 4, D9) |

## 2a. Input-shape table (written before the pins; one pin per cell)

| # | Code path | Input shape | Expected | Pin |
|---|---|---|---|---|
| F1 | forkquery `checkHybrid` / `textSearchLeaf` | text hybrid body with `must_not` [available_int<1, knowledge_graph_kwd any [entity, relation]] | admitted | recorded q1 cases (regenerated) + `TestStructureRowExclusion` |
| F2 | forkquery `checkDenseOnly` / `textSearchLeaf` (S14) | dense-only text body with the clause | admitted | same |
| F3 | forkquery `checkScroll` / `documentScrollLeaf` (S16) | doc scroll with the clause | admitted | same |
| F4 | text hybrid, S14, S16 | the same bodies without the clause | refused `filter` | `TestStructureRowExclusion` |
| F5 | text hybrid | `any` holding another kind / a superset / a single kind | refused `filter` | same |
| F6 | vision maxsim / vision sparse (`visionSearchLeaf`) | recorded vision body plus the clause | refused `filter` | same |
| I1 | forkindex `checkPayloadIndex` | `source_doc_ids`, `source_id`, `doc_ids_kwd` as keyword | admitted, count 10 | `TestGatewayAdmitsTheForkSchemaBodies` |
| I2 | forkindex `checkPayloadIndex` | one of the three with schema `integer` | refused | `TestGatewayRefusesNonForkSchemaValues` cell |
| L1 | labdata `mapKnowledgebase` | production row carrying `structure_published` | maps, column dropped | `columns_test.go` cell |
| P1 | forksettings PATCH | parser_config change + template-group change | no `StepEnrichmentTrigger` | `TestDocumentPatchResetDropsTheEnrichmentTrigger` + golden cases |
| P2 | forksettings PATCH | parser_config change + OCR-override change | no trigger | same |
| P3 | forksettings PATCH | parser_config change + `pipeline_id` | no trigger | same |
| P4 | forksettings PATCH | parser_config change + a different `chunk_method` | no trigger | same |
| P5 | forksettings PATCH | parser_config change + the same `chunk_method` on a document with a `pipeline_id` | no trigger | same |
| P6 | forksettings PATCH | parser_config change, no reset | trigger | same |
| C1 | Go `UpdateChat` PUT | submitted key over stored map | stored keys kept, submitted key set | `TestChatPutMergesOverTheStoredLLMSetting` |
| C2 | Go `UpdateChat` PUT | submitted null (non-pair key) | key removed (null not validated as a number) | `TestChatPutNullRemovesTheKey` |
| C3 | Go `UpdateChat` PUT | submitted `<key>` without `<key>_enabled`, stored `<key>_enabled` | stored `<key>_enabled` dropped | `TestChatPutValueDropsTheStoredEnabledSwitch` |
| C4 | Go `UpdateChat` PUT | a vision pair key submitted | stored pair replaced whole, only that pair normalized | `TestChatPutReplacesOnlyTheSubmittedPair` |
| C5 | Go `UpdateChat` PATCH | unchanged behaviour | deep merge as before | `TestChatPatchKeepsItsMerge` |
| E1 | entity `Knowledgebase` | AutoMigrate | nullable text `structure_published`, no index, not in JSON | `TestKnowledgebaseStructurePublishedColumn` |
| A1 | answer-mode narrowing + fork `_published_template_ids` | lab schema with `structure_published` (O2 A) | `[]` for NULL, the ids for a stored set | `NarrowingTests.test_the_published_structure_set_reads_as_none_published` |
| A2 | same | lab schema without it (masked) | `SideEffectDenied` escapes the fork's `except Exception` | `NarrowingTests.test_a_masked_published_structure_set_fails_the_turn` |
| R1 | enrich `bounded_adjudicator` | lane on, cap 0 | 0 calls, `stopped_at_cap`, errors 0 | `LabCallCapTests.test_cap_zero_makes_no_call` (C0), `BoundedAdjudicatorTests` |
| R2 | same | cap N < candidates | N calls, `stopped_at_cap` | `LabCallCapTests` C2 |
| R3 | same | first call errors | stop after the first error, errors 1 | `LabCallCapTests` C3 |
| R4 | same | candidate without a crop | `no_crop`, spends no call | `LabCallCapTests` C1a-c |
| R5 | same | fork's 6-argument call | accepted (5-argument wrapper raises `TypeError`) | `LabCallCapTests` (real vendored loop), `test_wrapper_keeps_the_forks_signature` |
| V1 | `canonical_validate.check_routes` | target `update_document` | no `route_drift` | validator start-up check + digest cell |
| G1 | settings generator wrapper | `reparse_needed` true + parser_config change | no backfill trigger call | golden cases |
| G2 | settings generator wrapper | `reparse_needed` false + parser_config change | trigger call | golden cases |
| L2 | labdata | (O2) the same row before production migrates: the column is absent | maps (drop marks only) | existing `TestMapKnowledgebase` |
| R65 | Go `clearParseResults` (RC-65) | SCHEDULED / RUNNING / STOPPING task row | cleared / refused / refused | `TestReparseClearOfAnActiveOrSettlingTask` |
| W1 | web `fork-profile/form-schema.ts` | a stored null for each of the 13 remaining RC-36 keys | admitted, kept as null | `form-schema.test.ts` `it.each` |
| W2 | web chat save body | switched-off variable / emptied value / memory switch / undeclared stored key | null / null / null / not sent | `llm-setting-put-body.test.ts`, `chat-settings-save.test.tsx` S1-S6 |
| M1 | `task_executor._build_vision_units` merge | region units with a skip report | report filled, `progress_callback` message, no `NameError` | `test_task_executor` P2b + `RegionSkipResultTests` |

## 3. Results against the enumeration

- **§1.3 vendor mechanics: as measured.** 1,331 files (1,329 + the two `EXACT` scripts). The 7 untouched lab files are
  byte-equal to the base fork blob and got their lab bytes back; fork digests moved for `task_executor.py`
  (`d20c0c2a785877cd…`) and `task_handler.py` (`40e2e8f6b43a9158…`) exactly as the enumeration measured.
- **§1.3 `task_executor.py` merge: the enumeration's blocker reproduced.** `git merge-file` exits 0 (output byte-equal
  to the enumeration's scratch merge) and the vendored P2b pins go **17 failed / 74 passed**, every failure
  `NameError: name 'report' is not defined` (`mutants/m1_mergefile/`). The hand merge threads
  `report=None, progress_callback=None` through `_build_vision_units` and `build_vision_points` passes both: **91
  passed** (`gates/m_task_executor/`). `RegionSkipResultTests` (4) pass on both: it does not catch the blocker (it pins
  the result shape around a stub), so the vendored file is the pin.
- **RC-12 (c) forkquery (B1):** flag on `textSearchLeaf` and `documentScrollLeaf` only; the clause is required there
  and admitted in any position; the kinds must be exactly `["entity", "relation"]` (`structure_rows.py`
  `STRUCTURE_GRAPH_ROW_KINDS`). The target worker's own bodies (recorded over `test_canonical_query` in the lab image,
  `record/`) put the clause on every hybrid prefetch, S14 and S16, never on a vision leaf, S21, S18, S24 or S29/S30.
  `test_canonical_query` itself was red on the new clause (40 failures: its shape inventory did not know the key) and
  is green after the inventory update.
- **RC-40:** 10 text filter indexes; per-field admit and a wrong-schema refusal.
- **RC-46/47 (O3):** reduced wrapper as specified. `test_canonical_enrich` cap3's `'error': 2` and the lane-failure
  messages: see gate 4.
- **RC-67:** "plan holds a `StepReset`" equals the fork's `reparse_needed` on all six cells; the settings golden moved
  on exactly the cases where a parser_config change meets a reset (19, each only loses the trigger call).
- **RC-59 generator (S1):** read from code, confirmed by running: the generator needs the new cut and the
  `reparse_needed` threading; with both it regenerates, 725 cases.
- **O2 option A / B2:** confirmed by the A2 cell: under the mask, `_published_template_ids` raises
  `SideEffectDenied: schema_divergent:knowledgebase.structure_published` through the fork's `except Exception`.
- **Validator (B3):** only `update_document` moved (`9542bc5905d5…`); the other 14 pinned definitions and the
  bindings are unchanged (`check_routes` passes after the bump). Both RC-59 and RC-67 lines follow
  `UpdateDocumentReq(**req)` (target `document_api.py:296` vs `:356`, `:384`).
- **Goldens:** settings golden as above; `q1_retrieval_goldens.json` and `embedding_check_golden.json` differ only in
  `vendored_source_head` / `source_sha256` (the q1 golden records route answers, not Qdrant bodies, so the clause does
  not appear there; the enumeration's "regenerate after the forkquery change" is satisfied, no case moved).
  `check_embedding` itself is unchanged (digest `5dd85b99…` holds); line references re-pointed (+55).
- **RC-65 (observation):** Go is safe; no port (deviation D4).

## 4. Pins and mutants

Raw: `revendor_r36/mutants/` (`go_mutant.sh`, `py_mutant.sh`; each restores the file; `git status` clean after).

| pin | mutant | result |
|---|---|---|
| vendored P2b (`test_task_executor.py`) | `git merge-file` output (M1) | KILLED: 17 failed, `NameError` |
| `TestStructureRowExclusion`, `TestRecordedRequestsAreAdmitted` | text leaf flag off (gm1) | KILLED |
| same, S16 cells | scroll leaf flag off (gm2) | KILLED: both S16 cells |
| same, vision cells | vision leaf flag on (gm3) | KILLED: MaxSim and sparse cells |
| same, kinds cells | any non-empty kinds list accepted (gm4) | KILLED: 3 kinds cells |
| `TestGatewayAdmitsTheForkSchemaBodies` | `source_doc_ids` dropped (im1) | KILLED (count 9) |
| `TestGatewayRefusesNonForkSchemaValues` | `source_doc_ids` as integer (im2) | KILLED |
| `TestMapKnowledgebase` structure_published cell | drop entry removed (lm1) | KILLED ("production columns not in the column map") |
| `TestKnowledgebaseStructurePublishedColumn` | `not null;default:''` (em1) | KILLED (nullable false) |
| same | `json:"structure_published,omitempty"` (em2) | KILLED (leaks into JSON) |
| `TestDocumentPatchResetDropsTheEnrichmentTrigger`, `TestGoldenCases` | trigger kept on a reset (pm1) | KILLED |
| same | trigger dropped always (pm2) | KILLED (no-reset cell + goldens) |
| `TestReparseClearOfAnActiveOrSettlingTask` | STOPPING not refused (rm1) | KILLED |
| `TestChatPut*` | PUT replaces instead of merging (cm1) | KILLED |
| same | stored `<key>_enabled` kept (cm2) | KILLED |
| same | null stored instead of removed (cm3) | KILLED |
| same | every pair normalized on PUT (cm4) | KILLED (stale stored pair blocks the PUT) |
| same | nulls validated as numbers on PUT (cm5) | KILLED |
| same | pair not replaced whole (cm6) | **SURVIVED** the first cell set; a submitted-id-only cell was added (`37ab2393d`): KILLED |
| `LabCallCapTests`, `BoundedAdjudicatorTests` | wrapper keeps the 5-argument signature (py1) | KILLED: `TypeError … 6 were given` |
| same | no lab cap check (py2) | KILLED (C0, C2) |
| same | a refused call counted as an error (py3) | KILLED (C0, C2 `errors`) |
| `ValidateWorkerTests` (start-up check) | old `update_document` digest (py4) | KILLED: worker answers no ready frame; `check_routes` raises `route_drift` |
| `test_fork_settings_golden` | generator wrapper ignores `reparse_needed` (py5) | KILLED: the 19 cases |
| `llm-setting-put-body.test.ts`, `chat-settings-save.test.tsx` | switched-off keys deleted, not nulled (wm1) | KILLED: 7 failed |
| `form-schema.test.ts` RC-36 cells | `mineru_lang` back to `.optional()` (wm2) | KILLED: that key's cell |
| A2 (`test_a_masked_published_structure_set_fails_the_turn`) | the column masked (the cell itself is the red state; A1 is the green state) | red/green pair |

## 5. Gates

| gate | result |
|---|---|
| 1 `vendor_tool.py verify` | verified, 1,331 files, 2 missing local imports (`gates/gate1_verify.json`); 0 `.pyc` under `vision_sidecar/` |
| 2 host pytest, r35's 13 named files | 266 passed, 247 skipped (r35: 243/228; the new cells) (`gates/gate2_host_pytest.txt`) |
| 3 `pyright --project vision_sidecar/pyrightconfig.lab.json` | 0 errors, 0 warnings (`.runtime/vision` linked to main's, gitignored) |
| validator start-up check (before gate 4) | `test_canonical_validate` in the lab image: 31 tests OK; the worker reaches ready (no `route_drift`) and answers the dataset create/update and document PATCH cells (`gates/validator/`) |
| 4 lab-image unittest, one module per process (34 modules, `run_modules.sh`) | 34/34 modules ran (one `Ran N` each): 1,311 tests, 17 skipped. 32 OK. `test_q1e_window` 19 failures: no `docker` inside the `--network none` suite container, as in r34/r35 (pre-existing, environmental). `test_canonical_plan` 1 failure: `plan_enrichment_golden.json` records the `common/constants.py` digest (D9); after the bump the module reran OK, 46 tests (`gates/gate4_rerun_test_canonical_plan.txt`). `test_q1e3_prodbug` (r35: n8a failed for the missing labdata mount) is OK: `suite_run.sh` mounts it. `test_canonical_enrich` 74 OK (cap3 `'error': 2` and the lane-failure texts held) |
| 5 vendored fork pins (51 files: 28 new, 23 changed incl. the lab-changed `test_task_executor.py`; lab image, inert config) | **36 green; 15 need a service or a file the lab vendor lacks, each classified below**; none fails on vendored code |
| 6 Go all-unit (`docker/go-lab-test.sh -count=1 ./...`, build root `build-r36`) | **rc 0, 155 packages ok** (`gates/gate6_all_unit.txt`) |
| 6 `bash build.sh --go` (builder, private build root `build-r36`, never `build-rc3/bin`) | built; `readelf -p .comment`: `Linker: Ubuntu LLD 20.1.8`; `--api/--admin/--ingestor/--syncer --help` print usage (exit 1 by design), `ragflow-cli --help` exit 0 (`gates/gate6_*`) |
| web | `jest` app-settings 53/53, fork-profile 80/80; `npm run lint` rc 0 (warnings only, none in touched files); `oxfmt --check`: 3 pre-existing files, none touched; `npm run type-check` 75 errors, none in touched files (`mergeChatLlmSetting` had no other importer) |

Gate 5 classification (`gates/gate5/`, base-vendor runs `gates/gate5_base/` for every changed file):

| class | files | evidence |
|---|---|---|
| needs a live Elasticsearch (the inert config has no `es`; `KeyError: 'hosts'` at import; with an inert `es.hosts` the pool blocks on connect, `gates/gate5_es/NOTE.txt`) | new: `test_chunk_api_parse_guard_inv223`, `test_parent_embed_inv227`, `test_structure_rows_excluded_inv229`; changed: `test_ingest_prodbug_fixes` (same error on base), `test_dataset_structure_merger` (6 new cells; base's 5 pass), `test_structure_graph_rebuild_visibility` (the changed cell reaches `runner.py` → `api.apps` → ES; structure compile is refused in the lab) | logs |
| needs a live MySQL | new: `test_enrichment_decisions_cleanup_inv216`, `test_settle_additive_rc45` (it collects: the sibling `test_document_service_purge` import resolves, enumeration §5), `test_structure_task_anchor_inv230`, `test_cancel_settle`; changed: `test_artifact_enrichment_queue` (same 2 failures on base) | logs |
| needs a live Redis (`register_script` on None) | changed: `test_structure_merger_inv172` (base: 25 failed, 1 passed; now 1 failed, 20 passed), `test_visual_graph` (the same 2 cells fail on base) | logs |
| reads a fork file outside the vendor | `test_reparse_stops_additive_inv219` (2 cells read `scripts/audit_vision_image_refs.py`, not allowlisted, enumeration §1.2); `test_vision_toggles` (2 cells read `web/…`; r35's baseline 2, the same 2 on base) | logs |

## 5a. S4 measure (main agent, 2026-11-04; recorded here, not re-run)

qdrant-go via `ragflow-go-app-api-1` (lab, not production), exact counts: every lab collection (14:
`ragflow_18ae…`, its 3 `_vision` collections, `ragflow_b6d5…`, its 6 `_vision` collections, both `doc_meta`,
trial-tenant) has **0** points with `knowledge_graph_kwd` in {entity, relation} AND `available_int` 1, and 0 of those
with `compile_kwd` structure. Control on `ragflow_18ae692a25c011f0b40b0242ac140007`: 314,126 points carry
`knowledge_graph_kwd` entity/relation (any `available_int`; sample payload `{available_int: 0, knowledge_graph_kwd:
relation}`); 61,180 points have no `knowledge_graph_kwd`. So the RC-12 (c) `must_not` clause drops nothing in the lab
today, and O1's eval divergence against production is nil on the current lab data.

## 6. Deviations

- **D1 `recorded_requests.json` partly derived.** The enumeration asked for "the exact bodies the vendored code
  sends". The recorder (`record/record_r36.py`, all of `test_canonical_query` in the lab image, 80 request sequences,
  `record/sequences_r36.json.gz`) reproduces 13 of the 23 cases body for body, each equal to the earlier body plus the
  clause (T1 T2 T3 T7 T7d P1 T8 T9 T12 T13 V1 V2 VG; `record/match_old_cases.txt`). The other 10 (T13d SIM V3 Vdoc Vthr
  Vint8 VT Vcomp TB VGdoc) have no test with their exact configuration; their clause is added by the rule the 13
  follow (a text-collection query or scroll filter with both `is_empty` exclusions and the availability `must_not`).
  The script asserts that the rule reproduces each of the 13 recorded cases exactly before writing
  (`record/rerecord_summary.txt`); the file's provenance says which cases are which.
- **D2 `/documents/exists` entries kept.** The new recordings of T1, T2, V1 and VG carry no `POST /documents/exists`
  (the old ones have one); the recorder ran every test in one worker, whose document cache differs from the original
  recording. The old entries were kept unchanged: the route has no filter and no gateway shape changed. Not
  investigated further.
- **D3 RC-37 web: `mergeChatLlmSetting` removed, not supplemented.** With the Go PUT merging over the stored map, the
  client-side merge only re-sent stored keys the server keeps anyway, and it could not remove a key (an omitted key
  is kept by the server). One path (AGENTS.md): the form now sends a null for every key it removes
  (`withRemovedLlmSettingKeys`, the fork's file) and no undeclared stored key; S1x/S6 assert those keys are not sent.
- **D4 RC-65: observation only, no port.** `TestReparseClearOfAnActiveOrSettlingTask` (new) plus the existing
  `TestClearDocumentParseResultsDoesNotClearResultsWhenTaskStartsRunning` (a SCHEDULED row that starts running during
  the clear is refused by `DeleteIfTerminal`) and `TestClearDocumentParseResults_DeletesTerminalIngestionTask`
  (CREATED/COMPLETED/STOPPED/FAILED deleted): Go never deletes a row under a live run; a STOPPING row (the "settling"
  state of Go's single task row) is refused.
- **D5 O7 recorded in the generator only.** The RC-59 stop-additive check is a recorded cut with the busy-refusal
  reason; the register line is step 12 (main agent).
- **D6 A1 uses a SQLite stand-in.** The A1 cell reads the KB row from a scratch SQLite file bound to the fork model
  (the pooled MySQL `DB` is not opened). The real-database read (Go AutoMigrate's column, NULL) is observable only after
  the api recreate (deploy step; check `information_schema` first).
- **D7 `LAB_GAPS` not re-read.** Unchanged under option A as the enumeration says; the `information_schema` re-read on
  a migrated copy needs the lab database (deploy step).
- **D8 Serena not used.** Not exposed to this agent; grep covered method values (§1).
- **D9 `plan_enrichment_golden.json` moved.** The enumeration expected a re-run only; the golden records the source
  digest of `common/constants.py`, which the target changes (two new constants, no version constant). The verdict cases
  all equal the target fork's functions (`test_enrichment_verdict_equals_the_forks_functions`), so only the digest was
  bumped (`ef184b193`). Found by gate 4.
- **D10 the vendored-pin runner has no Elasticsearch, MySQL or Redis.** 15 of 51 vendored pin files need one of them
  or a fork file outside the vendor (§5); no inert configuration makes them pass (an inert `es.hosts` blocks on
  connect).

## 7. Not done here (main agent: steps 9 gate 8, 10-12)

- **Gate 8** (live lab ingest and stub TCM turns, worktree vs main): the pre-deploy stub TCM part is in §9; the
  throwaway vision ingest, the agentic turn (post-deploy, §9) and the enrichment run are still open. What to look for:
  - a throwaway vision ingest: vision points written, `vision_region_skips` present, no `NameError` in the logs **or in
    the document's `progress_msg`** (`run_vision_sidecar` swallows it into "Vision indexing failed: name 'report' …");
  - stub TCM turns: text retrievals admitted with the new `must_not`, vision unchanged, 0 `RefusalFilter`; one agentic
    turn with a KB-wide compiled expansion (O2) that does not fail; compiled-row searches (`name_kwd`/`from_entity_kwd`
    leaves) are refused by the gateway today (S4/S6, pre-existing), so that turn's expansion yields no rows either way;
  - one stub enrichment run with the lane on: cap 0 → no call, cap N → `stopped_at_cap`.
- **S4**: done by the main agent, recorded above.
- **O6** (`ensure_qdrant_filter_indexes.py` where `payload_schema` lacks the three RC-40 indexes): not run.
- **Review** (`codex-code-reviewer`, `TIER: complex`).
- **Deploy order**: quiesce the ingestor first (live-mounted sidecar); fast-forward; recreate api → admin → ingestor so
  Go AutoMigrate adds `knowledgebase.structure_published` before any answer worker starts; check the column in
  `information_schema` (nullable `longtext`) before the first agentic smoke, and re-read `LAB_GAPS` there (D7); the
  deployed binary must be rebuilt from this branch (Go changed: forkquery, forkindex, forksettings, service/chat,
  entity) and the web rebuilt (RC-36/37).
- **Records (step 12)**: ledger; register lines per enumeration §3 (RC-41 dead in the lab, RC-46 wrapper reduced,
  RC-59/62 busy refusal O7, RC-51/48 confirmed, RC-65 no port D4, RC-37 ported); `go_lab_rebase_prompt.md` invariant
  lines still owed for the RC-12 (c) leaf flag, the RC-40 index set and the RC-37 PUT merge (this branch added the
  RC-49 threading and RC-46 wrapper lines only).
- **Lab data**: inv-208 B1/B2 backfill scripts are vendored (O4) but not run.

## 8. Open risks

- 15 vendored pin files do not run in the lab environment (§5 classes); their bytes equal the fork's, whose own gate
  runs them with services. 12 of them are new, so no lab run covers them. Only one covers code the lab reaches at
  runtime: `test_structure_rows_excluded_inv229` (`rag/nlp/search.py`, query and answer modes); its effect is covered
  here by the worker's recorded bodies and the forkquery cells. The rest cover Go-owned routes or paths the lab
  refuses (`handle_task`, structure compile: no `canonical_*.py` caller of `run_structure_compile_over_batches`,
  `canonical_plan.py:409-410` refuses `structure_compile`; RC-11 parents; the VG build).
- **Deploy coupling:** the Go binary and the sidecar ship together. The new gateway requires the clause the new
  sidecar sends; an old sidecar against the new binary, or the new sidecar against the old binary, refuses every text
  retrieval. The web ships with (not before) the Go PUT merge: the form now sends nulls, which the old PUT refuses as
  non-numbers.
- Build root: `/home/jo/rf/ragflow-go-lab/build-r36` (copies of `build-rc3`'s native, cpp, script-cache and deps;
  go-cache, go-mod and wordnet symlinked to `build/`); the r36 binaries are in its `bin/`. The worktree's
  `.runtime/vision` is a symlink to main's.
- `recorded_requests.json` derives 10 of 23 cases (D1); the gateway admission of those 10 rests on the rule, which the
  13 recorded cases validate.
- `/documents/exists` disappearance from some recordings is unexplained (D2); harmless for the gateway shapes.
- RC-37: the Go PUT now accepts a null for any `llm_setting` key (removal); PATCH and create still validate nulls as
  numbers (unchanged, fork PATCH unchanged).

## 9. Gate 8 (pre-deploy) (2026-11-05 01:55-02:23 UTC, stub chat, no paid call; `revendor_r36/gate8/`)

r35's procedure (§6 of `revendor_r35.md`): the 13 TCM stub turns of `w2a/cases.json` (sha256 `3f2866f0…`, as r35)
in one-off `run --rm` containers, worktree against a same-day main control (main checkout `002430983`, vendor fork
`9b5b74784`), with the S3b recording copy of the harness; then the recorded store logs through the gateway checks.
Overrides `gate8/compose.r36_g8tcm_{wt,main}.yml` are r35's, retargeted (project name, the three worktree binds,
output dir); `gate8/run.sh` runs one side with the watchdog. No lab app container, lab DB row or production service was
touched; the answer-chat forwarder was not joined (no `answer-chat` network, no key). Every bind mount lands in a
fresh container, so the single-file inode trap does not apply.

Preflight: 0 RUNNING `ingestion_task` before each of the three runs (COMPLETED 132, FAILED 11, STOPPED 2);
`vendor_tool verify` true on both trees (worktree 1,331 files, main 1,297); `free -m` 26.4 GiB available. Watchdog
(stop below 3 GiB): minimum 24,290 MiB (worktree), 24,172 and 24,654 MiB (main runs 1 and 2); it never fired.

- **13 TCM turns: PASS.** Worktree 13/13 PASS, main control 13/13 PASS, chat-call counts equal on all 13 turns
  (`tcm13/{worktree,main_1}/step0_summary.txt`). Worker provenance: worktree fork `22bb6433…` (manifest
  `736f18b7…`), main `9b5b7478…` (`2dbf4c8c…`).
  Per-turn logs (`gate8/turn_diff.py`, turns split at `Follow-up plan:`, timestamps and timing lines dropped):
  12 of 13 turns differ somewhere, 1 is identical (`tcm13/turn_diff_wt_vs_main1.txt`). Every first difference is in
  one of four classes: equal-score vision candidates in another order (`insomnia_acupoints` line 59,
  `sinusitis_a#non_stream` line 62, score 13.4447 / 6.5057 on both sides), a live jina-embeddings-v4 query-score
  variance (`qi_blood_stagnation` line 5, page-sparse 96.3841 vs 96.2775), live reranker jitter
  (`Post-fusion cross-encoder rerank` top blended ±0.0001-0.0008, same candidate count; on `stomach_meridian_chart`
  a different top candidate at near-equal blended score), and lines downstream of those (evidence selection,
  follow-up metrics). To show these are run-to-run noise and not r36, main ran a second time (A/A,
  `tcm13/main_2/`, `tcm13/turn_diff_main1_vs_main2_AA.txt`): 11 of 13 turns differ between the two main runs, with
  the same four classes at the same lines (including r35's `a550a4cc…` 25.7459 vs 26.0783), and the A/A run even moved
  two call counts (`stomach_meridian_chart` 151 → 105, `citri_semen` 54 → 53) where worktree vs main moved none.
- **Text ranking unchanged by the new clause (direct check on lab `qdrant-go`, container network, read-only
  `points/query` and `points/count`; `gate8/qdrant/`).** TCM text collection: 375,306 points, 314,126 with
  `knowledge_graph_kwd` in [entity, relation], **0** of them at `available_int >= 1`, so the clause excludes nothing
  the existing `available_int < 1` clause does not already exclude. The 13 recorded worktree hybrid bodies, each sent
  with and without the clause: every dense and sparse leaf returns the same id→score map (13/13, `q3_result.txt`);
  the fused RRF maps are equal on 11/13. The other two are Qdrant's own RRF tie order: the same body sent five times
  gives 4 and 2 distinct fused maps (`q4_result.txt`; the dense leaves carry 14 and 9 tied scores). Raw rank order is
  not reproducible even for one body (A/A false on all 13, `q2_result.txt`). The recorded text-hybrid bodies of
  worktree and main are equal as canonical JSON apart from the clause on 12/13 turns; on `qi_blood_stagnation` the query vector
  differs (the embedding variance above) (`replay/store_cmp_wt_vs_main1.txt`).
- **Replay through the gateway checks: PASS.** The overlay compiles against the worktree's `internal/forkquery`
  (`s3b/classify.sh` run from the worktree, builder root `build-r36`; main's tree through `gate8/classify_with.sh`,
  same overlay and builder, `<repo>` as argument):

  | store log | gateway checks | requests | refusals |
  |---|---|---|---|
  | worktree run | worktree forkquery | 1,564 | **0** (`replay/r36_wt_out.jsonl`) |
  | main run 1 | main forkquery | 1,569 | **0** (`replay/r36_main_out.jsonl`) |
  | worktree run | main forkquery (deployed) | 1,564 | 13, all `filter` on the 13 text hybrid searches |
  | main run 1 | worktree forkquery | 1,569 | 13, all `filter` on the 13 text hybrid searches |

  The two cross rows are the deploy coupling (§8): the new sidecar needs the new gateway and the old sidecar is refused
  by it. The clause (`replay/mustnot_*.txt`, `gate8/mustnot_count.py`): worktree **13/13** text hybrid searches carry
  it, on both the dense and the sparse leaf; 0 on every other shape (S1, S21, S24, S29, S30, doc-meta, every vision
  shape). Main: 0/13. No dense-only text search (S14) and no S16 retry occurred in these turns on either side, so those
  two leaves are covered by the forkquery cells only, not by this replay. The 26 S24 visual-graph scrolls use
  `knowledge_graph_kwd` as a positive `relation` match on both sides (unchanged, admitted).
  Request counts: vision S25 36 and vision `exists` 113 on both; the 5-request difference is doc-meta S26 (324 vs
  329), which follows the selected evidence (main vs main moves per-turn Qdrant counts too: `stomach_meridian_chart`
  113 vs 121).
  **Negative control** (`replay/negctl_*`): one recorded worktree hybrid body and four variants. Worktree forkquery:
  original admitted; `["entity"]` on both leaves, `["entity"]` on the dense leaf only, `["relation","entity"]` and the
  clause dropped are each refused `filter`. Main forkquery: the original is refused `filter`, the clause-dropped body
  admitted.
- **Logs: PASS** (`tcm13/*/log_scan.txt`, `gate8/log_scan.sh`). Each of the three runs: 16 tracebacks, all
  `RuntimeError: object read failed: HTTP 404`, each followed by `skipped image load failure` (the known 16 TCM page
  images missing in lab MinIO, as r34/r35); 0 `byte drift`, 0 `NameError`, 0 `SideEffectDenied`, 0
  `schema_divergent`, 0 `RefusalFilter`, 0 `panic`; 1 shutdown `Task was destroyed` per run (known).
- **KB-wide agentic turn with compiled expansion: not runnable pre-deploy; a post-deploy check.** The harness cannot
  reach it: the TCM dialog `7e44d1a3…` has `prompt_config.reasoning = false` (lab SELECT), the driver's request
  carries only `question`, `session_id` and `stream` (`harness/w2a_step0.py` `build_turn`), so `rag_agent` falls
  through to `async_chat` (both non-stream turns record site `async_chat`). `_published_template_ids` is reached only
  from `_expand_with_compiled`, i.e. `hybrid_search(use_compiled=True)` in the agentic loop
  (`orchestrator/direct.py`, `action_session.py`). Forcing it would need a dialog change (a lab DB write, not allowed
  here) or a harness change, and the stub chat would have to emit tool calls. The harness sources the schema from
  `information_schema.columns` (loader statement in the summary) and masks absent columns: the worktree run's
  `masked` line now lists `knowledgebase.structure_published` (main's does not; the two lines are otherwise equal), and
  `information_schema` has 0 rows for that column in the lab DB. Pre-deploy, such a turn would therefore fail with
  `SideEffectDenied: schema_divergent:knowledgebase.structure_published` (cell A2). After the deploy adds the column
  (O2 option A), run one agentic turn with a KB-wide compiled expansion and check it does not fail.

## 10. Diff review (codex gpt-6-astra r1, `review_revendor_r36_impl_r1.md`)

SHIP WITH FIXES, no blocker; fixed in `ef1e5447d`:
- F1 (Medium, regression): the multi-model card's Apply was a second PUT caller that still omitted switched-off
  sampling keys, which the new Go PUT merge keeps. It now sends them as `null` through `withRemovedLlmSettingKeys`;
  jest cells updated (mutant: wrapper dropped → 2 of 3 fail).
- F2 (deploy order): carried by §11 (app stopped from before the fast-forward until the new api runs).
- F3: `structure_published` declared `type:text` (the fork's `TextField(null=True)`), not `longtext`.
- F4: rebase-prompt invariant lines for RC-12(c), `structure_published`, RC-40, RC-37 and RC-67.
Re-run after the fixes: jest card suite 3/3, oxlint 0 on the touched files, oxfmt clean, Go `dao`/`entity`/`service`
0 FAIL (`TestKnowledgebaseStructurePublishedColumn` PASS).

## 11. Deploy (2026-11-05 02:28-02:35 UTC; lab restarts pre-cleared; `revendor_r36/deploy/`)

- **Build:** `build.sh --go` in the offline builder from `fb480f958` (the reviewed tip), root `build-r36`; LLD 20.1.8;
  `--api/--admin/--ingestor/--syncer --help` print usage; sha256 `b1c433c1…`.
- **Preflight:** `ingestion_task` COMPLETED 132 / FAILED 11 / STOPPED 2, 0 active; 0 `artifact_enrichment` task rows;
  26 GiB available.
- **Backups** (`/home/jo/rf/ragflow-go-lab/backups/`, tag `20261105_pre_r36`): binary (`e5b865d8…`), service_conf,
  `ragflow_go_20261105_pre_r36.sql.gz` (dump completed 02:29:15); Qdrant snapshots of the 3 text collections (O6
  targets), all `ok` (`qdrant_snapshots_pre_r36.txt`, inside qdrant-go's storage).
- **Quiesce (review N3 + F2):** ingestor, admin, api stopped before the fast-forward.
- **Fast-forward** of the lab main (`spike/go-qdrant-rc1`) `002430983` → `fb480f958`; `vendor_tool verify` true (1,331
  files, 0 `.pyc` under `vendor/`; 22 ignored `.pyc` in `vision_sidecar/__pycache__` and `harness/__pycache__`,
  outside the vendor tree). Binary installed into `build/bin` by copy + rename.
- **Correction to the plan (enumeration step 11, review F2, the implementer's §7):** "Go AutoMigrate runs in the api
  first" is wrong since rc3 (D15): a server-mode start only converges `autoMigrateRuntimeModels`; `knowledgebase` is
  migrated by `ragflow_server --migrate` only (`internal/dao/database.go` `InitDB`). The first api start left the
  column absent and the answer worker masked it. Remedy: api stopped, one `docker compose -f docker/compose.go-app.yml
  run --rm --no-deps api --migrate -f /ragflow-go/lab-conf/service_conf.yaml` (rc 0, `migrate.txt`), column
  `structure_published text NULL`, 27 datasets, 0 non-NULL. Every future deploy that adds a fork column needs the same
  `--migrate` before the server modes.
- **Recreate** api → admin → ingestor (`--no-deps --pull never --force-recreate`), all three on `b1c433c1…`. The answer
  worker's masked `knowledgebase` list no longer names `structure_published`. Smoke 4/4 (`deploy_smoke.txt`): 4 workers
  ready; TCM 6.4 s, Psychology 1.1 s, music 1.0 s, 30 chunks each; TCM reranked 18.4 s, top 0.8948/0.8406/0.836 (as
  r34/r35); log scan 0 in all three services. The one `refus` match is the known admin heartbeat race at start.
- **O6 (RC-40 data step):** the 3 text collections lacked `source_doc_ids`, `source_id`, `doc_ids_kwd`. Created with
  Qdrant's REST `PUT /collections/<c>/index?wait=true` `{"field_schema": "keyword"}`, the request the fork's
  `ensure_filter_indexes` sends for a missing field (deviation: the vendored script needs a lab service_conf for the
  sidecar settings, whose earlier copy is gone; the REST call is the same request). 9 created (TCM 1.7-1.8 s each,
  others 0.1 s); read back: all 3 keyword on each collection (`o6_apply.txt`).

## 12. Gate 8 (post-deploy) (2026-11-05 02:35-02:46 UTC)

- **Vision ingest** (`deploy/vision/`): dataset `1ed5d597…` from r35's deploy request (Docling, Yang PDF pp. 29-43, sha256
  `93ac4dcd…`, read from lab MinIO), COMPLETED in 300 s, 47 chunks (as r34/r35). 7 vision points on pages 41-42, equal
  to r35's: page 41 framed (`crop [129, 0, 1072, 1356]`, stored 943×1356), page 42 unframed (930×1355), 5 regions.
  `NameError` 0 in the ingestor log, the document's `progress_msg` (NULL) and the task log; traceback/byte drift/panic 0.
  - `vision_region_skips`: not observable on this document. Go writes it into the step text only when `skipped > 0`
    (`forkrun/runner.go:536`); here the step texts are "indexed 40 chunks" / "indexed 7 chunks". The result was
    validated by `visioncanonical` (a malformed report fails the step). UNVERIFIED that the field was present.
- **Enrichment lane** (the P3 stub procedure, `deploy/enrich/`): run0 cap 0 → `lane: capped (calls 0, … candidates 3,
  cap 0)`, 0 stub requests, 34 groups; cap 3 → same row done, 3 stub adjudication hits, 3 decisions, stamped
  `7.vlm1.f316c2c5b6`, 37 groups (P3's result exactly). Revert: config equal to the pre-r36 backup; cleanup 0 points,
  rows, decisions, inventory; token deleted.
- **Agentic KB-wide compiled-expansion turn: not run.** The lab stub cannot emit tool calls and the TCM dialog has
  `reasoning` false (§9 item 4). Covered instead by: the column present and no longer masked, and `test_canonical_answer`
  A1/A2. Open.
- **Cleanup:** vision throwaway deleted through Go (code 0): collection 404, 0 text points, 0 document/kb/inventory rows,
  0 active ingestion.
