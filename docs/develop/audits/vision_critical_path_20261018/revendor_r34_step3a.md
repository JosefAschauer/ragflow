# Re-vendor r34 step 3a: implementation evidence

Status: 2026-10-26, implementation of `revendor_r34_step3a_design.md` (v3) on branch `revendor/r34` (worktree
`/home/jo/rf/ragflow_go-revendor-r34`). Not deployed; gate 8 (S3b step-0 harness, throwaway dataset) and every lab-data
step (design §5, §6) are the main agent's. Raw logs: `revendor_r34_step3a/` next to this file.

## 1. Impact checked

CodeGraph (`codegraph callers`, worktree index synced first) for every symbol changed:

| symbol | callers |
|---|---|
| `checkNeighbourFetch` (forkquery/shapes.go) | `serveQdrant` (gateway.go); also the S3b classifier overlay `docs/.../s3b/zz_s3b_classify_test.go` (found by the all-unit build, updated) |
| `checkPayloadIndex` (forkindex/gateway.go) | the `routes` table (method value, gateway.go:487) |
| `checkVisionPoint` | `checkVisionUpsert`; `docEnabled` writers: `New` (gateway.go:261), `serveDocumentStatus` (state.go:223) |
| `serverErrorResponse`, `codeIs401` (forkquery/route) | `errorAnswer`, `BodyTooLarge`, `routeException`, `methodNotAllowed`, `ServeHTTP` |
| `validate.ServerErrorResponse` | `DatasetRouteError`, `DocumentEarlyError`, tests |
| `decideVision` | `resolver.serve` (route.go:296) |
| `mapAutoMetadataConfig` | `ApplyDatasetExt`, `CreateDatasetBlock` |
| `ApplyDatasetExt` / `CreateDatasetBlock` | `updateForkDatasetPass` / `CreateForkDataset` (the only writers the ext refusal reaches), golden runner |
| `DatasetParserConfigBlock` | `planForkDatasetConfig`, golden runner |
| `PlanVisionGuard` | `planForkDatasetConfig`, golden runner |
| `ApplyConfigWrite` | `propagateForkVisionSettings`, `applyForkVisionToggle`, `applyForkKB`, `recheckWritten`, golden, ports tests |
| `mergeDocumentParserConfig` | `planDocumentPatch`, `configDelta.merge`, golden |
| `forksettings.GetParserConfig` | `DatasetChunkMethodBlock`, `chunkMethodSteps`, `DatasetParserConfig` (create, `dao/migration.go` backfill), tests |
| `ErrAudioDefaults` (removed) | `fork_routes.go forkConfigError`, `fork_document_update.go`, `dao/migration.go` (all updated) |
| `runForkVisionSteps` | `updateForkDatasetVision` |
| `check_vision_models` | `Worker.handle` (canonical_query.py) |
| `LLMCacheAdapters` | `install_chat_adapters`, tests |
| `error_body` | `Worker.handle` (canonical_answer.py) |
| `safe_name` | `audit`, `plan_update`, `regular` |
| `set_task_language` | `index` |

Serena was not reachable from this agent (its MCP tools are not in the tool set); CodeGraph resolved the one
method-value site (`routes`). The validate worker's protocol change reaches `validate.CheckAnswer`, `DatasetRouteError`
and their tests (grep for `StageExt`/`RefusedKey`, all updated).

## 2. What changed (design §3)

- V1 `vendor_tool.EXACT` + the four scripts; V2 `vendor_tool update --source /home/jo/rf/ragflow_p1 --commit
  e2261192e0b4de7d236115fd4da61c65d79ff891 --allow-lab-change` with the 134 paths of `plan_update_sim.json` plus the
  four scripts (138): 1,289 files, 19,170,022 bytes, 2 missing local imports (`deepdoc.vision.dla_cli`,
  `rag.svr.jina_server`), 0 `lab_change` records; dependency sets equal the simulation's.
- S1 `canonical_validate.py`: F-SET-15 replay in `Worker.dataset` (the second `exclude_unset` parse), route digests
  `3fb133d1…` (create) and `d9321ced…` (update_document; the cut point `UpdateDocumentReq(**req)` precedes every
  write, `reparse_blocked` included). The worker's own ext rule is removed (inv-176, below).
- S2 `error_body`: structured 401 only; `RouteCopyDriftTests.REVIEWED` digests `ba63150b…`, `e7d5d15f…`, line comments
  and the docstrings' cited lines re-pointed to the target.
- S3 `check_vision_models`: the fork's id set; S4 chunk mode `set_language(context.language)` before
  `build_chunks`; S5 `LLMCacheAdapters(gateway, is_error_answer)` with the vendored `_is_llm_error_answer`; S6 docstring.
- S7 settings generator ported (§4 below); S7b `VisionStub.patch_layout` (jina-v4), the two F-Q-10 cases exact,
  determinism text; S8 both goldens regenerated in the lab image (`gen_run.sh`, `--network none`).
- G1 A4 admitted in `checkNeighbourFetch` (own counter `vision_late_vectors`); G2 inv-200 filter indexes (text and
  vision `/index` checks); G3 vision `available_int` follows `docEnabled`; G4 structured 401 in
  `forkquery/route/answers.go` and `forksettings/validate/route.go`; G5 the id set in `decideVision`; G6 settings ports
  (§5); G6b store-step order and texts; G7 VG2 lab fix retired (`q1_lab_answers.json` and `runLabFix` deleted, VG2
  through the worker), the four `meta_data_filter` rows' fork text; G8 RC-27 comment.
- T list (design §3 T) done; README module list (one process per module, 32 modules); enumeration §6.1 corrected;
  `go_lab_rebase_prompt.md` invariants (records none, inv-200 index list, F-V-1 vision availability, A4 shape, VG2,
  inv-176 ext, F-SET-1/11 wording, inv-177 401).

### Beyond the design's named files (stated, not discovered)

