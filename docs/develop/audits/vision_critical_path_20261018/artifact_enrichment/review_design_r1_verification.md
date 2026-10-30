# Verification log: Grok review r1 of artifact enrichment design r0 (2026-10-30)

Each finding verified against the code at spike/go-qdrant-rc1 (HEAD 9f0be2ebb). Verdict ACCEPT / REJECT / PARTLY with
file:line evidence. Fork paths are under `vision_sidecar/vendor/`; `AE` = `rag/svr/task_executor_refactor/artifact_enrichment.py`,
`TH` = `rag/svr/task_executor_refactor/task_handler.py`, `Q` = `rag/utils/qdrant_conn.py`, `CI` = `vision_sidecar/canonical_index.py`.

## High

**H1 — ACCEPT.** `rag/utils/vision_rag.py:40-41` define `VISION_SOURCE_CHUNK_IDS_FIELD = "source_chunk_ids_kwd"`,
`VISION_SCOPE_FIELD = "vision_scope_kwd"`; `:54` `VISION_SCOPE_GROUP = "group"`. Both writers use them: AE `:1591`, `:1596`
(ordinary), `:1768`, `:1773` (vision). The gateway already names them (`forkindex/visiongateway.go:44`, `:48`). The r0 W-table
said `vision_scope` / `source_chunk_ids`: wrong names.
Id sets: `_to_qdrant_point_id` (Q `:213-225`) returns `uuid5(NAMESPACE_URL, "ragflow:"+external)` unless the external id already
parses as a UUID; payload `"id"` stays external (Q `:955-957`); `set_payload`/`delete_payload` send the storage id from
`_fetch_scoped_payload` (Q `:1383-1400`, `:1421`, `:1437`); `delete` collects `_extract_storage_point_id` and sends those
(Q `:1897-1904`). So HTTP `points` lists carry storage uuids while `source_chunk_ids_kwd` / `artifact_group_region_ids` carry
external xxh64 hex (chunk id `chunk_identity.py:38`; gid AE `:608`; region ids AE `:1655-1666`). r0's "⊂ TextChunkIDs" for both
cannot hold with one set. `visionStorageID` (`visionunits.go:89-91`) is the Go side of the same mapping.
Vectors: `_make_point` always adds `SPARSE_VECTOR_NAME` to a vision point's vector map (Q `:963-966`); `StrictObject` refuses an
unexpected key (`strict.go:189-201`); the existing vision check allows `sparse` (`visiongateway.go:297`). `vision_global` only
when `vision_search_stages(pc) >= 3` (AE `:1714`, `:1785-1787`). `available_int` is `1` on both writers (AE `:1597`, `:1775`),
`img_id` `""` (`:1598`, `:1776`); the gateway compares `available_int` as `json.Number` (`gateway.go:826-828`).
GC: search filter `{"doc_id": [doc], vision_scope_kwd: ["group"]}` (AE `:1848`), then `delete({"id": stale, "doc_id": [doc]})`.
Member stamps `{"artifact_group_id": gid, "artifact_group_ord": ordinal}` with `enumerate` from 0 (AE `:1614-1618`).

**H2 — ACCEPT.** `Storage.__init__` reads `request["vision_model_config"]` and `request["object_keys"]` (CI `:384-385`);
`install_adapters` reads `request["embedding_batch_size"]` and `request["doc_bulk_size"]` (CI `:577-578`) after constructing
`Storage(gateway, request)` (`:576`). r0 Q2 dropped all three from the request and said `install_adapters` runs unchanged:
KeyError before any work.

**H3 — ACCEPT.** `common/settings.py:172-177`: `DOC_ENGINE` defaults to `elasticsearch`, so `DOC_ENGINE_QDRANT` is false in the
sidecar process. `set_engine_settings` (CI `:511-520`) sets it; index mode calls it at `:753` and assigns
`settings.docStoreConn = qdrant_connection(...)` at `:789` (`create_idx` at `:790` is index-only). `resolve_vision_runtime`
returns `(None, None)` when `not settings.DOC_ENGINE_QDRANT` (`rag/svr/task_executor.py:464-465`); the handler raises
`RuntimeError("vision runtime unavailable")` at TH `:808-809`. `_sparse_config` also requires the flag
(`rag/utils/sparse_vector.py:85-94`). r0 Q2 listed `qdrant_connection` for `docStoreConn` but never `set_engine_settings`.

