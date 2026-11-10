# WP9 U10: abstain crossing enumeration

Unit U10 of `wp9_design.md` v2.1 (row :364). This is an enumeration only: no design and no code. It lists every
crossing that the fork's two operator scripts make. For each one it gives the fork `file:line` and either the lab
counterpart `file:line` or **no adapter**. U11 (row :365) is briefed only after this document has been reviewed.

Scope facts (verified in this session):
- Fork scripts: `/home/jo/rf/ragflow_p1/scripts/export_abstain_candidates.py` (114 lines) and
  `scripts/run_abstain_ab.py` (86 lines), last commit `c1820fc3f` (2026-09-23). Neither is vendored in the lab.
  `vision_sidecar/vendor/scripts/` has no copy.
- These files are byte-equal between the fork and `vision_sidecar/vendor/`: `rag/svr/task_executor_refactor/artifact_enrichment.py`,
  `api/db/services/artifact_gold_service.py`, `api/db/services/abstain_eval_service.py` and
  `rag/utils/element_grouping.py`. `rag/utils/base64_image.py` differs only in `image2id`. `id2image` and
  `img_id_exists`, the functions on this path, are equal. The constants are equal (`common/constants.py:234`
  `ARTIFACT_ENRICHMENT_ANALYSIS_VERSION = "7"`, `:242` `ARTIFACT_ENRICHMENT_VLM_VERSION = "1"`, `:273`
  `ARTIFACT_ENRICHMENT_VLM_CALL_CAP` from the environment, default 0).
- Fork paths below are relative to `/home/jo/rf/ragflow_p1`. Lab paths are relative to `/home/jo/rf/ragflow_go`.
  Throughout the document, "AE" means `artifact_enrichment.py`, "gold" means `artifact_gold_service.py`, "ev"
  means `abstain_eval_service.py`, and "CE" means `vision_sidecar/canonical_enrich.py`.
- Operator decision Q5 (`wp9_enumeration.md:387`): WP9 ports the read route, the export **and** the A/B producer.
  The A/B producer runs only against scripted responses or a local model, never a paid model.

## 0. Surprises

1. **The scope does not match: both scripts work on a whole dataset, but every enrich adapter works on one
   document.** `fork-enrich.v1` takes one `scope.doc_id` (CE:117). Every other per-call input is tied to that one
   document:
   - `ObjectKeys` is the inventory of that document alone (`internal/ingestion/forkrun/enrich.go:143`,
     `store.go:134-145`);
   - the attempt's text read set is the document's point ids
     (`TextChunkIDs = documentPointIDs(..., qdrant.Scope{DatasetID, DocID}, ...)`,
     `internal/ingestion/forkrun/enrich.go:243-247`; `initEnrichment` builds `textChunks` from it,
     `internal/ingestion/forkindex/enrichment.go:153-161`);
   - `DocumentAdapter.get_by_id` refuses any other document (CE:348-350).

   The export loops over every DONE document of a dataset (export :50-81). The A/B reads crops that belong to many
   documents (ab :44-48). §3.8 assumes one sidecar call per dataset, but no adapter can carry that.
2. **In the lab, a missing crop ends the process; in the fork it is `no_crop`.** The fork reads a crop with
   `id2image(cid, storage_get)`. Its `except Exception` (`rag/utils/base64_image.py:178-184`) turns a failed read
   into `None`, and AE:1070-1077 then decides `no_crop`. The lab uses two storage paths, and both raise
   `SideEffectDenied`, which is a `BaseException` (`vision_sidecar/canonical.py:42-43`):
   - `EnrichStorage.get` raises it for a key outside `object_keys` (CE:541-543);
   - `Gateway.get_object` raises it on any non-200 answer (`vision_sidecar/canonical_index.py:302-306`). The Go
     side answers 403 for a key outside the set and 500 for a failed read (`internal/ingestion/forkindex/visiongateway.go:465-476`).

   Neither `id2image` nor `_adjudicate_candidate` (`except Exception`, AE:1091) catches a `BaseException`. An empty
   crop id ends as `no_crop` on both sides without any storage call (AE:1068, :1074 guard `if cid`). The lab's
   `obj_exist` (CE:546-549) is reached only when `get` returned bytes that PIL cannot open. `id2image` then gives
   `None`, `img_id_exists` → `True`, and the decision is `error`, as in the fork. This matters to the A/B: gold records survive reparses (surprise 5), so their crops can be
   gone. The same gap also affects the existing enrich lane. That is a **pre-existing lab deviation**, recorded here
   and not fixed.
