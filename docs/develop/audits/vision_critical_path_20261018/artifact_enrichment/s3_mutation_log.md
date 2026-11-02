# Slice S3 (sidecar mode `fork-enrich.v1`): impact, shape table, mutation log, deviations

Worktree `/home/jo/rf/ragflow_go-enrich`, branch `feat/lab-enrichment`. Implements design r2 §2 Q2 (the side-effect
table, request/result, dry run, lease holder), Q3 reads, Q6 (cap + stop-on-error wrapper, decisions store), Q7
(`EnrichStorage`), Q9, §4.1 cells P38–P48, P51–P53, P57, P59 (sidecar half), in `vision_sidecar/canonical_enrich.py`
(new), `canonical.py` (dispatch), `canonical_bootstrap.py` (`BUDGETS["enrich"]`), `CANONICAL.md` (contract section),
`test_canonical_enrich.py` (new), `pyrightconfig.lab.json` and `README.md` (module lists). No vendored change
(`vendor_tool.py verify` → `verified: true`, 1297 files). No Go change.

Commands: host `cd vision_sidecar && python3 -B -m unittest test_canonical_enrich`; lab runtime
`docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --user 0:1000 -v
/home/jo/rf/ragflow_go-enrich/vision_sidecar:/sidecar:ro --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -w
/sidecar -e PYTHONDONTWRITEBYTECODE=1 --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B -m unittest -v
test_canonical_enrich` (the worktree mounted over `/sidecar`; the lab process prints `MARKER:/sidecar/canonical_enrich.py`
from the mounted module).

## Impact checked (before any edit)

CodeGraph `callers` 2026-10-31 in the worktree:

- `canonical.main` ← `canonical.py:465` (`__main__`); `run_index_mode` ← `main`. The dispatch gains one `elif`
  (`fork-enrich.v1` → `run_enrich_mode`); the other schemas are untouched.
- `BUDGETS` ← `isolate` only (`canonical_bootstrap.py:246`, membership test `mode not in BUDGETS`): adding `"enrich"`
  makes `isolate("enrich")` valid and changes no other mode's budget.
- `load_index_modules` ← `canonical_index.index` only; reused unchanged.
- `install_adapters` (canonical_index) ← `index` only (the query-mode and harness `install_adapters` are different
  definitions); `install_vision_adapters` ← `index`, one test; `install_model_construction` ← `install_adapters` ×2
  (index, query); `set_engine_settings` ← `index`, one test; `qdrant_connection` ← `index`, `canonical_answer`,
  `canonical_query`; `set_task_language` ← `index`; `read_vision_model_config` ← `_read_vision_inputs`, query
  `_vision_config`; `read_settings` ← `read_index_request`, query `read_start`, one test; `allow_endpoint` ← four
  modes; `executed` ← six modes + test; `build_recording_context` ← `compute`, `index`; `ProgressRecorder` ← `index`
  + two tests; `chat_model_key` ← `_read_chat_config`, `resolve`, five tests; `model_key` ← `read_model_keys`,
  `by_name`, `index`, three tests. All reused by call only (additive callers); none is modified.
