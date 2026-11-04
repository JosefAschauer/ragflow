# Lab re-vendor r36 (fork invariants 209-230, prodbug round 4): enumeration

Status: 2026-11-04, v2, enumeration only. No code was changed and nothing was vendored. Review r1 (codex
gpt-6-astra + reviewer, SHIP WITH FIXES, `review_revendor_r36_enum_r1.md`) is folded in; §8 maps each finding to its
change. **Operator decisions 2026-11-04: O1-O7 accepted as recommended in §6** (O1 lab ahead of production on
216-230, structure-row count recorded; O2 Option A nullable Go column; O3 reduced wrapper with `take_call`, lab cap 0 =
no calls; O4 both backfill scripts in `EXACT`, not run; O5 RC-37 merge ported to Go `UpdateChat` + web; O6 indexes
only where `payload_schema` lacks them, after a backup; O7 busy refusal recorded as a deviation, "stop the
enrichment, then reset" a later slice). Next: implementation in `/home/jo/rf/ragflow_go-revendor-r36`.
Target: fork `22bb643314478d4399b6a19b410c611ae38dfbf5`, committed tree only. The fork working tree is dirty
(`AGENTS.md`, `.serena`, untracked files) and was ignored. Base: vendor `source_head`
`9b5b74784ebd67120e334e28a7da811f63ff8c49` (r35, 2026-10-27).
Every claim carries a file:line, a commit or a command. Inferences are marked INFERRED. "fork X:N" means
`git -C /home/jo/rf/ragflow_p1 show 22bb64331:X` at line N.

## 1. Hard facts (measured 2026-11-04, read-only)

### 1.1 Target choice

- **Recommended target: `22bb64331`** (RC-12 d-core, invariant 230, 2026-11-04). It is the latest fork commit that
  carries code. The ten commits after it, up to fork HEAD `7a4ff2cc7`, are docs only:
  `5ced39b48 628fb049e 225d10565 6fab1adaf 66ba1b31e daa3f6d4f c996513da b394621e8 36449962a 7a4ff2cc7`.
  `git diff --name-status 22bb64331 7a4ff2cc7` lists 4 files, all under `docs/`, so either commit gives the same
  vendored bytes.
- **Correction to the brief.** `git rev-list --count 9b5b74784..7a4ff2cc7` = **92** commits, not 50
  (`..22bb64331` = 82). The path count is right: `git diff --name-status 9b5b74784 7a4ff2cc7` = 177 paths.
- **The RCs cannot be taken one at a time.** One re-vendor carries every code commit in the range: the requested RCs
  (42, 40/41, 45, 34, 46/47, 12 d-core, 36/37/38, 43/44, 51, 48) and also RC-50, 53/54, 55, 59, 60(1), 62, 64, 65, 67,
  11, 12 (b), 12 (c) and inv-208 B1/B2. vendor_tool takes whole files from one commit (`plan_update`,
  `vendor_tool.py:195-262`), and the files are shared across RCs. For example, `rag/svr/task_executor.py` carries
  RC-41 (`3269f0be9`), B2 (`5f8f78522`), RC-11 (`a9f24b4cd`) and RC-12 d-core (`22bb64331`). §3 covers every RC in
  the range.
- **Production state.**
  - Invariants 209-215 are deployed in production: RC-40/41/45 on 2026-11-01 09:56 UTC (register :1504, :1572); RC-34
    and RC-36..38, 43/44, 46/47 per fork `e555c78bf` "211-215 deployed".
  - Invariants 216-230 are **not deployed** (fork `e555c78bf` onward; register RC-48 :1629, RC-51 :1742, RC-12 (b),
    (c) and (d-core) :470-510).
  - **This round puts the lab ahead of production** for 216-230 (decision O1).

### 1.2 Delta by class (`git diff --name-status 9b5b74784 22bb64331`, classified with `vendor_tool.safe_name` and the manifest)

- **75 modified, already vendored.**
  - 73 of them are byte-equal to the base blob.
  - The other 2 are `lab_change` files: `rag/svr/task_executor.py` and
    `rag/svr/task_executor_refactor/task_handler.py` (§1.3).
  - Runtime files: `api/apps/{canvas_app,restful_apis/agent_api,chat_api,chunk_api,document_api}.py`,
    `api/apps/services/{dataset_api_service,document_api_service}.py`, `api/db/__init__.py`,
    `api/db/db_models.py`, `api/db/services/{connector,document,file_commit,file,knowledgebase,pipeline_operation_log,task}_service.py`,
    `api/utils/image_utils.py`, `common/constants.py`, `common/doc_store/{doc_store_base,infinity_conn_base,ob_conn_base}.py`,
    `memory/utils/{es_conn,gaussdb_conn}.py`, `rag/advanced_rag/harness/tools/compiled_expansion.py`,
    `rag/advanced_rag/knowlege_compile/{runner,structure,wiki,wiki_incremental}.py`, `rag/graphrag/{search,utils}.py`,
    `rag/llm/embedding_model.py`, `rag/nlp/search.py`, `rag/svr/task_executor.py`, nine
    `rag/svr/task_executor_refactor/*` files (`artifact_enrichment`, `chunk_service`, `dataflow_service`,
    `dataset_skill_generator`, `dataset_structure_merger`, `dataset_wiki_generator`, `embedding_service`,
    `embedding_utils`, `raptor_service`, `task_handler`), and
    `rag/utils/{chunk_identity,es_conn,gaussdb_conn,minio_conn,opensearch_conn,qdrant_conn,serenedb_conn,text_lexical}.py`,
    `rag/visual_graph.py`.
  - Plus 24 vendored tests.
- **32 added, allowlisted** (`.py` under `rag/` or `test/unit_test/<root>/`):
  - 3 runtime modules: `rag/utils/doc_store_replace.py`, `structure_rows.py`, `vectorless_rows.py`.
  - 28 pins: `*_inv213`..`*_inv230`, `test_settle_additive_rc45.py`, `test_cancel_settle.py`, and the two backfill
    tests `test_backfill_vision_{frames,structural}_inv208.py`.
  - 1 harness: `structure_merge_harness.py`.
- **63 not allowlisted** (16 M + 47 A). Per item, whether the lab needs a port elsewhere:

  | Item | Lab port? |
  |---|---|
  | `docs/**` (44 files) | No. Fork records. They are cited here where they are evidence. |
  | `scripts/verify_vision_rebase.sh` | No. It is the fork's gate; the lab gates are §6. |
  | `scripts/backfill_vision_frames.py`, `scripts/backfill_vision_structural.py` (inv-208 B1/B2) | **Decision O4.** The two vendored backfill tests load these scripts by path at import (fork `test_backfill_vision_frames_inv208.py:22-23`, `..._structural_inv208.py:32-33`), so they fail at collection unless the scripts join `EXACT` (`vendor_tool.py:17-23`; precedent `scripts/backfill_vision_page_sizes.py`). r35 §6 deferred B1/B2 for lab data. |
  | `scripts/audit_vision_image_refs.py` | No. It is a fork audit script (RC-59 rename only). |
  | `conf/infinity_mapping.json` (`mom_kwd`) | No. The lab is on Qdrant, and RC-11 is refused in the lab (§3). |
  | `test/testcases/**` (5 files, incl. `test_chunk_image_restore_rc34_unit.py`) | No. They test HTTP routes the lab owns in Go (RC-34 lab fix `49dc9f2e4`). |
  | `web/.../dataset/setting/python/form-schema.ts` + test (RC-36: 24 keys `.nullish()`) | **Yes, a web port.** The lab form is `web/src/pages/dataset/setting/fork-profile/form-schema.ts`. Still `.optional()` there: e.g. `image_table_context_window` :52, `overlapped_percent` :53, `mineru_parse_method` :55, `mineru_lang` :58, `enable_metadata` :211, `llm_id` :212, `table_column_mode` :214, `table_column_names` :224, `vision_sparse_model_id` :244. The lab's `cf43e46ec` made only the vision and visual-graph keys nullish (register :1379). |
  | `web/.../next-chats/chat/app-settings/{chat-settings.tsx, llm-setting-put-body.ts(+test)}` (RC-37) | **Decision O5.** The lab web already merges on the client (`chat-llm-setting-schema.ts:92-100` `mergeChatLlmSetting`, slice B). The port depends on whether Go PUT merges (§3 RC-37). |
  | `web/.../dataset/compilation/utils/skill-tree.ts(+test)` (RC-12 b/RC-55, path-tail label) | Optional. The lab skill tree is Go-native (`internal/service/dataset_artifact.go:382`). It is needed only if the Go compiler writes path-shaped `skill_kwd` (INFERRED). |

### 1.3 Mechanics of `vendor_tool update` with lab changes (measured)

- **Dry run.** `plan_update` was called from Python against the real vendor, with `allow_lab_change=True`. It writes
  only to a temp copy (`vendor_tool.py:251-256`). Script:
  `/tmp/claude-1000/-home-jo-rf-ragflow-go/c9fc13f3-8289-4b08-8aab-8b0ad872ef79/scratchpad/plan.py`.
  - **107 delta paths only:** `ERROR Unlisted file differs from commit: deepdoc/parser/epub_parser.py`. Any
    allowlisted file not in `--path` must equal the commit blob (`vendor_tool.py:240-245`). The 7 untouched lab files
    carry lab bytes, so they fail that check.
  - **107 + 9 lab files (114 distinct):** OK. The manifest goes from 1,297 to **1,329** files.
    `missing_local_imports` stays at 2, so `test_vendor.py:32` holds. New external root `test_document_service_purge`:
    a bare sibling import (fork `test_settle_additive_rc45.py:18`) that resolves only with that test directory on
    `sys.path`. New dynamic-import file: `test_backfill_vision_frames_inv208.py`.
- **All 9 `lab_change` files are therefore overwritten by fork bytes.** `update` writes fresh entries without
  `lab_change` (`vendor_tool.py:247`). The lab hunks must be re-applied, then re-recorded with
  `vendor_tool.record_lab_changes` (`:279-300`). It has no CLI; call it from Python, as the P2 round and
  `test_q1e3_prodbug.py:762` did.
  - The 7 files the fork did not touch get their lab bytes back unchanged. Their recorded `fork_sha256` stays.
  - For `rag/svr/task_executor.py` and `task_handler.py`, the fork digest moves:
    - task_executor: `8e0e1189…` → `d20c0c2a785877cd…`
    - task_handler: `1b943e79…` → `40e2e8f6b43a9158…`

    `test_vendor.py:39-51` `LAB_CHANGES` changes for exactly these two entries.
- **Overlap with the 9 lab_change files** (three-way merge = `git merge-file lab base fork`, in the scratchpad):

  | File | Fork hunks (base→target) | Lab hunks (base→lab) | Textual conflict | Semantic conflict |
  |---|---|---|---|---|
  | `rag/svr/task_executor.py` | 15 hunks: B2 split of `build_vision_points` into `_build_vision_units` + `_encode_vision_units` (@1282, @1346, @1436, @1570); RC-11 parent embedding (@2259-2443, @2904-2912); RC-41 cancel settle (@3460); inv-230 log `kb_id` (@3482); imports (@15, @42, @346) | 13 hunks (RC-49 P2/P2b): region skip report (@854-1079), `build_vision_points(..., report=None)` + skip message after the region load (@1279, @1343), `run_vision_sidecar` returns the report (@1644-1812), `merge_vision_indexes_parser_config` (@1780), `vision_sidecar_required` (@3257) | **No** (`merge-file` exit 0) | **YES, blocking.** The lab's `report` parameter stays on `build_vision_points`, but the lines that use it (`_load_region_vision_units(..., report)`, `region_skip_message(report)`, `progress_callback(msg=…)`) land in the fork's new `_build_vision_units(task, binary, chunks)`, where neither `report` nor `progress_callback` is defined (merged file lines 1352-1434). Every vision ingest would raise `NameError` inside `run_vision_sidecar`, and index mode's `vision_region_skips` (`canonical_index.py:808-851`) would never fill. Resolution: thread `report=None, progress_callback=None` through `_build_vision_units`, and pass both from `build_vision_points`. The fork's B2 script calls `_build_vision_units(task, binary, chunks)` and keeps working with the defaults. Pyright does not catch this: `pyrightconfig.lab.json` covers neither `vendor/` nor `canonical_index.py`. Only the lab-image unittests do (`test_task_executor.py` P2b pins, `test_canonical_index_vision.RegionSkipResultTests`). |
  | `rag/svr/task_executor_refactor/task_handler.py` | 12 hunks, all RC-43/44 (`e56a3e697`): imports, `_enrichment_lease_holder`, lease `lock_value`, `report_stage` heartbeat (@23-931) | 1 hunk @1034 (vision gate through `vision_sidecar_required`) | No | No. Disjoint functions. |
  | `epub_parser.py`, `naive.py`, `chunk_builder.py`, `base64_image.py`, `test_epub_images.py`, `test_task_executor.py`, `test_base64_image.py` | none | RC-49 | n/a | n/a. Restore the lab bytes. |

- **Enrichment version constants.** No `ARTIFACT_ENRICHMENT_*_VERSION` constant changes in the delta (`git diff …
  artifact_enrichment.py common/constants.py | grep VERSION` is empty). The S6 r1 F8 re-vendor checklist
  (`go_lab_rebase_prompt.md:995-997`) therefore needs no re-enrichment.

## 2. Impact checked (method)

- Read the fork diff commit by commit (`git show <c> -- <file>`) for the 26 code commits. Each was classified by the
  lab mode that reaches it:
  - index: `canonical_index.py`, with the plan refusals in `canonical_plan.py:371-454`;
  - enrich: `canonical_enrich.py`, which runs `TaskHandler._run_artifact_enrichment` unmodified at `:759`;
  - query and answer: `canonical_query.py`, `canonical_answer.py`;
  - validate: `canonical_validate.py`;
  - or a Go-owned route.
- For every new datastore request, payload key or signature, read the Go gateway that admits it:
  - `internal/forkquery/shapes.go`: `checkFilter` :325, `checkMustNot` :520-547, leaf specs :225-248;
  - `internal/ingestion/forkindex/gateway.go`: `textFilterIndexes` :627-629, `checkPayloadIndex` :667-691;
  - `internal/ingestion/forkindex/enrichment.go`: lease and decision routes :512-525, :626-630.
- Go owners were found with `codegraph explore` / `codegraph callers`, e.g. callers of `checkMustNot` and
  `checkFilter`, and the enrichment sweep and lease call sites. Serena `find_referencing_symbols` was used for
  callbacks: the `bounded_adjudicator` install at `canonical_enrich.py:670`, and `_adjudicate_candidate`. grep was
  used for literals (`textFilterIndexes`, `vlm_call_cap`, `structure_published`, `LAB_GAPS`).
- Lab-change merges: `git merge-file` plus a symbol read of the merged `build_vision_points` (§1.3).
- The schema was checked against `internal/entity/dataset.go:160-185`, `internal/dao/migration.go`,
  `internal/forkquery/labdata/columns.go:21-23, 220-230`, and `canonical_answer.py:167-199` (`narrow_models`).
- Three read-only sub-enumerations (enrichment/task row; datastore/query; API/schema/web/goldens). The main agent
  re-checked their load-bearing claims:
  - the fork `_adjudicate_candidate(..., take_call=None)` at fork `artifact_enrichment.py:1047` and its 6-argument
    call at `:1208`;
  - `checkMustNot` admitting only two clauses (`shapes.go:518-547`);
  - `textFilterIndexes` with 7 fields (`gateway.go:627-629`);
  - the RC-67 Go plan always emitting `StepEnrichmentTrigger` (`forksettings/document.go:478-480`);
  - the settings generator's PATCH cut (`harness/gen_fork_settings_golden.py:497-500`) against fork
    `document_api.py:352-357`;
  - `LAB_GAPS` (`test_canonical_answer.py:383-386`).
- The implementation round repeats CodeGraph impact and Serena references for every Go symbol it changes.

## 3. Per RC

Columns: fork commits → vendored files → lab reach → Go-side counterpart → pin → risk. "Go-owned" means the lab
route is Go and the vendored Python is dead in the lab.

| RC (inv) | Fork commit → files | Lab reach | Go-side counterpart | Pin / test | Risk |
|---|---|---|---|---|---|
| **RC-40** (209) | `3269f0be9` `rag/utils/qdrant_conn.py` `TEXT_FILTER_INDEX_FIELDS` adds `source_doc_ids`, `source_id`, `doc_ids_kwd` (keyword), created only with a NEW collection (fork `qdrant_conn.py:63-80, 875-929`) | Index mode, on a tenant's first text collection | **Yes.** Add the 3 fields to `textFilterIndexes` (`forkindex/gateway.go:627-629`). Today `checkPayloadIndex` refuses them (`:667-691`). Register :1483 confirmed | `forkindex` gateway cells: one admit per field, one refusal with the wrong schema; the count pin at `gateway_test.go:362-363` goes from 7 to 10 | **High** for a new tenant's first ingest (refused). Existing collections: operator data step O6 (`scripts/ensure_qdrant_filter_indexes.py`, in `EXACT`) |
| **RC-41** (209) | `3269f0be9` `task_executor.handle_task` cancel settle, `task_service.settle_stalled_task(append)` | **Not reached.** The lab never runs `handle_task`; `has_canceled` is `lambda: False` (`canonical_bootstrap.py:408, 504`) | None. Go's ingestion task has its own STOPPED state machine (`internal/service/document_parse.go:773-794`). **Register :1505 ("re-vendor covers RC-41") is refuted:** the code is vendored but dead in the lab | Vendored `test_cancel_settle.py` | None |
| **RC-42** | `0251d7dee` `rag/visual_graph.py` `_evidence_text_extension` requires the dense vector | Not reached: the VG build is refused in plan mode (`canonical_plan.py:431-432`); the query leaf S24 is unchanged (`shapes.go:374-400`) | None. Register :1525 "re-vendor the fix" is satisfied by the vendor update | Vendored `test_visual_graph.py` | Low |
| **RC-45** (210) | `44c78de3e` `document_service._sync_progress` | Go-owned (document progress) | None. Go's ledger readers select only the empty `task_type`, so enrichment rows never set document state (`internal/ingestion/forkrun/enrichment.go:24-27`) | Vendored `test_settle_additive_rc45.py` (needs its sibling `test_document_service_purge` on `sys.path`, §1.3) | None |
| **RC-34** (211) | `81fc31153` `chunk_api.py`, `image_utils.py` | Go-owned. The fork's fix ports the lab's `49dc9f2e4`, and the lab also has the per-chunk lock the fork lists as a gap (register :1319-1338) | None | none | None |
| **RC-46/47** (212) | `4bc50dfe7` `artifact_enrichment.py` (fork :1047-1226): `_adjudicate_candidate(cand, bundle, system_prompt, storage_get, crop_exists=None, take_call=None)`, called with 6 positional arguments (fork :1208); per-run `_take_call` under `ARTIFACT_ENRICHMENT_VLM_CALL_CAP` (env, **0 = unbounded**, fork :1176); stop after the first error or at the cap (fork :1180-1210). `common/constants.py` +7 | **Reached** (enrich mode) | **Sidecar, blocking:** the lab wrapper `bounded_adjudicator`'s `adjudicate(cand, bundle, system_prompt, storage_get, crop_exists=None)` (`canonical_enrich.py:523`, installed :670) accepts 5 arguments, so the fork's 6-argument call raises `TypeError` outside the fork's catch-all, and every lane run with candidates fails. The wrapper cannot simply be removed (register :1602 suggests that). Lab `vlm_call_cap` **0 = no calls** (`internal/visioncanonical/enrich.go:50`, `validEnrichRequest` ~:172; `fork_sidecar_config.go:29-33`), while the fork's 0 = unbounded. The fork's `stats` (calls, stopped_at_cap) goes only to a log line, but the lab result needs them (`VLM_STAT_KEYS` `canonical_enrich.py:29`). **Recommended (decision O3):** keep a reduced wrapper that accepts `take_call` and passes `original` a `lab_take_call`: refuse at `stats.calls >= stats.cap` (set `stopped_at_cap`), else ask the fork's `take_call`, else count. Errors are counted only when not cap-blocked. Dead after the change: `BundleProxy`, the `error_prefix` reply, `VLMStats.stopped` and the wrapper's stop-on-error (:524-526); the fork now stops itself. The env var stays unset in the lab (none under `docker/` or `vision_sidecar/`), so the fork bound is inert. INFERRED: setting the fork global per request would be racy across concurrent runs in one worker. Go: none if the wrapper is kept | `test_canonical_enrich.py`: the fake original's shape (:614-690); C1a-d over the real vendored function (:1707-1768); delete the P44 control (`control_max_calls` :1175-1233, spec :1329, test :1462-1467), because `max_calls`/overflow are gone; recheck `'error': 2` at :1434. New cells: cap 0 with the lane, cap N, stop on the first error, no-crop spends nothing | **High** until the wrapper is adapted |
| **RC-12 (a)** (213) | `a3a1b47f8` skill/wiki writers, `dataset_api_service.delete_skill`, `es_conn.insert` | Go-owned/dead. The lab runs compiles in Go (`internal/.../knowledge_compile/consumer.go:1637`); plan refuses `structure_compile` (`canonical_plan.py:406-410`) | None in r36. Go-native equivalents are a lab item outside the re-vendor | Vendored `*_inv213` | None |
| **RC-36/37/38** (214) | `f5a483cda` `chat_api.py` `_merge_put_llm_setting`; web `form-schema.ts`, `chat-settings.tsx`, `llm-setting-put-body.ts` | Go-owned (chat API, dataset settings) | **RC-36:** web port of the 24-key nullish set (§1.2). **RC-37:** Go `UpdateChat` replaces `llm_setting` on PUT and merges on PATCH only (`internal/service/chat.go:972-982`); the lab web merges on the client. An SDK/API PUT and a switch-off still differ from the fork. Decision O5: port the merge rules into the Go PUT (null removes a key; a model pair is replaced whole; a submitted `<key>` drops `<key>_enabled`), or record the client merge as a deviation. **RC-38:** none; Go fills no `rerank_blend_alpha` (register :1434) | RC-36: `form-schema.test.ts` with null per key. RC-37 if ported: one Go cell per wire rule. Vendored `test_chat_llm_setting_put_inv214.py` (Python route, dead in the lab) | Medium (RC-37 API parity) |
| **RC-43/44** (215) | `e56a3e697` `task_handler.py` (stage progress 0.10/0.20/0.60/0.90 + 30 s heartbeat; lease `lock_value=f"{id}:{uuid}"`; `_enrichment_lease_holder`), `constants.ARTIFACT_ENRICHMENT_PROGRESS_INTERVAL_S` | Reached (enrich) | None required. Progress events go to `EnrichRecorder` only (`canonical_enrich.py:576-590`); the outcome reads the last event (:677). `lock_value` is absorbed by the lease adapter's `**kwargs` (:319); the holder read sits behind a failed `acquire()`, and `GatewayLease.acquire` always returns True (:299). Go's lease owner is already unique per run (`forkrun/fork_enrichment.go:104`). Showing stage progress on the Go row would need a new gateway route (optional, not proposed) | Recheck lane-failure `progress_msg` cells (`test_canonical_enrich.py` ~:1378/1434/1493; INFERRED they may now end on a stage message) | Low |
| **RC-51** (216) | `bab755c35` `document_service` decision-hash delete at re-parse/delete | Go-owned | None. Decisions live in `fork_enrichment_decision`, purged with the document (`forkrun/purge.go:133`). **Register :1762 "no gap" confirmed** | none | None |
| **RC-48** (217) | `30a2c0b4f` `document_service` enqueue failure deletes its row | Go-owned | None. Go creates an unpublished row and the sweep publishes or abandons it (`forkrun/enrichment.go:149-189, 289`). **Register :1653 confirmed** | none | None |
| RC-50 (218), RC-64 (222) | `19385de3f`, `11f4d083c` `rag/llm/embedding_model.py` (`JinaMultiVecEmbed` honours `base_url`; SiliconFlow path rule) | Model construction in the index/query workers (INFERRED) | Check which factories the lab model rows resolve to. A `JinaMultiVecEmbed` row with a non-empty `base_url` (e.g. model-egress) changes egress target. Register :1741 says the lab Jina is local (latent) | `embedding_check_golden.json` (§5) | Low-medium, INFERRED |
| RC-62 (220) | `6c0c276b1` `document_api.py` stop | Go-owned | Data safety: no gap. Go `StopParseDocuments` cancels only the ingestion task (`document_parse.go:680-718`) and has no enrichment-in-flight branch. **Behaviour differs** (review r1 S2): the lab stop cannot stop a running enrichment, so the RC-59 PATCH path below is refused as busy. Decision O7 | per O7 | Low (UX) |
| RC-59 (219) | `4b2162eaa`, `0aae6943f` (`document_service.stop_additive_runs_for_reparse`, `file_service`, `connector_service`, canvas/agent/chunk/document APIs) | Go-owned | None for behaviour. Parse, purge, marker pass and enrichment share the `forkrun_<doc>` Kvrocks lease (`forkrun/lease.go:31-48`; callers `fork_document.go:280,366`, `purge.go:298`, `enrichment_marker.go:138`, `fork_enrichment.go:104,212`), and the gateway checks the parse generation (`canonical_enrich.py:352-354`). **Register :1908 answered: no data-safety gap. Behaviour differs** (review r1 S2): during an enrichment run, a lab reset PATCH is refused by `GuardForkDocuments` ("busy … stop any running parse and retry", `forkrun/purge.go:298-302`), and the Go stop does not cancel enrichment. The fork stops the run and proceeds. Decision O7 (port "stop the enrichment, then reset", or record the busy refusal as a deviation in the register). It also **breaks the settings generator** (§5) | Generator cut with reason "shared forkrun lease; busy refusal (O7)"; if O7 = port, a Go cell: PATCH reset during a held enrichment lease stops the run and resets | Medium (generator, UX) |
| RC-60(1) (221) | `0a176123b` `artifact_enrichment` `cancel_check()` before `store.put` | Reached (enrich) | None: one more renew per stored decision via `GET /enrichment/lease`, admitted (`forkindex/enrichment.go:512-525`); Go refuses a put after stop (:626-630) | Optional: lease 409 before put → `lease_lost`, no put | Low |
| RC-65 (223) | `19c8654e2` `chunk_api.parse` uses `reparse_blocked` | Go-owned. Go `clearParseResults` refuses only RUNNING/STOPPING (`document_parse.go:441-443`), and deletes a SCHEDULED row through `DeleteIfTerminal` (:106-112) | **Pin first** (a SCHEDULED doc, and a FAIL doc still settling, re-parsed via `POST /datasets/:id/chunks`); port only if rows are deleted under a live run (INFERRED safe under the single Go task model) | as stated | Low-medium |
| **RC-67** (224) | `8ac8b8cf0` `document_api.py` PATCH: no enrichment backfill when `reparse_needed` (fork `document_api.py:377-385`) | Go-owned: **gap.** `forksettings/document.go:478-480` always emits `StepEnrichmentTrigger`; `StepReset` follows (:482-511) | **Go port** (review r1 S3): suppress `StepEnrichmentTrigger` whenever the final plan holds any `StepReset`. Key on the plan, not on a condition list: the fork's `reparse_needed` also covers `chunk_method` equal to the current one on a pipeline document, where Go `chunkMethodSteps` resets (`forksettings/document.go:540-542`) | Go cells, all with a `parser_config` change: template-group change → no trigger; OCR-override change → no trigger; `pipeline_id` → no trigger; a different `chunk_method` → no trigger; **the same `chunk_method` on a document with a `pipeline_id`** → no trigger; a config change with no reset → trigger. `golden_test.go:78` piece hash moves (§5) | Medium |
| RC-53/54 (225/226) | `1a52b52d7` doc-store deletes (ES/OS/OB/Infinity/GaussDB/SereneDB) | Not reached: `qdrant_conn.py` is untouched | None | Vendored `test_doc_store_delete_inv225_226` | None |
| RC-11 (227) | `a9f24b4cd` parent vectors + `mom_kwd` | Not reached: plan refuses `parent_chunks` (`canonical_plan.py:453-454`); index refuses `mom` rows (`canonical_index.py:225-226`) | None. `mom_kwd` in Go `List`/`SwitchChunks` (`internal/service/chunk/chunk.go:954` excludes `mom_id` only) is RC-83, a separate pre-existing item | Existing refusal pins | Low |
| RC-12 (b)/RC-55 (228) | `6f61fb8e6` `vectorless_rows.py`, `doc_store_replace.py`, `text_lexical.py`, wiki/skill/RAPTOR writers | Writers not reached (RAPTOR refused `canonical_plan.py:404`, structure_compile :410). `build_text_lexical_vector` is used by lab tests and oracles, but canonical rows never carry the closed kinds | None; web `skill-tree.ts` optional (§1.2) | Vendored `*_inv228` | Low |
| **RC-12 (c)** (229) | `9e5f56c6c` `rag/nlp/search.py` `_exclude_structure_graph_rows` (fork :1193-1205), wired into `Dealer.retrieval` (fork :2728); `graphrag/search.py`, `graphrag/utils.py`, `visual_graph.py`, `structure_rows.py` | **Every text retrieval** (query and answer modes): `Dealer.retrieval` sets `req["must_not"]` (fork search.py:2728). The S16 zero-hit retry reuses the same `filters` (fork search.py:1766-1768, VERIFIED). **Vision does not get the clause** (review r1 B1): `_vision_branch_candidates` builds its own condition from the navigation and group exclusions around `vision_context_only_b` only (fork search.py ~:581). Rendering (fork `qdrant_conn.py` `_build_filter` :566-617): the group and navigation exclusions are `must_not.exists`, rendered as `IsEmpty` on `must` (:584-593). The new list value renders as a real `must_not` entry `{key: knowledge_graph_kwd, match: {any: ["entity","relation"]}}` (:594-595) | **Yes, blocking.** `checkMustNot` admits only `available_int < 1` and `vision_context_only_b` (`shapes.go:518-547`), reached through `checkFilter` (:325). Add a leaf flag (e.g. `structureGraphRows`) to `leafSpec` (:225) and set it on **`textSearchLeaf` and `documentScrollLeaf` only** (:240-248). **Not** on `visionSearchLeaf`: the vision leaves (`shapes.go:723, 746, 780`) stay exact. Admit exactly that clause. The KG legs (`must_not exists compile_kwd`) hit S4/S6, which stay refused (:71-75) | Forkquery cells, one per shape: text hybrid with the clause → admitted; S16 scroll with the clause → admitted; the same text/S16 body without it → refused; `any` holding another kind → refused; **a vision maxsim body carrying the clause → refused** (pins the clause's absence on vision). The implementation round replays the exact bodies the vendored code sends (as r35 C5) | **Blocking**: all lab text retrieval is refused until it lands |
| **RC-12 (d-core)** (230) | `22bb64331` `dataset_structure_merger.py` (+989), `compiled_expansion.py`, `runner.py`, `structure.py`, `knowledgebase_service.py`, `task_service.py`, `pipeline_operation_log_service.py`, `api/db/__init__.py` `STRUCTURE_MERGE_TASK_TYPES`, `db_models.Knowledgebase.structure_published` | W5 merges, triggers and log re-anchoring: dead (the lab's structure merges are Go-native, `knowledge_compile/consumer.go:1637`, routes `router.go:371, 424-426`). **Exception:** answer mode imports `compiled_expansion.py` (`agentic_rag.py:51` → `harness/tools/search.py:290`). A KB-wide compiled expansion reads `KnowledgebaseService.get_structure_published` (fork `knowledgebase_service.py:126`, `cls.model.structure_published`). Under the narrowing that column is masked: `MaskedColumn.__get__` raises `SideEffectDenied` (`canonical_answer.py:113-124`). **`SideEffectDenied` is a `BaseException`** (`vision_sidecar/canonical.py:40`), and the fork catches `Exception` only (fork `compiled_expansion.py:297-300`). So **the agentic turn fails**; there is no fallback (review r1 B2, verified) | Schema: §4, decision O2 (Option A: a nullable Go column; Option B: a descriptor answering None). No Go port of the vendored W5. The Go-native analogue (W5 ownership, RC-93 exclusion) is outside the re-vendor | One answer-mode cell: an agentic turn with a KB-wide compiled expansion returns document rows only and does not fail (red today, under the masked column). `LAB_GAPS` per O2 (§4) | **Blocking for agentic KB-wide compiled expansion** until O2 lands |
| inv-208 B1/B2 | `a166c3084`…`e49651dc2`: `scripts/backfill_vision_{frames,structural}.py`; `task_executor` split; `artifact_enrichment.pool_group_vectors` extraction; `task_service.pdf_task_page_ranges` extraction; `minio_conn.obj_missing` | Split reached (index, §1.3 conflict); extractions reached (plan capture `CANONICAL.md:221`, enrich group writer), behaviour-preserving on reading; `obj_missing` B2-only | None unless B2 runs in the lab (the storage adapter would need `obj_missing`) | Existing plan and `test_canonical_enrich` vision-group cells stay green; backfill tests per O4 | Low (plus the §1.3 blocker) |

## 4. Schema

- **Only one schema change in the delta:** `Knowledgebase.structure_published TextField(null=True)` (fork
  `api/db/db_models.py:1317`), added by `migrate_db` (fork :2643). There is no new index and no new table.
  `PipelineOperationLog.kb_id`, used by the inv-230 re-anchor, already exists in Go (`internal/entity/pipeline.go:33`).
  The `task_service`, `pipeline_operation_log_service`, `knowledgebase_service` and `document_service` hunks query no
  column the lab lacks.
- **Go entity / migration.** `internal/entity/dataset.go:160-185` has no `structure_published`, and neither does
  `internal/dao/migration.go`.
  - **v1 premise refuted (review r1 B2).** v1 recommended no Go column and assumed answer mode masks the column
    harmlessly. In fact the masked read raises `SideEffectDenied`, a `BaseException` (`canonical.py:40`, raised by
    `MaskedColumn.__get__`, `canonical_answer.py:113-124`). The fork's `except Exception` (fork
    `compiled_expansion.py:297-300`) does not catch it, so an agentic turn with a KB-wide compiled expansion fails.
  - **Option A (recommended): a Go column.** Add a nullable `text` column `structure_published` to
    `entity.Knowledgebase` (`internal/entity/dataset.go`), created by GORM AutoMigrate, with no index and no Go writer.
    - In the lab it stays NULL. The fork reads NULL as `[]`, i.e. no published pairs, so compiled expansion uses
      document rows only.
    - The narrowing sees the column and stops masking it. `LAB_GAPS["knowledgebase"]` (`test_canonical_answer.py:383-386`)
      stays unchanged, as does the labdata drop entry below: the lab does not copy production's published set.
    - This is consistent with AGENTS.md "Shared database schema": one column, nullable, no index, defined on both sides
      (Peewee fork model + Go entity).
  - **Option B: a narrowing descriptor.** Answer `None` for `structure_published` through a descriptor in
    `canonical_answer.py`, as `TenantDefaultColumn` (:127) does for the relocated tenant columns. `LAB_GAPS` then gains
    `structure_published` and its descriptor cell. There is no schema change, but the shim lives in the sidecar.
- **Migration before executors (the production rule).** Under Option A, the API (Go AutoMigrate) must run before any
  sidecar answer worker reads the column. The recreate order api → admin → ingestor gives that; the deploy step checks
  the column in `information_schema` before the first agentic smoke. Under Option B there is no migration.
- **labdata importer (required in r36).** Add `structure_published` to the knowledgebase drop list
  (`internal/forkquery/labdata/columns.go:225-229`). An unlisted production column fails the map (`:21-23`, `c.done()`).
  Without the entry, the first TCM export after production deploys inv-230 fails. The entry is safe before production
  migrates: `drop()` only marks a column as used (`columns.go:162-166`; review r1 N4). Pin: a `columns_test.go` cell
  with a production row carrying `structure_published`, which must map and drop it.
- **Answer-mode narrowing pin:** `test_canonical_answer.py:383-386` `LAB_GAPS`. It is unchanged under Option A and
  gains the column under Option B. Its comment records the date of the schema read; re-read `information_schema` on a
  migrated copy.

## 5. Goldens and lab wrappers

| Golden / wrapper | Why it moves | Action |
|---|---|---|
| `vision_sidecar/testdata/fork_settings_golden.json` + corpus (`harness/gen_fork_settings_golden.py`, Go `internal/forksettings/golden_test.go`) | (a) The generator hashes pieces from 14 vendored files, 6 of them in the delta. The only piece whose text changed is "update_document parser_config write" (RC-67); the others only shift line numbers. (b) **The generator exits** (`gen_fork_settings_golden.py:497-500`): RC-59 inserts `if reparse_needed and not DocumentService.stop_additive_runs_for_reparse(doc)` (fork `document_api.py:354-357`) at `route.body[index+4]`, where the generator expects only the `meta_fields` and rename writes. Read from code; confirm by running | (c) **The wrapped write raises a `NameError` in the fixtures** (review r1 S1): the wrapper "update_document parser_config write" (`gen_fork_settings_golden.py:512-514`) passes no `reparse_needed`, but the target write block now holds `if not reparse_needed:` (fork `document_api.py:384`). Fix: the wrapper takes `reparse_needed`, passed from the precondition wrapper's result, with one fixture cell per outcome: `reparse_needed` true → no backfill trigger; false → trigger. Then add a recorded cut for the stop-additive check (reason: the lab's shared `forkrun_<doc>` lease and the busy refusal, §3 RC-59, O7), next to the `reparse_blocked` cut (:523-524). Port RC-67 in Go, then move `portedPieces` at `golden_test.go:78` (`b063e99c…`) to the new hash. Regenerate in the lab image (`--network none`, r34 S8 procedure). `TestGoldenCases` and `TestGoldenPiecesMatchThePorts` must pass |
| `vision_sidecar/testdata/q1_retrieval_goldens.json` (Go golden runner; `harness/q1_fake_gateway.py`) | `rag/nlp/search.py` adds the RC-12 (c) `must_not` to every text retrieval (not vision, review r1 B1) | Regenerate after the forkquery change. Expected: no case change unless a fixture holds available kg entity/relation rows (INFERRED). Explain any changed case in the evidence |
| `vision_sidecar/testdata/embedding_check_golden.json` (`test_fork_embedding_check.py:87` pins `source_sha256` of the whole vendored `dataset_api_service.py`) | `dataset_api_service.py` changes (RC-12 a/b/c/d-core). `check_embedding` itself is unchanged; it moved from :1797 to :1852 | Regenerate. The AST digest (:44) should hold (INFERRED). Update the docstring line references at :36 |
| **Validator route digest** (`vision_sidecar/canonical_validate.py:71-72`, `ROUTE_FUNCTIONS[("api/apps/restful_apis/document_api.py", "update_document")]` = `d9321ced4f26…`) (review r1 B3) | The target's `update_document` hashes to `9542bc5905d5…` under the same `_segment` rule; the other 14 pinned definitions are unchanged. `check_routes` (:174-180) raises `route_drift` at worker start-up, so **every dataset/document validation would stop** | **A reviewed digest bump.** The worker runs `update_document` only up to `UpdateDocumentReq(**req)` (`canonical_validate.py:58-65`). The RC-59 stop-additive check and the RC-67 `if not reparse_needed` both come after that cut, so the validated behaviour is unchanged (reason: RC-59/RC-67). `NAME_NULL_MESSAGE` is still in the target. Gate: a validator start-up check (worker reaches ready, no `route_drift`), run **before** the lab-image gate |
| `plan_enrichment_golden.json`, `go_enrich_request_*` | Read by the enrichment lane; no request field changes (`REQUEST_FIELDS` `canonical_enrich.py:20-22` unchanged under O3) | Re-run only; no regeneration expected |
| `bounded_adjudicator` (`canonical_enrich.py:494-534`) | RC-46/47 signature and cap semantics (§3) | Reduce it, do not delete it (O3). Update its docstring; drop `BundleProxy` and the `error_prefix` trick; update `go_lab_rebase_prompt.md` (the `LabCallCapTests` line at :990-994) |
| `lab_change` records (`manifest.json`, `test_vendor.py:39-51`) | §1.3 | Re-record all 9; 2 fork digests move |
| `test_vendor.py` closure pins | §1.3: missing locals stay at 2 (:32); the external-roots set gains `test_document_service_purge` | Run it; no count pin on the roots (only `missing_local_imports`). The vendored pins are fork pytest files. The lab's `test_vendored_inv171.py` is a unittest wrapper for inv-171 only (:19, :36-37), so the new pins run under pytest in the lab image from the vendor root. The fork suite uses the same layout, and there `test_settle_additive_rc45.py`'s sibling import resolves (INFERRED from the fork gate passing). Confirm that it collects in step 9 |
| `vendor_tool.EXACT` | O4 | Add the 2 backfill scripts, or record 2 known failures |
| `test_vision_toggles.py` (vendored, changed in `f5a483cda`) | The r35 baseline had 2 pre-existing failures that read fork `web/` files | Re-measure the baseline. The changed test reads `web/.../python/form-schema.ts`, which the lab does not have (INFERRED: the same 2 failures, maybe different text) |

## 6. Proposed steps and open decisions

**Steps (after review of this enumeration):**

1. **Worktree** `/home/jo/rf/ragflow_go-revendor-r36` (branch `revendor/r36` from `spike/go-qdrant-rc1`), then
   `codegraph init`. The main checkout stays untouched until every gate passes: `vision_sidecar` is live-mounted, and
   the mount runs `verify` at activation.
2. **Pins first**, each shown red where a mutant exists. Order constraint: the B1 leaf split (text and S16 only)
   comes before any forkquery pin is written.
   - forkquery RC-12 (c) cells (§3): text and S16 admitted with the clause; the same bodies without it refused;
     another kind refused; a vision body carrying the clause refused;
   - forkindex RC-40 cells;
   - labdata `structure_published` drop cell;
   - Go RC-67 PATCH cells (§3, including the same-method-on-pipeline-document cell);
   - RC-59/O7 cell if O7 = port;
   - RC-65 SCHEDULED/settling re-parse cell (observation, §3);
   - sidecar:
     - RC-46/47 lane cells (cap 0, cap N, stop on the first error, no-crop) against the fake original with the
       6-argument shape;
     - the answer-mode KB-wide compiled-expansion cell (red under the masked column, green under O2);
     - the generator `reparse_needed` fixture cells (§5).
3. **V (vendor):** `python3 -B vision_sidecar/vendor_tool.py update --source /home/jo/rf/ragflow_p1 --commit
   22bb643314478d4399b6a19b410c611ae38dfbf5 --allow-lab-change` with `--path` × 114 (75 modified + 32 added + the 7
   untouched lab files; the 2 overlapping lab files are already among the 75). Add `--path` × 2 for the scripts if
   O4 = EXACT, after editing `EXACT`.
4. **M (three-way merges):**
   - restore the lab bytes of the 7 untouched lab files;
   - `git merge-file` `task_handler.py` (clean);
   - `git merge-file` `task_executor.py`, then fix the `_build_vision_units` semantic conflict (§1.3);
   - re-record all 9 with `record_lab_changes` (register `RC-49`; plans unchanged);
   - update `test_vendor.LAB_CHANGES` (2 digests);
   - update `go_lab_rebase_prompt.md` RC-49 lines (:123-161) for the new `_build_vision_units` threading.
5. **G (Go counterparts):**
   - `forkquery/shapes.go` (RC-12 c);
   - `forkindex/gateway.go` `textFilterIndexes` (RC-40);
   - `labdata/columns.go` drop list;
   - `forksettings/document.go` RC-67 (no trigger when the plan holds a `StepReset`);
   - RC-37 Go PUT merge if O5 = port;
   - RC-59 "stop the enrichment, then reset" if O7 = port;
   - `entity.Knowledgebase.StructurePublished` (nullable text, AutoMigrate) if O2 = Option A.
6. **W (web):** RC-36 nullish keys in `fork-profile/form-schema.ts` (+ test); RC-37 PUT body if O5 = port; optional
   skill-tree label. Then `npm run lint`, `type-check`, `test` in `web/`.
7. **S (sidecar wrappers):**
   - reduced `bounded_adjudicator` (O3) and its tests (§3 RC-46/47);
   - the `canonical_validate.py` `update_document` digest bump (§5, B3), with its reason;
   - the O2 Option B descriptor, if chosen.
8. **Goldens (lab image, `--network none`):**
   - generator `reparse_needed` wrapper + stop-additive cut + `fork_settings_golden.json`/corpus;
   - `q1_retrieval_goldens.json`;
   - `embedding_check_golden.json`.
9. **Gates:**
   - Go: `bash build.sh --test ./internal/forkquery/... ./internal/ingestion/forkindex/... ./internal/forksettings/...
     ./internal/forkquery/labdata/... ./internal/ingestion/forkrun/... ./internal/service/...`, then
     `bash build.sh --go` and the binary's help for each changed mode.
   - Sidecar offline (`vision_sidecar/README.md` "Offline boundary checks", :140-146): named-file host pytest
     (`test_canonical.py test_vendor.py`; never the whole directory), `pyright --project
     vision_sidecar/pyrightconfig.lab.json`, `python3 -B vision_sidecar/vendor_tool.py verify`.
   - **Validator start-up check (before the lab-image gate; review r1 B3):** start the validate worker on the worktree
     vendor (lab image, `--network none`). It must reach ready with no `route_drift`; then run one dataset create and
     one document PATCH validation case.
   - The full lab-image unittest suite (README :164-190: 34 modules, one per process, count the `Ran N` lines), plus
     the vendored pins in the lab image (the 28 new pins + the changed tests, under `test_vendored_inv171.py`'s inert
     environment). Baseline: re-measure the `test_vision_toggles` failures.
   - Gate 8 (r34/r35 procedure): a throwaway vision ingest and stub TCM turns.
     - Ingest: vision points written, `vision_region_skips` present, no refusal in the ingest log.
     - No `NameError` in the logs **or in the document's progress text**. `run_vision_sidecar` catches it and writes
       progress -1 "Vision indexing failed: name 'report' is not defined" (merged :1837; review r1 N1), so grep
       `progress_msg` too, not only tracebacks.
     - Stub TCM turns: text retrievals admitted with the new `must_not`, vision retrievals unchanged, 0
       `RefusalFilter`.
     - One agentic turn with a KB-wide compiled expansion (O2) that does not fail.
   - One stub enrichment run with the lane on (cap 0 → no call; cap N → `stopped_at_cap`).
   - **S4 measure (before O1 is accepted):** in `qdrant-go` (container IP; never `localhost:6333`, which is
     production), count the points in each lab text collection with `knowledge_graph_kwd` in {entity, relation} and
     `available_int` 1. Record whether they carry `compile_kwd` and `doc_id`, and whether the TCM import's text
     selection copies them (`labdata` `selection.go:44-46`). A non-zero count is the size of the lab-vs-production
     retrieval divergence O1 accepts.
10. **Review:** `codex-code-reviewer`, `TIER: complex`, at most two rounds.
11. **Deploy** (lab restarts are cleared for the lab stack):
    - Preflight: no ingestion or enrichment task RUNNING (lab MySQL).
    - **Quiesce first (review r1 N3, SUSPECTED risk):** `vision_sidecar` is live-mounted, so stop the ingestor (the
      enrichment sweep runs there) or pause the sweep before the fast-forward. A sweep could otherwise start an enrich
      worker on a half-updated vendor.
    - Fast-forward merge, then recreate api → admin → ingestor. Go AutoMigrate runs in api first. Under O2 Option A,
      check `knowledgebase.structure_published` in `information_schema` before the first agentic smoke.
    - Check for "fork worker ready" lines and no `byte drift`.
    - One retrieval smoke per test dataset.
    - Log scan for `byte drift|traceback|panic|RefusalFilter`.
12. **Records:**
    - ledger checkpoint;
    - register lab-status lines for every RC in §3, including the corrections: RC-41 "dead in the lab", RC-46 "wrapper
      reduced, not removed", RC-59/62 "no data-safety gap; busy refusal per O7", RC-51/48 confirmed;
    - `go_lab_rebase_prompt.md` invariant lines (RC-12 (c) leaf flag, RC-40 index set, RC-46 wrapper, RC-49
      threading).

**Open decisions for the operator:**

- **O1: lab ahead of production.** r36 takes invariants 216-230 (RC-51, 48, 50, 62, 59, 60(1), 64, 65, 67, 53/54, 11,
  12 b/c/d-core), which production has not deployed. Accept it, or stop at an earlier fork commit. An earlier commit
  is not useful here: the requested RC-12 d-core is the last code commit, and the files are shared (§1.1).
  - **Eval consequence (review r1 S4):** after r36, lab text retrieval drops `knowledge_graph_kwd` entity/relation rows
    at `available_int` 1 (structure-compile rows). Production still ranks them until it deploys inv-229.
  - Lab-vs-production comparisons on the imported TCM data can therefore diverge wherever such rows exist and are
    imported.
  - Step 9's S4 measure sizes this before acceptance (SUSPECTED small: production has no structure templates,
    register RC-12 (c) "no data step").
  - Recommendation: accept, with the measured count recorded.
