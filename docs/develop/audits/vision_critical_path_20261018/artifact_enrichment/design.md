# Artifact enrichment in the lab: design (draft r0, 2026-10-30)

Status: DRAFT r0 for review (drafted by a Fable planner agent, edited by the main agent; no code). Input: `artifact_enrichment/enumeration.md` (amended after review
r1), `review_enumeration_r1.md`, D25/D26 (`decisions.md`), coordinator facts of 2026-10-30 (RC-40, RC-41, RC-45).
TIER complex. Fork paths are under `vision_sidecar/vendor/`; every cite was read in this session.

Summary of the shape: a second NATS task type carried by a ledger `task` row (`task_type = artifact_enrichment`),
enqueued by Go after the parse task completes and claimed under the document's run lease; a sidecar mode
`fork-enrich.v1` that runs `TaskHandler._run_artifact_enrichment` unmodified with its side effects replaced at the
same boundaries index mode uses; a gateway attempt kind `Enrichment` that admits exactly the fork's enrichment
writes scoped to the document; Go stamps `document.artifact_enrichment_version` and clears it at run start; the
VLM lane is a second credential-free model slot with a per-run call cap and stop-on-error enforced in the sidecar
wrapper and evidenced in the result. Vendored changes: none. Harness changes: one (chat stub rule for the lane).

## 0. Impact checked

CodeGraph `callers`/`impact` run 2026-10-30; interface and method-value sites grepped (CodeGraph misses them).
"Hook" = a new call or branch added; "change" = an edit of the symbol itself.