**H4 — ACCEPT.** `adjudicate_abstain_candidates` is from-imported into `task_handler` (TH `:56`) and called at `:768`; a patch of
`artifact_enrichment.adjudicate_abstain_candidates` does not reach that binding. The call sits in `try … except (TaskCanceled,
_EnrichmentLeaseLost): raise; except ResidualVlmLaneError; except Exception` (TH `:774-780`): a `DryRunStop(Exception)` is
swallowed as `vlm_lane_failure` and the writers run. `_bind_embedding_model` probes `encode(["ok"])` (TH `:413`) before the
ordinary writer and before the vision fallback writer (`:800`, `:819`). `_adjudicate_candidate` and `_DecisionStore` are looked
up in the `artifact_enrichment` module at call time (AE `:1172`, `:1181`), so those patches do take effect. Cache hit precedes
the call (AE `:1178-1181`); only `stats["error"]` raises (AE `:1193-1197`).

**H5 — ACCEPT.** Design text: Q1 "(ingestion task id, generation, "enrich")", duplicate = no-op; §3.3 "new row id includes
the digest". Contradiction; a same-generation digest change (model pick) would be a no-op under Q1's id.

**H6 — ACCEPT.** Design text: §3.1 step 2a creates the row before `completeTask` (task still RUNNING); Q8 abandons a row
"whose task is not COMPLETED". The window makes the live parse's row abandoned. Lab facts: `completeTask` is only called from
`runTask` (`ingestion_service.go:913`) after `runDocumentTask` returned.

## Medium

**M1 — ACCEPT.** `grep -rn "\.Purge(" internal --include=*.go` (non-test): `admin/user_delete.go:240`,
`service/connector.go:1243`, `service/document/document_dataset_update.go:365`, `service/document/document_parse.go:260`,
`service/document/document_crud.go:281`, `service/document/document_crud.go:337` (`RemoveDocumentKeepFile`),
`service/document/fork_document_update.go:385` (`Reset`), `service/dataset/crud.go:436` (`deleteDataset`). r0 §0 omitted the
last three. `Guard.Purge` → `PurgeDocument` at `forkrun/purge.go:379`; ledger delete `:129` `task_type = ''`.

**M2 — ACCEPT.** TH `:903-913`: `updated = update_by_id(...)`; `if not updated and (getattr(doc3, "artifact_enrichment_version",
None) or "") != stamp_version: raise`. `doc3` is the `get_by_id` at `:885`. r0 Q2's GET serves `run` and `process_begin_at`
only, so a rows-changed-0 restamp raises.

**M3 — ACCEPT.** `_SETTLED_DECISIONS = ("merge", "split", "abstain")` (AE `:1092`); abstain returns `ids=None` (`:1016-1023`);
`store.put(field, decision, ids)` for every settled decision (`:1182-1183`); `put` logs and continues on failure
(`:1133-1137`); `get` returns `(decision, ids)` or None (`:1121-1131`); `_decision_field` is xxh64 hex (`:1095-1105`);
constructed `_DecisionStore(kb_id, doc_id)` (`:1170`). r0 W9 `{ids: [str]}` refuses abstain.