- **O2: `structure_published` (review r1 B2; the v1 premise was false).** A masked read fails the agentic turn.
  - **Option A (recommended):** a nullable text column on `entity.Knowledgebase` via AutoMigrate. NULL reads as `[]`,
    i.e. document rows only. `LAB_GAPS` is unchanged; the labdata drop entry stays.
  - **Option B:** a narrowing descriptor answering None, like `TenantDefaultColumn` (`canonical_answer.py:127`); no
    schema change.
- **O3: RC-46/47 wrapper.** Recommended: keep a reduced `bounded_adjudicator` (lab 0 = no calls; stats in the
  result). The alternative is to change Go's cap semantics to the fork's (0 = unbounded), which touches
  `fork_sidecar_config.go:29-33`, `visioncanonical/enrich.go` and the `SweepCandidates(cap)` caller at
  `fork_enrichment.go:191`.
- **O4: inv-208 B1/B2 scripts.** Both are mode `100644` at the target (`git ls-tree 22bb64331 scripts/backfill_vision_*`),
  so `plan_update`'s executable refusal does not apply and `EXACT` is a real option. Add both to `EXACT` (vendored, so the two pins run; lab data backfill still needs its
  own OK), or record 2 known collection failures.
- **O5: RC-37.** Port the PUT merge into Go `UpdateChat` and mirror `llm-setting-put-body.ts`, or record the lab's
  client-side merge as a deliberate deviation for web saves. SDK/API PUT callers would then still replace.
