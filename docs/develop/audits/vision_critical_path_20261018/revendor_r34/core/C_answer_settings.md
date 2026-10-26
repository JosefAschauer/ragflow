# Fork C raw: answer + settings copies (r34 second pass)

Read-only. Current vendor = `vision_sidecar/vendor` (worktree fb7ad743c); target = `scratchpad/enum/sim/vendor` (= e2261192e for the 134 paths).

Scripts (not in the repo): `/tmp/claude-1000/-home-jo-rf-ragflow-go/bfdc8f57-7092-4f0b-9631-ca6d66d082f9/scratchpad/core/C/{symdiff.py,anchors.py,async_chat.diff,das.diff}`.

Method: `core/changed_syms.json` (symbol-level current vs target), `symdiff.py` (per-symbol unified diff),
`anchors.py` (re-implements every extraction anchor of `harness/gen_fork_settings_golden.py` `extract()`
non-fatally; run on both trees: current 77/77 OK, target 62 OK + 7 FAIL), `cmp` of whole files for unchanged
dependencies, grep for pins. Lab positions / pending commits from `revendor_r34/delta.tsv`. Files not in the delta
(`rag/graphrag/config.py`, `api/db/services/file_service.py`, `api/constants.py`, `rag/utils/web_search_conn.py`,
`_generation_params.py`, `conversation_service.py`, `user_service.py`, `tenant_llm_service.py`, `common/constants.py`,
`common/settings.py`, `common/misc_utils.py`, `common_service.py`, `vision_pipeline.py`) are identical at the target
(`cmp`, or absent from the 212-path diff).

## Inventory

