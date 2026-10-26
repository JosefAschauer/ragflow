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