- **O6: RC-40 data step.** Run `scripts/ensure_qdrant_filter_indexes.py` against the existing lab text collections
  (back them up first), or let only new collections get the 3 indexes.
  - First read each lab text collection's `payload_schema` (review r1 N2). Production deployed RC-40 on 2026-11-01,
    and the TCM importer copies production's payload indexes (`labdata/importer.go:972-976`), so imported collections
    may already have them.
  - Run the script only where they are missing.
- **O7: RC-59/62 behaviour (review r1 S2).**
  - **Port:** the Go PATCH reset (and the Go stop) stops a running enrichment run and then resets, as the fork does.
  - **Deviation:** keep the lab's busy refusal (`forkrun/purge.go:298-302`; the user retries after the run ends) and
    record it as a deliberate deviation in the register.
  - Recommendation: record the deviation in r36; schedule the port as its own lab slice. The data is safe either way;
    porting means a new cancel path into the enrichment lease, which is outside a re-vendor.

## 7. Remaining risk

- RC-12 (c): S16 is VERIFIED (search.py:1766-1768). The exact bodies are still proven only by the step-2 replay.
- O2: the agentic failure is read from code (`BaseException` vs `except Exception`). The step-2 cell makes it
  observable before the fix.
- The settings-generator exit and `NameError` (§5) are read from the AST checks and the fork text, not run.
- RC-65 Go behaviour on a SCHEDULED or settling document is unproven until its observation pin runs.
- S4 divergence size is unknown until the step-9 measure.