3. **`lane_off` comes only from one lab path.** The fork's `_resolve_adjudication_bundle` catches `Exception`
   (AE:1042-1044) and returns `None`. Every candidate then gets `lane_off` (AE:1256-1258).
   - In the lab, `vlm_lookup` produces `lane_off` only when `vlm_unresolvable` is true. It raises a `LookupError`
     there (CE:413-424), which the fork's handler catches.
   - When the slot is absent (`vlm_model_config` null), the lookup raises `SideEffectDenied` (CE:425-428).
   - A ref that is not the slot's ref also raises `SideEffectDenied` (CE:436-437).

   Both `SideEffectDenied` paths end the process and produce no `lane_off`. Design pin A4 ("all `lane_off` →
   logged") can therefore be reached only if Go sends `vlm_unresolvable` on purpose.
4. **The fork's A/B has no call cap and no decision store.** `adjudicate_decisions_for_eval` passes no `take_call`
   and constructs no `_DecisionStore` (AE:1260-1264). Every labelled record costs exactly one model call. A failed
   call does not stop the run, and no settled answer is reused. If `fork-abstain.v1` reuses `EnrichRun.install`
   (CE:650-665), two changes follow:
   - `bounded_adjudicator` (CE:493-527) wraps `_adjudicate_candidate`, so the lab cap
     `fork_sidecar.enrichment_vlm_call_cap` applies. Each refused call becomes `error`, and the metric scores it as
     `abstain` (ev:37-41), so the coverage drops without any sign;
   - `_DecisionStore` is replaced by the gateway store (CE:662), which the eval path never uses.
5. **The fork's re-export keeps stale records.** `merge_exported_candidates` builds `refreshed_docs` from the
   **fresh** records only (gold:208). As a result, prior records stay verbatim for any document that:
   - had candidates before and yields **zero** now, for example after a reparse or after its config was switched
     to ungrouped (AE:93-116, 155-156);
   - is no longer DONE;
   - was deleted.

   Their stale crops and labels then reach `labelled_records` and the A/B. This is a fork defect and a candidate
   for the bug register. It is not fixed here.
6. **The parse generation means something different in the lab.** The fork stores
   `str(doc.process_begin_at)`, a datetime (export :72), in the canonical descriptor and in the hashed
   `candidate_key` (gold:59-79). The lab's enrich gateway answers `process_begin_at` with the attempt's
   generation (`internal/ingestion/forkindex/enrichment.go:483-508`). That generation is
   `ingestion_task.pipeline_log_id` (`internal/ingestion/forkrun/enrichment.go:348-353`). Label carry-over requires
   the full descriptor to be equal (gold:216), so the export must use one stable value.
7. **The lab `document` entity has no `run` column.** A grep for `column:run` in `internal/entity/document.go`
   finds nothing. The fork's DONE filter (`run == "3"`, export :51 and :67) has no Go field to read. The enrich lane
   defines "current" as `ingestion_task.status == COMPLETED && document.progress == 1 && generation equal`
   (`internal/ingestion/forkrun/enrichment.go:358-385`, `forkindex/enrichment.go:480-482`). It then synthesises
   `run` `"3"` or `"1"` from that (`forkindex/enrichment.go:502-507`).
8. **The export's document list runs a document-store search whose result it never uses.**
   `DocumentService.get_list` (`api/db/services/document_service.py:383-417`) joins `file2document`, `file` and
   `user_canvas`. It also calls `DocMetadataService.get_metadata_for_documents`
   (`doc_metadata_service.py:1247-1277`), a doc-meta search wrapped in a `try`. The export reads only `r["id"]`
   (export :53). The inner join on `file2document`/`file` also silently drops any document without a file row.
9. **The A/B makes no usage-accounting write.** The docstring says "READ-ONLY", and that is accurate.
   `LLMBundle.async_chat` (`api/db/services/llm_service.py:624-663`) calls only `_report_usage` (:118-138), a token
   record scoped to the run with no database write. The fork's `get_model_config_by_id` config also carries no
   `id` (`api/db/joint_services/tenant_model_service.py:661-678`). The model construction does make one network
   crossing: Langfuse (surprise-free, row M3).
10. **The fork's A/B reads the labels outside the lock.** `labelled_records` reads S4 without the lock
    (gold:255-258 → :132). Only `save_ab_result` takes the per-dataset lock, and it takes it only around the S5
    write (ev:127). The export's closing `gold_summary` (export :86) also reads after the lock is released. D14 and
    D15 already widen the lab's lock window; this item records how narrow the fork's windows are.
11. **The fork's A/B pairs crops with the wrong member ids.** The record's `canonical.member_ids` are **sorted**
    (gold:70), but its `crop_img_ids` keep discovery's reading order (AE:695, gold:187). The A/B sends the sorted
    `member_ids` with the reading-order crops (ab :45, AE:1079). The prompt tells the model that the member ids
    are "ordered … matching the crops" (`artifact_group_adjudication.md`). Whenever the sorted order differs from
    the reading order, the model sees member id *i* next to the crop of another member. For a merge of exactly
    two members the returned subset is the same set, so the effect is limited to the model's judgement and the
    stub's keying. This is a fork defect and a candidate for the bug register. It is not fixed here; it is
    recorded because a vendored byte-equal script carries it over.

## 1. Export: `export_abstain_candidates.py`

| # | Crossing | Fork | Lab counterpart |
|---|---|---|---|
| E1 | Process init: `settings.init_settings()` (service_conf, MySQL, doc store, `STORAGE_IMPL`, Redis) | export :109 | Replaced wholesale by the mode bootstrap: `install_adapters` (`vision_sidecar/canonical_index.py:532-580`), `set_engine_settings` (:513-522), `qdrant_connection` over the gateway (:583-598), as `enrich` does (CE:717-737) |
| E2 | CLI `--kb-id` (required), `--doc-id` (optional) | export :104-105 | §3.8 names `--fork-abstain export --dataset <id>` only; **no adapter for `--doc-id`** (U11) |
| E3 | DB read `knowledgebase` by id (`KnowledgebaseService.get_by_id`): `tenant_id`, `parser_config`; missing → log + exit 1 | export :41-45 | Go `entity.Knowledgebase` row, as `Runner.Enrich` receives it (`internal/ingestion/forkrun/enrich.go:75-81`); the dataset's parser config comes from the fork profile (`planConfigs`, enrich.go:103), not the KB column |
| E4 | DB read: DONE documents of the KB (`DocumentService.get_list(..., run="3")`, joins `file2document`, `file`, `user_canvas`; ordered by `create_time` desc) | export :50-53; `document_service.py:383-417` | **No adapter** (U11): no Go document listing with the fork's DONE predicate; lab DONE is `LiveDocument`/`current` (`internal/ingestion/forkrun/enrichment.go:358-385`) and needs the `ingestion_task` row too (surprise 7) |
| E5 | Doc-store read inside E4: `DocMetadataService.get_metadata_for_documents` (doc-meta search, result unused) | `document_service.py:414`; `doc_metadata_service.py:1247-1277` | None needed (result unused); dropping it is a named, harmless deviation (surprise 8) |
| E6 | DB read per document (`DocumentService.get_by_id`): `kb_id`, `run`, `parser_config`, `name`, `process_begin_at`; skips not-found, foreign-KB, not-DONE with a warning | export :56-69 | Partial: `DocumentAdapter.get_by_id` (CE:348-359) serves the attempt's one document with `run`/`process_begin_at` synthesised by Go (`forkindex/enrichment.go:487-508`); for a dataset loop **no adapter** (surprise 1) |
| E7 | Effective parser config: `grouping_effective_parser_config(doc.parser_config, kb.parser_config, doc.name)` | export :71; `rag/utils/element_grouping.py:50-58` | Same vendored function in `dry_run` (CE:703-706) over the request's `task.parser_config` / `kb_parser_config`, which Go fills from `planConfigs(profile, docConfig)` (enrich.go:103, :153-154) |
| E8 | Parse generation `getattr(doc, "process_begin_at", None)` (a datetime → `str()` in the descriptor) | export :72; gold:68 | Lab generation is `pipeline_log_id` (`internal/ingestion/forkrun/enrichment.go:348-353`), served as `process_begin_at` (`forkindex/enrichment.go:507`); **no adapter decides which value the export descriptor carries** (U11, surprise 6) |
| E9 | Qdrant read: `index_exist("ragflow_<tenant>", kb_id)`, then paged `search` over `ENRICHMENT_SELECT_FIELDS` with `doc_id`, `available_int=1`, `must_not exists [compile_kwd, artifact_group_kind]`, order `page_num_int, chunk_order_int, chunk_sub_ord_int`, batch 500; `get_fields` | AE:58-88, 134-201 | `ci.qdrant_connection(gateway_url)` (CE:733) on a gateway attempt; `dryRunReads` admits collection get/exists, points, scroll, count (`internal/ingestion/forkindex/enrichment.go:107-120`); the read set is the document's point ids (`forkrun/enrich.go:243-247`, `forkindex/enrichment.go:153-161`). Per document only |
| E10 | Whole-document ungrouped gates (config, missing index) → `[]` | AE:93-116, 155-159 | Same vendored code |
| E11 | Pure discovery: `abstain_candidates_for_labelling` = `discover_artifact_groups` + `discover_abstain_candidates` + `_join_member_ocr` (preview, markup stripped) | AE:976-987, 642-789, 1369-1381 | `dry_run` runs the two discoveries (CE:707-709) but returns counts only (CE:710-714); **no adapter returns candidates + previews** (U11) |
| E12 | `crop_img_ids` = each member chunk's `img_id` (composite `bucket-key`, `""` when absent); no object read in the export | AE:695 | Comes from the Qdrant payload (E9); no MinIO crossing in the export |
| E13 | Record build: `build_candidate_record` (canonical descriptor, xxh64 `candidate_key` over sorted-keys JSON, `generator_version "p2-4a-1"`, `grouper_version = ARTIFACT_ENRICHMENT_ANALYSIS_VERSION`, `exported_at` = UTC isoformat now, label/labeler/labeled_at null) | export :76-80; gold:48, 59-79, 172-194 | Vendored pure functions; **no adapter calls them** (U11). `exported_at` is taken in whichever process runs the builder |
| E14 | S4 locked read-modify-write: `persist_export` (lock, `read_records`, `merge_exported_candidates`, `_write_records_unlocked`) | export :85; gold:223-229 | Design §3.8: Go holds `<id>.lock`, reads the prior records, sends them, the sidecar merges, Go replaces (D14/D15); **no adapter today** (U11 + U6 locking helpers); see §3 |
| E15 | S4 read after the write, outside the lock: `gold_summary` | export :86; gold:261-276 | U6 ports `gold_summary` in Go (design row U6, :360) |
| E16 | Outputs: log line (count, docs, path, summary); stdout `Abstain candidates exported: N total (u unlabelled, m merge, s split, x unsure). Label the 'label' field in <path>.`; exit 0; exit 1 on missing KB. `invalid` count is in the summary dict but not printed | export :87-97 | **No adapter** (U11: command output text, exit codes) |

## 2. A/B: `run_abstain_ab.py`

| # | Crossing | Fork | Lab counterpart |
|---|---|---|---|
| A1 | Process init `settings.init_settings()` | ab :81 | As E1 |
| A2 | CLI `--kb-id`, `--model` (required, an IMAGE2TEXT model id), `--language` (default `English`) | ab :75-77 | §3.8 names `--dataset`, `--model`; **no adapter for `--language`** (U11) |
| A3 | DB read `knowledgebase` (`tenant_id`); missing → exit 1 | ab :31-34 | As E3 |
| A4 | S4 read, **unlocked**: `labelled_records` (label ∈ {merge, split}; unsure, null, invalid excluded); empty → stdout hint, exit 1 | ab :36-39; gold:255-258, 132-145 | U6 ports `gold_summary`/`read_ab_result` only; **no Go port of `labelled_records`** (U11, or send all records and filter in the sidecar) |
| A5 | Labels map `labels_from_records` (`candidate_key → label`) | ab :40; ev:32-34 | Vendored pure function; **no adapter calls it** (U11) |
| A6 | Candidates from the records: `member_ids` (from `canonical`, sorted), `crop_img_ids`, `reason` (record order preserved) | ab :44-48 | **No adapter** (U11); member_ids here are the descriptor's **sorted** ids, whereas the enrich lane sends discovery's reading-order ids (AE:684): the locator differs from the lane's for the same candidate, and the crops stay in reading order (surprise 11) |
| A7 | Model resolution: `get_model_config_by_id(tenant, IMAGE2TEXT, model_id)` then `LLMBundle(tenant, config, lang=language)` and `load_prompt("artifact_group_adjudication")`; any exception → `None` → every candidate `lane_off` | AE:1026-1044, 1256-1258 | `vlm_lookup` (CE:404-440) admits only `(scope tenant, image2text, slot ref)`; `_read_vlm_config` requires the slot's ref to equal the dataset's `artifact_enrichment_vlm_model` picker (CE:69-71, `vlm_model_ref`), and `check_inputs` refuses `vlm_inputs` unless the slot's presence equals the dataset's lane gate (`artifact_enrichment_vlm_model_for_doc` ∧ `is_artifact_enrichment_enabled_for_doc`, CE:182-185): an A/B on a dataset with no picker or enrichment off is refused at validation. The A/B's `--model` is free: **no adapter for an arbitrary `--model`** (U11). Go resolves with `Image2TextConfig` (see M1) |
| A8 | Crop reads: per crop `id2image(cid, STORAGE_IMPL.get)` → `_image_to_data_uri`; on `None`, `img_id_exists(cid, STORAGE_IMPL.obj_exist)` decides `error` (exists, unreadable) vs `no_crop`; crop count ≠ member count → `no_crop` before any read; < 2 members → `abstain` | AE:1055-1078; `base64_image.py:143-158, 161-206` | `EnrichStorage` (CE:530-566) over `object_keys` of **one** document; out-of-set or failed read ends the process (surprise 2); **no adapter for a cross-document key set or for the `no_crop` path** (U11) |
| A9 | The model call (one per labelled record, see §4) | AE:1079-1090 | `bundle.async_chat` over the slot config; endpoint is the chat stub in stub mode (`ChatEndpoint`, `internal/ingestion/forkrun/chatmodel.go:378-396`); sidecar endpoint allow-list `endpoints()` (CE:783-797) |
| A10 | No cap, no stop-after-error, no decision store in the eval path | AE:1246-1265 | Enrich installs both (CE:662-663); **decision for U11** whether the abstain mode installs `bounded_adjudicator` and must **not** install `decision_store_class` (surprise 4) |
| A11 | Order/length check `assert len(raw) == len(records)` (uncaught `AssertionError` → traceback, exit ≠ 0) | ab :55 | Vendored script line; no adapter needed |
| A12 | Decisions map `candidate_key → decision` (duplicate keys in a hand-edited file collapse, last wins, while the assert counts records) | ab :56 | Vendored |
| A13 | `lane_off` check: decisions non-empty and all `lane_off` → `logging.error(... "not a real result")`, run continues and persists | ab :58-62 | Reachable in the lab only through `vlm_unresolvable` (surprise 3); **decision for U11** |
| A14 | Metric `run_abstain_ab(labels, decisions)`: 2×3 confusion, `_normalize` maps `no_crop`/`error`/`lane_off` to abstain, P1-only baseline all abstain, deltas | ab :64; ev:37-105 | Vendored pure functions; design: sidecar returns `ab_result` (§3.8) |
| A15 | S5 write: `save_ab_result` builds `{dataset_id, model_id, computed_at (UTC isoformat), decisions, ab_result}` and writes it under the S4 lock: `mkstemp` in the gold dir, `json.dump(ensure_ascii=False, indent=2)`, flush, fsync, `os.replace` to `<id>.abtest.json` | ab :65; ev:114-140 | Design: Go writes S5 under the lock (U11, pin A4 requires the vendored payload shape); **no adapter today** |
| A16 | Output: stdout JSON `{model, n, deltas, p1_vlm: {false_merge_rate, false_split_rate, correct_merge_rate, coverage}}` (indent 2); exit 0 | ab :66-70 | **No adapter** (U11) |

## 3. Store S4/S5 crossings (both scripts)

| # | Crossing | Fork | Lab counterpart |
|---|---|---|---|
| S1 | Directory: env `ARTIFACT_GOLD_DIR`, else `<project base>/logs/artifact_gold` | gold:82-86 | U1 `fork_sidecar.eval_store` root + confined `artifact_gold_dir` (design :216-221); not built yet (**no adapter**, U1/U6) |
| S2 | Dataset id as one safe path segment (no separator, not `.`/`..`, no NUL) → `ValueError` | gold:89-96 | U6 (no adapter yet) |
| S3 | Path confinement: realpath of `<dir>/<id>.json` must stay inside realpath of the dir | gold:99-107 | U6 / U1 confinement (no adapter yet) |
| S4 | Lock: `makedirs(dir)`, `open(<id>.lock, O_CREAT\|O_RDWR, 0o644)`, `flock(LOCK_EX)` (blocking), unlock + close | gold:110-125 | D14: lab refuses `abstain_busy` instead of waiting; U6 locking helper (no adapter yet) |
| S5 | Read: missing file → `[]`; JSON error → `RuntimeError` (refuses, "would destroy labels"); accepts a dict with `records` **or** a bare list; drops entries that are not dicts or lack `candidate_key` | gold:132-145 | U6 (no adapter yet); R8 reads the same file |
| S6 | Write: `mkstemp(prefix "<id>.", suffix ".tmp")` in the dir, `json.dump({"dataset_id", "records"}, ensure_ascii=False, indent=2)`, flush, fsync(file), `os.replace`; temp unlinked on any `BaseException`; no directory fsync | gold:148-163 | U6 (no adapter yet) |
| S7 | Label carry-over: per-document staleness scope (`refreshed_docs` from fresh records), label/labeler/labeled_at carried only when prior label non-null **and** full `canonical` equal; prior records of other documents kept verbatim | gold:197-220 | Vendored `merge_exported_candidates`; §3.8 runs it in the sidecar over the records Go sends; defect in surprise 5 |
| S8 | Human labelling: hand edit of `label` (no lock); `set_label` exists with no caller | export :91-96; gold:232-252 | Runbook rule (design S4 row :79) |
| S9 | `gold_summary` counts (`invalid` logged per record) | gold:261-276 | U6 Go port |
| S10 | S5 path `<dir>/<id>.abtest.json`; read raises on corrupt | ev:114-115, 143-151 | U6 `read_ab_result` port |

## 4. Model resolution and the model call

| # | Crossing | Fork | Lab counterpart |
|---|---|---|---|
| M1 | Tables read by `get_model_config_by_id`: `tenant_model` (status, `model_type` bitmask), `tenant_model_provider` (owner; a **joined** tenant's provider is admitted via `TenantService.get_joined_tenants_by_user_id`), `tenant_model_instance` (api key, extra `base_url`); legacy fallback `tenant_llm` by id with type aliases image2text↔vision | `api/db/joint_services/tenant_model_service.py:614-678` | `ChatModelResolver.Image2TextConfig` + `byID` (`internal/ingestion/forkrun/chatmodel.go:97-170`): refuses a legacy id (`ErrVLMLegacyModel`) and a provider of another tenant (`ErrChatForeignProvider`); both are named lab deviations from the fork; in the fork they would resolve and run |
| M2 | Config shape: `llm_factory, api_key, llm_name, api_base, model_type, is_tools, max_tokens, runtime_model_name, profile` (+ `api_key_payload`); **no `id`** | tenant_model_service.py:661-678 | Credential-free slot (`CHAT_MODEL_FIELDS`/`OPTIONAL`, `vision_sidecar/canonical_index.py:53-55`), `id`/`api_key`/`api_key_payload` refused (CE:25, 57-59); key injected by `chat_model_key(mode)` (stub placeholder, cloud secret) (`canonical_index.py:620-632`) |
| M3 | Model construction side effects: `TenantLLMService.model_instance` under `DB.connection_context`; `TenantLangfuseService.filter_by_tenant` (DB) and, with keys, a live Langfuse `auth_check` (network) | `api/db/services/tenant_llm_service.py:708-735` | `install_model_construction` strips both (`canonical_index.py:525-529`), called by `install_adapters` (:575) |
| M4 | What one call sends: system = `rag/prompts/artifact_group_adjudication.md` (vendored); one user message whose content is the locator `json.dumps({"member_ids", "reason"})`; `gen_conf {}`; `images=` one JPEG data URI per crop in record order (`_image_to_data_uri`: RGB convert, long-edge thumbnail, JPEG, PNG fallback) | AE:1079-1082; `vision_sidecar/vendor/api/db/services/vision_pipeline.py:5379-5404` | Same vendored code inside the sidecar |
| M5 | Reply handling: `**ERROR**` prefix → `error`; JSON object or embedded object parsed; no decision → `error`; non-merge → `split`/`abstain`; merge needs a ≥ 2 subset of `member_ids`, else `abstain`; any exception → `error` | AE:1083-1093, 990-1023 | Vendored |
| M6 | Scripted stand-in | n/a | The chat stub answers adjudication requests by `member_ids` before any hash lookup (`{"member_ids": [...], "decision": ...}` keyed, `{"decision": "split"}` unkeyed) and has `error_text`/`http500` failure rules per candidate (`vision_sidecar/harness/chat_stub.py:18-28`; `docker/compose.chat-stub.yml`). It can therefore stand in for `merge`, `split`, `abstain` (unkeyed `{"decision": "abstain"}`, by the parse rule AE:1012-1013), and `error`. `no_crop` and `lane_off` are decided before any call and need no response. The keys are the **sorted** member ids the A/B sends (A6) |
| M7 | Call count: exactly `len(labelled_records)` calls, minus records ending before the call (< 2 members, crop count mismatch, unreadable crop) | AE:1262-1264, 1057-1060 | Under `bounded_adjudicator` the lab cap would bound it (A10) |
| M8 | Usage accounting | None on this path (surprise 9) | None (slot has no `id`) |

## 5. Environment flags, settings, `lane_off`

| # | Item | Fork | Lab |
|---|---|---|---|
| F1 | `ARTIFACT_GOLD_DIR` | gold:83-85 | U1 config replaces it (design :221) |
| F2 | `ARTIFACT_ENRICHMENT_VLM_CALL_CAP` | constants.py:273; read only by the production lane (AE:1176), **not** by the eval path | `fork_sidecar.enrichment_vlm_call_cap` (`internal/server/config/fork_sidecar_config.go:30-33, 290-293`) via `bounded_adjudicator`; applies to the abstain mode only if U11 installs it |
| F3 | `ARTIFACT_ENRICHMENT_ANALYSIS_VERSION` as `grouper_version` | export :78; constants.py:234 | Vendored constant, equal |
| F4 | `lane_off` producers: unresolvable bundle (AE:1256-1258), including `--model` that strips to empty (AE:1031-1033) | | `vlm_unresolvable` only (surprise 3) |
| F5 | `settings` used on the path: `docStoreConn` (E9), `STORAGE_IMPL` (A8) | AE:158-182, 1260 | `settings.docStoreConn = qdrant_connection(...)`, `settings.STORAGE_IMPL = EnrichStorage` (CE:733, 664) |
| F6 | Sidecar network allow-list | n/a | `endpoints()` (CE:783-797); design adds `fork_sidecar.abstain.endpoints` guard before any call (§3.8; pin A1) |

## 6. Impact checked

The changes are read-only. CodeGraph `explore` from `/home/jo/rf/ragflow_go` covered `runForkEnrichment`,
`handleForkEnrichment`, `initEnrichment` and `serveEnrichment`. Reads of `Runner.Enrich`/`ProcessSidecar.Enrich`,
`Image2TextConfig`/`byID`/`ChatEndpoint`, `parseGeneration`/`LiveDocument`, `ObjectInventory`, `serveObjectGet`,
`serveEnrichmentDocument` and `dryRunReads` gave the lab counterparts. Fork functions were read in full at the cited
lines. The Go code has no existing abstain or `artifact_gold` symbol. A grep over `internal`/`cmd` matches only the
decision vocabulary in `forkindex/enrichment.go` and `chunker/group.go`.

## Decisions for U11 (the crossings with no adapter)

1. **Scope** (E4, E6, E9, A8; surprise 1). There are two options:
   - one sidecar call per DONE document (per-document gateway attempts, as `dry_run`), with Go collecting the
     records and one merge over the union;
   - a new multi-document gateway scope.

   The choice also decides where `persist_export`'s merge runs, and whether the D15 lock spans N calls.
2. **DONE document list** (E4; surprise 7). Which Go predicate stands for `run == "3"`: the enrich lane's
   `current()` (task COMPLETED, progress 1, generation), or something else. Also whether the
   `file2document`/`file` inner join of E4 is kept.
3. **Parse generation in the descriptor** (E8; surprise 6): `pipeline_log_id`, as the enrich lane uses, or
   `document.process_begin_at`, plus the exact string form. It must stay stable across exports so that labels carry
   over.
4. **Candidates + previews + records result** (E11, E13): a new result shape for `fork-abstain.v1 export`.
   `dry_run` returns counts only. The decision also covers where `exported_at` is stamped.
5. **Prior-record hand-off** (E14, S5-S7): whether Go sends raw file bytes, so that the vendored `read_records`
   semantics apply (list or dict, drop entries without a key, refuse a corrupt file), or parsed records. It also
   covers who writes the merged list back.
6. **`--doc-id`** (E2): keep it (with the ownership and DONE re-check at export :61-69) or drop it as a named
   deviation.
7. **`--language`** (A2): keep it or fix it to `English`.
8. **`labelled_records` / `labels_from_records` owner** (A4, A5): a Go port, or all records sent to the sidecar
   for filtering.
9. **Arbitrary `--model`** (A7): the lab slot admits only the dataset picker (`vlm_model_ref`). The abstain mode
   needs its own slot rule (model ref from the command) and must still pass the endpoint guard.
10. **Cross-document crop key set and `no_crop` reachability** (A8; surprise 2): the `object_keys` union over every
    labelled record's document inventory. A missing or out-of-set crop must map to the fork's `no_crop`, not to
    process death. Otherwise the deviation must be named.
11. **Cap and decision store** (A10, M7; surprise 4): install `bounded_adjudicator` (a deviation: the fork is
    unbounded) or not. The abstain mode must not install the gateway decision store either way.
12. **`lane_off` reachability** (A13, F4; surprise 3): whether Go sends `vlm_unresolvable` for a model it cannot
    resolve, which persists an all-`lane_off` S5 as the fork does, or refuses before any call.
13. **S5 payload builder** (A15): Go or the sidecar builds `save_ab_result`'s payload, including where
    `computed_at` is stamped. The payload must match the vendored shape (pin A4).
14. **Outputs and exit codes** (E16, A16): the command's stdout text and JSON, and its exit codes (missing KB,
    no labelled records).
15. **Store primitives** (S1-S6, S10): these belong to U1/U6. U11 consumes them, so they are listed so that none is
    assumed to exist.

## Not verified

- No fork or lab run was observed. Every statement comes from reading source.
- Whether every member crop's object (`img_id` of a tier0 chunk) is recorded in `fork_object_inventory` for its
  document. If not, the A/B would reach surprise 2 on every candidate even with a per-document key set.
- Whether the lab database's `document.run` column (from the shared Peewee schema) exists or is populated. Only
  the Go entity was checked.
- How Peewee renders `cls.model.run.in_("3")`, a string instead of a list (`document_service.py:403`). It is
  harmless only while the DONE value is one character.
- What `str(process_begin_at)` looks like in the fork (microseconds, timezone) as stored by Peewee.
- Whether `--language` has any effect on the adjudication call beyond the `LLMBundle(lang=)` constructor argument.
- Parity of `vision_pipeline._image_to_data_uri` between the fork and the vendored copy. Only the vendored copy was
  read.
- That the chat stub accepts a request whose `member_ids` are sorted rather than in reading order (M6). The stub
  keys on the ids it receives, but no fixture was run.
- The `fork_sidecar.enrichment_vlm_call_cap` value in the lab's `service_conf.go-lab.yaml`. It was not read.