**M4 — ACCEPT (PARTLY on the put signature).** `img_id_exists` calls `storage_obj_exist_func(bucket=bkt, filename=nm)`
(`rag/utils/base64_image.py:203`) and returns False on any exception (`:204-206`); `id2image` calls `get(bucket=, fnm=)`
(`:179`); `image2id` calls `storage_put_func(bucket=, fnm=, binary=)` (`:122`) and the writer binds it as
`partial(settings.STORAGE_IMPL.put, tenant_id=tenant_id)` (AE `:1487`), so the enrich `put` must also accept `tenant_id`
(index's `put(*, bucket, fnm, binary, tenant_id=None)`, CI `:395`). Index `Storage` (CI `:375-409`) has no `obj_exist`: an
`AttributeError` at `partial(settings.STORAGE_IMPL.obj_exist)` (AE `:1181`) is raised eagerly at the partial, not inside
`img_id_exists`; r0 said "would raise and count as lane error" — with the partial built at the call site it raises out of
`adjudicate_abstain_candidates` as an `Exception` → `vlm_lane_failure`; either way the fix (an `obj_exist(bucket, filename)`
method) is the same and the design text gets the exact signature. A `TypeError` from a wrong keyword is the `no_crop`
(stamped skip) path the review names (AE `:1072-1075`). `GROUP_DISPLAY_VERSION = "v3"` (AE `:1372`); `display_img_id =
f"{bucket}-{objname}"` (`:140`). `put` returning None fails closed only with `fail_closed=True` (`:124-137`); the panel passes
`fail_closed=False` (AE `:1491`).

**M5 — ACCEPT.** TH `:915-917`: `except _EnrichmentLeaseLost: ctx.progress_cb(prog=-1, msg="... lost the document lock ...")`
then `finally: lock.release()`; normal return. Lock constructed `RedisDistributedLock(key, timeout=1800, blocking_timeout=0)`
(`:707`), `acquire()` `:708`, `renew()` in `cancel_check` `:731-732`. r0's failure table said "none (no terminal write)" but
the recorder maps every -1 to a terminal row; the outcome needs its own name.

**M6 — ACCEPT.** r0 pin cells P16, P25, P28, P30, P31, P38, P40, P44, P46, P47, P48 carry "—"; P13/P16/P18 use the wrong
field names; P49's mutation lives in §4.2 only.

## Low

**L1 — ACCEPT (cite).** `forksettings/document.go:341` interface method; `Execute` `:363`; call `:374`
(`effects.TriggerEnrichmentBackfill(s.Old, s.New)`); implementation `service/document/fork_document_update.go:465-484`.

**L2 — ACCEPT.** `TaskContext` binds `partial(callbacks.progress, self.id, self.from_page, self.to_page)`
(`task_context.py:283-288`); `ProgressRecorder.progress(self, task_id, from_page=0, to_page=-1, prog=None, msg="Processing...")`
(CI `:421-423`); `check()` raises on any recorded `prog < 0` (`:426-428`). The enrich recorder must keep the signature.

**L3 — ACCEPT.** TH `:865-867`: `hp_has_markers = any(heading_prefix_kwd …)`; branch taken when `hp_enabled or hp_has_markers`.
With the flag off and a marker present the rollback upsert (W10) runs and the gateway refuses it: an unnamed refusal in r0.

**L4 — ACCEPT (cites).** `completeTask` called only at `ingestion_service.go:913`; `SQLStore.Ledger` via the interface
`runner.go:114`, invoked at `:265` (r0 said `:263`); `handleAndExecute` `:458`, called from `workerLoop:677`. `HoldRunLease`
production callers: `purge.go:291`, `fork_document.go:267`, `fork_document.go:350`; no separate admission symbol.

## LLMBundle parent (review's AGENTS.md note) — RESOLVED, covered.

`LLMBundle.__init__` (`api/db/services/llm_service.py:73`) only calls `super().__init__`. `LLM4Tenant.__init__`
(`api/db/services/tenant_llm_service.py`, class body read) touches two services: `TenantLLMService.model_instance(model_config,
lang, **kwargs)` (the `@DB.connection_context()`-wrapped classmethod) and `TenantLangfuseService.filter_by_tenant(tenant_id=)`.
`install_model_construction` (CI `:522-526`) unwraps the first (`__wrapped__`) and replaces the second with `lambda **kw: None`.
No other Peewee access in the constructor. So `install_model_construction` covers the VLM bundle too; the design states it.

## Rejected

None. Every finding verified against the cited lines.

## Amendment notes (after advisor review of the log)

- H1 `vision_global` by stage — PARTLY. `visionSettingKeys` (`visiongateway.go:37`) are `vision_quantization, vision_sparse_mode,
  vision_sparse_model_id, vision_retrieval_id`; the snapshot does not carry `vision_search_stages`, so the gateway cannot tie
  `vision_global` to a stage. The existing unit rule already treats `vision_global` as an optional allowed key
  (`visiongateway.go:297-299`: StrictObject over the four names, dense+late required). W2 adopts that rule and states the
  stage dependency as a non-check (the collection schema declares the vector; the upsert fails at Qdrant, not at admission).
- Q6 `reused`: the wrapper on `_adjudicate_candidate` never sees a cache hit (AE `:1178-1181`) and the fork's `stats` dict is
  local to `adjudicate_abstain_candidates` (returned only inside `ResidualVlmLaneError`). `reused` is therefore counted by
  `GatewayDecisionStore.get` hits; `calls/errors/stopped_at_cap` by the wrapper.
- H3 scope: `set_engine_settings` gates the text sparse vector of ordinary groups too (`_sparse_config`, `sparse_vector.py:94`,
  reached from `embedding([point], ...)` AE `:1605`) and the loader scrolls through `settings.docStoreConn` (AE `:171`), so
  both run unconditionally before the loader, dry run included.
- H2 follow-up (advisor): every other `request[...]` read by the reused installers checked against the r1 field list.
  `CreditLedger.__init__` reads `task.id`, `scope.doc_id`, `scope.kb_id` (CI `:327-329`); `install_adapters` reads
  `scope`, `task.id` (`:547`, `:557`, `:564`); `vision_model_lookup` reads `scope`, `vision_model_config` (`:459-460`);
  `set_engine_settings` reads `settings.qdrant`. `install_chat_adapters`/`install_chat_resolver` (`chat_model_config`,
  `:636-637`, `:713`) and index `endpoints` (`:882-893`) are not called by the enrich mode. `chunks`/`source` are read
  only by `read_request`/`index` (`:176-177`, `:218`, `:770`), which the mode does not use. No further KeyError class.
- H5 follow-up: the supersede state introduced in Q1 was propagated to P6 (same (generation, digest)), §3.3 skip #2,
  a §3.2 "superseded" row, and Q4 (the backfill create holds the document's run lease, so it cannot race a running row).
- "Changes since r0" H3 cite corrected to P51/P53.