| # | lab copy (file:line) | fork source (lab position) | pending commits | verdict | evidence | pin to change/add + mutant |
|---|---|---|---|---|---|---|
| C1 | `canonical_answer.py:467-605` `run_turn` (calls `dialog_service.async_chat(dia, msg, True, session_id=…, **req)`, `rag_agent(dia, msg, False, …)`, `DialogService.get_by_id`, `_extract_visible_answer`, `conversation_service.structure_answer`, `user_service.TenantService`, `_generation_params.pop/merge_generation_config`) | `dialog_service.py` (fork_digest@cc916f926) | 6f5cfe3c6, f65316eb6, cac6e0b38, 6a7dadf60, 0626b62bc, 14b4a7fed | UNCHANGED (copy); RE-VENDOR carries the behaviour | Signatures identical at target (`async_chat` :1189, `rag_agent` :4989 `(dialog, messages, stream=True, **kwargs)`); `_extract_visible_answer`, `DialogService.get_by_id` not in changed list; `structure_answer`/`TenantService`/`_generation_params` files identical. Event-shape changes are inside the vendored generators: inv-196 `_finished_answer_events` (think/visible/final split), inv-203 placeholder only for stream, inv-194/RC-26 stream penalties strip in `rag_agent` (target :5177-5182). `run_turn` consumes the same keys (`final`, `answer`, `start_to_think`, `end_to_think`) the target route does (§5: only the liveness/relay hunks differ in `session_completion`). Go relays event `data` opaque (`internal/forkanswer/contract.go:130`, `contract_test.go:152-160`). | fork pins `test_dialog_service_chat_tail_round3.py`, `test_dialog_service_nonstream_first_event.py`, `test_rag_tool_answer_round3.py` (enumeration §7) |
| C2 | `canonical_answer.py:36-41,128-163` `RELOCATED_COLUMNS`, `DROPPED_TABLES`, `narrow_models` | `api/db/db_models.py` (2d3c63ea4) | 6a7dadf60, 20e407852 | UNCHANGED | Only `Dialog.llm_setting` default (inv-202 b, target :1484-1486) and `Search` default `search_config.llm_setting` penalties 0/disabled (inv-195, :1675-1681) change; no model, table or column added or removed (`changed_syms`: only `Dialog`, `Search`). Go has no copy of the 0.7/0.4 Dialog default (grep `presence_penalty` in `internal/`: only request passthroughs). | none |
| C3 | `canonical_answer.py:191-202` `install_endpoint_check` (monkeypatches `TenantLLMService.model_instance`) | `api/db/services/tenant_llm_service.py` (identical) + `llm_service.LLMBundle` (462a10720) | 6fdb3e945, f65316eb6, 6a7dadf60, 2d6ed6e86, e2261192e | UNCHANGED | `tenant_llm_service.py` identical; `LLMBundle.__init__` not in changed list (changed: `async_chat*`, `_remove_reasoning_content`; new `_end_generation_on_error`, `patch_layout` which uses the already-built `self.mdl`), so every model construction still passes `model_instance`. | none |
| C4 | `canonical_answer.py:297-300` `settings.docStoreConn = conn` for `DocMetadataService.get_document_metadata_or_raise` (S26/S27) | `doc_metadata_service.py` (f3f9f399c) | b21d55431 (inv-204) | RE-VENDOR; gateway reach (fork B / §6.1 inv-204) | Target `get_flatted_meta_by_kbs` (:916-1006) reads per tenant (`_kb_ids_by_tenant`, new :131-144, `Knowledgebase.get_by_id` per kb) and calls `docStoreConn.index_exist(index_name, "")` (= `GET /collections/<c>/exists`, `qdrant_conn.py:1284-1289`) before each search; `_search_metadata` no longer creates the collection (:279-287). The query gateway admits `GET …/exists` on the bound tenant's doc-meta collection and refuses another tenant's (`internal/forkquery/gateway.go:154,169,192`; `gateway_test.go:753`). Multi-tenant answer turns bind every tenant (`canonical_answer.bound`), so each per-tenant read is in scope. Not run. | fork pins `test_doc_metadata_tenant_reads_inv204.py`, `test_qdrant_get_missing_collection_inv204.py`; the doc-meta "missing collection" read cell is §6.1's open row (UNVERIFIED) |
| C5 | `canonical_answer.py:661-678` `error_body` | `api_utils.server_error_response` (48239dc4d) | 90ca91295 | PORT NEEDED (known, §5) | §5 row; target `api_utils.py:138-155`. | §5 / §8 (`RouteCopyDriftTests` digest `e7d5d15f…`); add a cell: `Exception("upstream 401 unauthorized")` -> code 100, HTTP 200; mutant: restore the message test |
| C6 | `canonical_answer.py:254-260` `_generation_params` exec by path; `:412-437` `_get_bool_request_flag`, `_sanitize_json_floats`; `:614-650` RetCode ints, `get_json_result`, `get_error_data_result`, `get_data_error_result` | `_generation_params.py`, `chat_api.py`, `api_utils.py`, `common/constants.py` | - / §5 | UNCHANGED | files identical or functions unchanged (§5 table). Line comments drift (`chat_api.py:422-430` -> target 468-476 per §5). | none |
| C7 | `internal/forkanswer/laberror.go:202` `DefaultKeepalive` (= `_SSE_KEEPALIVE_INTERVAL_SECONDS`) | `chat_api.py` (fork_digest@8226e37e9) | 6f5cfe3c6, f65316eb6, 2d6ed6e86 | UNCHANGED (comment line drift :107 -> :109) | target `chat_api.py:109` same `"15"` default. New `_sse_idle_timeout_for`/`_relay_sse_with_keepalive` idle bound = §9 Q6 (recorded difference / 3b port). | none |
| C8 | `internal/service/chat_fork.go:367-370` `forkHasWebSearchProvider`; `:389-414` `forkMessagesRefusal`; `:437` `forkBoolFlag` | `web_search_conn.py`, `chat_api._normalize_completion_messages`, `_get_bool_request_flag` | - | UNCHANGED | `web_search_conn.py` not in the delta; `_normalize_completion_messages` and `_get_bool_request_flag` not in the changed list. | none |
| C9 | `canonical_validate.py:212-247` `Worker.dataset` (create) | `dataset_api.create` (8226e37e9) | 6f5cfe3c6 (F-SET-15) | PORT NEEDED (known §5.1/§6; detail added) | Target `dataset_api.py` create, right after the first validate (`validate_create.lab_vs_target.diff` +65-71): `sent, _ = await validate_and_parse_json_request(request, CreateDatasetReq, exclude_unset=True)`; `if req.get("parser_config") is not None: req["parser_config"] = (sent or {}).get("parser_config")`. Port: the same two statements in `Worker.dataset` for `create` before the `ext` pop (lab `canonical_validate.py:217-219`), then digest `3fb133d1…` in `ROUTE_FUNCTIONS` (:68). **Go needs no code change**: `CreateForkDataset` passes `req["parser_config"]` to `forksettings.DatasetParserConfig` -> `GetParserConfig`, which deep-merges defaults under the given keys like target `create_with_name` -> `get_parser_config(parser_id, kwargs.get("parser_config"))` (`knowledgebase_service.py:498`; `fork_routes.go:192-195`, `create.go:17-26`); `validate.CheckAnswer` treats `dump` as an opaque object (`validate.go:353`). | change `test_canonical_validate.py:310` `test_create_full_dump_with_aliases_and_defaults` (asserts `vision_topk` 20 and `raptor.max_token` 256 filled in the dump; after the port the dump's `parser_config` is `{"chunk_token_num": 256}`); add a cell `{"name": "x"}` -> dump has `parser_config` None/absent as the full dump says. Mutant: drop the second validate (dump carries every default). Go pin (unit): `CreateForkDataset` with a stub answer `parser_config: {"chunk_token_num": 256}` stores `vision_sparse_mode` from `ProductionEnv` (`VISION_SPARSE_MODE`), mutant: merge ParserConfig defaults back in |
| C10 | `canonical_validate.py:283-297` `Worker.document` | `document_api.update_document` (8226e37e9) | 6f5cfe3c6 | RE-DIGEST only | Target hunks start after `validate_document_update_fields` (`validate_update_document.lab_vs_target.diff` @@ -82): the mirrored head (`get_request_json`, `_normalize_legacy_raptor_config`, null-name refusal, `UpdateDocumentReq(**req)`) is unchanged; `parser_config.ext` is still read (`update_doc_req.parser_config.ext`). New digest `d9321ced…` (`ROUTE_FUNCTIONS` :72). | `test_canonical_validate.py:125` `test_route_functions_are_pinned` (digest) |
| C11 | `canonical_validate.py:240` vendored `validation_utils` (CreateDatasetReq/UpdateDatasetReq/ParserConfig) | `validation_utils.py` (8226e37e9) | 6f5cfe3c6, e2261192e | RE-VENDOR, **two pins flip** | Target: `ParserConfig.validate_vision_selection` gone (:659-663 old), moved to `CreateDatasetReq` (:781-787, checks `self.parser_config`), `UpdateDatasetReq.validate_vision_selection` a no-op (:1077-1082); `overlapped_percent` int|float (:557-559); `ParserConfig.validate_typed_ext_fields` new (:661-670); `vision_patch_percentile` default 90 (:610). Imports identical (worker's standalone import chain holds). Update now passes the validator; Go re-checks the merged config on update and create (`fork_routes.go:213-217`, `:585-591` `verifyForkVisionSelection`) as target `update_dataset` :789-794 / `create_dataset` :480-485 -> IN-GO. | flip `test_canonical_validate.py:342-344` `test_update_partial_model_validator_mirrored` (now `ok`, dump `{"parser_config": {"enable_vision_rag": true}}`) and `internal/forksettings/validate/validate_integration_test.go:80-85` (integration tier); add a create cell `{"name":"x","parser_config":{"enable_vision_rag":true}}` refused with the model-level message (new `Field:` location: UNVERIFIED text, run at 3a). Mutant: restore the ParserConfig validator in a scratch vendor |
| C12 | `canonical_validate.py:53-87` `EXTRACTED`, `ROUTE_BINDINGS` | `api_utils.get_request_json/_coerce_request_data`, `document_api._normalize_legacy_raptor_config` | - | UNCHANGED | §5.1 (digests and bindings hold on the target). | none |
| C13 | `internal/forksettings/parser_config.go:122-159` `GetParserConfig` | `api_utils.get_parser_config` (48239dc4d) | 6f5cfe3c6 | PORT NEEDED (known §6 F-SET-11) | Target `api_utils.py` `key_mapping["audio"] = None` and `raise ValueError(f"Unknown chunk method …")` (was KeyError). Go: `audio` -> `ErrAudioDefaults` (:126-128). | §6; flip the golden `lab_exception F-SET-11` cells (`golden_test.go:215-220`) and `ErrAudioDefaults` pins; mutant: re-add the audio refusal |
| C14 | `parser_config.go:293-302` `mergeDocumentParserConfig` (+ `ApplyConfigWrite` remove list) | `document_api_service.merge_document_parser_config` (8226e37e9) | 6f5cfe3c6 | PORT NEEDED (known §6 F-SET-6) | Target `document_api_service.py:42-50`: submitted `ext` popped; `validated_ext` if not None else the submitted dict; `deep_merge(flatten_document_parser_config_ext(existing), incoming)` (`flatten…` :31-39, stored `ext` folded under top-level values). Route removes stored `ext` (`update_document` `parser_config_remove_keys.append("ext")`, `update_parser_config(..., remove_keys=)`). | §6 |
| C15 | `parser_config.go:347-382` `ApplyConfigWrite` (`DefaultsFor`, lab F-SET-13) | `DocumentService.update_parser_config` (fork_digest@2d3c63ea4) + `update_chunk_method` | 6f5cfe3c6 | **PORT NEEDED (new, parity)** | (a) F-SET-13: target `document_service.py` `update_parser_config` deletes the stored `raptor` only when `"raptor" in config and not config["raptor"]`; lab never deletes. Delta: an explicit `raptor: {}` keeps the stored raptor in Go (dfsUpdate merges `{}` into it) and is deleted by the fork; `raptor: null`/`false` is stored as null in Go and deleted by the fork. (b) F-SET-1: target `update_chunk_method` writes `deep_merge(get_parser_config(method, None), flatten(stored))` (recursive: missing nested default keys, e.g. inside `raptor`/`graphrag`, are added) and removes `ext`; Go `DefaultsFor` is top-level only (`after = defaults; after[k] = stored[k]`, :349-360). §6 says F-SET-1 "differs only in the ext flatten": it also differs at nested keys. (c) `remove_keys` (F-SET-6/12): Go's `ResetKeys` delete already = F-SET-12; the `ext` removal is C14. | add Go pins in `internal/forksettings/ports_test.go`: `ApplyConfigWrite(stored{raptor:{use_raptor:true}}, Config{raptor:{}})` -> no `raptor` key (mutant: drop the explicit-clear rule); `DefaultsFor` with stored `raptor:{use_raptor:true}` -> nested default keys present (mutant: top-level merge). Golden cells come from the regenerated golden once the generator's F-SET-1/F-SET-13 lab rules are retired (C20) |
| C16 | `internal/forksettings/dataset.go:24-32, 43-62, 65-104` `ApplyDatasetExt`, `CreateDatasetBlock`, `mapAutoMetadataConfig` | `dataset_api_service.create_dataset/update_dataset` ext + auto-metadata (8226e37e9) | 90ca91295, 6f5cfe3c6, 750acf7cb | PORT NEEDED (known §6 inv-176, F-SET-14) | Target `_dataset_ext_fields` :306-321 (only `similarity_threshold`/`vector_similarity_weight`, numbers in [0,1], else refusal text), `_auto_metadata_parser_fields` :324-329 (`metadata`/`built_in_metadata`), used at `create_dataset` :449-458 and `update_dataset` :704-712. | §6 |
| C17 | `dataset.go:126-149` `DatasetParserConfigBlock` | `update_dataset` parent_child block | 6f5cfe3c6 | PORT NEEDED (known §6 F-SET-5) | Target `update_dataset` (symdiff hunk @@ -54): flatten only `if "parent_child" in pc or "enable_children" in pc`, and `pc = … .get("parent_child") or {}`. Go flattens unconditionally (:134-146). | §6 |
| C18 | `dataset.go:173-216` `PlanVisionGuard` (store steps) | `update_dataset` vision guard + new `_apply_vision_store_changes` (:346-423) | 6f5cfe3c6 | IN-GO, order differs (known §6 F-SET-9/16) | Store steps moved out of the guard block to after every refusal; order quantization -> sparse wipe; failure refuses. | §6 |
| C19 | `internal/forksettings/normalise.go:111-140` `normalizeOCRConfig` | `ocr_config.normalize_ocr_config` (85a66bff5) | 6f5cfe3c6 | UNCHANGED (behaviour); RE-DIGEST in the golden | Target adds only two `logging.warning` lines (F-OCR-4); return values identical. | golden piece hash only |
| C20 | `internal/forksettings/*` other ports: `templateGroupIDs`/`normalizeTemplateGroupIDs`/`templateGroupIDsChanged`, `NormalizeLegacyRaptorConfig`, `documentOCROverrideChanged`, `Turn2JSONSchema`/`metadataSchema`, `GraphragEffectiveLimits`/`resolveGraphragLimits`, `flattenParserConfigExt`, `mergeParserConfig`, `RemapDictionaryKeys`, `deepMerge`, `validateImmutableFields`/`validateDocumentName`/`validateChunkMethod`/`validateDocumentUpdateFields`, `applyEnrichmentOverrideReset`, `EnrichmentBackfill`, `PropagateVisionSettings`, `DatasetChunkMethodBlock`, `ApplyKB`, `UploadSnapshot`, `visionQuantization`, `FileNameLenLimit` | chunk_post_processor, document_api, ocr_config, metadata_utils, graphrag/config, dataset_api_service, api_utils, validation_utils, document_service, vision_rag, file_service, api/constants | - | UNCHANGED | none of these fork symbols is in the changed list (`_parser_config_compilation_template_group_ids`, `_normalize_*`, `_compilation_template_group_id_changed`, `document_ocr_override_changed`, `turn2jsonschema`, `metadata_schema`, `_graphrag_effective_limits`, `_deployment_limit`, `_flatten_parser_config_ext`, `_merge_parser_config`, `_propagate_vision_settings_to_unparsed_documents`, `remap_dictionary_keys`, `deep_merge`, `validate_*`, `apply_enrichment_override_reset`, `trigger_enrichment_backfill_on_config_change`, `_run_sync`, `vision_quantization`); config.py/file_service.py/api/constants.py not in the delta. Line citations may drift. | none |
| C21 | `forksettings/create.go:17-26` + `fork_routes.go:226-247` (row assembly) | `KnowledgebaseService.create_with_name` (8226e37e9) | 90ca91295 (inv-176) | UNCHANGED (IN-GO equivalent) | Target moves `**kwargs` before the server-owned keys (:490-497). Go builds the row field by field (`ID: common.GenerateToken()`, `TenantID`, `CreatedBy`) so a request never sets them. | none |
| C22 | `internal/service/document/fork_document_update.go:39` `errForkPriorParse` and the precondition | `document_api_service.reset_document_for_reparse` -> new `reparse_blocked` (:126-136) | 6f5cfe3c6 | UNCHANGED | Same condition and message, moved into a helper (symdiff). | none |
| C23 | `forksettings/vision.go` `VisionAdmission` | `vision_sidecar/canonical_plan.py vision_admission` (lab code) | - | UNCHANGED (lab-to-lab) | mirrors a lab module, not a fork function. | none |
| C24 | `internal/admin/bootstrap.go` | `admin/server/auth.py` (706e87af9) | 90ca91295 | PORT NEEDED (known §6 inv-179a/c) | changed: `_write_bootstrap_password_file`, `init_default_admin`, `add_tenant_for_admin`; new `_remove_half_created_admin`. | §6 |
| C25 | `internal/forksettings/validate/route.go:112-133` `ServerErrorResponse`/`codeIs401` | `api_utils.server_error_response` | 90ca91295 | PORT NEEDED (known §6 inv-177) | §6. | §6 |

Out of partition but found: `internal/service/search.go:367-380` `generationFloat` and `ask_service.go:43` mirror the
pre-inv-195 `resolve_llm_setting` (penalty fallback); upstream search/ask path, which refuses fork-profile datasets
(enumeration §6 F3), so out of scope. `common/metadata_utils.apply_meta_data_filter` F-Q-11 (unknown method raises;
an un-run filter keeps the incoming scope) is cited by `internal/forkquery/route/route.go` (fork B's partition).

## `harness/gen_fork_settings_golden.py` anchors at the target

`anchors.py` re-implements every check of `extract()` (`:311-530`). Current vendor: all 77 hold. Target: 7 fail
(the generator stops at the first, `SystemExit`):

1. `stmt_index(update_dataset, 'ext_fields = req.pop("ext", {})')` (`:369`): 0 found (target :704
   `ext_fields, ext_err = _dataset_ext_fields(req.pop("ext", {}))` + `if ext_err: return False, ext_err`). The 4-statement
   `ext_block` (`:370-375`) and the cut `req = ensure_tenant_model_id_for_params(...)` at `i_ext + 4` (`:377`) shift by one;
   the `if auto_meta:` body is now one statement (F-SET-14).
2. `update_dataset` order check (`:393`): fails as a consequence of 1 (`ext=None pc=15 guard=16 chunk=17`); the three `if`
   blocks themselves are still found and back to back.
3. `DocumentService.update_parser_config` unpacks `early, lookup, missing, dfs, apply, raptor, write = upc.body` (`:434`):
   target body has 10 statements (docstring; `if not config and not remove_keys`; `config = config or {}`; lookup;
   missing; dfs def; apply; the new explicit-clear raptor rule; `for key in remove_keys`; write). Signature gained
   `remove_keys=None`. The raptor `expect` (`:444`) also fails (new text).
4. `stmt_with_test(update_document, "update_doc_req.parser_config or update_doc_req.parser_config_reset_keys")` (`:482`):
   2 hits (target route statements 18 and 24: the merge block, then the write block after the precondition).
5. PATCH flag initialisation (`:485-488`): the two statements before the block are now `parser_config_remove_keys = []`,
   `old_parser_config = dict(doc.parser_config or {})` (the two `= False` flags moved up).
6. "reparse block right after the parser_config block" (`:490`): the statement after the merge block is now
   `chunk_method = update_doc_req.chunk_method`, then `reparse_needed = …`, `if reparse_needed and (error :=
   reparse_blocked(doc))`, the meta/name writes, the config write, and the old `if "pipeline_id" in req` block at 25.
7. (counted in 4) uniqueness of that block.

Holding at the target: every `define`d helper, `constants`/`constant`, the graphrag imports, the `update_dataset`
parent_child/guard/chunk-method `if` tests, chunk_post/ocr/metadata/validation pieces, `merge_document_parser_config`,
`update_chunk_method`, `validate_document_update_fields`, the decorators, `_ENRICHMENT_CONFIG_KEYS`,
`apply_enrichment_override_reset`, `trigger_enrichment_backfill_on_config_change`, the three `document_api` helpers,
`update_metadata_config` (try/write/handler), `_run_sync` apply_kb.

Semantic port beyond the anchors (the generator encodes lab rules in `DEVIATIONS`, `:78-110`, and per-rule branches
`:322, 572, 598, 810, 842, 854`):
- F-SET-10 and F-SET-12: the fork now does what the lab rule says (precondition before writes; reset keys removed from
  the stored row) -> retire both rules and their branches.
- F-SET-1: the fork's text is false (the fork now keeps stored keys); a residual difference remains (nested defaults,
  `ext` removal; C15b) -> rewrite or retire with the Go port.
- F-SET-11: fork text false (audio now gets the base defaults; unknown method is ValueError) -> keep the lab rule until
  the Go port (C13), with new fork text.
- F-SET-13: fork text false (only an explicit clear deletes) -> keep the lab rule until C15a, with new fork text.
- The vision guard piece: the store steps the generator records inside the guard block (`CUTS["update_dataset vision
  guard block"]`) are now in `_apply_vision_store_changes`, called after every refusal: a new piece/cut is needed for
  `PlanVisionGuard`'s store-step output.
- F-SET-15 for create cells and `_dataset_ext_fields`/`_auto_metadata_parser_fields`/`flatten_document_parser_config_ext`/
  `reparse_blocked` need `define`s (new helpers the changed bodies call).

## 3a-unsafe items beyond enumeration §10

- **Fork-settings golden couples 3b ports into 3a.** `test_fork_settings_golden.py:77-88` pins the vendored source
  digests and head, so the golden must be regenerated in 3a (R3). `internal/forksettings/golden_test.go`
  `TestGoldenPiecesMatchThePorts` (:69-85) fails on every moved piece hash (`get_parser_config`,
  `merge_document_parser_config`, `update_chunk_method`, `normalize_ocr_config`, both `update_parser_config` pieces,
  the four validation models, the `update_dataset` ext and vision-guard pieces, and both `update_document` blocks),
  and the per-case comparison (`:121-240`) compares Go with the fork `output` wherever no lab rule applies. So every
  fork change the golden exercises and Go has not ported (F-SET-6, F-SET-14, F-SET-5, inv-176 ext set, F-SET-1 nested,
  F-SET-11, F-SET-13, the store-step move) fails the Go unit tier in 3a. Either 3a carries those Go ports (they move
  from 3b to 3a), or the regenerated generator records each one as a temporary lab rule (a `DEVIATIONS` entry with
  `lab_output`), which 3b then retires one by one. Choose one before the 3a design.
- **Two validator pins flip in 3a** (C11): `test_canonical_validate.py:342-344` and the integration-tier
  `validate_integration_test.go:80-85`.
- **`test_canonical_validate.py:310` flips with the F-SET-15 port** (C9).
- **`test_golden_validated_flags` (`test_canonical_validate.py:518`)** derives the `validated` flags from the golden's
  cases through the worker: with the vision validator moved and F-SET-15, flags of regenerated cases may change.
  UNVERIFIED (not run).

## UNVERIFIED

- C11: the exact `format_validation_error_message` text for the model-level `CreateDatasetReq.validate_vision_selection`
  refusal (field location of a model validator). Needs a worker run in the lab image.
- C4: the gateway answer for `index_exist` on a missing doc-meta collection and the multi-tenant per-tenant reads
  (fork B / §6.1 RC-27 row). Not traced.
- Whether `ErrUnknownChunkMethod` vs the fork's new `ValueError` changes an answered message (golden records the
  exception type; Go only checks that an error occurs, `golden_test.go:239`). Not run.
- No pin or generator was run in this pass (read-only); anchors were checked by `anchors.py` only.