- **inv-176 (the ext set)** is on the audited list, but a port confined to `internal/forksettings` cannot give parity:
  the validator worker's own ext rule refused the two admitted keys as `unknown_field`, and Go never wrote the
  `similarity_threshold`/`vector_similarity_weight` columns. Single-path port: the worker answers the dump's `ext`
  unfiltered (`canonical_validate.py`, `VALIDATE.md`), Go applies `forksettings.DatasetExtFields` (the fork's
  `_dataset_ext_fields`, refusal code 102 as the routes' `get_error_data_result`), and `CreateForkDataset` /
  `updateForkDatasetPass` write the two columns (create: an `Updates` after the insert, because GORM leaves a zero of
  a defaulted column out of the INSERT). The worker's `stage: ext` refusal outcome is gone from the protocol
  (`validate.CheckAnswer` now rejects it fail-closed; `route.go`, `route_test.go`, `validate_test.go`,
  `validate_integration_test.go`, `fork_routes_test.go` follow). Writers the new refusal reaches: `CreateForkDataset`,
  `UpdateForkDataset` (both pinned).
- **G1 coupling:** `docs/.../s3b/zz_s3b_classify_test.go` (the gate-8 replay harness) called `checkNeighbourFetch` with
  the old signature; updated to the new one, classifying A4 as `vision_late_vectors`. `classify.sh` re-run on the
  recorded music store log: 112 requests classified, refusal histogram equal to the committed `s3c_music_out.jsonl`
  (`revendor_r34_step3a/s3b_classify_music_out.jsonl`).
- **G4:** one more text-401 pin than the design listed: `route_test.go TestDecodingEdges` "rerank_id with 401"
  (now code 100 with the lookup's repr).
- **G7:** the meta_data_filter rows' `reason` text changed with their fork text (the fork now raises ValueError).
- **T:** `test_prodbug_evidence_text.py` cannot "compare with the manifest sha256" as the design says: its old blob
  (lab commit `c1c88e247`) is fork `d0cfeec38`'s bytes (`41e220d1…`), not the vendored file's (`068923e7…`, fork
  `109e9bfbf`). The digest is pinned as a named constant `FORK_BASE_SHA256` (the old record's value).
  `test_prodbug_qdrant_fork.py` does compare with the manifest (the vendored file is now the fork's own).
- **dao backfill:** `migrateForkSettingsBackfill` now completes an `audio` dataset (F-SET-11); its test's
  "cannot be completed" cell uses an unknown method instead. The migration ran once on the lab already.

## 3. Shape tables (input shapes × code paths, one pin per cell)

**G1 `checkNeighbourFetch` (vision collection by-id read)** — `gateway_test.go TestVisionLateVectorRead`:

| shape | path | pin cell |
|---|---|---|
| `with_vector: ["vision_late"]`, VG on / off | admitted, forwarded verbatim, counter `vision_late_vectors` | loop over visualGraph |
| answer point of another dataset | `checkPoints` refusal `RefusalNeighbour` | "a point of another dataset" |
| answer point of another document under `document_ids` | dropped from the answer | "document restriction" |
| `with_vector: true`, `["vision_dense"]`, `["vision_late","vision_dense"]`, `"vision_late"` (string) | refused `RefusalWithVector`, not forwarded | four named cells |
| `with_vector: ["vision_late"]` on a text collection | `checkRetrieve` refusal | "text collection" |
| `with_vector: false` (S25) | neighbour fetch, counter `vision_neighbours` | existing `TestNeighbourFetch*` cells |

**G2 `/index`** — text: `TestGatewayAdmitsTheForkSchemaBodies` (each of the 7 fields with its schema, and the count),
`TestGatewayRefusesNonForkSchemaValues` (`kb_id` integer, `available_int` keyword, `vision_context_only_b` on text),
`TestGatewayRefusesForeignRequests` "foreign index field" (`tenant_id`); vision: `TestVisionFilterIndexes` (each of the
6 admitted, count 6; `kb_id` integer, `available_int` keyword, `vision_context_only_b` keyword, `compile_kwd` (text
only), `tenant_id`, an extra key refused); text marker on vision: existing "text index on vision".

**G3 vision `available_int`** — `TestVisionUpsertCarriesDisabledDocumentAvailability`: disabled × {0 admitted, 1
refused}, enabled × {1 admitted, 0 refused}; missing value: existing "available missing".

**G4 401** — structured `code == 401` int / float → 401; `"401"` string, `true` → 100; repr naming 401 / unauthorized
→ 100 (both copies: `TestWorkerErrorFrameMapping`, `TestServerErrorResponse`, `ErrorBodyTests.test_branches`);
goldens "in-try exception mentioning Unauthorized", "embedding id containing 401 unknown"; rerank `r401`.

**G5 + S3 the vision id set** (Go `TestVisionIDSetIsTheForks`, worker `test_vision_models_must_match_the_forks_decision`):

| rows (pk order) | fork | Go plan | worker cell |
|---|---|---|---|
| legacy-only (`tenant_vision_retrieval_id` both) | lookup by id (lab cannot serve) | `RefuseVisionModel`, no worker | - (Go refuses first) |
| modern + legacy-different | `VisionSettingsConflict` (100) | no models | none passes, vision=True refused |
| modern + missing id | conflict (`""` member) | no models | same |
| modern + legacy-equal | vision, first row | `VisionConfig` | passes (pk order cell) |
| numeric id | one id, lookup fails, text-only | `VisionLookupError` | passes with lookup_error |
| list id | one id (`str(list)`), lookup fails | `VisionLookupError("'list' … rsplit")` | passes; vision None → missing |
| `[]` / `0` ids | `""` member, conflict | no models | none passes |

**G6b store steps** (`fork_vision_settings_test.go`): quantization + sparse change → quantize, then both wipes
(success); quantization fails → no wipe, the fork's text; second wipe fails → the text names the 3 vectors already
cleared; first wipe fails → "0 … already cleared"; the empty-dataset reset fails → the fork's reset text.

**S5 LLM cache** — stored `**ERROR**` value → miss (one GET); `set` of an error answer → no PUT, no error count; a
text containing `**ERROR**` not at the start → written and served.

**S4 chunk-mode language** — German task → `kind ergebnis`; English → `kinder ergebniss`
(`ChunkModeLanguageTests`, lab runtime).

**inv-176 ext envelope** — golden cells (accepted floats, bounds inclusive, `{}`, null (not validated), non-object,
unknown key, unknown keys sorted, >1, <0, bool, string, refusal before the mapping) plus service cells (create
refusal, out of range, pipeline in ext; update columns incl. 0, update refusal writes nothing; create stores 0).

## 4. S7: the settings generator at the target, and the DEVIATIONS decisions

Anchors ported: the ext block (`_dataset_ext_fields`, the refusal statement), `DocumentService.update_parser_config`
(docstring, `config = config or {}`, explicit raptor clear, `remove_keys` loop), the `update_document` route split
into merge (4 flag statements), the reparse precondition (`chunk_method`, `reparse_needed`, `reparse_blocked`), the
cut meta/name writes, the config write, the reparse block; the store steps moved to `_apply_vision_store_changes`
(new helper, defined with `_vision_schema_settings`; its call site asserted after the chunk-method block). New
defines: `_DATASET_EXT_FIELDS`, `_dataset_ext_fields`, `_auto_metadata_parser_fields`,
`flatten_document_parser_config_ext`; `OcrLanguage` hashed (the typed-ext `validated` tags of the recorded UI bodies
with tesseract `deu`). Go runners added/changed: `_apply_vision_store_changes`, the vision guard (`return` only), the
ext block (refusal tuple), the pure part (`remove_keys`), the PATCH recorder (`reparse_blocked`).

| entry | target | decision |
|---|---|---|
| F-SET-1 | `update_chunk_method`: `deep_merge(defaults, flatten(stored))`, `ext` removed | retired; Go ported (`ApplyConfigWrite` DefaultsFor) |
| F-SET-10 | `reparse_blocked` before the first write | retired; Go already planned it (recorder shows `reparse_blocked`) |
| F-SET-11 | `audio` base defaults; unknown method ValueError | retired; Go ported (`ErrAudioDefaults` removed) |
| F-SET-12 | `remove_keys` deletes the reset keys | retired; Go already did (`RemoveKeys`, now also `ext`) |
| F-SET-13 | only an explicit falsy `raptor` that leaves a truthy merge deletes | retired; Go ported |

`DEVIATIONS = {}`; the lab-rule mechanism (`lab_output`, `deviation`) stays for a future rule; the F-SET-11-specific
`lab_exception` is removed from the generator and from `golden_test.go`. The F-SET-17 empty-dataset reset is not run by
the golden (its store has no `drop_vision_idx_if_empty`): the lab's reset is its own record-based rule
(`planForkVisionSteps`), pinned by the service tests; stated in the helper's note.

## 5. G6 measured (the regenerated golden against unported Go)

`revendor_r34_step3a/g6_measure_forksettings.log`, `g6_measured_failures.txt`: 147 failing cells plus the structural
pieces/runner failures, every one on the audited list or a new target helper:

| helper | cells | item |
|---|---|---|
| document PATCH config path | 95 | F-SET-6 (ext), F-SET-10 recorder (`reparse_blocked`), F-SET-11 |
| update_dataset vision guard block | 16 | runner shape (store steps moved: F-SET-9/16) |
| update_dataset ext + auto_metadata_config block | 15 | inv-176, F-SET-14 |
| merge_document_parser_config | 7 | F-SET-6 |
| update_dataset parser_config block | 4 | F-SET-5 |
| get_parser_config | 3 | F-SET-11 (audio, ValueError) |
| DocumentService.update_parser_config (pure part) | 3 | F-SET-13, remove_keys |
| update_chunk_method | 3 | F-SET-1, F-SET-11 |
| update_dataset chunk-method block | 1 | F-SET-11 |
| `_apply_vision_store_changes` (no runner) | - | F-SET-16 |

Nothing beyond the audited list. After the ports: `./internal/forksettings/...` green (`g6_after_ports3.log`).

## 6. Gates

| gate | command | result |
|---|---|---|
| 1 | `python3 -B vision_sidecar/vendor_tool.py verify` | verified, 1,289 files, 19,170,022 bytes, 2 missing local imports (`gate1_verify_after_gate2.json`) |
| 2 | `/home/jo/.venv/bin/python -B -m pytest -q -p no:cacheprovider` on 13 named files (test_canonical, test_vendor, test_fork_settings_golden, test_retrieval_goldens, test_canonical_answer, test_canonical_index_chat, test_canonical_index_toc, test_canonical_index_language, test_prodbug_evidence_text, test_prodbug_qdrant_fork, test_prodbug_index_writers, test_canonical_query, test_canonical_validate) | 243 passed, 228 skipped (lab-only); verify again: verified, no `__pycache__` (`gate2_host_pytest.log`) |
| 3 | `pyright --project vision_sidecar/pyrightconfig.lab.json` (temporary `.runtime` link, removed) | 0 errors, 0 warnings (`gate3_pyright.log`) |
| 4 | one module per process over `test_*.py` (32), lab image, worktree and main-tree baseline | §6.1 |
| 5 | the 58 vendored fork pins of enum §7 incl. the script pin, lab image, `--network none`, inert config, scratch vendor copy | §6.2 |
| 6 | `go-lab-test.sh` (GO_LAB_BUILD=build-rc2) on forkquery, forkindex, forksettings, service/dataset, service/document | all ok (`gate6_packages.log`) |
| 6 | all unit (`go-lab-test.sh` without packages) | 145 packages ok; 1 FAIL: `docs/develop/audits/vision_critical_path_20261018/s3b` [build failed], pre-existing (the S3b overlay test file sits in a docs directory and only compiles inside a copy of `internal/forkquery`; its undefined names predate 3a) (`gate6_all_unit.log`) |
| 6 | `build.sh --go` in the builder on build-rc2 | `build-rc2/bin/ragflow_server` built; linker `Ubuntu LLD 20.1.8` (`readelf -p .comment`); `--api/--admin/--ingestor --help` in `ragflow-go-lab-app:local` print each mode's usage (rc 1, as the live binary's `--help`) (`gate6_build_go.log`, `gate6_help.log`) |
| 7 | mutants | §7: 18 Go + 10 sidecar + 2 vendor_tool, all killed |

### 6.1 Gate 4

`revendor_r34_step3a/gate4/` (`run_modules.sh`: one `python -B -m unittest -v <module>` per process in
`ragflow-go-lab-app:local`, the `suite_run.sh` mounts, the tree under test at `/sidecar` read-only; `summary.tsv` per
tree). 32 modules globbed, 32 run on each tree, each with its own `Ran N`. Worktree 1,146 tests, main tree (baseline,
`/home/jo/rf/ragflow_go/vision_sidecar` read-only) 1,144. Failures on both trees are the same and environmental only:
`test_q1e_window` 19 (docker not runnable inside) and `test_q1e3_prodbug` n8a (no `internal/` in the mount). The first
worktree run also failed `test_q1e_prod` 2 (the harness's vendored usage lines, fixed and re-run green:
`worktree_fix/`).

| module | worktree ran / skipped / failed | main ran / skipped / failed |
|---|---|---|
| test_answer_stub | 10 / 0 / 0 | 10 / 0 / 0 |
| test_auth_goldens | 2 / 0 / 0 | 2 / 0 / 0 |
| test_canonical | 33 / 1 / 0 | 33 / 1 / 0 |
| test_canonical_admit | 13 / 0 / 0 | 13 / 0 / 0 |
| test_canonical_answer | 93 / 2 / 0 | 93 / 2 / 0 |
| test_canonical_index | 29 / 0 / 0 | 29 / 0 / 0 |
| test_canonical_index_chat | 56 / 0 / 0 | 55 / 0 / 0 |
| test_canonical_index_language | 13 / 0 / 0 | 12 / 0 / 0 |
| test_canonical_index_toc | 35 / 0 / 0 | 35 / 0 / 0 |
| test_canonical_index_vision | 46 / 0 / 0 | 46 / 0 / 0 |
| test_canonical_plan | 34 / 0 / 0 | 34 / 0 / 0 |
| test_canonical_query | 60 / 0 / 0 | 60 / 0 / 0 |
| test_canonical_validate | 31 / 0 / 0 | 33 / 0 / 0 |
| test_chat_stub | 8 / 0 / 0 | 8 / 0 / 0 |
| test_fork_settings_golden | 27 / 0 / 0 | 25 / 0 / 0 |
| test_form_goldens | 2 / 0 / 0 | 2 / 0 / 0 |
| test_prodbug_evidence_text | 7 / 1 / 0 | 7 / 1 / 0 |
| test_prodbug_index_writers | 79 / 0 / 0 | 79 / 0 / 0 |
| test_prodbug_qdrant_fork | 2 / 0 / 0 | 2 / 2 / 0 |
| test_prodbug_qdrant_write | 18 / 0 / 0 | 18 / 0 / 0 |
| test_prodbug_rerank_refusal | 10 / 0 / 0 | 10 / 0 / 0 |
| test_prodbug_synonym_order | 6 / 0 / 0 | 6 / 0 / 0 |
| test_q1e3 | 106 / 1 / 0 | 106 / 1 / 0 |
| test_q1e3_prodbug | 67 / 0 / 1 (n8a) | 67 / 0 / 1 (n8a) |
| test_q1e_driver | 27 / 0 / 0 | 27 / 0 / 0 |
| test_q1e_prod | 102 / 0 / 0 (after the fix) | 102 / 0 / 0 |
| test_q1e_servers | 48 / 2 / 0 | 48 / 2 / 0 |
| test_q1e_window | 48 / 0 / 19 | 48 / 0 / 19 |
| test_retrieval_goldens | 13 / 1 / 0 | 13 / 1 / 0 |
| test_vendor | 22 / 0 / 0 | 22 / 0 / 0 |
| test_vendored_inv171 | 1 / 0 / 0 | 1 / 0 / 0 |
| test_w2a_step0 | 98 / 8 / 0 | 98 / 8 / 0 |

Count deltas: `test_canonical_validate` -2 (the lab ext-rule cells gone, the envelope and create-only vision cells
added), `test_fork_settings_golden` +2 (F-SET-5, F-SET-6), `test_canonical_index_chat` +1 (S5),
`test_canonical_index_language` +1 (S4); `test_prodbug_qdrant_fork` no longer needs git (it compares with the manifest).
The regeneration tests ran in the image: settings golden (two hash seeds) and retrieval golden (forward, reverse, seeds
4 and 8) byte-equal to the committed files.

### 6.2 Gate 5

`revendor_r34_step3a/gate5/` (per-file logs, `summary.tsv`): the 58 pin files of enum §7 (one pytest process each,
`ragflow-go-lab-app:local`, `--network none`, `RAGFLOW_CONFIG` = an inert service_conf, a scratch copy of the
vendor): **46 files green, 12 not runnable here; 1,062 tests passed, 55 failed, 2 skipped, 4 collection errors.**
Every failure and collection error is environmental (checked per traceback: no other exception kind occurs):

| reason | files |
|---|---|
| the fork's ES connection pool needs `es.hosts` (`KeyError: 'hosts'`; with a dummy host it times out connecting) | test_text_sparse_inv172 (2), test_structure_merger_inv172 (25), test_settings_prodbug_fixes (3), test_session_delete_null_id, test_ingest_prodbug_fixes, test_sse_producer_liveness, test_sse_response_timeout (collection) |
| MySQL / Redis on 127.0.0.1 refused (`--network none`) | test_heading_prefix_sparse_reconcile (4), test_search_pagination (1), test_dialog_service_chat_tail_round3 (10), test_dialog_service_nonstream_first_event (9) |
| `conf/public.pem` is not vendored | test_auth_hardening (1) |

The four allowlisted scripts' pins: `test_backfill_vision_page_sizes_inv206.py` 11 passed (loads
`scripts/backfill_vision_page_sizes.py` by path), `test_prodbug_text_vectors_store.py` 52 passed (its
`scripts.migrate_pb3_text_vectors` cells included), `test_qdrant_filter_indexes.py` 10 passed; the reconcile script's
cells in `test_heading_prefix_sparse_reconcile.py` need MySQL (4 of 15 failed as above). UNVERIFIED in the lab image
therefore: inv-172's own pins (text sparse, structure merger, reconcile apply), the chunk-route and SSE pins. They need the
fork's own test environment (its verify gate), not run here; gate 4 covers the lab's couplings to the same code.

## 7. Mutants (each on a scratch copy; Go overlays via `BUILDER_EXTRA`)

`revendor_r34_step3a/mutants/` (`go_results.tsv`, `sidecar_results.tsv`, each mutant's old/new text and log).

| id | change | pin that went red |
|---|---|---|
| MG1a | A4 admits any non-null `with_vector` | TestVisionLateVectorRead |
| MG1b | A4 counted as `vision_neighbours` | TestVisionLateVectorRead |
| MG2a | text filter index `compile_kwd` dropped | TestGatewayAdmitsTheForkSchemaBodies |
| MG2b | vision filter index `vision_context_only_b` dropped | TestVisionFilterIndexes |
| MG3 | vision `available_int` constant "1" | TestVisionUpsertCarriesDisabledDocumentAvailability |
| MG4a | forkquery text-401 rule back | TestGoldens (2 cases), TestWorkerErrorFrameMapping, TestDecodingEdges |
| MG4b | validator text-401 rule back | TestServerErrorResponse |
| MG5a | `tenant_vision_retrieval_id` fallback dropped | TestVisionIDSetIsTheForks (legacy-only, legacy-equal) |
| MG5b | `""` member not a conflict | TestVisionIDSetIsTheForks (empty list, zero) |
| MG6-FSET1 | defaults write top-level `{**defaults, **stored}` | TestGoldenCases (nested defaults, ext folded) |
| MG6-FSET5 | parent_child flattened unconditionally | TestGoldenCases (F-SET-5 cells) |
| MG6-FSET6 | stored `ext` not folded | TestGoldenCases (merge, PATCH ext) |
| MG6-FSET11 | `audio` without defaults entry | TestGoldenCases (audio) |
| MG6-FSET13 | no explicit raptor clear | TestGoldenCases ("empty raptor deletes") |
| MG6-FSET12 | RemoveKeys not deleted | TestGoldenCases (remove_keys, ext removed) |
| MG6-FSET14 | auto-metadata maps `fields`/`enabled` | TestGoldenCases (ext block) |
| MG6-INV176 | unknown ext keys admitted | TestGoldenCases (ext refusals) |
| MG6b | wipes before quantization (old order) | TestUpdateForkDatasetVisionStoreSteps, …RefusesBeforeAnySideEffect |
| MS1 | F-SET-15 replay dropped (lab) | test_create_full_dump_with_aliases_and_defaults |
| MS1b | create route digest back to the old one (lab) | test_route_functions_are_pinned (worker refuses to start) |
| MS1c | worker filters the ext envelope (lab) | test_ext_envelope_travels_as_validated |
| MS2 | `error_body` message test back | ErrorBodyTests.test_branches |
| MS3a | worker id set from raw `vision_retrieval_id` | test_vision_models_must_match_the_forks_decision |
| MS3b | `""` member not a conflict (worker) | same |
| MS4 | chunk mode sets no language (lab) | ChunkModeLanguageTests |
| MS5a / MS5b | cache serves / writes an error answer | test_an_error_answer_is_neither_served_nor_written |
| MS7b | `VisionStub.patch_layout` removed (lab) | test_goldens_are_what_the_vendored_route_answers (generator exits) |
| MV1a / MV1b | a script dropped from EXACT / `scripts/*.py` admitted | test_path_allowlist |
| (pre-3a lines) | the vendored usage call sites at their pre-re-vendor lines | test_q1e_prod.VendoredAssertionTests (2 red in the first gate-4 run, `gate4/worktree/test_q1e_prod.log`) |

Not mutated: the vendor-side behaviour pins that moved with the fork bytes (TOC F-T-3 retry, B3/B4/VG2, index-writer
re-baselines, tokenizer reset): their pins are the fork's own vendored pins (gate 5).

## 8. Open risks and not done

- Gate 8 and the lab-data steps (design §5, §6) are not run here (main agent).
- `canonical_answer.error_body` mirrors the fork's unguarded `getattr(e, "code", None)`: an exception whose `code`
  property raises now raises out of the handler, as the fork's does (pinned); in the answer worker that ends the
  process instead of answering. Reached only by an exception class with a raising `code` property.
- G5: a non-string `vision_retrieval_id` plans a lookup failure (text-only) without a lookup. For a list or dict of a
  canonical ref the frame's text is the fork's measured `'list' object has no attribute 'rsplit'`; for a scalar the
  fork's exception was not measured (it fails later in the name lookup), so the frame's text only names the value;
  the answer (code 0, text-only) is the same. The fork's MySQL lookup of a non-string name could match a
  numeric-looking model name by implicit cast. No lab data has a non-string id.
- inv-176: with both ext values wrong, the fork names the first in the request's order; Go names `similarity_threshold`
  first (a decoded object has no order).
- `validate_integration_test.go` (integration tier, real worker) was edited (ext envelope, F-SET-15, F-SET-3 flip) but
  not run: the offline builder has no lab Python. The same three requests ran through the real worker in gate 4
  (`test_canonical_validate`: `test_ext_envelope_travels_as_validated`, `test_create_full_dump_with_aliases_and_defaults`,
  `test_vision_selection_is_checked_on_create_only`, all green), which is the evidence for the edited assertions.
- `chunkMethodSteps` / `DatasetChunkMethodBlock` leave `req["parser_config"]` = the method defaults, where the fork sets
  it to `deep_merge(defaults, flatten(stored))`; the stored result is the same (the merge runs in
  `ApplyConfigWrite`'s DefaultsFor), and no Go reader takes `body["parser_config"]` after planning (checked:
  `fork_document_update.go`). The service's `DocumentEffects.CheckReset` is unchanged by 3a; only the golden's test
  double records `reparse_blocked`.
- Gate 4 found a stale vendored-line pin the enumeration missed (`harness/q1e_prod_retrieval.py` usage call sites);
  re-pointed, and the two prose cites of the same lines (`q1e_driver.py`, `w2a_step0.py`). Other harness cites into
  `rag/nlp/search.py` are descriptive and not re-pointed: `gen_retrieval_goldens.py:815-824, 1175, 1449`,
  `q1e_data_gates.py:12, 18, 557, 619`, `q1e_driver.py:1426`, `q1e_fq20_recompute.py:62`, `w2a_step0.py:95`.
- Records not updated here: ledger checkpoint, production bug register lab-status lines, `revendor_r34_plan.md`
  status (design §7); left to the main agent with the gate-8 results.

## 9. Diff review r1 (`review_revendor_r34_step3a_diff_r1.md`, codex gpt-6-astra + reviewer pass: SHIP WITH FIXES)

Each finding checked by the main agent.
- F1 (raw logs gitignored by `*.log`): fixed, `d63f29fa5` force-adds all 164 (235 files tracked; the one secret-pattern
  hit is the fixture `password=password`).
- F2 (gate 8 not run, A4 response size unmeasured): open; gate 8 runs before the merge.
- F3 (`error_body` unguarded `getattr`): recorded above (fork behaviour, edge input); not changed.
- F4 (VG2 golden case name still says "the fork appends the cross-document neighbour" while it pins the opposite):
  recorded; the name is renamed at the next regeneration of `q1_retrieval_goldens.json`.
- F5 (`docs/.../s3b/zz_s3b_classify_test.go` breaks every all-unit `build.sh --test`, pre-existing since
  `66c4076a9`): not in this slice; a build tag is the fix (recorded in the ledger checkpoint as a lab test defect).
- F6 (G3 pinned only on the Go side; no index-mode sidecar cell for a disabled document's vision `available_int` 0):
  recorded as a test gap; the wiring is read as correct (`canonical_index.py:550-570` routes `get_by_id` to the
  gateway's `document_status`).

## 10. Gate 8 (design §4 item 8; run 2026-10-26 17:04-18:05 UTC)

Raw outputs: `revendor_r34_step3a/gate8/` (`api/`, `backfill/`, `harness/`, `replay/`, `tcm13/`, `cleanup/`, the
scripts and compose overrides in `tools/`, the running log `gate8_progress.md`). The lab service_conf used by the
backfill holds the lab MinIO password and stays in the session scratchpad (not committed).

**Outcome.** (a) sidecar side of RC-28 on sized page points: **PASS**. (b) G1 through the Go gateway checks: **PASS**.
The design's other gate-8 criterion, all 13 TCM turns on the worktree with a same-day main-tree control at PASS 13/13:
**FAIL** on the worktree (control PASS 13/13); see 10.6. That result blocks the merge until it is ruled on.

### 10.1 Preflight
`ingestion_task`: COMPLETED 112, FAILED 8, STOPPED 2, none RUNNING; `free -g`: 26 GiB available (swap 7/7 used).
Worktree on `revendor/r34`. No api/admin/ingestor recreate; the live binary dir was not touched.

### 10.2 Throwaway dataset through the lab Go API (deployed old Go + old sidecar)
- Client: a helper container in the api's netns (`tools/labapi.sh`), token `tcm-copy-api-token` (tenant
  `18ae692a25c011f0b40b0242ac140007`, `dialog_id` NULL) on stdin only.
- Config: TCM's `fork_dataset_profile.parser_config` (`api/tcm_profile_parser_config.json`) with the vision keys
  unchanged, and: `graphrag.use_graphrag`, `raptor.use_raptor`, `artifact_enrichment_enabled`, `visual_graph_enabled`
  false (no LLM stage; no graph is built), `pages [[29,43]]` (Yang, *Chinese Herbal Medicines*, chapter 2), the stored
  `tenant_llm_id` / `tenant_vision_retrieval_id` left out. `embedding_model` `jinaai/jina-embeddings-v4@default@HuggingFace`
  (the tenant has no default; its HuggingFace instance is `http://model-egress:18080`). Go's create stored
  `tenant_vision_retrieval_id` `2c388462…` itself (the design's "none has it" inventories the pre-existing datasets).
- Attempt 1 (kb `f31af30df0d74c7787c0a374b6929661`, doc `447a52b1fb87406f9b55f47845b9ac73`): ingest FAILED
  `fork profile: stage not admitted: vision:adaptive_scope, parent_chunks` (the deployed Go admits neither stage);
  deleted through the API (code 0, `success_count` 1), no collection created (`api/attempt1/`).
- Attempt 2: kb **`e1a25f31e0e44c0ebd2726856bae2ccd`**, doc `aaefbf390409493fad5864e0571475bc`, with also
  `vision_adaptive_scope` false and `parent_child.use_parent_child` false. Source = the TCM document
  `f177f224ff4d1472f44bd2349210acf1` read from lab MinIO (`mc cat`, sha256 `93ac4dcd…`). `POST /documents/ingest`
  17:14:57, COMPLETED 17:19:42, 43 chunks. Collection **`ragflow_18ae692a25c011f0b40b0242ac140007_e1a25f31e0e44c0ebd2726856bae2ccd_vision`**:
  18 points (9 page: pages 29, 30, 32, 34, 36, 38, 40, 41, 42; 9 region), 0 with `image_width`
  (`api/vision_points_before.json`).

### 10.3 Backfill (design §6 invocation, worktree vendored `scripts/backfill_vision_page_sizes.py`)
`tools/backfill.sh` + `tools/run_backfill.py`: lab image, `--user 0:1000 --cap-drop ALL --read-only`, network
`ragflow-go-lab_qdrant-go-private` only (qdrant-go, minio-go; it also carries mysql-go, which the conf points away
from: mysql `127.0.0.1:1`, redis empty), `/sidecar` = the worktree's `vision_sidecar` read-only, lab conf at
`/conf/service_conf.yaml` via `RAGFLOW_CONFIG`, `DOC_ENGINE=qdrant`, `STORAGE_IMPL=MINIO`, `python -B`,
`PYTHONDONTWRITEBYTECODE=1`, every write under `/out` (scratchpad). The wrapper refuses any argv other than
`--collection <the throwaway>` and aborts unless the resolved endpoints are the lab ones; it printed
`PREFLIGHT qdrant=http://qdrant-go:6333 minio_host=minio-go:9000 bucket=ragflow-go prefix='' storage=RAGFlowMinio`.
- Dry run: `{'page_points': 9, 'would_write': 9}`, sizes 943×1355 (one 930×1355, two ×1356): the fork's single-bucket
  MinIO mode reads the Go layout `<kb>/<key>` as is (`backfill/backfill_dryrun.log`).
- Apply `--apply --log /out/backfill_apply.jsonl`: `{'page_points': 9, 'written': 9}`, 18 log lines (intent + done);
  afterwards 9/9 page points sized, regions unchanged (`api/vision_points_after.json`).
- `python3 -B vision_sidecar/vendor_tool.py verify` on the worktree after each run: verified, 1,289 files
  (`backfill/vendor_verify_after_*.log`); `git status` of `vision_sidecar/` clean.
- No other collection was passed; no other script applied.

### 10.4 Stub harness on a throwaway dialog (goal a)
- Dialog **`803d27958170481e8be62d43f88e09f3`** (`POST /chats`), a clone of the step-0 harness's dialog (TCM
  `7e44d1a3…`): `llm_setting` and `prompt_config` equal as JSON, the same `llm_id`, `rerank_id`, thresholds and
  `top_n`; Go resolved `tenant_llm_id` `2c389cc2…` and `tenant_rerank_id` `2c38846c…`, both TCM's.
  `dataset_ids` = [the throwaway]. (A first create was refused before the parse finished: code 102 "doesn't own
  parsed file".)
- Run: `s3b/compose.record.yml` as in step 1 (`/sidecar`, vendor `conf/`, `rag/prompts` from the worktree; the
  worktree's `s3b/record_answer_shapes.py` over the harness), `-e S3B_DIALOG=803d…`, four synthetic first-turn cases on
  pp. 29-43 (`harness/cases.json`), `--non-stream g8_ma_huang_gui_zhi`. Free by topology (stub chat; egress probes
  341 targets, 0 not in their wanted state, before and after; rerank control ok before and after).
- Result **PASS 5/5** (`harness/step0_summary.txt`): 41 chat calls per turn (G1 39), all stub rows matched.
- Patch grounding: `Patch grounding: localized 8/8 page candidates, 0 without a patch layout` once per turn (5);
  `grounded_bbox` present in the records.
- A4 (`POST …_vision/points`, `with_vector: ["vision_late"]`, 8 ids): 5 reads, all HTTP 200, `resp_bytes`
  9,486,295-9,486,296 (about 1.19 MB per page point).
- `skipped image load failure` 0; `traceback|byte drift` 0 (one `RuntimeWarning … enable tracemalloc to get the object
  allocation traceback` line); one `ERROR asyncio Task was destroyed but it is pending!` at worker shutdown, also once
  in each of the step-1 and control runs of this morning (pre-existing shutdown artefact).

### 10.5 Replay through the Go gateway checks (goal b)
`s3b/classify.sh` in the worktree (the overlay `zz_s3b_classify_test.go` on a copy of the worktree's
`internal/forkquery`, `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc2`, `TMPDIR` in the scratchpad) over the
recorded store log, scope = the throwaway dataset, `vision: true`, `visual_graph: false` (its stored value):
- **305 requests classified, 0 refusals**; A4: **5/5 admitted as `vision_late_vectors`** (the name the live gateway
  counts with `e.admit("vision_late_vectors")`, `gateway.go:228`); also text `exists` 120, S30 65, S29 30, S21 20,
  doc-meta S26 10, vision `exists` 25, S19 5, S20 5, `info` 10, S1 5, S2/S10/S13/S15 5 (`replay/r34g8_out.jsonl`).
- The worktree's live route checks every vision `POST /points` with `checkNeighbourFetch` regardless of the
  delegation's `VisualGraph` (`gateway.go:216-235`), as the overlay does.
- Negative control: seq 13 with `with_vector: ["vision_dense","vision_late"]` -> `refusal: with_vector`. (The second
  mutant set `with_payload: true`, which the recorded body already had: it tested nothing.)
- Size against the cap: largest A4 response 9,486,296 B vs `maxRequestBytes` 64 MiB = 67,108,864 B (`gateway.go:64`,
  applied to the relay response at `:306`): 14 %. The throwaway has 9 page points; a TCM read at the dialog's
  `vision_grounding_topk` 25 is larger. Measured read-only on lab qdrant-go, the same body shape for 25 TCM page
  points (`with_payload: true`, `with_vector: ["vision_late"]`): 28,041,490 B (42 % of the cap), late lengths 32-771
  tokens (`api/tcm_a4_probe_status.txt`). Not measured: the largest page points of TCM or other datasets.

### 10.6 The 13 TCM turns (design: PASS 13/13, worktree vs same-day main control) — FAIL on the worktree
`tools/compose.r34_g8tcm_wt.yml` / `…_main.yml` (step 1's overrides, new output dirs), `w2a/cases.json`, run one after
the other (`tcm13/`).

| | control (main tree) | worktree |
|---|---|---|
| result | PASS 13/13 | FAIL, 1 of 13 turns run |
| sinusitis_a | 56 chat calls (G1 54), text-only grounding calls 29 | stopped at the harness cap (`paid_call_cap`, `CALL_CAP` 100): 100 G1 attempts, 75 of them with no image (control 29), the 22 two-image and 3 one-image calls identical |
| `skipped image load failure` | 16 (as step 1) | 0 in the turns that ran |

The remaining turns on the worktree (`--only` the other 10 stream cases, `--non-stream low_back_followup`):
sinusitis_b PASS (96 chat calls, text-only 69; control 50 calls, 28), lung_qi_herbs PASS (60, 33; control 54, 27),
herpes_table PASS (42, 15; control 42, 15), stomach_meridian_chart FAIL at the same cap (105 calls, plus 1 stub MISS
on `gen_json_validated` after the cap), the other 7 not run (the run stops at a failed turn). So the worktree's
grounding fan-out grows in 3 of 4 measured turns, twice past the harness's paid-spend cap of 100 calls per turn.

Reading: only the text-only grounding calls grow; the image calls and their bodies do not. Root cause and the
measurement of all 13 turns: 10.9. (Corrected: an earlier text here said the control never prints `Grounding region
budget`; it prints it 7 times in `tcm13/control/worker_stderr.log`, and `efc6763e0` was already in the old vendor
`d0cfeec38`.) Not changed: the committed `CALL_CAP` (a spend guard of the harness).

### 10.7 Cleanup (through the Go API)
`DELETE /chats {"ids":["803d…"]}` code 0 `success_count` 1, `GET /chats/803d…` 404 (the row stays with `status` 0,
Go's soft delete). `DELETE /datasets {"ids":["e1a25f31…"]}` code 0 `success_count` 1, `GET` 404. Both vision
collections (attempts 1 and 2) 404; text collection `ragflow_18ae…` 0 points of either kb; 0 `knowledgebase`,
`fork_dataset_profile`, `document` rows; 0 MinIO objects under either kb prefix. The 2 `ingestion_task` rows of the two
documents survive (as in F-h). `ingestion_task` totals after: COMPLETED 113, FAILED 9, STOPPED 2.

### 10.8 Not run / caveats
- The 7 TCM turns after stomach_meridian_chart and `sinusitis_a#non_stream` at the committed cap: not reached; all 13
  measured under the scratch cap in 10.9.
- G1 through the live Go gateway: no free harness reaches it (design §9); the replay runs the gateway's checks, not its
  relay or the live counter.
- Live paid turns: not run (not approved).
- One stray read-only `curl` from the host to `127.0.0.1:6333` (a GET of the then-nonexistent throwaway collection)
  reached **production's** Qdrant on its host-published port and was answered 404 (read-only, no write); every other
  Qdrant call went to qdrant-go on the lab network.
- The two stages the deployed Go refused on attempt 1 (`vision:adaptive_scope`, `parent_chunks`) are on the ledger's
  deferred-refusal list (`docs/develop/go_migration_execution.md:609ff`, operator 2026-10-08).

### 10.9 Follow-up: root cause and all 13 TCM turns under a scratch cap

**Root cause (main agent's analysis; not re-investigated here).** Retrieval is identical between the worktree and the
control runs; the difference starts at section grouping. Fork `0626b62bc` (inv-201, "TCM forms section groups again")
is in the target and live in production since 2026-10-24: in the worktree sinusitis_a has `prompt_chunks` 176 against
54 in the control. The growth of the text-only grounding calls is the target's intended behaviour, so the harness's
D18 budget (`CALL_CAP` 100, "~50-60 calls per TCM turn") is stale against the target.

**Run.** The worktree sidecar, stub mode (free by topology), all 13 turns of `w2a/cases.json` including both
non-stream repeats. The harness used is a **scratch copy** of `s3b/record_answer_shapes.py` with `CALL_CAP` 300 and
`ATTEMPT_CAP` 450 (diff `tcm13/worktree_cap300/cap300.diff`: those two lines only), bound over
`/sidecar/harness/w2a_step0.py` by the override `tcm13/worktree_cap300/compose.r34_g8tcm_cap300.yml`. The
committed harness, `vision_sidecar/harness/w2a_step0.py` and `test_w2a_step0.py` are unchanged; the committed cap
stays 100 (the paid-run ceiling; raising it is the operator's decision). No lab data written, no app container
recreated.

**Result: PASS 13/13** (`tcm13/worktree_cap300/tcm_cap300_driver.log`): rerank control ok before and after, egress
probes 341 targets, 0 not in their wanted state, before and after; `skipped image load failure` 16 and 17 traceback
lines (the image-load 404s), both the same as the control's; 0 stub MISS; slowest turn 85.3 s; worker peak VmHWM
2,218 MiB. No turn fails for a reason other than the cap. Image batches and text-only calls are from the turn's
`Grounding map-reduce` line, `prompt_chunks` from `Multimodal preflight image budget`; in every row G1 = image
batches + text-only calls.

| turn | worktree G1 | control G1 | text_only_calls wt / ctl | image batches wt / ctl | prompt_chunks wt / ctl | result wt (cap 300) | failures |
|---|---|---|---|---|---|---|---|
| sinusitis_a | 148 | 54 | 123 / 29 | 25 / 25 | 176 / 54 | PASS | - |
| sinusitis_b | 94 | 48 | 69 / 28 | 25 / 20 | 110 / 48 | PASS | - |
| lung_qi_herbs | 58 | 52 | 33 / 27 | 25 / 25 | 65 / 54 | PASS | - |
| herpes_table | 40 | 40 | 15 / 15 | 25 / 25 | 41 / 41 | PASS | - |
| stomach_meridian_chart | 103 | 43 | 78 / 18 | 25 / 25 | 159 / 50 | PASS | - |
| insomnia_acupoints | 265 | 49 | 240 / 24 | 25 / 25 | 296 / 51 | PASS | - |
| governor_vessel | 135 | 41 | 110 / 16 | 25 / 25 | 165 / 48 | PASS | - |
| citri_semen | 51 | 47 | 26 / 22 | 25 / 25 | 56 / 51 | PASS | - |
| qi_blood_stagnation | 114 | 53 | 89 / 28 | 25 / 25 | 165 / 53 | PASS | - |
| nieren_meridian_de | 197 | 47 | 172 / 22 | 25 / 25 | 256 / 54 | PASS | - |
| low_back_followup | 82 | 56 | 58 / 32 | 24 / 24 | 86 / 60 | PASS | - |
| sinusitis_a#non_stream | 148 | 54 | 123 / 29 | 25 / 25 | 176 / 54 | PASS | - |
| low_back_followup#non_stream | 82 | 56 | 58 / 32 | 24 / 24 | 86 / 60 | PASS | - |

Worktree G1: max 265, range 40-265; chat calls max 267, range 42-267; text_only max 240, range 15-240; control G1 range 40-56

The control's sinusitis_b has 20 image batches (worktree 25), so for that turn the image batches are not identical; in
the other 12 turns they are. Under the committed cap (100 calls) 7 of the 13 worktree turns would stop (G1 > 100 or
chat calls > 100: sinusitis_a and its repeat, stomach_meridian_chart, insomnia_acupoints, governor_vessel,
qi_blood_stagnation, nieren_meridian_de; sinusitis_b at 96 calls is under it). A paid TCM turn on the target makes up
to 267 chat calls (control max 58).

## 11. Deploy (design §5; 2026-10-26 20:49-21:10 UTC, operator go-ahead)

Raw outputs: `revendor_r34_step3a/deploy/`.

- **Preflight:** `ingestion_task` COMPLETED 113 / FAILED 9 / STOPPED 2, 0 RUNNING; host 24 GiB available.
  - Backups in `/home/jo/rf/ragflow-go-lab/backups/`:
    - `ragflow_server.20261026_pre_r34`: sha256 `be8a7340…`, the S3c binary.
    - `service_conf.go-lab.yaml.20261026_pre_r34`.
    - `ragflow_go_20261026_pre_r34.sql.gz`: dump completed 20:49:33.
  - Qdrant snapshots of all 14 lab collections, all `ok` (`qdrant_snapshots_pre_r34.txt`; inside qdrant-go's storage).
- **Step 2:**
  - Build: `build.sh --go` in the offline builder on the `build-rc2` root, source = worktree at `969a673ea`.
  - Linker: Ubuntu LLD 20.1.8. `--help` for the default, `--api`, `--admin` and `--ingestor` modes prints usage, exit 1 (the documented help exit).
  - Installed by rename (sha256 `52390f31…`) at 20:52:09; api, admin and ingestor recreated.
  - The 4 workers are ready; their import times match S3c.
  - Smoke 4/4, HTTP 200, code 0, 30 chunks each:
    - TCM 16.7 s, Psychology 6.2 s, music 4.2 s (top 0.0107/0.0105/0.0103);
    - TCM reranked 25.2 s, top 0.8948/0.8406/0.836.
  - Log scan 0 in all three services.
  - `l14_probes.sh` PASS: 3 expected reachable, 337 blocked, 0 unexpected in the gating section. The 7 `UNEXPECTED` lines are in the non-gating gateway-sshd section, where the result is stricter than declared.
- **Step 3:**
  - Main (`1535029df`, 4 register-only commits ahead of the branch base, no file overlap) merged `revendor/r34` as `b1ca2e4a2`.
  - `vendor_tool verify` true (1,289 files). Recreated at 20:57:59; 4 workers ready.
  - Smoke 4/4: TCM 11.9 s, Psychology 3.3 s, music 3.6 s, TCM reranked 23.2 s, top 0.8947/0.8406/0.8359. Log scan 0.
- **Throwaway vision ingest:**
  - Dataset `e6b5c822…`, gate 8's settings, Yang PDF pages [[29,43]]. Created a new collection; COMPLETED, 47 text chunks (gate 8 on the old stack: 43).
  - 10 vision points, all on pages 41-42: 2 page points and 8 region/caption points.
  - Range 1 (pages 29-40) made no `/pooling` call (jina-hf-runtime log); gate 8's old-stack run made 7 for that range.
    - pdfplumber: pages 29-40 have 2,953-4,746 native chars and 0 images each, and their 40 chunks are all text.
    - So `build_vision_points` drops them as source-proven native prose, and `run_vision_sidecar` returns "native prose is text-index only". That is the designed outcome.
    - The old stack's 7 page units (29, 30, 32, …, 40) are most likely the random per-page language sample that F-D6-2 (`pdf_parser.py` `_stride_sample`, `KMeans random_state=0`) made deterministic. This is not proven: the old run's sidecar log is gone.
  - Deleted through the Go API: GET 404, vision collection 404, 0 text points, 0 kb/document/inventory rows, 0 RUNNING.

### 11.1 Defect found at the deploy: the vendored target lacks the RC-28 writer fix

- The two page points were written with `image_width`/`image_height` 1072×1395. The stored page images they name measure 930×1355 and 943×1356 (backfill's `image_size`, read-only; `deploy/measure.py`).
- The target `e2261192e` predates fork `88c02dfb0` ("a page point stores the size of the image it stores, read after autocrop and padding", 2026-10-26 10:42, deployed in production 13:53).
- So every lab vision page ingested from now on carries the pre-autocrop size, and patch grounding uses a wrong grid on it.
- Points ingested before the deploy are unsized, and the backfill sizes them from the stored image, which is correct.
- Remedy: take `88c02dfb0` into the lab vendor. Until then, no lab vision ingest.

### 11.2 Remedy: vendor update to fork 88c02dfb0 (RC-28 writer fix)

- `vendor_tool update --source /home/jo/rf/ragflow_p1 --commit 88c02dfb0658ed8774b870ff51773c88b20b24df`, with
  `--path` for `rag/svr/task_executor.py` and `test/unit_test/rag/svr/test_task_executor.py`. Between e2261192e and
  88c02dfb0 the fork changed only docs and the unvendored `scripts/verify_vision_rebase.sh` besides these two files.
  - `verify` true: 1,289 files, `source_head` 88c02dfb0, 0 lab changes.
- **Tests:**
  - Vendored `test_task_executor.py` on a scratch copy in the lab image: 74 passed.
  - Mutant: `task_executor.py` restored to e2261192e fails the autocropped and aspect-padded inv-206 cells; the plain cell passes, as it should.
- **Goldens:** `fork_settings_golden.json` and `q1_retrieval_goldens.json` regenerated with `gen_run.sh`. Each differs from the committed copy only in the fork commit id.
- **Lab suite, one module per process:** all OK except `test_q1e_window`, which has 19 failures: `docker` is not runnable in the `--network none` suite container. Main fails identically, so this is environmental.
- **Go:** forksettings, forkquery (labdata, route, worker), service/dataset and forkindex all ok on `build-rc2`.
- **Review:** `review_revendor_r34_writerfix_r1.md` (codex gpt-6.1-sol): SHIP. Its one Low finding, a stale comment in `gen_retrieval_goldens.py:233`, is fixed.

### 11.3 Writer fix deployed (2026-10-26 21:42 UTC)

- **Deploy:** main fast-forwarded to `869b8b736` (writer fix `467f20be0`, paid cap 300/450 `869b8b736`); `vendor_tool verify` true (`source_head` 88c02dfb0).
  - api, admin and ingestor recreated at 21:42:34; the Go binary is unchanged. 4 workers ready.
  - Smoke 4/4, HTTP 200 code 0, 30 chunks each: TCM 15.2 s, Psychology 5.8 s, music 3.8 s. TCM reranked 34.7 s, top 0.8952/0.8406/0.8359 (rerank jitter of 0.0005 against step 3).
  - Log scan 0.
- **Throwaway ingest `b843217e…`** (same settings and PDF): COMPLETED, 47 chunks, 10 vision points. The page points carry 930×1355 (p. 42) and 943×1356 (p. 41), the sizes of their stored images.
  - Deleted through the Go API: collection 404, 0 points, 0 rows, 0 RUNNING (`deploy/writerfix/`).
- **Register:** RC-33 (grounding calls grow with section-group size) added as a candidate (`eea6c9a97`).

## 12. Lab data steps: dry runs (design §6; 2026-10-27)

Raw outputs: `revendor_r34_step3a/datastep/`. The runner is `run.sh` + `dry.py`: the design §6 invocation against the
main checkout's `vision_sidecar` (read-only), and it refuses every write flag. The preflight resolved `qdrant-go:6333`,
`minio-go:9000` and bucket `ragflow-go`. The scratch conf's `qdrant` section matches the live lab conf, and neither sets
`sparse_vocab_size`. `vendor_tool verify` was true after the runs (1,289 files).

- **inv-200 `ensure_qdrant_filter_indexes.py`:** all 12 lab text and vision collections lack every inv-200 index.
  - Production's TCM text collection already has the text set (read-only GET of its `payload_schema`).
  - So the lab now differs from production, and the labdata importer's schema check (`importer.go:1000`) would refuse a re-import until the lab gets the indexes too. This reverses the concern in design §6 / review r1 F10.
- **RC-28 `backfill_vision_page_sizes.py`:** 9 vision collections, 19,101 page points, would_write 19,101, 0 refusals.
- **inv-172 `reconcile_heading_prefix_sparse.py`:** scoped 0 in all 3 text collections. This is correct, not a scope defect:
  - The lab holds 0 points with `heading_prefix_kwd` (exact count, TCM collection 375,306 points).
  - Production's 27,483 such points all belong to KB `476a19c4…` (3 documents; read-only scroll in `prod_heading_docs.json`).
  - The lab holds 0 points of that KB and of those documents.
- **PB-3 `migrate_pb3_text_vectors.py`:** 5 points selected, all in `ragflow_b6d5c4fe…` (test datasets, 3 KBs), all with the same `evidence_sha256` (`pb3_selection.json`). An apply needs `--writes-paused`, so the lab api and executors must be stopped first.

### 12.1 Applies (2026-10-27 10:25-11:15 UTC; advisor verdicts A/B GO, C deferred then taken; operator OK, D21/D22)

The verdicts came from the advisor (Fable, read-only). The operator OKed them, and C was taken in this window after the operator's "restart whenever needed". The runner is `apply.sh` + `apply.py`. It keeps `dry.py`'s isolation and preflight, and admits only the three reviewed applies, with every path under `/out`. Refusal tests: an unlisted script, a backfill `--apply` without `--log`, a positional collection, and a `--selection` outside `/out`. Before each apply: 0 RUNNING in `ingestion_task`, and `free -g` 19-25 GiB available.

- **A, inv-200 indexes:** created on all 12 collections, 0 failed, 29.9 s (TCM text collection 12.3 s; `indexes_apply.log`).
  - A re-run without `--apply` reports `complete` on all 12, and every collection is green.
  - TCM text index point counts have the production shape: `doc_id` on 61,180 of 375,306 points, `knowledge_graph_kwd` on 314,126. Production has 140,960 and 400,930 of 541,890 (read-only).
- **B, RC-28 backfill:** `--apply --log`, 19,101 page points written in 9 collections, 0 refused, 5 min 25 s.
  - The log has 38,202 lines, intent and done per point (`backfill_apply.jsonl.gz`).
  - A re-run reports 19,101 `already_sized`.
- **C, PB-3:** the lab api, admin and ingestor were stopped. A fresh dry run gave the same selection, byte-equal.
  - `--apply --selection --backup --writes-paused`: 5 deleted, 5-line backup (`pb3_vectors_backup.jsonl`).
  - Services recreated 10:50:16 (api, admin, ingestor); `vendor_tool verify` true.
  - A dry run afterwards selects 0.
- **Smoke after:** 4 workers ready; 4/4 HTTP 200, code 0, 30 chunks each.
  - TCM 6.1 s, Psychology 2.5 s, music 1.1 s; TCM reranked 17.4 s, top 0.8947/0.8406/0.8359. Before the indexes these were 15.2 / 5.8 / 3.8 / 34.7 s (§11.3).
  - Log scan 0 in all three services, both right after the restart and after the harness.
- **13 TCM turns, stub mode on the live collections:** free by topology; the run never joins the answer-chat network.
  - Setup: main tree, the S3b recording harness with its cap aligned to the committed 300/450 (D20), `datastep/compose.tcm13.yml`.
  - Result: **PASS 13/13** (`datastep/tcm13/`). Rerank control ok before and after. Egress probes: 341 targets, 0 not in their wanted state.
  - G1 per turn equals the gate-8 cap-300 run (148/94/58/40/103/…/265). Slowest turn 41.7 s (gate 8: 85.3 s). Worker VmHWM 2,272 MiB.
  - `skipped image load failure` 16 and 17 traceback lines, the same as the control (image-load 404s).
- **Patch grounding on TCM:** no `Patch grounding` line in the 13 turns. Read as designed, not a defect:
  - The vision query returns full payloads (`with_payload: true`).
  - TCM's vision candidates are regions. `_ground_page_candidates` returns silently when no sized page candidate is in the list (`search.py:906-913`).
  - The 200 page records in the answers have `grounded_bbox` `[]`, so they are page companions added after grounding.
  - Production shows the same on TCM (register RC-28: 70 page vs 2,586 region candidates). The writer and backfill are proven on the gate-8 throwaway, which localized 8/8.
- **Snapshots:** the 14 pre-r34 snapshots were deleted, 20.9 GB (`snapshot_delete.txt`).
  - Two older snapshots of the TCM text collection remain (2026-10-15, 2026-10-17, 4.39 GB each). They predate r34 and were not taken by this work, so they were kept.