| Symbol | Kind | Callers / blast radius | How the design treats it |
|---|---|---|---|
| `Ingestor.handleAndExecute` `ingestion_service.go:458` | hook | the NATS consumer; branches by `TaskType` (`:481` memory, `:497-501` acks every other type) | a third branch for `TaskTypeForkEnrichment`; the existing ingestion branch is untouched |
| `Ingestor.runTask` `:846` / `completeTask` `:944` | hook | `runTask` from `executeTaskWithHeartbeat`; `completeTask` only from `runTask:913` | the enqueue runs after `completeTask` returns nil, beside `publishPendingCompileEvent` (`:917`); a failed `completeTask` enqueues nothing |
| `Ingestor.runForkDocument` `fork_document.go:205` | none | `defaultRunDocumentTask:1226` | unchanged (the parse path is not touched) |
| `forkrun.Runner.Run` `runner.go:206` | hook (plan result consumer) | `runForkDocument`, 9 runner tests; `admitModels:434` also from `admit.go:325` (`admitResources`) | reads the plan's new `enrichment` field; `admitModels` unchanged |
| `visioncanonical.PlanResult` `plan.go:65` / `canonical_plan.py` serializer | change | `CallPlan:81`, `Runner.Run`, `admitResources`, plan tests, `test_canonical_plan.py` | one new optional field; the refusal `artifact_enrichment` (`canonical_plan.py:403-405`) is removed |
| `canonical.main` `canonical.py:420-460` | hook | the sidecar entry; dispatch by `schema` `:434-441` | a third schema `fork-enrich.v1` |
| `canonical_index` adapters (`Gateway:251`, `Storage:375`, `ProgressRecorder:411`, `install_adapters:530`, `install_vision_adapters:501`, `install_chat_adapters:708`, `qdrant_connection:581`, `endpoints:882`) | reuse | `index:740` | reused by `canonical_enrich.py` through their `__all__`; `Storage` gets an `obj_exist` and an enrichment allow-set (new class in the new module, index mode's untouched) |
| `canonical_bootstrap.BUDGETS` `:217`, `load_index_modules` `:484` | change | `isolate:246`, `index:740` | a new budget key `enrich`; the module loader is reused (no SQL, no Redis, as index mode) |
| `forkindex.Attempt` `gateway.go:100`, `forkindex.New`, `routes` `:492-509` | change | `ProcessSidecar.newGateway` `sidecar.go:341-372`; `toc_test.go:664` `forkAttempt`; gateway tests | a new optional `Enrichment *EnrichmentAttempt`; three new Qdrant routes (retrieve, payload set, payload delete) whose checks refuse without that field |
| `Gateway.checkUpsert` `:807-839`, `checkVisionUpsert` `:245-258`, `checkDelete` `:963-977` | change (method values, registered `:503-504`, `:508`; no CodeGraph callers) | every index attempt (TOC branch `toc.go:329-355` inside `checkUpsert`) | each gains a branch taken only when `attempt.Enrichment != nil`; the canonical/TOC/vision-unit paths are unchanged and pinned |
| `checkPayloadIndex` `:617-641` | re-vendor dependency, no change now | every text insert: `qdrant_conn.insert:1686` → `_ensure_text_indexes:1700` | enrichment group inserts hit the same route; after the RC-40 re-vendor the three owner keyword indexes join `TEXT_FILTER_INDEX_FIELDS` (`qdrant_conn.py:67-73`) and `textFilterIndexes` must widen (§6) |
| `EnginePurger.PurgeDocument` `purge.go:65-130` | change (interface `runner.go:138`) | `runner.go:270` (rerun), `fork_document.go:366` (sweep), `purge.go:379` `Guard.Purge` ← `admin/user_delete.go:240`, `service/connector.go:1243`, `document/document_dataset_update.go:365`, `document/document_parse.go:260`, `document/document_crud.go:281`; 7 purge tests | the ledger delete `:129` widens to the enrichment row kind and the decisions rows; the display object is already covered through the inventory (§2 Q7). Every caller listed above reaches the widened delete; none is out of scope |
| `forkPurgeCandidates` `fork_document.go:303-319` | none | `sweepForkPurges:321`, `purgeForkDocument:349`, one test | unchanged: `t.task_type = ''` keeps an enrichment row out of the candidate set (RC-45 evidence, §3) |
| `SQLStore.Ledger` `store.go:34-38` | none | `Runner.Run:263` | unchanged: `task_type = ''` keeps enrichment rows out of the prior-run ledger |
| `entity.Document` `document.go:22-45` | change | 1182 symbols by CodeGraph (every reader of the struct); the column is additive and nullable, no reader changes | add `ArtifactEnrichmentVersion *string` (size 32) |
| `resetDocumentForRun` `ingestion_task_service.go:277-300` | change | `:311` (run queue) | clears the version in the same UPDATE (the fork's `begin2parse` clear, `document_service.py:1462-1476`) |
| `labdata` document copier `columns.go:256` (`drop ... artifact_enrichment_version`) | none | the copier manifest `:44` | keeps dropping, now deliberately (§2 Q5) |
| `forkrun.Models` `runner.go:142-150`, `ChatModelResolver` `chatmodel.go:52-78` (`byID:83` refuses a model without the chat bit) | change | `admitModels`, `admitResources`, the ingestor wiring | a new `Image2TextConfig(ctx, tenant, id)` for the KB's 32-hex `artifact_enrichment_vlm_model` (IMAGE2TEXT capability bit) |
| `forkPatchEffects.TriggerEnrichmentBackfill` `fork_document_update.go:465-484` | change | `forksettings.DocumentEffects.Execute:363` | the "lab deferral fork_enrichment_backfill" warning becomes an enqueue (same decision function `forksettings.EnrichmentBackfill:238-266`) |
| `forkrun.HoldRunLease` `lease.go:42-48`, `ProcessSidecar.Index` `sidecar.go:157-290`, `checkSettingsGeneration` `:293-305` | reuse | ingestor, purge, admission worker | the enrichment call holds the same leases in the same order and reuses the fence |
| fork `TaskHandler._run_artifact_enrichment` `task_handler.py:667-919` and helpers | none (runs unmodified) | `handle:213`, branch `:244-246` | side effects replaced by name at module boundaries (§2 Q2); no vendored edit |

Not reached: `docStateUpdater.apply` (`doc_state.go:59-81`, document counts), `ingestion_task` rows, the canvas
pipeline, query mode, `web/`.

## 1. Goals / non-goals

Goals
- G1 Remove the plan refusal `artifact_enrichment` (`canonical_plan.py:403-405`) by running the fork's settle-time
  follow-up in the lab (D25): the sidecar runs `_run_artifact_enrichment` unmodified; Go is the only applier
  (every store write passes the validating gateway, the document stamp is a Go write).
- G2 Parity of outcome with the fork for a DONE document: the same group points (ordinary or vision), member
  stamps, GC, display panels and version stamp; a -1 follow-up never changes the parsed document's state.
- G3 Bounded VLM lane (D26): scripted responses in pins and unit tiers; live only at acceptance, after a sample and
  an estimate, under a per-run call cap and stop-on-error; a bounded re-queue of failed follow-ups.
- G4 Existing lab mechanisms first: ledger `task` row kind, NATS task type dispatch, run lease, tenant index lock,
  settings fence, gateway attempt kinds, the chat slot pattern, the object inventory, the purge.

Non-goals
- Visual graph (its own design after the RC-42 re-vendor, D25).
- The P3 heading-prefix re-embed: refused by the plan (`artifact_heading_prefix`), see Q10.
- The fork's resweep loop and its unbounded retry; the fork's Redis lock and decisions hash as such.
- Web UI for enrichment state; `DocumentListItem` and `web/` untouched.
- Compensation of a failed enrichment attempt beyond what the fork's own idempotent re-run gives (§3).

## 2. Answers to the enumeration's open questions

### Q1 Task carrier: ledger `task` row + NATS type `fork_enrichment`

Decision: one row in the ledger `task` table (`entity/task.go:22-35`) per (document, expected version, parse
generation), `task_type = "artifact_enrichment"` (the fork's `ARTIFACT_ENRICHMENT_TASK_TYPE`), `from_page = to_page
= 100000000`, `digest = xxh64("<doc_id>:<expected_version>")` (the fork's digest, `document_service.py:1836-1838`),
`progress` 0 → 1 or -1, `progress_msg` the handler's terminal text, `retry_count` the re-queue counter (Q8), and
`chunk_ids` (longtext, unused by this row kind in the fork) holding the row's verdict as JSON:
`{"generation": <ingestion task pipeline_log_id>, "settings_generation": <profile generation>, "expected_version":
..., "vlm_model": ..., "vision_for_doc": bool, "published": bool}` — the values every later reader needs (claim
checks, the document and stamp routes, the sweep) and that `entity.Task` has no column for. The row id is derived
`ledgerID`-style from (ingestion task id, generation, "enrich"), so a row is unique per generation and a duplicate
create is a no-op. The NATS message is `TaskMessage{TaskID: <row id>, TaskType: "fork_enrichment"}` on
`tasks.RAGFLOW` (`common/task.go:24`), a wake-up only, like memory tasks (`:37-41`).

Why not a field on `ingestion_task`: it is one row per document (`uniqueIndex` `ingestion_task.go:22`), its status
machine is the parse's (claim, RUNNING, COMPLETED, purge candidates), and a follow-up that re-runs on a config
change without a re-parse needs its own status and digest.

How existing filters treat the row (all three are reasons to use this table, none needs a change):
- `SQLStore.Ledger` (`store.go:36`, `task_type = ''`): the enrichment row is not a "prior run" range; `Runner.Run`
  purges and re-ledgers ranges only (`runner.go:263-285`).
- `forkPurgeCandidates` (`fork_document.go:310`, `t.task_type = '' AND it.status IN (FAILED, STOPPED)`): an
  enrichment row at -1 never makes the document a purge candidate (the RC-45 shape, §3).
- `PurgeDocument` ledger delete (`purge.go:129`, `task_type = ''`): today it would leave enrichment rows behind
  after a delete or rerun. Change: `task_type IN ('', 'artifact_enrichment')` in the same transaction, plus the
  decisions rows (Q6). Reach: every purge caller in §0 (rerun, sweep, admin user delete, connector, dataset update,
  parse route, crud delete). Each is a document purge that already removes every point of the document, so
  removing its follow-up rows with them is the right scope; no caller is excluded.

Writers of the row: the enqueue (create, progress 0) in Go; the handler (progress -1/1, `progress_msg`,
`process_duration`, `retry_count`) in Go; the purge (delete). Readers: the handler's claim, the enqueue's in-flight
check, the bounded sweep (Q8), acceptance queries. The sidecar never sees the row (`TaskService` stays `Closed()`).

Dispatch: `handleAndExecute` gets a branch before `:497`: load the row (`task_type` must be `artifact_enrichment`,
else ack-skip), take the document's run lease (`leaseForkRun` as `:520-530`; `ErrLeaseUnavailable` → renew the
broker handle and return, as a duplicate delivery), run `runForkEnrichment` under the heartbeat, ack on a
terminal row (1 or -1), nack on an infrastructure error before any write (DB read, lease). The heartbeat and
`registerLease` are reused unchanged.

### Q2 Sidecar mode: `fork-enrich.v1`, the index-mode pattern

Decision: a new module `vision_sidecar/canonical_enrich.py` with `read_enrich_request`, `enrich`,
`serialize_enrich_result`, `endpoints`, dispatched from `canonical.main` by schema (`canonical.py:434-441`), isolated
with a new budget `BUDGETS["enrich"]` (`canonical_bootstrap.py:217`; proposed 3 h like index: a vision-ON TCM
document reads up to all its lates; the fork's lock lease is 1800 s but renewable). The mode loads
`load_index_modules()` (`:484-522`: Peewee denied, `REDIS_CONN = Closed()`, `set_progress`/`close_connection`
denied, `has_canceled` false) and runs:

```
ctx = TaskContext(task=request["task"], limiters=..., callbacks=TaskCallbacks(progress=recorder.progress,
                  has_canceled=executor.has_canceled), recording_context=...)
set_task_language(ctx, rag_tokenizer)            # as index mode
await TaskHandler(ctx)._run_artifact_enrichment()  # the fork's run, unmodified
```

Request (`REQUEST_FIELDS` of index mode minus `chunks`, `source`, `object_keys`, `embedding_batch_size`,
`doc_bulk_size`; plus the new fields):
`schema, request_id, scope, profile, task, collection, model_config (embedding), gateway_url, settings,
vision_model_config|null, vlm_model_config|null, vlm_call_cap (int ≥ 0), vlm_dry_run (bool), parse_generation (str)`.
`task` is the fork task dict `forkTask` builds for a range (`runner.go:302`) with the sentinel pages; the handler
reads `ctx.parser_config`, `ctx.kb_parser_config`, `ctx.name`, `ctx.language`, `ctx.raw_task`, `ctx.embd_id`,
`ctx.tenant_embd_id`.

Side effects replaced by name (the boundaries the fork's own run crosses; none is an algorithm):

| Fork call | Where | Lab replacement |
|---|---|---|
| `RedisDistributedLock(...)` `task_handler.py:704` | name imported into `task_handler` (`:58`) | `task_handler.RedisDistributedLock = GatewayLease`: `acquire()` True, `renew()` = `GET /enrichment/lease` 200 (Go answers while the run lease context is alive; a lost lease answers 409 → `False` → the fork's `_EnrichmentLeaseLost` path), `release()` no-op |
| `DocumentService.get_by_id` `:691`, `:716`, `:822`, `:887` | `task_handler` imports the class (`:39`) | `DocumentService.get_by_id = staticmethod(enrich_doc)` → `GET /enrichment/document`: Go answers `run = "3"` (DONE) and `process_begin_at = request["parse_generation"]` only while `ingestion_task.status == COMPLETED`, `pipeline_log_id == generation`, `document.progress == 1`; otherwise `run = "1"`. The fork's three re-checks then abandon by themselves (-1, no stamp) |
| `DocumentService.update_by_id(doc, {"artifact_enrichment_version": v})` `:901` | same | `PUT /enrichment/version {version}` → Go re-checks the generation under the lease and writes the column (the only document write), returns rows-changed; a refusal raises in the fork (`:902-906`) |
| `_bind_embedding_model` `:367-410` (`get_model_config_by_id`, `resolve_model_config`, `get_tenant_default_model_by_type` from the `task_handler` namespace `:43-47`) | `task_handler` namespace | `task_handler.get_model_config_by_id` / `resolve_model_config` / `get_tenant_default_model_by_type` = request-answered resolvers returning `model_config` (embedding) with `api_key = model_key()`; any other (tenant, type, ref) → `SideEffectDenied`. (Index mode never calls `_bind_embedding_model`; it builds `LLMBundle` itself, `canonical_index.py:775-777`.) `install_model_construction` as index mode |
| `resolve_vision_runtime(ctx.raw_task)` `:807` → `get_vision_model_config_by_name` `task_executor.py:473` | `executor` namespace | `install_vision_adapters(request, executor, TenantLLMService)` (`canonical_index.py:501-508`), unchanged |
| `_resolve_adjudication_bundle` `artifact_enrichment.py:1026-1044` imports `get_model_config_by_id` from `tenant_model_service` at call time | `api.db.joint_services.tenant_model_service` module attribute | `tenant_model_service.get_model_config_by_id = vlm_lookup(request)`: (tenant, IMAGE2TEXT, model id == `vlm_model_config.ref`) → the credential-free config + `chat_model_key(mode)`; else denied. A distinct patch point from the embedding one above and from `executor.get_model_config_by_id` (which `install_vision_adapters` sets to deny) |
| `_DecisionStore` `:1108-1135` (Redis hash) | `artifact_enrichment` module attribute | `artifact_enrichment._DecisionStore = GatewayDecisionStore`: `get(field)` → `GET /enrichment/decisions/{field}`, `put` → `PUT`; same failure semantics (a failed read re-asks, a failed write is logged) |
| `_adjudicate_candidate` `:1046-1091` (one `bundle.async_chat` per candidate `:1079`) | module attribute | `artifact_enrichment._adjudicate_candidate = bounded(orig, cap, stop_on_error)` (Q6) |
| `settings.STORAGE_IMPL.get` (crops: `id2image` `:1066`, `:1460`), `.obj_exist` (`img_id_exists` `:1071`), `.put` (panel `:1485-1491`) | `common.settings` | `EnrichStorage`: `get` admitted for objects in the document's inventory (`fork_object_inventory` rows of the doc, sent as `object_keys`), `obj_exist` → `GET /objects/exists` (index mode's `Storage` has none: `img_id_exists` would raise and count as lane "error"), `put` admitted for bucket `kb_id`, key `^[0-9a-f]{16}\.display\.v3$` (`GROUP_DISPLAY_VERSION`), `delete` denied |
| `settings.docStoreConn` | `common.settings` | `qdrant_connection(gateway_url)` (`:581-597`), unchanged |
| `SqlMigrationStateStore` seams (`_assert_text_lexical_writable` runs on every insert `qdrant_conn.py:1687`, set `:1419` and delete `:1435`; reads `/state/<name>`) | `install_adapters(request, gateway)` `:530-578` | called first, unchanged; it also sets `DocumentService.get_by_id` (`:566`) and `settings.STORAGE_IMPL` (`:576`), so the enrichment overrides above are installed **after** it |
| `ctx.progress_cb` | TaskCallbacks | `EnrichRecorder`: records every `(prog, msg)`; a -1 is an outcome, not `parser_failure` (index mode's recorder `:411-429` would fail the call) |
| `ctx.has_canceled_func` | `executor.has_canceled` | false (Go cancels by killing the process and the gateway refuses mutations of a cancelled attempt, as index mode) |
| `DocumentService.credit_task_chunks`, `TaskService.*` | `install_adapters` | not reached by the enrichment run; left as index mode installs them (deny on a foreign task) |

Result: `{schema, request_id, scope, profile, outcome: "done"|"abandoned"|"lane_failed"|"lease_lost",
progress_msg, stamp_version|null, stats: {chunks, unplaced, groups, vlm_groups, vision_written, ordinary_written,
gc_removed, stamps_cleared, vlm: {calls, reused, errors, stopped_at_cap, candidates}}, executed}`. `done` requires a
stamp the gateway accepted (Go cross-checks the stamp it wrote against `stamp_version`, as `checkTOCResult` does for
the TOC id). `vlm_dry_run` true returns `stats.vlm.candidates` and makes no call and no write (the mode stops after
`discover_abstain_candidates`; it replaces `adjudicate_abstain_candidates` with a counter that raises a typed
`DryRunStop` the mode catches before any writer runs).

Egress allow list (`endpoints`): the gateway, the embedding endpoint, the vision endpoint when `vision_model_config`
is set, the VLM endpoint when `vlm_model_config` is set (`allow_endpoint` per pair as `run_index_mode`
`canonical.py:406-414`).

Vendored changes: none. Everything above is a module-attribute replacement at the same kind of boundary index mode
already uses (`install_adapters`, `install_chat_resolver`, `install_vision_adapters`).

### Q3 Gateway attempt kind `Enrichment`

`forkindex.Attempt.Enrichment *EnrichmentAttempt` with, computed by Go before the call under the leases:
`TextChunkIDs` (every text point of the document that is not a group and not compiled: a scroll with
`doc_id`, `must_not exists artifact_group_kind, compile_kwd`, ids only, paged), `VisionPointIDs` (every vision point
of the document, ids only), `ObjectKeys` (the inventory rows), `VisionCollection`, `VisionSettings` (snapshot),
`VLM *ChatModel` (for the decisions route, nil when the lane is off). `Chunks`/`Objects` of the canonical kind stay
empty; `pointIDs` is therefore empty and every canonical-path check falls through to the enrichment branch.

Every writer the fork's run makes, the route it uses, and the verdict (W = new admission, R = already admitted):

| # | Fork writer | Qdrant/gateway request | Verdict |
|---|---|---|---|
| W1 | ordinary group insert `build_and_index_ordinary_groups:1601` (`insert` → `_make_point:948`) | `PUT /collections/ragflow_<t>/points` | `checkUpsert` enrichment branch: payload `vision_scope == "group"`, `artifact_group_kind` non-empty, `artifact_group_id == payload.id`, point id `== visionStorageID(payload.id)` (`visionunits.go:89-91` is exactly `uuid5(NAMESPACE_URL, "ragflow:"+id)`, the storage id `qdrant_conn.py:225`), `kb_id`/`doc_id` of the attempt, `available_int == 1` (`:1578`), `source_chunk_ids` a non-empty list ⊂ `TextChunkIDs`, `img_id == ""`, `display_img_id` either `""` or `<kb_id>-<key>` of an object this attempt's `/objects/put` journaled, `textVectorShape`. The gid itself is not recomputed: `_member_key` (`:333-346`) needs `docling_self_ref` and tag-matched blocks of each member; membership ⊂ this document's chunks plus the uuid5 binding is the scope guarantee (the TOC check recomputes its id because it can, `toc.go:345`) |
| W2 | vision group insert `build_and_index_vision_groups:1791` | `PUT /collections/<vision>/points` | `checkVisionUpsert` enrichment branch (the unit branch `:261-325` refuses an unknown id, which a group id always is): W1's payload rules plus `artifact_group_region_ids` a non-empty list ⊂ `VisionPointIDs`, vectors exactly `vision_dense` + `vision_late` (+ `vision_global`), `available_int == 1` (the fork hard-codes it for both writers, `:1578`, `:1774`; a disabled document loads no chunks, loader condition `:165`, so it mints no group — the unit path's live-status rule `:283-290` does not apply here); `visionSettings: true` keeps the create-time settings fence (`checkVisionSettings:222-240`) |
| W3 | text-twin delete `:1796` (`delete({"id": gid})` → scroll then `POST .../points/delete` with a `points` list, `qdrant_conn.py:1885-1906`) | `POST /collections/ragflow_<t>/points/delete` | `checkDelete` enrichment branch: for each id not in the journal, a backend retrieve of the id on that collection; admitted iff the point does not exist (a twin that was never written: the fork's scroll returns nothing, so no delete is sent, but the check must still be defined) or its payload has `doc_id == attempt.DocID` and `vision_scope == "group"`. A tier0 chunk id or another document's group is refused |
| W4 | GC of stale groups `gc_stale_group_points:1856-1858` (`delete({"id": [...], "doc_id": [doc]})`, both collections) | same route, text and vision | W3's rule (the fork's own `doc_id` condition is re-read by Go from the points) |
| W5 | member stamps `set_payload_fields:1421` (`:1612`, `:1798`) | `POST /collections/ragflow_<t>/points/payload` (new route) | body `{points: [id], payload: {...}}` with keys exactly `{artifact_group_id, artifact_group_ord}`, `points` ⊂ `TextChunkIDs`, `artifact_group_id` a gid whose W1/W2 point this attempt journaled, `artifact_group_ord` a non-negative integer |
| W6 | stale stamp clear `delete_payload_fields:1437` (`gc_stale_member_stamps:1925`) | `POST /collections/ragflow_<t>/points/payload/delete` (new route) | body `{points: [id], keys: [...]}` with keys exactly `{artifact_group_id, artifact_group_ord}` and `points` ⊂ `TextChunkIDs` |
| W7 | display panel `image2id` `:1485-1491` | `POST /objects/put?bucket=<kb>&key=<gid>.display.v3` | admitted when the key matches the pattern and the bucket is `kb_id`; Go `RecordObject` before the put (`visionAttempt` pattern `runner.go:588-593`) with `task_id` = the enrichment row id |
| W8 | version stamp `:901` | `PUT /enrichment/version` | Go-only write (Q5) |
| W9 | decisions `_DecisionStore.put` | `PUT /enrichment/decisions/{field}` | field `^[0-9a-f]{16}$`, value `{decision ∈ merge|split|abstain, ids: [str]}`, size-bounded; refused when `VLM == nil` |
| W10 | heading-prefix re-upsert of existing chunk ids `reembed_heading_prefixes_for_doc:944-952` | `PUT .../points` of a canonical id | **not admitted** (Q10): refused by the plan before any run; the branch is unreachable in the lab (D22: no lab point carries `heading_prefix_kwd`, and the flag is refused) |
| W11 | `_ensure_text_indexes` on every insert (`qdrant_conn.py:1700`) | `PUT .../index` | R: `checkPayloadIndex` (`:617-641`); RC-40 re-vendor widens it (§6) |
| W12 | `_ensure_sparse_schema` on insert (`:1698`) | `PATCH /collections/<c>` | R: `checkSparsePatch` / `checkVisionSparsePatch` |
| W13 | `create_idx` of the vision collection | — | not reached: the vision writer inserts into an existing collection; a missing collection makes `index_exist` false and the vision writer fall back (`retrieve_vision_vectors:1341`) |

Reads the run makes, admitted as reads on both collections (as scroll and count are today, `gateway.go:505-506`):
`POST .../points/scroll` (loader `:170-179`, GC `:1841-1844`, stamp GC `:1900-1903`, delete's own scroll), `POST
.../points/count`, `GET /collections/<c>` (`index_exist`), `GET /state/<name>` (the migration state seams
`install_adapters` installs; the `POST|PUT|DELETE /state/` writes stay admitted as in index mode, they are the fork's
own text-lexical marker bookkeeping), and the new `POST /collections/<c>/points` (retrieve:
`get:1300`, `retrieve_vision_vectors:1347`, `_fetch_scoped_payload:1388` before every set/delete, `get_points_payloads:1454`).
Retrieve is admitted unscoped like scroll: the body names ids, the sidecar already sees every payload through scroll,
and the Python scope check (`_fetch_scoped_payload:1407`) is defence in depth. `GET /objects/get` admitted for
`ObjectKeys` (the document's inventory, not a range's canonical objects); `GET /objects/exists` new, same set.

Refusal policy for this kind: any refusal fails the attempt (`gateway.Refusal()` non-nil → `outcome` is not
`done`, Go records -1 "gateway refused: …"). Index mode tolerates refusals the fork swallows; here the one swallowed
path is the panel put (`fail_closed=False`), and a refused put is an admission gap that must surface, not an
OCR-only panel.

Compensation: none for this kind (§3). The journal still records every admitted mutation (`journalIntent`) for the
W3/W5 checks and for the audit log (`OnForward`).

### Q4 Single-flight and fences without Redis

| Fork mechanism | Lab mechanism | Where |
|---|---|---|
| Redis lock `artifact_enrichment::{kb}::{doc}` (1800 s, renewed by `cancel_check`) | the document's run lease `forkrun_<doc>` (`lease.go:19-48`), held by the enrichment handler for the whole call; the same lease every parse run, purge, admission and sweep takes, so a reparse, a purge or a second enrichment cannot interleave. `renew()` is answered from the lease context (`held.Err()`), a lost lease cancels the call (`leaseError`, `LeaseLost`) and the row is left for redelivery (no terminal write), as `runTask:875-878` does | handler |
| `doc.run == DONE` (`TaskStatus.DONE = "3"`, `constants.py:118`) re-checks and `process_begin_at` parse generation | `ingestion_task.status == COMPLETED` and `pipeline_log_id == row.generation` (from the row's `chunk_ids` JSON, Q1) and `document.progress == 1`, read by Go at claim (abandon -1 "stale" before any sidecar call), served live on `GET /enrichment/document` (`run = "3"` while they hold, else `"1"`), and re-read inside `PUT /enrichment/version` under the lease (the fork's re-check "immediately before the stamp", `:887-892`). The generation is the ingestion task's `PipelineLogID` at row create (`Scope.Generation`, `runner.go:218`) | row create, handler, gateway |
| tenant index lock `forkindex_<collection>` | held as index mode (`sidecar.go:216-225`): the settings fence needs it, and the fork's `_ensure_*` calls on insert touch collection schema | sidecar `Enrich` |
| vision runtime lease | **not taken**: the vision writer makes no encode; `pool_multivector_rows` / `pool_multivector_toolkit` are numpy over stored lates (`vision_retrieval_model.py:782-830`) and `retrieve_vision_vectors` is a Qdrant read. The vision endpoint stays on the egress list only because `LLMBundle` construction for `vision_retrieval` may probe it; the acceptance run reads the Jina runtime's request log for the document's window and, if any encode request appears, the lease is added before the tenant lock as index mode does (`sidecar.go:166-180`) | sidecar `Enrich` |
| settings generation | `checkSettingsGeneration` with `SettingsGeneration` read at enqueue; mismatch → -1 "settings changed; re-run" (a retryable cause, Q8) | sidecar `Enrich` |

Ordering: run lease (handler) → claim checks → tenant lock → settings fence → gateway → sidecar → stop gateway →
terminal row write → release.

### Q5 Version column, clear on reparse, copier

- `entity.Document.ArtifactEnrichmentVersion *string` `gorm:"column:artifact_enrichment_version;size:32"`
  (the fork's column size; the Peewee side already declares it in `db_models.py`; shared-schema rule: both sides
  recreate by column, no index involved).
- Writers: (1) the gateway's `PUT /enrichment/version` (success path only, value `^[0-9A-Za-z.]{1,32}$` and the
  generation re-check); (2) `resetDocumentForRun` (`ingestion_task_service.go:277-300`) sets it to `""` in the same
  UPDATE as `process_begin_at` — the fork's `begin2parse` clear (`document_service.py:1462-1476`) at every real parse
  start, including a non-fork document (harmless: the column is nullable and unread there); (3) the purge does not
  touch it (the fork's `_purge_document_chunks` does not either). No other writer: the sidecar's
  `update_by_id` is the gateway call above.
- Readers: the enqueue and the sweep (`stored == expected` → skip, the fork's skip-queue #1 `:1812-1814`);
  acceptance queries.
- Expected version: not ported to Go. Plan mode runs the fork's `expected_artifact_enrichment_version`
  (`vision_rag.py:207-234`) and `is_artifact_enrichment_enabled_for_doc` (`:149-179`) already (the refusal reads
  them); `PlanResult` gains `enrichment: {enabled: bool, expected_version: str, vlm_model: str, vision_for_doc:
  bool}` (`plan.go:65-76`, `canonical_plan.py` serializer, `CallPlan` validation: version pattern as above, model
  `^[0-9a-f]{32}$|^$`). `vision_for_doc` is the raw `is_vision_enabled_for_doc(doc, kb)` the vision writer gates on
  (`task_handler.py:797`), not `plan.Vision` (which also requires `_supports_vision_sidecar_indexing`,
  `canonical_index.py:435`): a vision-ON KB with a document type the sidecar does not render has `plan.Vision`
  false but still needs the vision model resolved for the writer, or `resolve_vision_runtime` (`:807`) would fall
  into the denied lookup and raise at `:809` whenever groups exist. Go resolves the vision model on
  `vision_for_doc`; the enrich request reader refuses `vision_inputs` by name when `vision_for_doc` and
  `vision_model_config` disagree.
- Where the verdict is kept: the parse run records the plan's `enrichment` verdict on the enrichment ledger row
  (`chunk_ids` JSON, Q1) when it creates the row, before `completeTask` (§3.1). A plan request carries the full
  source (`planRequest`, `runner.go:655-660`, `Source` = base64 of up to 128 MiB), so neither the sweep nor the
  claim ever re-plans: they read the row. Only the config-change backfill (`TriggerEnrichmentBackfill`) re-plans,
  once per PATCH, because the expected version changed with the config; that one source read per PATCH is accepted
  (no config-only plan variant: new machinery).
- Copier: keeps dropping the column (`columns.go:256`), now on purpose: a copied document's stored points are
  re-parsed in the lab, and a copied stamp would skip the follow-up on content the lab never enriched. The manifest
  text `:44` gets the reason.
- `DocumentListItem` (`document.go:48`) and `web/` unchanged.

### Q6 VLM slot, per-run call cap, stop-on-error, decisions cache

Slot. `vlm_model_config` in the enrich request, the chat slot's shape (`CHAT_MODEL_FIELDS`, `canonical_index.py:53`:
`ref, llm_factory, llm_name, model_type, api_base, max_tokens, mode`) with `model_type = "image2text"`. Go resolves
the KB's `artifact_enrichment_vlm_model` (a 32-hex `tenant_model` id, TCM `62812a38b00c11f1b27127838a5dd4f4`) through
a new `Models.Image2TextConfig` that shares `ChatModelResolver.byID` internals but requires the IMAGE2TEXT capability
bit (the fork's `get_model_config_by_id(tenant, IMAGE2TEXT, id)`); `ChatEndpoint(config, ChatMode, ChatStubURL)`
applies stub/cloud exactly as the TOC slot (`chatmodel.go:312-330`); cloud requires the chat key file before any
work (`requireChatKey`, `runner.go:474-488`); the sidecar reads the key with `chat_model_key(mode)` (`:618-630`).
`vlm_model_config` is null when the lane is off (`artifact_enrichment_vlm_model` empty) and the fork's own gate
(`:763`) then skips the lane. The plan's `enrichment.vlm_model` tells Go whether to resolve it. The gateway attempt
carries `VLM = &ChatModel{Name, Mode, InputLimit}` for the decisions route.

Cap and stop-on-error (D26; the fork has neither). Where: the sidecar wrapper of `_adjudicate_candidate` (the
model calls leave the sidecar directly, not through the gateway, so Go cannot count them; the wrapper is the one
place that sees each call). Not `max_calls`: it is positional over candidates (`:1167`, `:1173-1175`), counts reused
decisions as slots, and its overflow **abstains and still stamps** the version — a silent permanent truncation.
Wrapper semantics: a counter of real calls (a cache hit never reaches the wrapper: `store.get` precedes `:1181`);
when `calls == cap` or after the first `error` decision, every further candidate returns `("error", None)` without a
call; the fork then raises `ResidualVlmLaneError` at the end (`:1195`), keeps the settled merges, writes the groups,
ends -1 and does not stamp (`:894-900`). The lane's `stats` are copied into the result (`stopped_at_cap`,
`calls`, `errors`, `reused`). `vlm_call_cap` comes from the lab config `fork_sidecar.enrichment_vlm_call_cap`
(default 0: a document with a VLM model and candidates > 0 ends -1 "lane capped" until the operator raises it; the
deterministic groups are still written). A -1 for cap or error is not auto-retried (Q8).

Decisions cache. `GatewayDecisionStore` over `GET|PUT /enrichment/decisions/{field}`; Go stores rows in a new table
`fork_enrichment_decision (kb_id, doc_id, field PK, decision, ids_json, model_name, BaseModel)` — SQL rather than
the Kvrocks LLM cache route because the fork's hash has no TTL (`:1197-1200`: kept across complete runs) and the
purge must delete it with the document (the field already encodes `parse_generation`, so a reparse never hits; the
rows are dead weight after it and the purge removes them). Writers: the gateway PUT (attempt with `VLM` set, field
pattern, value shape), the purge DELETE. Readers: the gateway GET, the acceptance estimate (count of settled
decisions per document = what a re-run will not pay for).

Estimate before the full TCM run (D26). `vlm_dry_run = true`: the mode runs the loader and discovery, then
`discover_abstain_candidates` (pure, `:642-789`) and returns `stats.vlm.candidates` per document with no call and
no write. The estimate is `Σ_docs max(0, candidates − settled decisions) × (tokens per call measured on the sample)`.

Scripted responses. Pins (Go): an `httptest` VLM endpoint in the sidecar tests' fake and in the gateway tests (the
Go side never calls the model; its pins cover the slot, the cap plumbing and the result shape). Unit tier (sidecar,
lab image unittest): the chat stub (`vision_sidecar/harness/chat_stub.py`) in strict mode. The stub hashes the whole
canonical body (`request_hash`), which for this lane includes the member crops as data URIs — a fixture per crop set
is brittle. Harness change (the one in this design): a stub rule kind `adjudication` keyed on the user message's
locator JSON (`{"member_ids", "reason"}`, `:1077`) that answers a scripted `merge|split|abstain` body, plus the
existing `http500` / `error_text` rules for the stop-on-error pin. Fixtures and transcripts stay in the stub's
directories.

### Q7 Display panel object: purge and inventory

The put is `/objects/put` with `RecordObject(doc, kb, enrichment row id, bucket, key)` before the store (W7), so the
object is in `fork_object_inventory` whether or not the group point is later written, and `PurgeDocument` removes it
from the inventory (`purge.go:68-74`) as well as through the point's `display_img_id` (`imageRefs:142-157`). Window:
after a remint, the old group's panel is unreferenced (the GC deletes the point, not the object) and stays in the
bucket until the next purge of the document; stated as accepted (the fork leaks it forever: `restitch_group_displays`
has no caller). A refused put fails the attempt (Q3), never an OCR-only panel.

### Q8 Re-queue bound

The fork re-queues at every settle poll with no backoff and no cap (`_resweep_artifact_enrichment:1988-2011`). Lab:
- In-run: stop-on-error and the call cap (Q6).
- Across runs: `task.retry_count` on the enrichment row. A -1 with a retryable cause (gateway backend failure,
  settings changed, lease lost without terminal write is a redelivery not a retry, sidecar failure code other than a
  refusal, transient store error) re-publishes the same row with `retry_count + 1` after the sweep interval, up to
  `enrichment_max_retries = 3`; then the row stays -1 "retries exhausted" and a warning names the document. Not
  retried: `abandoned` (stale generation: the new parse enqueues its own row), `lane_failed` by cap or model error
  (the operator raises the cap or fixes the model, then a PATCH of the config or a manual enqueue re-queues: the
  backfill path, Q5), a gateway refusal (an admission gap: a bug, not a transient).
- Crash window between the row create and the publish: the row is created with the plan verdict before
  `completeTask` and `published: false`; the publish happens after `completeTask` returned nil and sets
  `published: true`. A bounded sweep beside `sweepForkPurges` (`fork_document.go:321-342`, same ticker) publishes
  rows with `published: false` whose ingestion task is COMPLETED with the row's generation (a row whose generation
  is no longer the task's, or whose task is not COMPLETED, is marked -1 "abandoned"), and re-publishes -1 rows with
  `retry_count < max` and a retryable cause; batch 100 per pass (the fork's resweep batch, `constants.py:266`).
  The sweep never calls plan mode (Q5); `stored == expected` (from the row) skips.

### Q9 Loader fields and EPUB

Settled by the enumeration and review r1: the lab stores what the fork chunker set; TCM PDFs carry the ordinals and
most carry `source_blocks_json`; EPUB chunks carry none, as in the fork. Consequence in the run: an EPUB document
loads all chunks as unplaced, `discover_artifact_groups` yields no group, the writers do not run, GC removes any
stale group, and the version is stamped (`:907`: "N unplaced … 0 groups"). No sidecar or gateway change; the
acceptance expects the EPUB stamp with 0 groups and the warning `has N/N chunks without reading-order ordinals`.

### Q10 Heading prefix

The P3 re-embed (`reembed_heading_prefixes_for_doc:933-973`) is a full upsert of existing canonical ids with
changed vectors (W10), reached when `artifact_heading_prefix_enabled` is on or any loaded chunk carries
`heading_prefix_kwd` (`task_handler.py:866-868`). Lab TCM copy, read 2026-10-30: the flag is unset on the KB's `fork_dataset_profile.parser_config` and on all 55
documents (the fork's default is off, `vision_rag.py:237-241`), and 0 text points of the KB carry
`heading_prefix_kwd` (lab Qdrant count). So the branch is not reached on TCM. Decision: plan mode refuses `artifact_heading_prefix` when the flag is on
(`is_artifact_heading_prefix_enabled_for_doc`), the same way other unported slices are refused; the gateway does not
admit W10. If a dataset has it on, the operator decides between turning it off on the lab copy (the fork's expected
version then drops the `.hp1` suffix) and a later slice that admits W10 (content fields fixed against the stored
point, vector shape, id ∈ `TextChunkIDs`). Not a vendored change.

## 3. Sequencing, failure states, idempotency

### 3.1 Happy path

1. Parse. `Runner.Run` plans (`runner.go:233`); the plan carries `enrichment{enabled, expected_version, vlm_model}`
   and no longer refuses `artifact_enrichment`. Ranges run as today. `runForkDocument` → `docState.apply` →
   `completeTask` (`ingestion_service.go:913`).
2. Enqueue, two halves. (a) Row create (Go, in `runForkDocument` after `runner.Run` returned, before
   `docState.apply`/`completeTask`): if `enrichment.enabled` and the document's stored version ≠ `expected_version`:
   create the ledger row (progress 0, digest, `retry_count 0`, `chunk_ids` JSON with generation = the ingestion
   task's `PipelineLogID`, the profile's settings generation, the plan's verdict, `published false`); a duplicate id
   is a no-op. (b) Publish (Go, after `completeTask` returned nil, `:917`): set `published true`, publish
   `TaskMessage{row id, "fork_enrichment"}`. The publish is after the ingestion task is COMPLETED, so the handler's
   claim check holds immediately; a crash between (a) and (b) leaves the sweep to publish (Q8). The backfill (config
   PATCH, `TriggerEnrichmentBackfill`) re-plans once and does (a)+(b) for a COMPLETED task; the sweep does (b) only.
3. Claim (`handleAndExecute` branch): run lease → row read (progress must be 0 and `published`, or a retryable -1
   re-published by the sweep) → generation checks (Q4) → the enrichment ledger row's `progress` set to 0.01
   "enrichment started" (never `ingestion_task` or `document`).
4. Run (`runForkEnrichment`): load doc/KB/tenant as `LoadFromIngestionTask` does; plan-equivalent inputs
   (`planConfigs` for `parser_config`/`kb_parser_config`); resolve models (`admitModels` for embedding and vision
   with `modelNeeds{vision: is_vision_enabled_for_doc}`, plus `Image2TextConfig` when `vlm_model` set); scroll
   `TextChunkIDs`/`VisionPointIDs`, read inventory; tenant lock; settings fence; gateway with `Enrichment`; sidecar
   call `fork-enrich.v1`; stop gateway.
5. Apply. During the call the gateway applied W1–W9 as they came (Go is the applier: every write is Go's forward of
   an admitted request, the stamp is Go's own UPDATE). The stamp route compares the sidecar's value with the row's
   `expected_version` and refuses a mismatch before writing (one check, no compensating write; the fork then raises
   at `:902-906` and the attempt ends -1 "stamp refused"). After the call Go cross-checks `outcome == done` ⇔ the
   gateway wrote the stamp (as `checkTOCResult` cross-checks the TOC id); a disagreement is -1 "stamp mismatch".
6. Stamp and terminal row: progress 1, `progress_msg` = the fork's final message (`:907`), `process_duration`.
   Document counts are not touched (groups are not counted chunks in the fork either: the enrichment task has a
   `task_type`, so `_sync_progress` never credits it).

### 3.2 Failure states

| State | Trigger | Row | Document | Retry |
|---|---|---|---|---|
| stale | generation/COMPLETED/progress check fails at claim or inside the run (`run = "1"` served → fork abandons `:693`, `:718`, `:824`, `:889`) | -1 "abandoned: reparsed" | untouched (still DONE under its new run) | no; the new parse enqueues its own row |
| lease unavailable | another holder (parse, purge, admission, enrichment) | none | untouched | broker redelivery (duplicate handling as `:521-523`) |
| lease lost mid-run | renewal failed; gateway refuses further mutations, call cancelled | none (no terminal write, as `runTask:875-878`) | partial groups/stamps possible; the next run's GC and idempotent writes converge; the version is not stamped | redelivery |
| settings changed | `checkSettingsGeneration` | -1 "settings changed" | untouched | yes (retryable) |
| gateway refusal | any W1–W9 refused | -1 "gateway refused: <reason>" | partial as above | no (admission gap → bug register / fix) |
| backend failure | Qdrant/DB error inside a check or forward | -1 "backend: <text>" | partial as above | yes |
| lane capped / model error | wrapper (Q6) → `ResidualVlmLaneError` | -1 "lane: <stats>" | deterministic groups written, GC done, no stamp (the fork's own path `:894-900`) | no; operator action then backfill/manual enqueue |
| lane unresolvable model | `_resolve_adjudication_bundle` None with a model set (`:1156-1160`) | -1 "lane: unresolvable_model" | as above | no |
| sidecar failure code | process error, deadline (`BUDGETS["enrich"]`), refusal code | -1 "sidecar: <code>" | partial as above | yes, bounded |
| ingestor shutdown | ctx cancelled | none | partial as above | redelivery |
| user stop | there is no stop for a follow-up in the lab UI; a document delete or re-parse takes the run lease and waits/refuses as it does for a parse | — | — | — |

RC-45 (coordinator fact): the fork's `_sync_progress` purges a parsed document when a per-document non-ingestion row
ends at -1 (seen with RAPTOR). In the lab the settle of the parsed document is `runTask` → `completeTask` on the
`ingestion_task` row only; the enrichment row is in the ledger `task` table with `task_type = artifact_enrichment`,
and the three readers of that table filter it out (`SQLStore.Ledger` `store.go:36`, `forkPurgeCandidates`
`fork_document.go:310`, `PurgeDocument` `purge.go:129` — the last one widened only to delete rows with the document,
never to select a document for purge). The enrichment handler writes its own row, the stamp column and nothing
else on `document` or `ingestion_task`; `markFailed`, `markStopped`, `ApplyDocCounts`, `UpdateRunState` are not
called on its path. A -1 enrichment row therefore cannot FAIL, zero or purge the parsed document. Pin cell in §4.

### 3.3 Idempotency

- Row identity: one row per (document, generation); the digest `xxh64(doc:version)` changes with the expected
  version (model pick, analysis bump), which the backfill treats as a new need (new row id includes the digest).
- The fork's run is idempotent by construction: group id = hash of ordered member keys (`:608`), insert is an upsert,
  stamps are set-payload merges, GC deletes only what is not in the keep set, the decisions cache is keyed by
  candidate content. A re-run after any partial state converges; this is why the kind has no compensation.
- The stamp is written once per successful run; a duplicate delivery after a terminal row is acked at the claim.
- The enqueue skips when `stored == expected` (fork skip #1) or a row for the generation is in flight (fork skip #2);
  the fork's skip #3 (the lock) is the run lease at claim.

Cancellation: Go kills the sidecar process on context cancel; the gateway's `canceled` refuses in-flight mutations
and `Stop` drains (as index mode). Member stamps already set cannot be undone by compensation; they are consistent
(they point at a group this attempt journaled) and the next run restamps or clears them.

## 4. Test plan

Tiers: Go unit (`bash build.sh --test ./internal/ingestion/forkindex/... ./internal/ingestion/forkrun/...
./internal/ingestion/service/... ./internal/visioncanonical/... ./internal/entity/...`), sidecar host pytest on named
files only (`vision_sidecar/test_canonical_enrich.py`, `test_canonical_plan.py`, never the directory), `pyright
--project vision_sidecar/pyrightconfig.lab.json`, `python3 -B vision_sidecar/vendor_tool.py verify`, and the lab-image
unittest suite for the parts that import the fork (`canonical_enrich` adapters, the chat stub rule). Every pin is
mutation-checked: the table names the mutation that must turn it red.

### 4.1 Pin table (input shape × code path, one pin per cell)

| # | Code path | Input shape | Expected | Mutation that must fail it |
|---|---|---|---|---|
| P1 | plan result | TCM KB config (enabled, VLM model), doc config inherit | `enrichment{enabled true, expected "7.vlm1.<hash>", vlm_model id}`; no `artifact_enrichment` refusal; golden shared with the fork's `expected_artifact_enrichment_version` (cross-boundary golden) | hash the model without `[:10]` |
| P2 | plan result | doc `artifact_enrichment_enabled: false` | `enabled false`, no enqueue | drop the doc-False-wins branch |
| P3 | plan result | `artifact_heading_prefix_enabled` true | refused `artifact_heading_prefix` | remove the refusal |
| P4 | enqueue | parse COMPLETED, enabled, stored version ≠ expected | row created (type, digest, pages, generation), message published | write digest of doc only |
| P5 | enqueue | stored == expected | no row, no message | compare with `!=` inverted |
| P6 | enqueue | in-flight row for the generation | no second row | drop the in-flight filter |
| P7 | enqueue | `completeTask` error | row exists with `published false`, no message; the sweep does not publish it while the task is not COMPLETED, and marks it -1 "abandoned" once the task's `pipeline_log_id` differs | publish before `completeTask` |
| P8 | dispatch | message type `fork_enrichment` for a row with `task_type ''` | ack-skip, nothing runs | drop the type check |
| P9 | claim | run lease held elsewhere | broker handle renewed, row untouched | ack instead of renew |
| P10 | claim | `pipeline_log_id` ≠ row generation | row -1 "abandoned", no sidecar call, document untouched | skip the generation check |
| P11 | claim | ingestion task FAILED | same as P10 | check only pipeline_log_id |
| P12 | RC-45 | inject a -1 enrichment row for a COMPLETED fork document; run `sweepForkPurges`, `forkPurgeCandidates`, `SQLStore.Ledger`, then `PurgeDocument` of another document | document progress stays 1, `chunk_num` unchanged, points intact, not a candidate, not a ledger range; after a purge of THIS document the enrichment row is gone | widen `forkPurgeCandidates` to any `task_type` / narrow the purge delete back to `''` |
| P13 | gateway W1 | group text point, members ⊂ doc, id = uuid5(gid) | admitted and journaled | compare point id to the raw gid |
| P14 | gateway W1 | a member id of another document | refused | drop the membership check |
| P15 | gateway W1 | `display_img_id` naming an object not journaled by `/objects/put` | refused | admit any `<kb>-` prefix |
| P16 | gateway W1 | `vision_scope` missing or `img_id` non-empty | refused | — (shape) |
| P17 | gateway W1 | same body on a canonical (index) attempt without `Enrichment` | refused "point id outside this attempt" (the existing path, unchanged) | take the enrichment branch when `Enrichment == nil` |
| P18 | gateway W2 | vision group with `artifact_group_region_ids` ⊂ doc vision points, settings equal | admitted; settings gate called before body | region ids unchecked |
| P19 | gateway W2 | settings snapshot differs | refused by the fence, no body evidence recorded | `settingsBeforeBody` false |
| P20 | gateway W3/W4 | delete of ids whose payload is `doc_id == attempt, vision_scope group` | admitted | skip the retrieve |
| P21 | gateway W3/W4 | delete of a tier0 chunk id of the same document | refused | admit any id of the document |
| P22 | gateway W3/W4 | delete of another document's group id | refused | compare `vision_scope` only |
| P23 | gateway W5 | payload set `{artifact_group_id: journaled gid, artifact_group_ord: 0}` on a doc chunk | admitted | admit a non-journaled gid |
| P24 | gateway W5 | an extra key (`artifact_group_kind`) | refused | allow superset |
| P25 | gateway W6 | payload delete of exactly the two keys on a doc chunk | admitted; a third key refused | — |
| P26 | gateway W7 | `/objects/put` key `<gid>.display.v3` bucket kb | inventory row written before the store (fake store fails → inventory present, as `TestRunnerStoresNoObjectItCouldNotInventory`) | put before record |
| P27 | gateway W7 | key `foo.jpg` | refused; attempt outcome not `done` | admit any key |
| P28 | gateway reads | `POST /collections/<c>/points` (retrieve) on text and vision | forwarded | — |
| P29 | gateway W8 | `PUT /enrichment/version` with the row's expected version and current generation; then with a changed `pipeline_log_id`; then with another version string | written / refused, column unchanged / refused, column unchanged | drop the generation re-check; drop the value comparison |
| P30 | gateway W9 | decisions PUT/GET with `VLM` set; without `VLM` | stored/returned; 403 | — |
| P31 | gateway W11 | `PUT .../index` for `artifact_group_kind` keyword | admitted (existing) | — |
| P32 | handler result | `outcome done` while the gateway recorded no stamp write | row -1 "stamp mismatch" | skip cross-check |
| P32a | plan/enrich reader | `vision_for_doc` true with `vision_model_config` null (and the converse) | `BoundaryError("vision_inputs")` before any work | resolve vision on `plan.Vision` |
| P33 | handler result | `outcome lane_failed` | row -1, `retry_count` unchanged, no re-publish | retry on lane failure |
| P34 | handler result | sidecar backend failure | re-published with `retry_count + 1` up to 3, then "retries exhausted" | unbounded |
| P35 | `resetDocumentForRun` | document with a stamped version | version `""` after the reset UPDATE | drop the column from the update map |
| P36 | copier | production document row with a version | dropped, manifest text names the reason | copy it |
| P37 | `Image2TextConfig` | TCM VLM tenant_model id (image2text bit), a chat-only id, a vision_retrieval id | config / refused / refused | reuse `ChatConfig` |
| P38 | sidecar mode (pytest) | request shape: missing `vlm_model_config` with `vlm_call_cap` > 0; `vision_model_config` present while the task's vision is off | `BoundaryError` by name | — |
| P39 | sidecar adapters (lab unittest) | `GatewayLease.renew()` on 409 | `_EnrichmentLeaseLost` path: -1 "lost the document lock", no stamp request | renew always True |
| P40 | sidecar adapters | `get_by_id` served `run "1"` before GC | fork abandons `:824`, no delete requests, no stamp | — |
| P41 | VLM wrapper | 5 candidates, cap 3, all answered `merge` by the stub | 3 calls, 2 `error`, `ResidualVlmLaneError`, groups written, no stamp, `stats.stopped_at_cap true` | cap off-by-one |
| P42 | VLM wrapper | candidate 2 answers `**ERROR**` | calls stop after 2, lane failed | continue after error |
| P43 | VLM wrapper | 3 candidates with 2 settled decisions in the store | 1 call, `reused 2` | count reused as calls |
| P44 | overflow parity | the same 5-candidate shape through the fork's `max_calls=3` (control) | the fork stamps (documents the pre-existing truncation the wrapper replaces) | — |
| P45 | `vlm_dry_run` | TCM-shaped fixture document | `stats.vlm.candidates` returned, zero model calls, zero mutations at the fake gateway | dry run still writes |
| P46 | EPUB (Q9) | chunks without ordinals | 0 groups, stamp requested, warning text | — |
| P47 | `EnrichStorage` | `obj_exist` on an inventoried key / not inventoried; `get` outside inventory; `put` with `delete` | True / False; denied; denied | — |
| P48 | egress | request with/without VLM slot | endpoint list includes/excludes the VLM pair | — |
| P49 | existing index path | the full `forkindex` and `forkrun` suites | green, unchanged behaviour of canonical, TOC and vision unit checks | — |

### 4.2 Mutation checks

Each Go pin is run once against the listed mutation (a temporary edit in the worktree, reverted) and must fail; the
review brief requires the mutation log per pin. For the gateway, the mutation set also includes "return nil from the
enrichment branch" (every W pin must go red) and "set `Enrichment` on an index attempt" (P17/P49 must go red).

### 4.3 Scripted VLM responses

Stub rule `adjudication` (harness change): `{kind: "adjudication", match: {member_ids: [...]}, answer: {decision:
"merge"|"split"|"abstain", ids: [...]}}`, plus the existing `http500` and `error_text` actions for P42. Transcripts
give the per-run call count the acceptance compares with `stats.vlm.calls`.

## 5. Acceptance plan (D26)

A0 Preconditions. Lab deploy of the slice (ingestor + sidecar image), `fork_sidecar.chat_model: stub`,
`enrichment_vlm_call_cap: 0`; no ingestion task RUNNING before touching `vision_sidecar/` (bind mount); Qdrant is
`qdrant-go` (172.20.0.2:6333) only. Re-read the TCM copy's `artifact_heading_prefix_enabled` (Q10; off on 2026-10-30) and record it.

A1 Throwaway dataset, no VLM. Create a fork-profile dataset with `artifact_enrichment_enabled` true, no VLM model,
vision off; upload one TCM PDF with figures/tables and one EPUB; parse. Expect: parse COMPLETED → enrichment row 1
for both; PDF: groups > 0 in the text collection (`vision_scope group`, `doc_id`), member stamps on the listed
members only, panels present as inventory rows and objects; EPUB: 0 groups, stamped. Retrieval smoke on the dataset:
group points excluded from candidates (`_exclude_group_points`, `search.py:1165`) and `annotate_group_displays`
hydrates a cited member's group. Delete the PDF: panels, group points and the enrichment row gone. Re-parse the
EPUB: version cleared at run start, new row for the new generation, stamped again. Logs: no `byte drift|traceback|
panic`. Vision ON variant on a second throwaway dataset (jina-v4 tenant model, D24 precedent): vision groups in
the vision collection, text twins absent, Jina request log shows no encode during the enrichment window (Q4).

A2 Small VLM sample under caps. Same dataset, set `artifact_enrichment_vlm_model` to the TCM VLM id; first
`vlm_dry_run` on both documents (candidates count); then stub mode with the `adjudication` rule (P41-P43 live in
the lab); then, with operator OK, `chat_model: cloud` for the ingestor, `enrichment_vlm_call_cap: 10`, one PDF:
expect calls ≤ 10 (transcript/OpenRouter), `stats` in the row message, a `lane: capped` -1 if candidates > 10 with
groups still written, and tokens per call measured from the provider's usage. No other document is enriched with
the VLM in this step (the cap is per run; the dataset holds the two documents).

A3 TCM estimate and run. `vlm_dry_run` over all TCM documents (plan + enrich dry run, no writes): Σ candidates,
minus settled decisions (0 at first) → calls; × measured tokens per call → tokens; written to the audit directory
with the per-document table. Operator approves calls and tokens and the per-run cap (sized to the largest
document's candidates). Then the backfill enqueue for TCM (the KB already has the model); the sweep runs the rows
with the lab's concurrency; stop rule: any `lane_failed` beyond the first document stops the operator's run (no
auto-retry of lane failures). Smoke one retrieval per test dataset afterwards.

## 6. Open risks; regression vs pre-existing

Re-vendor dependencies (coordinator facts 2026-10-30; register `ragflow_go e30ceb228`, fork `ragflow_p1 3269f0be9`)
- RC-40 (fixed in the fork, `3269f0be9`, invariant 200 amended): three owner keyword indexes join
  `TEXT_FILTER_INDEX_FIELDS` (`qdrant_conn.py:67-73` in the current vendored copy). Every text insert ensures them
  (`insert:1700`), so after the re-vendor the enrichment group inserts (W1) and the parse inserts hit
  `checkPayloadIndex` with new field names; `textFilterIndexes` must widen in the same re-vendor slice or both paths
  refuse. This design does not change `checkPayloadIndex`; it lists the dependency.
- RC-41 (fixed in the fork, `3269f0be9`, invariant 209; NOT deployed, blocked on RC-45): the cancel-branch settle
  (`task_executor.py handle_task`) and `settle_stalled_task(append=)` (`task_service.py`) are vendored in the lab and
  change with the re-vendor; neither is on the lab's enrichment path (`TaskService` is `Closed()`/denied, the lab
  has no settle loop). The re-vendor that brings them follows the RC-45 fix; this design does not depend on it.
- RC-45 (open; fork design pending, `prodbug_round4_20261025/design_RC45.md`): `_sync_progress` counts a
  per-document non-ingestion -1 row as `bad`, FAILs the document and `_purge_document_chunks` wipes its chunks
  (register entry at the end of `production_bug_register.md`, `e30ceb228`). Not reachable in the lab (§3.2); pin
  P12 guards the lab's own three readers of the ledger `task` table. The fork fix, when vendored, changes
  `document_service.py`, which the lab never executes on this path; referenced as pending.
- RC-43 (no progress reported during enrichment) is inherited: the lab's row shows 0.01 until terminal; the
  fork's `progress_cb` calls are recorded by `EnrichRecorder` and could be forwarded to the ingestion progress sink
  later. RC-44 (stale per-document lock after a crash) is structurally closed in the lab by the run lease (TTL 5 min,
  renewed) replacing the 1800 s Redis key; a crashed handler's lease expires and the row is redelivered.

Risks, with their class
- R1 (regression risk, new machinery) Gateway admission gaps: a fork write shape not listed in W1–W13 refuses and
  fails the attempt; the acceptance A1 is the only full exercise. Mitigation: the gateway's audit log (`OnForward`)
  and refusal text name the route and reason; P49 keeps the index path unchanged.
- R2 (regression risk) Two readers of the ledger `task` table change meaning for one row kind (purge delete widened);
  P12 pins the three readers.
- R3 (pre-existing, fork) Positional `max_calls` overflow stamps the version; the lab replaces it with the wrapper
  (P41/P44). The fork's lane has no cap at all; a lab cap of 0 by default refuses the lane until set.
- R4 (pre-existing, fork) `_stitch_group_display` is best effort; in the lab a refused put fails the attempt (a
  deliberate deviation, stated in §2 Q3). A genuine PIL failure still degrades to OCR-only as in the fork.
- R5 (pre-existing, fork parity) EPUB documents are wholly unplaced; no groups.
- R6 (new) The crash window between `completeTask` and the enqueue is closed by the sweep (Q8), not by a
  transaction; a document can be enriched one sweep interval late.
- R7 (new) The decisions table grows per (doc, candidate, generation) and is purged only with the document; a
  reparse leaves dead rows until a delete. Bounded by candidates per document.
- R8 (settled 2026-10-30) `artifact_heading_prefix_enabled` is off on the TCM copy (KB and every document) and no
  point carries `heading_prefix_kwd`; the Q10 refusal does not fire on TCM. Another dataset with the flag on is refused
  by name until a later slice admits W10.
- R9 (open) Whether `LLMBundle(vision_retrieval)` construction contacts the Jina runtime; A1's log check decides the
  vision lease (Q4).
- R10 (open) The chat stub's request hashing versus crop data URIs: the harness rule (Q6) is a change to
  `chat_stub.py`; until it lands the sidecar lane tests run against a local fake endpoint in the test process.
- R11 (scope) `DocumentListItem`/web do not show the enrichment state; operators read the ledger row. Deferred.
- R12 (pre-existing, lab) `TriggerEnrichmentBackfill` logged a deferral; it now enqueues. The PATCH route's
  behaviour otherwise unchanged; the backfill decision function is the already-golden-tested `EnrichmentBackfill`.

What the review should check first: the W-table against `_run_artifact_enrichment` line by line (one missing shape
fails every TCM document), the three `task` readers (P12), the stamp route's generation re-check (P29), and the
wrapper's cap semantics (P41-P44).