- Fork binding sites (grep, from-import vs module attribute, each verified against the vendored file):
  `task_handler.py:58` from-imports `RedisDistributedLock` (looked up at `:707` in `task_handler`'s namespace →
  patch `task_handler.RedisDistributedLock`); `:39` imports the class `DocumentService` (→ class attributes
  `get_by_id`, `update_by_id`; both inherited from `CommonService`, absent from `DocumentService.__dict__`);
  `:43-47` from-import the three embedding resolvers (→ `task_handler.*`); `artifact_enrichment.py:1035` imports
  `get_model_config_by_id` from `api.db.joint_services.tenant_model_service` at call time (→ that module's attribute);
  `:1170` `_DecisionStore(...)` and `:1181` `_adjudicate_candidate(...)` are module globals of `artifact_enrichment`
  (→ module attributes); `:1066`, `:1181`, `:1452`, `:1487` read `settings.STORAGE_IMPL` at call time (→
  `common.settings.STORAGE_IMPL`); the step names `load_ordered_chunks_for_enrichment … gc_stale_member_stamps` are
  from-imported into `task_handler` (`:56`) and called there (→ `task_handler.*` for the observation-only recorders).
  Every binding is proved by a lab mutant that removes it (L10–L16 below).

## Shape table (input shape × code path; one pin per cell; H = host tier, L = lab runtime)

| Cell | Code path | Input shape | Expected | Pin |
|---|---|---|---|---|
| P38a | `read_enrich_request` | `vlm_model_config` null with `vlm_call_cap` 1; cap -1, `"3"`, `true` | `vlm_call_cap` | H `RequestTests.test_rejections_by_name` |
| P38b | `check_inputs` (stub predicates) / `enrich` (real) | `vision_model_config` set while `is_vision_enabled_for_doc` false; absent while true | `vision_inputs`, before `install_adapters` (spy saw no call) | H `CheckInputsTests.test_vision_slot…`; L `test_slots_disagreeing…` (`off_slot`) |
| P38c | `read_enrich_request` | request without `object_keys` / `embedding_batch_size` / `doc_bulk_size` / `vlm_call_cap` / `parse_generation`; with `chunks` or `source` | `envelope_fields` | H `test_rejections_by_name` |
| P38d | `_read_vlm_config` | ref ≠ dataset picker, picker missing; `model_type chat`; `mode live`; `api_key`, `api_key_payload`, `id`; missing `mode`, extra key, negative tokens, a list | `vlm_model_ref` / `vlm_model_type` / `vlm_model_mode` / `vlm_model_credential` / `vlm_model_payload` / `vlm_model_id` / `vlm_model_config` | H `test_rejections_by_name` |
| P38e | `check_inputs` | VLM slot while the picker is empty or enrichment disabled; no slot while the lane gate is open | `vlm_inputs` | H `test_vlm_slot_must_match_the_lane_gate`; L `lane_missing` |
| — | `_read_vlm_config` cloud | `mode cloud`, no key file / key file | `chat_model_key` / admitted | H `test_cloud_vlm_requires_its_key_before_any_work` |
| — | `read_enrich_request` | `parse_generation` `""`, `a/b`, 7, null | `identifier` | H `test_parse_generation_is_an_identifier` |
| P39 | `enrich()` through the real handler | the gateway stand-in answers the 2nd `renew()` lost | `outcome lease_lost`, -1 "lost the document lock", no version PUT, ≤2 VLM calls | L `test_lease_lost_on_the_second_renew` |
| P39b | same | `run "1"` at the first `get_by_id` (`:691`) | `outcome abandoned`, no lease constructed, no scroll | L `test_handler_returning_before_the_lock…` |
| — | `GatewayLease`/holder | renew True, True, False | `lost` on the lease and the holder; empty holder not lost; foreign key `lock_scope` | H `LeaseTests` |
| P40 | `enrich()` | `run "3","3","1"` (the `:822` re-check) | `abandoned`, groups inserted, no delete, no stamp | L `test_reparse_before_gc…` |
| P41 | bounded adjudicator | 5 candidates, cap 3, stub answers merge | 3 calls, 2 `error` without a call, `stopped_at_cap`; L: `lane_failed`, 4 groups written, "Version not stamped", no PUT | H `test_cap_stops_real_calls…`; L `test_cap_stops_the_lane…` |
| P42 | same | candidate 2 answers `**ERROR**` | 2 calls, `errors 1`, the rest `error` without a call; L `lane_failed`, 1 decision stored | H `test_first_error_stops_the_lane`; L `test_model_error_stops…` |
| — | same | cap 0; `no_crop`/`split`/`abstain` answers | no call, `stopped_at_cap`; not errors, no stop | H `test_cap_zero…` |
| P43 | decision store + wrapper | 2 settled decisions of 5 | 1 hit → `reused`; L: 3 calls, `reused 2`, 4 VLM groups | H `DecisionStoreTests`; L `test_settled_decisions_are_reused…` |
| P44 | control (fork `max_calls=3`) | the same 5 candidates through the fork's own cap | 3 merges, no `ResidualVlmLaneError` (the fork would stamp) | L `test_control_the_forks_max_calls…` |
| P45 | `dry_run` | `vlm_dry_run` true, lane on | `outcome dry_run`, `candidates 5`, handler spy 0, 0 VLM calls, no store write, no gateway write/read of document, lease or decisions | L `test_dry_run_discovers…` |
| P46 | `enrich()` | 17 chunks without ordinals, lane off, a stale group | `done`, 0 groups, `unplaced 17`, `gc_removed 1`, warning "17/17 chunks without reading-order ordinals" | L `test_document_without_ordinals…` |
| P47 | `EnrichStorage` | `obj_exist(bucket=, filename=)` in / out of the inventory, through `partial`; `get` out; `put` panel / other tenant / other bucket / `foo.jpg` / `.display.v2` / str / oversize; `delete` | True / False (no call); `object_read`; True / `object_scope` ×2 / `object_key` ×2 / `object_bytes` / `object_limit`; `object_write` | H `StorageTests` |
| P48 | `endpoints` | with https VLM slot; without; vision pair; duplicate pair; dry run | VLM pair 443 included / excluded; vision pair; dedup; gateway only | H `EndpointTests` |
| P51 | `enrich()` vision | vision on, a two-table group with stored region lates | `DOC_ENGINE_QDRANT` true at the loader's first read; one vision insert (`vision_dense_vec`, `vision_late_vec`, region ids); text-twin delete; one panel; `done` | L `test_vision_document_writes…` |
| P52 | `install_adapters` spy | the request | `EMBEDDING_BATCH_SIZE 16`, `DOC_BULK_SIZE 4`, index `Storage.allowed` = the inventory, then `EnrichStorage` | L `test_install_order…` |
| P53 | dry run | `vlm_dry_run` true | the loader's scroll reached the stand-in store assigned on `settings.docStoreConn` | L `test_dry_run…` (`store_set`), `test_install_order…` |
| P57 | version adapter | `updated 0`, GET serving the expected version | `done`, `stamp_version` = expected | L `test_rows_changed_zero…` |
| P59 (sidecar) | `enrich()` | a loaded chunk with `heading_prefix_kwd`, flag off; the store refuses the canonical-id upsert | the fork reads and re-upserts the chunk id; `SideEffectDenied gateway_refused` ends the run, no stamp | L `test_heading_prefix_rollback…` |
| new | `EnrichGateway` over loopback HTTP | lease 200/409/403; document body shapes, 502; version 200 `{updated}`/409 `{"stale":true}`/409 Go cancel text/409 other JSON/403/non-int; decisions 200 found/miss, 502, 403, PUT body; objects/exists 200/403 | True/False/refused; body/refused; int/`document_stale`/refused/refused/refused/refused; body/`GatewayError`/refused; bool/refused | H `GatewayRouteTests` |
| new | `DocumentAdapter` | runs served; other doc; `process_begin_at` ≠ `parse_generation`; update with other keys / extra key / non-str; 409 | `abandoned` flag; `document_scope`; `generation_scope`; `document_write`; `document_stale`, no stamp recorded | H `DocumentAdapterTests`; L `wrong_generation`, `version_stale` |
| new | `embedding_lookup`, `vlm_lookup` | by id / by ref / default; other tenant / type / ref; lane off | configs with keys / denied by name | H `LookupTests` |
| new | `EnrichRun.outcome` | lost+abandoned+stamp; abandoned; stamp+1.0; lane on no stamp; lane off no stamp; stamp without 1.0 | `lease_lost` / `abandoned` / `done` / `lane_failed` / `outcome` / `outcome` | H `OutcomeTests` |
| new | `serialize_enrich_result` | valid ×5; `done` without stamp; stamp on `abandoned`; bad stamp text; unknown outcome; extra key; msg non-str / too long; stats key missing; `stopped_at_cap` int; negative count | encoded / `stamp_version` ×3 / `outcome` ×2 / `progress_msg` ×2 / `stats` ×3 | H `SerializeTests` |
| new | `canonical.main`, `run_enrich_mode` | schema `fork-enrich.v1` (marker; reader); `isolate` mode; `BUDGETS["enrich"]` | dispatched; `envelope_fields`; `"enrich"`; = index budget | H `DispatchTests` |
| new | `EnrichRecorder` | -1 then 1.0 | recorded, never raises | H `RecorderTests` |
| new | request fields | `REQUEST_FIELDS` | index's minus `chunks`, `source`, `chat_model_config` plus the four lane fields | H `test_request_fields…` |
| new | happy path | lane on, cap 10, 1 paragraph group + 5 image-pair candidates + a stale group + a stale stamp | `done`; stats `{17, 0, 6, 5, 0, 6, 1, 1, vlm {5,0,0,false,5}}`; 6 inserts with `q_4_vec`; 5 panels `<gid>.display.v3`; 12 member stamps naming the inserted gids; GC delete `{id:[stale], doc_id:[doc]}`; one stamp clear; 5 decisions stored; 4 document reads all `"3"` | L `test_happy_path…` |
| new | embedding egress | the probe `encode(["ok"])` and the writers | the fake TEI saw one-text calls and >10 calls over the module | L `test_embedding_endpoint…` |

Baseline: host `Ran 60, OK (skipped=17)`; lab runtime `Ran 60 tests in 428 s, OK` (log: session scratchpad
`lab_enrich_run2.log`). `pyright --project vision_sidecar/pyrightconfig.lab.json`: 6 errors, 9 warnings, unchanged
(the pre-existing import-resolution diagnostics); the two new files, now in the include list, report 0.
`python3 -B vision_sidecar/vendor_tool.py verify` → `verified: true`.

## Guard reach

The mode adds no guard that can fail a Go write. Its refusals (`SideEffectDenied`) end the sidecar process; the writers
they reach are the fork's own calls listed in the binding sites above, every one inside this mode's run. The gateway
admits or refuses the writes themselves (S2).

## Mutation log

One exact-string mutant at a time (driver: session scratchpad `mut/mutate.py` + `mutations.json`). Host mutants run
the module on a scratch copy of `vision_sidecar` with the mutated file; lab mutants overlay the mutant on
`/sidecar/canonical_enrich.py` of the worktree mount (`-v <mutant>:/sidecar/canonical_enrich.py:ro`) and run
`test_canonical_enrich.LabEnrichTests` in the lab runtime (MARKER printed from the mounted file). Each row: the mutant
and the pins that went red (baseline 60/60 in both tiers).

### Host tier: 35 mutants, 35 killed

| Mutant (cell) | Edit | Killed by |
|---|---|---|
| H1 (P38a) | drop the cap-without-lane refusal | `test_rejections_by_name` |
| H2 (P38d) | accept any `ref` with a string picker | `test_rejections_by_name` |
| H3 (P38b) | drop the `vision_inputs` check | `test_vision_slot_must_match_the_handlers_branch` |
| H4 (P38e) | drop the `vlm_inputs` check | `test_vlm_slot_must_match_the_lane_gate` |
| H5 | drop the vision ref comparison | `test_vision_ref_and_sparse_mode` |
| H6a (P48) | dry run allows every endpoint | `test_dry_run_reaches_the_gateway_only` |
| H6b (P48) | never include the VLM pair | `test_vlm_pair_only_with_the_slot` |
| H7 | lease 409 answers True | `test_lease_200_true_409_false_else_refused` |
| H8 (P39) | a false renew does not set `lost` | `LeaseTests.test_factory_has_the_forks_signature…` |
| H9 | any lock key admitted | `test_foreign_lock_key_is_denied` |
| H10 | version 409 not named (`gateway_refused`) | `test_version_rows_changed_stale_and_refused` |
| H11 | decision 403 swallowed as a `GatewayError` | `test_decisions_found_miss_backend_failure_refusal` |
| H12 (P47) | `obj_exist` outside the inventory asks the gateway | `test_obj_exist_answers_the_inventory_and_false_outside_it` |
| H13 (P47) | any put key admitted | `test_put_admits_the_groups_display_panel_only` |
| H14 (P47) | tenant not checked on put | same |
| H15 (P47) | `get` outside the inventory served | `test_get_serves_the_inventory_only` |
| H16 | `generation_scope` check dropped | `test_scope_and_generation` |
| H17 | `update_by_id` admits extra keys / non-str | `test_update_writes_the_version_only` |
| H18 (P40) | `abandoned` always False | `test_served_runs_decide_abandoned`, `OutcomeTests.test_precedence` |
| H19 | embedding by-id ref unchecked | `test_embedding_resolvers_answer_the_datasets_model` |
| H20 | VLM ref unchecked | `test_vlm_lookup` |
| H21 (P43) | hits not counted as `reused` | `test_hits_count_as_reused_and_misses_as_none` |
| H22 (P41) | cap off by one (`>`) | `test_cap_stops_real_calls…`, `test_cap_zero…` |
| H23 (P42) | continue after an `error` decision | `test_first_error_stops_the_lane` |
| H24 (P43) | count reused as calls | `test_hits_count_as_reused…` |
| H25 | `abandoned` before `lease_lost` | `test_precedence` |
| H26 | `done` without the fork's 1.0 | `test_unclassifiable_end_is_loud` |
| H27 | serializer drops `done ⇔ stamp_version` | `SerializeTests.test_refusals` |
| H28 (canonical.py) | dispatch on `fork-enrich.v0` | `test_schema_selects_the_enrich_mode` |
| H29 (canonical_bootstrap.py) | `BUDGETS["enrich"] = 150` | `test_isolation_mode_and_budget` |
| H30 (P38d) | `model_type` unchecked | `test_rejections_by_name` |
| H31 | `vlm_dry_run` not required boolean | `test_rejections_by_name` |
| H32 | `parse_generation` dropped from `REQUEST_FIELDS` | five request pins |
| H33 | recorder raises on -1 (index mode's `check` shape) | `test_records_every_call_and_never_raises`, `OutcomeTests` ×2 |
| H34 | store swallows `BaseException` | `test_backend_failures_cost_a_re_ask_refusals_end_the_process` |

### Lab runtime: 18 mutants, 18 killed

Baseline for this tier: `LabEnrichTests` 17/17 (the host classes are not run under the overlay). 18 mutants, 18 killed; every run printed `MARKER:/sidecar/canonical_enrich.py` (the overlaid mutant) and `Ran 17` (no harness crash).

| Mutant (cell) | Edit | Killed by |
|---|---|---|
| L1 (P39 holder records) | the constructor does not record the lease on the holder | `test_lease_lost_on_the_second_renew` |
| L2 (P40/P39b abandoned) | `abandoned` always False | `test_handler_returning_before_the_lock_is_abandoned_not_lease_lost`, `test_reparse_before_gc_abandons_without_delete_or_stamp` |
| L3 (P51 engine settings) | drop the `set_engine_settings` call | `test_dry_run_discovers_without_the_handler_a_model_or_a_write`, `test_install_order_engine_settings_and_storage_replacement`, `test_vision_document_writes_the_vision_group_and_deletes_the_text_twin` |
| L4 (P53 store before loader) | assign `docStoreConn` only on the handler path | `test_dry_run_discovers_without_the_handler_a_model_or_a_write` |
| L5 (P45 dry run outside handler) | route the dry run through the handler | `test_dry_run_discovers_without_the_handler_a_model_or_a_write` |
| L6 (overrides after install_adapters) | install the overrides before `install_adapters` (which then re-replaces `get_by_id` and `STORAGE_IMPL`) | `test_cap_stops_the_lane_and_the_version_is_not_stamped`, `test_document_without_ordinals_stamps_zero_groups`, `test_embedding_endpoint_served_the_probe_and_the_writers` and 11 more (14 of 17) |
| L7 (P38 before any installer) | run `check_inputs` after `install_adapters` | `test_slots_disagreeing_with_the_forks_predicates_are_refused_before_any_installer` |
| L8 (P57 version served) | serve `artifact_enrichment_version` as None | `test_rows_changed_zero_with_the_version_served_is_done` |
| L9 (P46 unplaced count) | count `unplaced` as 0 | `test_document_without_ordinals_stamps_zero_groups` |
| L10 (P41 wrapper bound) | leave `artifact_enrichment._adjudicate_candidate` unwrapped | `test_cap_stops_the_lane_and_the_version_is_not_stamped`, `test_happy_path_writes_groups_panels_stamps_and_the_version`, `test_model_error_stops_the_lane_after_the_failed_call`, `test_settled_decisions_are_reused_not_called` |
| L11 (P43 store bound) | leave `artifact_enrichment._DecisionStore` the fork's (Redis) | `test_cap_stops_the_lane_and_the_version_is_not_stamped`, `test_happy_path_writes_groups_panels_stamps_and_the_version`, `test_model_error_stops_the_lane_after_the_failed_call`, `test_settled_decisions_are_reused_not_called` |
| L12 (lease bound) | leave `task_handler.RedisDistributedLock` the fork's | `test_cap_stops_the_lane_and_the_version_is_not_stamped`, `test_document_without_ordinals_stamps_zero_groups`, `test_embedding_endpoint_served_the_probe_and_the_writers` and 10 more (13 of 17) |
| L13 (embedding resolvers bound) | leave the three embedding resolvers the fork's | `test_cap_stops_the_lane_and_the_version_is_not_stamped`, `test_embedding_endpoint_served_the_probe_and_the_writers`, `test_generation_disagreement_and_stale_stamp_end_the_process_by_name` and 6 more (9 of 17) |
| L14 (vlm lookup bound) | leave `tenant_model_service.get_model_config_by_id` the fork's | `test_cap_stops_the_lane_and_the_version_is_not_stamped`, `test_control_the_forks_max_calls_truncates_silently`, `test_embedding_endpoint_served_the_probe_and_the_writers` and 6 more (9 of 17) |
| L15 (P47 storage bound) | leave `settings.STORAGE_IMPL` index mode's `Storage` | `test_cap_stops_the_lane_and_the_version_is_not_stamped`, `test_control_the_forks_max_calls_truncates_silently`, `test_happy_path_writes_groups_panels_stamps_and_the_version` and 5 more (8 of 17) |
| L16 (recorders bound) | no recorders on the step names | `test_cap_stops_the_lane_and_the_version_is_not_stamped`, `test_document_without_ordinals_stamps_zero_groups`, `test_happy_path_writes_groups_panels_stamps_and_the_version` and 3 more (6 of 17) |
| L17 (P52 install_adapters called) | do not call `install_adapters` | `test_cap_stops_the_lane_and_the_version_is_not_stamped`, `test_embedding_endpoint_served_the_probe_and_the_writers`, `test_generation_disagreement_and_stale_stamp_end_the_process_by_name` and 9 more (12 of 17) |
| L18 (vision adapters bound) | do not call `install_vision_adapters` | `test_vision_document_writes_the_vision_group_and_deletes_the_text_twin` |

## Design deviations and decisions the design left open

1. **Result counts through observation-only recorders.** `chunks`, `unplaced`, `groups`, `vlm_groups`,
   `vision_written`, `ordinary_written`, `gc_removed`, `stamps_cleared` are locals of `_run_artifact_enrichment`,
   surfaced by the fork only in its final progress text. The mode wraps the from-imported step names in
   `task_handler`'s namespace (`load_ordered_chunks_for_enrichment`, `discover_artifact_groups`,
   `discover_abstain_candidates`, `build_groups_from_merges`, `merge_vlm_groups`, `build_and_index_ordinary_groups`,
   `build_and_index_vision_groups`, `gc_stale_group_points`, `gc_stale_member_stamps`) with call-through recorders of
   the return value (`RunCounters`). Q2 lists no such patch; the alternative was parsing the fork's message. Nothing
   replaces `adjudicate_abstain_candidates` (Q6). `stats.vlm.candidates` comes from the `discover_abstain_candidates`
   recorder (the design: "from discovery").
2. **Outcome by structured flags, never by text** (Q2's rule for `lease_lost`, applied to every outcome): `lease_lost`
   from the holder; `abandoned` when a served `run` was not `"3"` (the four re-checks); `done` when the version PUT was
   accepted and the fork reported `1.0`; `lane_failed` when the lane is on and nothing was stamped; any other end is a
   `BoundaryError("outcome")`. The `-1` text is carried verbatim as `progress_msg`.
3. **A 409 on `PUT /enrichment/version`** (the document is no longer the attempt's generation, S2 deviation 4) is
   `SideEffectDenied("document_stale")`: the fork's stamp call is outside any `try`, and returning 0 would make the fork
   raise its own "failed to stamp" `RuntimeError` instead. The process ends with the named code and no result document;
   S4 classifies it as the stale/abandon row (its claim re-check abandons the redelivery anyway), not as a retryable
   failure. A 403 is `gateway_refused` (Go recorded the refusal first).
4. **Decision route 403 is not swallowed.** The fork swallows every Redis failure; here a 502 (backend) keeps that
   semantics (a re-ask or a logged write), a 403 (Go's refusal: no VLM lane, bad field) is a `SideEffectDenied`, since
   swallowing it would pay every VLM call before Go fails the attempt anyway.
5. **`parse_generation`** is validated as an identifier and cross-checked against the `process_begin_at` the gateway
   serves (`generation_scope` on a mismatch); it is not required to equal `scope.generation`. S4 sends the attempt's
   `Enrichment.Generation` in both.
6. **`vlm_model_config.ref`** must equal `kb_parser_config.artifact_enrichment_vlm_model` verbatim (the fork resolves
   that picker by id, `artifact_enrichment.py:1035`), the same rule as the chat slot's `ref == task.llm_id`. The
   32-hex shape of the picker is the plan's refusal (S1), not re-checked here.
7. **`vision_inputs`** uses the handler's own branch predicate `is_vision_enabled_for_doc(parser_config,
   kb_parser_config)` (`task_handler.py:795`), not index mode's `vision_decision` (which also requires
   `_supports_vision_sidecar_indexing`): a vision dataset's EPUB is vision-ON for the handler (the plan's
   `vision_for_doc`, S1). The ref and sparse checks are index mode's.
8. **Cap 0** refuses the first uncached candidate without a call (`stopped_at_cap`); a fully cached document still
   stamps (Q6's intended reuse).
9. `EnrichStorage.obj_exist` answers `False` without a gateway call for a key outside `object_keys` (S2 constraint:
   the gateway 403s it, which would end the process inside `img_id_exists`).
10. The embedding by-id resolver answers only when `task.tenant_embd_id` is set and equals the id; by-ref only when
    `task.embd_id` equals the ref; the tenant default is denied (`_bind_embedding_model` only reaches it on a missing
    binding, which Go's request never has).

## Test runs

- Host: `python3 -B -m unittest test_canonical_enrich` → `Ran 60, OK (skipped=17)`.
- Lab runtime (command above): `Ran 60 tests in 428.333s, OK`; MARKER `/sidecar/canonical_enrich.py`.
- `pyright --project vision_sidecar/pyrightconfig.lab.json` → 6 errors, 9 warnings (pre-existing; the two new files
  are included and clean).
- `python3 -B vision_sidecar/vendor_tool.py verify` → `{"files": 1297, "verified": true, …}`.
- Surrounding host suites (named modules): `test_canonical_plan` 46 OK (32 skipped), `test_canonical_index_vision`
  50 OK (7), `test_canonical_index_toc` 35 OK (17), `test_canonical_index_chat` 56 OK (4), `test_canonical_admit` 13 OK
  (6); `test_canonical` 38 with 1 failure and `test_canonical_index` 29 with 1 failure, both pre-existing host-environment
  failures (host Python 3.10: `enum.StrEnum` missing in the vendored `common/constants.py` import; httpx transport import
  under the audit hook) that reproduce identically on the unchanged main checkout `/home/jo/rf/ragflow_go` and belong to
  the lab-image gate, not to this slice.
- Not run: Go (no Go change in this slice).

## Open risks

- The lab tier replaces the fork's `QdrantConnection` with a recording stand-in (`ci.qdrant_connection` patched, as
  the TOC lab tests do), so the connection's own seams never ran from the sidecar side here: `_assert_text_lexical_writable`
  (`GET /state/<name>` on every insert/set/delete), `_ensure_text_indexes` (`PUT …/index`), `_ensure_sparse_schema`
  (`PATCH`), the retrieve in `_fetch_scoped_payload` before every set/delete, and the storage-id translation of the
  delete bodies. S2 pins the Go side of each; acceptance A1 is the first end-to-end exercise. The first real run must
  scan the sidecar stderr for `canonical: <code>` lines (`AttributeError` would appear as `runtime_failure:AttributeError:…`).
- `DocumentAdapter.get_by_id` serves `run`, `process_begin_at`, `artifact_enrichment_version`, `id`, `kb_id` only;
  index mode's answer carried `status`. No path of the enrichment run reads `.status` (the group writers hard-code
  `available_int` 1 and call no `chunk_service` insert), verified by the stand-in runs, not by the real connection.
- The embedding fake is TEI-shaped (`HuggingFaceEmbed` without a jina profile); the lab's real embedding slot is the
  remote jina runtime (`profile jina_v4_retrieval`), whose `encode_texts` path this module did not exercise.

## Constraints for S4 (Go handler) and S5

- Request: exactly `REQUEST_FIELDS` of `canonical_enrich.py` (index's minus `chunks`, `source`, `chat_model_config`,
  plus `vlm_model_config`, `vlm_call_cap`, `vlm_dry_run`, `parse_generation`). `object_keys` must carry **every member
  crop** of the document's inventory (`img_id` keys), not only panels: the lane reads crops through `EnrichStorage.get`
  and the panel stitch reads them too; a crop outside the set ends the run (`object_read`). `parse_generation` =
  `Enrichment.Generation` (the gateway serves it as `process_begin_at`; a mismatch is `generation_scope`).
  `vlm_model_config.ref` = the KB picker verbatim; `model_type "image2text"`; `mode` stub/cloud; `vlm_call_cap` from
  `fork_sidecar.enrichment_vlm_call_cap`, 0 when the lane is off. `vision_model_config` present iff
  `is_vision_enabled_for_doc` (the plan's `vision_for_doc`), with `settings.qdrant`.
- Result: `outcome ∈ done|abandoned|lane_failed|lease_lost|dry_run`; `done ⇔ stamp_version != null`; Go cross-checks
  `stamp_version` with `gateway.Stamp()` (step 5 (iv)). `progress_msg` is the fork's text (≤ 4096). A non-zero exit
  with `Refusal() == nil` is the retryable sidecar row **except** code `document_stale` (stale/abandon) — S4 reads the
  code from stderr `canonical: <code>` as the TOC path does.
- Exit codes this mode adds: `lock_scope`, `document_scope`, `generation_scope`, `document_write`, `document_stale`,
  `tenant_scope`, `embedding_model_type`, `embedding_model_ref`, `tenant_default_model`, `vlm_model_type`,
  `vlm_model_ref`, `decision_scope`, `object_read`, `object_scope`, `object_key`, `object_bytes`, `object_limit`,
  `object_write`; boundary codes `vision_inputs`, `vlm_inputs`, `vlm_call_cap`, `vlm_model_*`, `vlm_dry_run`.
- The dry run calls none of `/enrichment/document`, `/enrichment/lease`, `/document/status`, the decisions routes
  (pinned: `doc_served`, `renewals`, `decision_get` all empty) — S2's constraint holds.
- Budget `BUDGETS["enrich"]` = 3 h: Go's call deadline must not be shorter.
- A dry-run request must carry `vision_model_config` whenever `is_vision_enabled_for_doc` is true: `check_inputs` runs
  before the dry-run branch (`vision_inputs` otherwise); `endpoints` still admits the gateway only.
- The exit code `document_stale` (version 409 with the JSON body `{"stale": true}`, written only by the stale branch of
  `serveEnrichmentVersion`) must map to the stale/abandon row, not the retryable sidecar row; nothing else
  distinguishes the two. The cancel branch's 409 stays Go's plain-text `http.Error` and exits `gateway_refused` with
  `Refusal() == nil`: the retryable row.
- Classify a 502 (backend failure) from the gateway's `BackendFailure()` / `Refusal()`, not from the stderr code: the
  sidecar exits `gateway_refused` on a 502 of the document and version routes as on a 403, so that name alone says
  nothing about who failed (review r1, Low).
- S5: the lane tests here use a loopback OpenAI-compatible fake (`FakeChat`) answering
  `{"decision","member_ids"}` from the locator JSON; the chat-stub `adjudication` rule must answer the same shape and
  the `**ERROR**` text for the stop-on-error case. `Image2TextConfig` must produce the `vlm_model_config` shape above.
- Not pinned here: P59's refusal is the gateway's (S2); the sidecar half proves the fork reaches the canonical-id
  upsert and that a refused store write ends the run. P49/P54/P58/P60–P63 are Go pins.

## Review r1 fix (version 409 contract)

Review r1 (High): Go answered both version 409s with `http.Error` text, the sidecar admitted 409 and then parsed JSON,
so the stale run exited `gateway_refused` (retried, not abandoned) against the real gateway; the loopback pin always
sent JSON and stayed green. Fix: Go's stale branch now writes 409 `{"stale":true}` (`application/json`, no refusal
recorded; S2 log, "Review r1 fix"); `EnrichGateway.write_version` reads a 409 body without trusting it: a JSON object
with `stale` exactly `true` is `document_stale`, anything else (Go's cancel text, other JSON, non-object) is
`gateway_refused`; statuses other than 200/409 are refused before any parse. `_answer` is unchanged for the other
routes. `Loopback` answers may carry a raw body and content type; `GatewayRouteTests.test_version_rows_changed_stale_and_refused`
now sends Go's exact bodies (`{"stale":true}\n`, `forkindex: attempt cancelled or stopping\n` as
`text/plain; charset=utf-8`), the other-JSON 409s `{"stale": false}`, `{"stale": "true"}`, `{"held": false}`, `[true]`,
and a 403 carrying `{"updated": 0}`.

Mutants (host tier, `python3 -B -m unittest test_canonical_enrich` per mutant; all killed, 7/7):

| Mutant | Edit | Killed by |
|---|---|---|
| PY1 | every 409 that decodes is `document_stale` | the four other-JSON 409 subtests |
| PY2 | the pre-fix body (`_answer` admitting 409, any 409 stale) | the four other-JSON 409 subtests |
| PY3 | stale = key present | `{"stale": false}`, `{"stale": "true"}` |
| PY4 | stale = truthy value | `{"stale": "true"}` |
| PY5 | drop the 200/409 status gate | the 403 `{"updated": 0}` cell |
| PY6 | stale never matches (`== "true"`) | Go's exact stale body |
| PY7 | an undecodable 409 is `document_stale` | Go's exact cancel text body |

PY2 also shows the sidecar half alone was not the bug: against Go's new bodies the pre-fix client already maps both exact
bodies right; the fix that matters for the wire is the Go body, the sidecar change removes the reliance on "any 409 is
stale". Runs after the fix: host 60 tests OK (17 skipped, lab-only); lab runtime (command above) 60 tests OK, marker
`MARKER:/sidecar/canonical_enrich.py`; `pyright --project vision_sidecar/pyrightconfig.lab.json` 6 errors, 9 warnings
(unchanged, pre-existing); `vendor_tool.py verify` `verified: true` (no vendored change).