## 8. Review r1 (codex gpt-6-astra + main-agent reviewer: SHIP WITH FIXES; findings in the session scratchpad `r36_enum_review.md`)

| Finding | Verified against | Change in v2 |
|---|---|---|
| B1: vision leaves do not get the RC-12 (c) clause | fork search.py ~:581 (`_vision_branch_candidates`) vs :2728 | §3 RC-12 (c): flag on `textSearchLeaf` + `documentScrollLeaf` only; a vision cell pins the refusal of a vision body carrying the clause; S16 VERIFIED (:1766-1768); §5 q1 row; §6 step 2 order note; §7 |
| B2: masked `structure_published` fails the turn (`SideEffectDenied` is a `BaseException`) | `canonical.py:40`; fork `compiled_expansion.py:297-300`, `knowledgebase_service.py:126`; `canonical_answer.py:113-124, 127` | §3 RC-12 (d-core) blocking; §4 rewritten (Option A column, Option B descriptor, migration order); O2 reframed; step 2 cell, step 5, gate 8 agentic turn, deploy column check |
| B3: validator `update_document` digest drift | `canonical_validate.py:58-65, 71-72, 174-180` | §5 new row (reviewed digest bump, reason RC-59/RC-67, both after the `UpdateDocumentReq` cut); step 7; validator start-up check in step 9, before the lab-image gate |
| S1: generator wrapper lacks `reparse_needed` | `gen_fork_settings_golden.py:512-514`; fork `document_api.py:384` | §5 settings row (c): the wrapper takes `reparse_needed`, one cell per outcome; step 2, step 8 |
| S2: RC-59/62 "no gap" is data safety only | `forkrun/purge.go:298-302`; `document_parse.go:680-718` | §3 RC-59 and RC-62 rows; new O7; step 5; records line |
| S3: RC-67 condition list misses the same method on a pipeline document | `forksettings/document.go:536-542` | §3 RC-67: key on "the plan holds any `StepReset`"; cell added; step 5 |
| S4: O1 eval consequence | register RC-12 (c); `labdata/selection.go:44-46` (SUSPECTED) | O1 consequence; step 9 S4 measure in `qdrant-go` |
| N1: `NameError` is swallowed into progress text | merged `task_executor.py` :1837 | Gate 8 greps `progress_msg` |
| N2: payload indexes may already be imported | `labdata/importer.go:972-976` | O6: read `payload_schema` first |
| N3: quiesce before the fast-forward | live mount (SUSPECTED) | Deploy step: stop the ingestor or pause the sweep |
| N4: the drop entry is safe before production migrates | `columns.go:162-166` | §4 labdata bullet |
| Added: RC-41 reach VERIFIED; `DOC_ENGINE` string safe for `warn_if_structure_exclusion_unexpressed` | `canonical_*.py` grep; vendor `common/settings.py:172`, `canonical_index.py:521`, `canonical_query.py:609` | §3 RC-41 stands; no change needed (at most one warning per process) |
