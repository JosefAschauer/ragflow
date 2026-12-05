# P-RC267 Go enumeration: consumers and Go→sidecar wire trace (2026-12-05)

HEAD `377b42f6f`. Read-only tracer. Line numbers are at this HEAD. INFERRED marks rows not traced end to end.

## Report

- Q1 consumers: ANSWERED. Every builder's consumers are listed in Q1a-Q1i. The three rows the 12-01 enumeration left
  open are resolved:
  - `labdata/importer.go:971,993` takes the collection names from the manifest keys that export wrote
    (`selection.go:27`, gen 0) and does not derive them again.
  - `GuardForkDocuments` with an empty document list returns an empty `Guard` (`forkrun/purge.go:338`). Dataset
    delete then drops the vision collection (`crud.go:602`) with no lease and no tenant index lock.
  - `search.py:628,688,782,960` are the four callers of `_vision_collection_names` and sit on the query path (Q3).
  - Correction to the 12-01 §2b: `forkindex/enrichment.go:311` is a journal lookup (`journaledGroup`), not a
    compensation delete.
  - Every lock key is the text collection name `ragflow_{t}`.
  - User delete (`admin/user_delete.go:455,471`) drops under document run leases only (`:578` `HoldGuard`), and
    under none when the user has no documents (`:541-542`).
- Q2 request shapes: ANSWERED.
  - No request carries a vision collection name. index, enrich and vg carry only the text name, and both sides check
    it.
  - No request carries the settings generation either. It is a Go-side fence only (`runner.go:985`,
    `enrich.go:206`, `forkrun/visualgraph.go:190`).
  - Where a generation could travel:
    - index and enrich: the task dict (open key set, built by Go `forkTask`, `runner.go:1098-1106`). The key
      `generation` is already used for the parse generation; prod uses the key `vision_generation`.
    - vg: the closed `TASK_FIELDS` and `scope`, or the `dataset_lookup` row.
    - query and answer: the closed `KB_FIELDS` / `FrameKB`, plus the kb adapters.
    - plan: reaches vendored `queue_tasks` (`canonical_plan.py:504`). That is prod's stamp site (`_queue_tasks` →
      `KnowledgebaseService.get_vision_state`), which the lab `Knowledgebases(Closed)` adapter would deny.
  - Prod's `get_vision_generation(s)`/`get_vision_state` are direct `cls.model.select` reads, not `get_by_ids`, so
    the frame-row adapter does not answer them:
    - query mode denies `peewee.Database.connect/execute_sql` (`canonical_bootstrap.py:768-770`), so the read is
      refused.
    - answer mode has a SELECT-only narrowed database, and the lab schema has no `vision_generation` column
      (`git grep` over `internal/entity`: none). INFERRED: refused as schema-divergent.
  - Goldens per mode are in the table.
- Q3 vendored derivation: ANSWERED.
  - Reached: `task_executor.py:1717,1822` (index), `artifact_enrichment.py:1767,1884` (enrich), `visual_graph.py:1921-1922`
    (vg), `search.py:288/291` through `:628,688,782,960` and `:1291` (query and answer), and
    `vision_pipeline.py:3038,5748` (answer).
  - Not reached: `cleanup_partial_document_index` (overridden), `restitch_group_displays` (only a test calls it), the
    `dataset_api_service`, `storage_artifact_gc` and `document_service` vision helpers (REST and script callers), and
    the scripts.
  - The lab vendored `vision_index_name` takes no generation.
- Q4 lab-owned sites: ANSWERED.
  - No `canonical_*.py` production site exists.
  - The harness and test sites, and the JSON fixtures that hold literal names, are listed in Q4.
- Q5 suffix predicates: ANSWERED.
  - All 15 `HasSuffix` rows accept a `_g{N}_vision` name, and none parses an owner id.
  - `TextCollection` classifies a gN name correctly as not text.
  - The only possible misclassification exists already and does not depend on gN: a tenant id ending in `_vision`,
    which `collectionName` admits.

Impact checked (commands, all at HEAD `377b42f6f`, run in `/home/jo/rf/ragflow_go`):
- `codegraph callers` for `visionAttempt` (with `-f forkrun/runner.go`), `PrepareEnrich`, `prepareForkEnrichment`,
  `initVision`, `initEnrichment`, `initVisualGraph`, `VisionCollectionNames`, `legacyCollectionName`,
  `DropVisionCollection`, `DropDatasetVision`, `visionCollection`, `build`/`Register` (forkquery), `Stores`,
  `exportStores`, `planForkVisionSteps`, `runForkVisionSteps`, `DeleteVisionDocumentPoints`, `VisionDocumentImageIDs`,
  `SetVisionDocAvailability`, `DeleteLegacy{Document,Dataset}Points`, `PurgeDocument`, `deleteDataset`, `indexRange`,
  `frameKB`.
- `codegraph node GuardForkDocuments` and `visualGraphRequest`.
- Python `codegraph callers` for `_encode_vision_units`, `run_vision_sidecar`, `build_vision_points`,
  `_load_vision_points`, `run_visual_graph_for_kb`, `refresh_depicted_in_for_kb`, `_refresh`,
  `restitch_group_displays`, `build_and_index_vision_groups`, `gc_stale_group_points`, `_vision_collection_names` (3
  definitions), `_vision_branch_candidates`, `_expand_visual_neighbors`, `_ground_page_candidates`, `_apply_vision_branch`,
  `annotate_group_displays`, `_hydrate_group_members`, `_fetch_page_frames`, `_apply_vision_store_changes`,
  `_delete_datasets_sync`, `collect_vision_image_ids`, `collect_referenced_artifacts`, the six `DocumentService` vision
  helpers, `_purge_document_chunks` and `cleanup_partial_document_index`.
- `git grep` for the attempt fields (`VisionCollection`, `visionReadName`, `vgVisionReads`, `e.collections`), the
  `ragflow_` builders, the frame builders, the golden readers, the vendored and non-vendored name literals, and
  name parsing. Read-only `git show 6a21c9db9` in `/home/jo/rf/ragflow_p1` for `vision_rag.py`, `search.py`,
  `task_service.py`, `knowledgebase_service.py` and the writer/reader generation sources.
- Method values: a no-paren `git grep -nw` of `PurgeDocument|DropDatasetVision|SetVisionDocAvailability|
  DropVisionCollection|VisionCollectionNames|DeleteVisionDocumentPoints|VisionDocumentImageIDs|visionAttempt|
  visualGraphRequest|visionSettingsGate` (non-test, with call sites and comments removed) returns no hits, so none of
  these is passed as a method value. Serena was not used: Serena is blind to the sidecar Python, and the Go interface
  hops (`Purger`, `VisionLifecycle`, `forkVisionStore`) were followed through codegraph's interface edges.
- Repo-wide `git grep -lE 'ragflow_..._vision' -- '*.json'`: outside `docs/` it finds exactly the 5 fixtures in Q4.
  Under `docs/` it finds 218 audit evidence files, which are not fixtures and are not listed. Untracked and ignored
  files are not covered.

## Q1. Consumers of each builder

Method: `codegraph callers <builder fn>` (non-test callers kept), then `git grep` for the struct fields that carry the
built name (`VisionAttempt.Collection`, `EnrichAttempt.VisionCollection`, `forkindex.Attempt.VisionCollection`,
`visionReadName`, `vgVisionReads`, `e.collections`). Lock names: "tenant index lock" = `p.tenantLock(TenantCollection(t))`
(`forkrun/sidecar.go:402`) or `forkSettingsLock` (`service/dataset/fork_vision_settings.go:72-78`, the same
`forkrun.IndexLockKey(TenantCollection(t))` key). Every lock key is the TEXT collection `ragflow_{t}`, never a vision
name.

### Q1a. `forkrun/runner.go:1017` (`Runner.visionAttempt`, caller `indexRange` `runner.go:994`)

| Consumer | Op | Lock / fence on the path |
|---|---|---|
| `forkrun/sidecar.go:596` `earlySettingsCheck`: `collectionExists(vision.Collection)` | READ (exists) | under the vision runtime lease (`sidecar.go:260`), BEFORE the tenant lock; settings-generation check `:274` before it |
| `forkrun/sidecar.go:444` `collectionReady` (called from `holdTenant` `:407,412`) | READ (exists) | first call before, second call under the shared tenant lock; picks shared vs exclusive hold |
| `forkrun/sidecar.go:516` `newGateway`: `gatewayAttempt.VisionCollection = vision.Collection` | pass to gateway | after `holdTenant` `:290` + settings-generation fence `:297` |
| `forkrun/sidecar.go:550` `visionSettingsGate`: absent → `Record` snapshot, present → compare | READ (exists) + DB write of the settings record | installed as `gateway.VisionSettings` at `sidecar.go:536` (on the gateway built by `newGateway` `:301`, after `holdTenant` `:290` and the fence `:297`) and at `enrich.go:346` (gateway built `:337`, after the exclusive lock `:322` and the fence `:330`); the gateway serves while the lock is held |
| `forkindex/gateway.go:340-341` `New` → `initVision` | MATCH | `visiongateway.go:57` exact `Collection+"_"+KBID+"_vision"` |
| `forkindex/gateway.go:899` request routing | MATCH (path group == VisionCollection → vision route, create/upsert/delete admitted) | tenant lock held by caller |
| `forkindex/gateway.go:1343-1347` `VisionUpserted` | READ journal by name | post-call |
| `forkindex/state.go:260` `Compensate` | DELETE journalled points in `Collection` and `VisionCollection` | index attempts only (`:253-258` refuse VG and enrichment) |

### Q1b. `forkrun/enrich.go:201` (`Runner.PrepareEnrich` `enrich.go:105`; caller `service/fork_enrichment.go:207` `prepareForkEnrichment` ← `handleForkEnrichment` `:128`)

| Consumer | Op | Lock / fence |
|---|---|---|
| `forkrun/enrich.go:300` `client.CollectionExists(attempt.VisionCollection)` | READ (exists) | BEFORE the tenant lock (`:322`); admission grant held (`:286`) |
| `forkrun/enrich.go:315` `documentPointIDs(…, attempt.VisionCollection, …)` | READ (scroll) | before the tenant lock |
| `forkrun/enrich.go:318-319` sets `gatewayAttempt.VisionCollection` and `VisionAttempt.Collection` | pass | only when exists; then exclusive tenant lock `:322` + settings-generation fence `:330` |
| `forkindex/visiongateway.go:57` (via `gateway.go:340`) | MATCH | as Q1a |
| `forkindex/enrichment.go:311` `journaledGroup` | READ journal over `Collection` and `VisionCollection` | (correction to old §2b: this is a journal lookup, not a compensation delete; `Compensate` refuses enrichment, `state.go:256-258`) |

Effect with a gN-only dataset (INFERRED from the code above): the gen-0 name is absent at `enrich.go:300`, so `vision`
stays nil and the attempt carries no vision collection; the enrichment proceeds text-only.

### Q1c. `forkindex/enrichment.go:170` (`initEnrichment`, caller `gateway.go:331`)

| Consumer | Op | Lock / fence |
|---|---|---|
| `forkindex/gateway.go:901` | MATCH, read-only routes (`!matched.mutation`): the enrichment GC's exists/read on the dataset vision collection | tenant lock held (enrich.go:322) |

### Q1d. `forkindex/visualgraph.go:187` (`initVisualGraph`, caller `gateway.go:336`)

| Consumer | Op | Lock / fence |
|---|---|---|
| `forkindex/visualgraph.go:193-195` `isVisualGraphVision` ← `gateway.go:905` | MATCH set {`{t}_{kb}_vision`, `{t}_vision`}; mutation refused `:907-909` | VG attempt built at `forkrun/visualgraph.go:195-200`; tenant lock via `vgLease` (`forkrun/visualgraph.go:189`, `lock: p.tenantLock(collection)`, fence = settings generation `:190`), acquired per request (`Acquire: lease.acquire`) |

### Q1e. `forkquery/registry.go:243,247` (`Registry.build` ← `Register` `registry.go:151`)

| Consumer | Op | Lock / fence |
|---|---|---|
| `forkquery/gateway.go:159-161` `e.collections[collection]`; unknown → `RefusalCollection` | MATCH (read gateway admits only registered names) | none (read path); delegation registered by `forkquery/route/route.go:721` (retrieve) and `service/chat_fork.go:185` (chat turn) |

### Q1f. `forkquery/labdata/selection.go:27` (`visionCollection`)

| Consumer | Op | Lock / fence |
|---|---|---|
| `labdata/selection.go:87` `Selection.Stores` → `Store{Name:"vision", Collection: visionCollection(...)}` | name for export READ | operator tool; prod read-only |
| `labdata/export.go:430-431` `snapshot` (Count), `:538` (ScrollFields), `:855-871` `exportStores` (CollectionInfo; absent → error `:864`; writes `manifest.Collections[name]`), `:915-995` (Scroll, Count, digest per name) | READ prod | operator tool |
| `labdata/export.go:878` `visionSettingsFor(flat, infos[visionCollection(t, d.ID)])` | READ (info lookup by name) | operator tool |
| `labdata/importer.go:971-979` `write`: iterates `sortedKeys(manifest.Collections)` → `writeCollection` `:1065` (exists check, journal, `CreateCollection` `:1089`) | CREATE in lab | importer `connect` verifies lab targets (`:497`), journal; the importer does NOT re-derive names: it trusts the manifest keys written by export (`git grep` of `Stores(`/`visionCollection(` in importer.go: none) |
| `labdata/importer.go:993` `upsert(ctx, store.Store.Collection, points)` | WRITE in lab | journal per batch |
| `labdata/importer.go:1228-1264` verify (Count, CollectionInfo, Scroll; `_vision` suffix picks page size 32) | READ lab | — |
| `labdata/importer.go:1339` rollback `DeleteCollection(e.Key)` | DROP in lab | only journalled collections |

### Q1g. `engine/qdrant/vision.go:232` (`Client.DropVisionCollection`)

| Consumer | Op | Lock / fence |
|---|---|---|
| `service/dataset/fork_vision_settings.go:486` `runForkVisionSteps` (via `forkVisionStore` iface `:45`) ← `updateForkDatasetVision` `:293` | DROP | exclusive tenant index lock `fork_vision_settings.go:268` (`held` passed at `:289,:293`) |
| `engine/qdrant/vision_lifecycle.go:196` `Client.DropDatasetVision` ← `forkrun/purge.go:301` `DropDatasetVision` | DROP | see next rows |
| `service/dataset/crud.go:602` `deleteDataset` | DROP | `forkrun.GuardForkDocuments(ctx, t, kb, docIDs...)` `crud.go:542`. RESOLVED: `purge.go:338` returns an empty `&Guard{}` when `len(docIDs)==0` (also when no fork profile, `:345-346`), so a dataset with no documents drops its vision collection under NO lease and NO tenant index lock. With documents: per-document run leases (`holdConfiguredGuard` `:373-383` → `HoldGuard` `:388-421`, one `HoldRunLease` per DocID `:404`), not the tenant index lock. The row locks (`crud.go:650-686`) come after the drop. `BumpPurgeTokenUnderFence` `:560` is the VG fence, taken before the drop |
| `admin/user_delete.go:455,471` `deleteExternalData` | DROP | `data.guardForkDocuments` `user_delete.go:149` → `:540-578`: empty `Guard` when the user has no documents or fork mode is off (`:541-542`), or no profiled dataset (`:573`); otherwise `forkrun.HoldGuard` (`:578`, per-document run leases). No tenant index lock: an uncut `git grep -n -iE 'lock|guard|lease' user_delete.go` finds only row locks inside the later row transaction (`lockDeletedTasks` `:779-808` called `:1059`, `lockReleasedObjects` `:1304`, FOR SHARE `:1199`), which runs after `deleteExternalData` (`:154` before `:161`) |

### Q1h. `engine/qdrant/vision_lifecycle.go:14` (`VisionCollectionNames`) and `:21` (`legacyCollectionName`)

| Consumer | Op | Lock / fence |
|---|---|---|
| `service/dataset/fork_vision_settings.go:369` `planForkVisionSteps`: `CollectionExists(perDataset)` `:374/388`, `VisionCollectionState(perDataset)` `:396`, legacy exists `:442`, `steps.wipe` = {perDataset, legacy} `:440,447` → `DeleteSparseVectorsByDataset(collection, kbID)` `:497`; `SetVisionQuantization(steps.perDataset)` `:491` | READ / WRITE (sparse wipe, quantization) | exclusive tenant index lock `:268` |
| `vision_lifecycle.go:125` `DeleteVisionDocumentPoints` (perDataset; absent → skipped `:134`; legacy via `DeleteLegacyDocumentPoints` `:148`) ← `forkrun/purge.go:129` `EnginePurger.PurgeDocument` | DELETE points | callers of `PurgeDocument` (`Purger` iface `runner.go:150`): `runner.go:415` (run purge), `ingestion/service/fork_document.go:450` (`held` ctx), `forkrun/purge.go:493` (`Guard.Purge`, document leases). Not the tenant index lock (INFERRED: no `tenantLock` on these paths) |
| `vision_lifecycle.go:156` `VisionDocumentImageIDs` (perDataset + legacy, absent skipped `:173`) ← `purge.go:104` | READ | as above |
| `vision_lifecycle.go:210` `SetVisionDocAvailability` (perDataset + legacy, absent skipped `:228`) ← `forkrun/purge.go:286` ← `service/document/document_dataset_update.go:146,217`, `document_parse.go:1019` | WRITE payload | no vision lock (document status update path; INFERRED) |
| `vision_lifecycle.go:95` `DeleteLegacyDocumentPoints`, `:110` `DeleteLegacyDatasetPoints` (← `DropDatasetVision` `:199`) | DELETE legacy points | as the caller |

Effect with a gN-only dataset (INFERRED): every Q1h reader checks existence of the gen-0 name and skips when absent,
so purge, availability and image-id reads would silently miss a gN collection.

### Q1i. Other `ragflow_` builders checked

`git grep -nE '"ragflow_" *\+|HasPrefix\(.., *"ragflow_'` (non-test, excluding `_vision"`): only text-collection
builders (`ragflow_{t}`) and `ragflow_doc_meta_` prefixes. The vision `ragflow_`+`_vision` literals are exactly the 26
lines of `name_sites.txt`. `visioncanonical/{index,enrich,visualgraph}.go:187,172,188` validate that the request's
`Collection` is the TEXT name `ragflow_{t}` (relevant to Q2).

## Q2. Go→sidecar request shapes for modes that touch a vision collection

Common facts:
- No canonical request carries a vision collection name. index, enrich and vg carry only `collection` = TEXT name, and
  both sides check it: Go `visioncanonical/index.go:187`, `enrich.go:172`, `visualgraph.go:188`; Python
  `canonical_index.py:240`, `canonical_enrich.py:300`, `canonical_vg.py:96`.
- `fields()` (`vision_sidecar/canonical.py:65-67`) is an exact key-set check (`set(value) != set(expected)` →
  `envelope_fields`). So a new key in a `fields()`-checked dict is refused by the current sidecar.
- The task dict key `generation` is already taken: it is the PARSE generation (`forkrun/runner.go:1101`
  `"generation": scope.Generation`; `canonical_enrich.py:290-291` requires it equal `scope.generation`). Prod's
  collection stamp uses the key `vision_generation` (prod `vision_rag.task_vision_generation`, commit `6a21c9db9`), so
  no key collision.
- Prod step 4 sources of the generation (`git show 6a21c9db9`): WRITERS read the task stamp
  `task_vision_generation(task)` (`task_executor.py` vision create/insert, `artifact_enrichment.py` vindex and
  `gc_stale_group_points(vision_generation=)`, `task_handler.py` `vision_stamp = task_vision_generation(ctx.raw_task)`);
  READERS read the dataset row: `KnowledgebaseService.get_vision_generations(kb_ids)` (`search.py`
  `_vision_collection_names`), `int(kb.vision_generation)` on `KnowledgebaseService.get_by_ids` rows (`search.py`
  group hydration), `KnowledgebaseService.get_vision_generation(kb_id)` (`visual_graph.py`, `artifact_enrichment.py`
  reader, `task_handler.py` `vision_generation_check`). Each is a new or changed slot the lab adapters must answer.
  The STAMP is written at task creation: `task_service._queue_tasks` reads `KnowledgebaseService.get_vision_state(kb)`
  and sets `task["vision_generation"]`, and `queue_dataflow` reads `get_vision_generation`. `get_task`/`task_view`
  select `vision_generation` and `kb_vision_generation`. `receive_generation_state` is new.
- Prod's `get_vision_generation`, `get_vision_state` and `get_vision_generations` (prod `knowledgebase_service.py`,
  `6a21c9db9`) are `@DB.connection_context()` methods with a direct `cls.model.select(...)`, not `get_by_id(s)`. So
  the lab's frame-row adapters (`canonical_query.install_kb_adapters`, `canonical_vg.dataset_lookup`, the plan
  `Knowledgebases` adapter) do not answer them:
  - query mode: `load_query_modules` sets `peewee.Database.connect`/`execute_sql` = `deny`
    (`canonical_bootstrap.py:765-770`), so such a select is refused.
  - answer mode: SELECT-only narrowed database (`canonical_answer.py:332-337`). The lab schema has no
    `vision_generation` column (`git grep -i vision_generation internal/entity`: none). INFERRED: the select fails or
    is masked as schema-divergent (`canonical_answer.py:67-68`); not run.
  - index, enrich and vg: `canonical_bootstrap.py:587-589,713-715,803-805` deny peewee in the other loaders too.
    INFERRED: each of those loaders serves one of these modes; the mapping was not traced.
- SETTINGS generation is not on the wire in any mode. `IndexRequest` (`visioncanonical/index.go:89-106`),
  `EnrichRequest` (`enrich.go:40-59`), `VisualGraphRequest` (`visualgraph.go:55-66`), `RetrieveFrame` (`frame.go:72-84`)
  and `AnswerFrame` (`forkanswer/contract.go:69-87`) have no such field. It is a Go-side fence only:
  `IndexAttempt.SettingsGeneration` (`forkrun/runner.go:985`), `EnrichAttempt.SettingsGeneration` (`enrich.go:206`),
  and the VG lease fence (`forkrun/visualgraph.go:190`), each checked under the tenant lock (`sidecar.go:297`,
  `enrich.go:330`, `vgLease`).

| Mode | Go request builder | Fields sent (name-relevant) | Sidecar reader | Slot a generation would use | Go-side name that must agree | Goldens pinning the shape |
|---|---|---|---|---|---|---|
| index `fork-index.v1` | `forkrun/runner.go:979-982` (`indexRange`), task dict `forkTask` `runner.go:1098-1106` (called `:488`) | `scope{tenant_id,kb_id,doc_id,generation}` (`transport.go:25-30`), `collection`=`ragflow_{t}`, `task` (22 keys: id, doc_id, kb_id, tenant_id, generation(parse), name, type, size, location, parser_id, from_page, to_page, language, pagerank, llm_id, embd_id, tenant_embd_id, tenant_llm_id, img2txt_id, asr_id, parser_config, kb_parser_config) | `canonical_index.read_index_request` `:219-263` (task: only tenant/kb/doc equality `:237`, id `:239`, vision checks `:186-213`; task key set OPEN); `index()` `:877`, passes `ctx.raw_task` = `request["task"]` to vendored `executor.run_vision_sidecar(..., task_tenant_id=ctx.tenant_id, task_dataset_id=ctx.kb_id, ...)` `:954-956` | `request.task.vision_generation` (open dict; Go `forkTask` map) | `VisionAttempt.Collection` `runner.go:1017` → gateway exact gate `visiongateway.go:57`, route match `gateway.go:899` | `vision_sidecar/testdata/go_vision_index_request.json` (read by `forkrun/vision_test.go`, `test_canonical_index.py`, `test_canonical_index_chat.py`, `test_canonical_index_vision.py`), `go_toc_index_request.json` (read by `forkindex/toc_test.go`, `forkrun/toc_test.go`, `visioncanonical/index_test.go`, `test_canonical_index{,_chat,_language,_toc}.py`); both have the 22-key task above. `internal/ingestion/forkindex/testdata/vision_qdrant_bodies.json` pins the gateway's vision Qdrant bodies (Go tests only) |
| enrich `fork-enrich.v1` | `forkrun/enrich.go:189-193` (`PrepareEnrich`), task `forkTask` via `enrich.go:182-184` | as index minus chunks/source, plus `parse_generation`, VLM slots (`visioncanonical/enrich.go:40-59`) | `canonical_enrich.read_enrich_request` `:272-322` (task key set OPEN; `generation` must equal scope `:290`); vendored `TaskHandler(ctx)._run_artifact_enrichment()` `:992` with `task=request["task"]` `:982`; `ci.install_vision_adapters` `:974`. No `KnowledgebaseService` adapter in `canonical_enrich.py`/`canonical_index.py` (grep: none) | `request.task.vision_generation` for writers; a `KnowledgebaseService.get_vision_generation` answer for prod's reader/check (no slot today, INFERRED) | `EnrichAttempt.VisionCollection` `enrich.go:201` (exists probe `:300`), `visionReadName` `forkindex/enrichment.go:170` | `go_enrich_request_lane_unresolvable.json` (read by `visioncanonical/enrich_test.go`, `test_canonical_enrich.py`; same 22-key task). `enrich_resource_wire.json` pins resource codes/routes, not the request fields (keys: about, bodies, code_prefixes, codes, events, refused_bodies, resources, route, route_resources, vlm_stat_keys) |
| visual graph `fork-vg.v1` | `forkrun/visualgraph.go:289-295` `visualGraphRequest` (called `:175,:206`) | `scope{tenant_id,kb_id}` (closed, `visualgraph.go:35-38`), `task{id,tenant_id,kb_id,task_type,language,kb_parser_config}` (closed, `:43-50`), `collection`=`ragflow_{t}` | `canonical_vg.read_vg_request` `:75-108`: `fields(request["scope"], ("tenant_id","kb_id"))` `:84`, `fields(task, TASK_FIELDS)` `:88` (CLOSED, `TASK_FIELDS` `:22`); `KnowledgebaseService.get_by_id` adapter `dataset_lookup` `:264-274` returns `SimpleNamespace(id, tenant_id, parser_config)` only, installed `:382` | a new key in the closed `TASK_FIELDS`/`VisualGraphTask` or in `scope`, or an attribute on the `dataset_lookup` row; prod's `visual_graph.py` reads `KnowledgebaseService.get_vision_generation(kb_id)` | `vgVisionReads` `forkindex/visualgraph.go:187` | no JSON golden for the request; inline in `forkrun/visualgraph_test.go`, `visioncanonical/visualgraph_test.go`, `test_canonical_vg.py`. `internal/ingestion/forkindex/testdata/vg_point_fields.json` pins point fields (`test_canonical_vg.py:28`), not names |
| query (retrieve) | `forkquery/route/route.go:727-728` `RetrieveFrame`; kb rows `frameKB` `route/datasets.go:55-64` (also `FrameKBs` `:40-50`) | `tenant_ids`, `kbs[]` FrameKB `{id,tenant_id,status,embd_id,tenant_embd_id,permission,parser_config,name,language,pagerank}` (`frame.go:96-107`), `documents`, `models`, `params`, `legs` | `canonical_query.read_kbs` `:338-367`, `fields(kb, KB_FIELDS)` `:344` (CLOSED, `KB_FIELDS` `:39-40`); rows served by `install_kb_adapters` `:529-550` (`get_by_ids`/`get_by_id` from the frame rows only, `kb_scope` refusal otherwise) | a new key in `KB_FIELDS`/`FrameKB` (prod reads `kb.vision_generation` on `get_by_ids` rows, `search.py` `annotate_group_displays`) and an adapter for prod's `KnowledgebaseService.get_vision_generations` (a direct select, refused in query mode: peewee denied, `canonical_bootstrap.py:768-770`) | `forkquery/registry.go:243,247` from `forkquery.Dataset{ID,TenantID}` (`route/datasets.go:48`; `route.go:721-722`) | `vision_sidecar/testdata/probe_frames.json` (2 frames, kb rows with exactly the 10 KB_FIELDS; read by `forkquery/route/probe_test.go`, `test_canonical_probe.py`). `q1_retrieval_goldens.json` pins HTTP request/response pairs, not frames (no `"kbs"` key in it). `internal/forkquery/testdata/recorded_requests.json`, `answer_requests.json`, `vision_collection_info.json` pin the gateway's Qdrant traffic (see Q4 for names) |
| answer | `service/chat_fork.go:235-236` `AnswerFrame`; delegation `chat_fork.go:185` | `tenant_ids`, `kbs[]` (same `route.FrameKB`, `forkanswer/contract.go:77`), conversation, request, tenant_defaults, dialog_columns | `canonical_answer` `ANSWER_FIELDS` `:55-56`; `read_answer` binds `frame["kbs"]` via the shared query reader; `cq.install_kb_adapters` `:342`; answer mode also opens a narrowed ORM database (`START_FIELDS` `:54`, `read_database` `:332`, `load_answer_modules` `:337`) | same as query (KB row key for `get_by_ids` rows); prod's `get_vision_generations` is a direct model select, so in answer mode it goes to the narrowed SELECT-only database, not the kb adapter, and needs a lab `knowledgebase.vision_generation` column (absent today; failure mode INFERRED) | `registry.go:243,247` | `answer_tenant_defaults.json`, `answer_dialog_columns.json` (read by `forkanswer/contract_test.go`, `test_canonical_answer.py`) pin two frame members; no golden pins the whole answer frame's kb rows (INFERRED from the `"tenant_embd_id"` grep: only `answer_tenant_defaults.json` among answer goldens, as a tenant-default key) |
| plan `fork-plan.v1` (no collection, but prod's STAMP site) | `forkrun/runner.go:1091-1093` `PlanRequest` | `scope`, `source`, `doc{id,kb_id,name,type,parser_id,parser_config,size,location}`, `kb_parser_config`, `chunking_config`, `composite_models` (`canonical_plan.py:21-23`, closed via `fields`) | `canonical_plan.plan` `:498-510` runs vendored `task_service.queue_tasks` (`:504`) → `_queue_tasks` (`vendor/api/db/services/task_service.py:642,704`) under `PlanRecorder.install` `:231-261`: `ts.KnowledgebaseService = Knowledgebases()` (`Closed` subclass, only `get_by_id` `:193-196,248-249`; `Closed.__getattr__` returns `deny`, `canonical.py:56-58`) | prod's `_queue_tasks` calls `KnowledgebaseService.get_vision_state(doc["kb_id"])` and stamps `task["vision_generation"]`; on the lab adapter that attribute is `deny` (refused). The plan result returns only `{from_page,to_page,digest}` per range (`:293-300`), so a stamp on the inserted rows does not return to Go; Go builds the index task dict itself (`forkTask`) | none | `plan_enrichment_golden.json` (not inspected for this question) |

Modes checked and not touching a vision collection or a generation slot:
- admit (`canonical_admit.py:9`: "`queue_tasks` is not called"; FRAME_FIELDS `:30`, no collection).
- abstain (`canonical_abstain.py`: grep `vision|collection` has no hit).
- probe: canonical_probe.py has no vision/collection hit (`grep -nE 'vision|collection'`) and uses the query frame (row
  above).
- embedding check (`service/dataset/fork_embedding_check.go:222,292`: text collection only).

## Q3. Vendored name derivation reached from canonical modes (lab bytes at HEAD)

Command: `grep -rnE 'vision_index_name\(|_vision_collection_names\(|VISION_COLLECTION_SUFFIX|_vision"|_is_vision_index'
--include=*.py vision_sidecar/vendor` (non-test). Callers from `codegraph callers`. The lab vendored builder is
pre-step-4: `vendor/rag/utils/vision_rag.py:114-122` `vision_index_name(tenant_id, kb_id=None)` returns
`ragflow_{t}_{kb}_vision` or `ragflow_{t}_vision`; no generation parameter, no `task_vision_generation`, no parser.

### Reached

| Site | Enclosing fn | Op | Name inputs | Canonical path (call chain) |
|---|---|---|---|---|
| `rag/svr/task_executor.py:1717` | `_encode_vision_units` (`:1541`) | CREATE (`docStoreConn.create_vision_idx`) | `task["tenant_id"]`, `task["kb_id"]` | index: `canonical_index.index` `:954` → `run_vision_sidecar` (`task_executor.py:1738`) → `build_vision_points` `:1779` → `_encode_vision_units` `:1372` |
| `rag/svr/task_executor.py:1822` | `run_vision_sidecar` (`:1738`) | INSERT vision points | `task_tenant_id`, `task_dataset_id` (kwargs; `canonical_index.py:955-956` passes `ctx.tenant_id`, `ctx.kb_id`) | index: `canonical_index.py:954` |
| `rag/svr/task_executor_refactor/artifact_enrichment.py:1767` | `build_and_index_vision_groups` (`:1745`) | WRITE vision GROUP points | `tenant_id`, `kb_id` kwargs | enrich: `canonical_enrich.py:992` `_run_artifact_enrichment` → `task_handler.py:853`; wrapped by `canonical_enrich.py:859-860` |
| `rag/svr/task_executor_refactor/artifact_enrichment.py:1884` | `gc_stale_group_points` (`:1855`) | READ (`index_exist`) + DELETE stale groups in text and vision | `tenant_id`, `kb_id` | enrich: `task_handler.py:889`; referenced `canonical_enrich.py:862` |
| `rag/visual_graph.py:1921-1922` | `_load_vision_points` (`:1895`) | READ per-KB then legacy (`:1925` loop) | `tenant_id`, `kb_id` | vg: `canonical_vg.py:455` `TaskHandler._run_visual_graph` → `task_handler.py:678` `run_visual_graph_for_kb` → `visual_graph.py:2001` |
| `rag/nlp/search.py:288,291` | `Dealer._vision_collection_names` (`:278`) | BUILD read list (per-KB per tenant×kb, then legacy) | `tenant_ids`, `kb_ids` | via the four rows below |
| `rag/nlp/search.py:628` | `_vision_branch_candidates` (`:567`) | READ (dense/late search) | as above | query: `canonical_query.py:682` `settings.retriever.retrieval` → `Dealer.retrieval` → `_apply_vision_branch` `search.py:2855` → `:2535`; answer: `dialog_service.async_chat` (`dialog_service.py:1268`; called `canonical_answer.py:652,686`) → `retriever = settings.retriever` `:1335` → `retriever.retrieval(` `:1636,1671,1707,1930` (the retriever `cq.configure` installs, `canonical_answer.py:343`) |
| `rag/nlp/search.py:688` | `_vision_branch_candidates` (inner `to_candidates` region) | READ (sparse search) | as above | as `:628` |
| `rag/nlp/search.py:782` | `_expand_visual_neighbors` (`:699`) | READ (`get_points_payloads`) | as above | `_vision_branch_candidates` `:694` |
| `rag/nlp/search.py:960` | `_ground_page_candidates` (`:919`) | READ (late multivectors) | as above | `_apply_vision_branch` `:2565` |
| `rag/nlp/search.py:1291` | `annotate_group_displays` (`:1251`) | READ group points in text and per-KB vision | `tenant_id` from `KnowledgebaseService.get_by_ids` rows (served by `canonical_query.install_kb_adapters` `:529-550` from frame kbs) | `Dealer.retrieval` `:2947`, `retrieval_by_toc` `:3150` |
| `api/db/services/vision_pipeline.py:3038` | `_hydrate_group_members` (`:2994`) | READ via `retriever._vision_collection_names` | `tenant_ids`, `kb_ids` | answer: `dialog_service.py:2065` `async_chat` ← `canonical_answer.run_turn` `:652,686` (`ANSWER_MODULES` `:46-49`) |
| `api/db/services/vision_pipeline.py:5748` | `_fetch_page_frames` (`:5716`) | READ payloads | as above | answer: `dialog_service.py:2399`; also `_prompt_image_ids` `:5868` |

The earlier unverified rows `search.py:628,688,782,960` are RESOLVED: all four are callers of `_vision_collection_names`
(codegraph), on the query path through `_apply_vision_branch` ← `retrieval` `:2855`.

### Not reached (evidence)

| Site | Enclosing fn | Evidence |
|---|---|---|
| `task_executor.py` `cleanup_partial_document_index` (`:507`; reaches `DocumentService.delete_chunk_images` `:510` and `delete_vision_points_by_doc_id` `:532`) | — | replaced by `keep_partial_index` (`canonical_index.py:517-520`, installed `:533` in `install_vision_adapters`, used by index `:950` and enrich `:974`) |
| `artifact_enrichment.py:1546` | `restitch_group_displays` (`:1532`) | codegraph callers: one test only |
| `api/apps/services/dataset_api_service.py:436,497` | `_apply_vision_store_changes` (`:424`) ← `update_dataset` `:935` | REST service; Go owns the settings route (`service/dataset/fork_vision_settings.go`); no canonical module imports it (`grep dataset_api_service canonical_*.py`: only comments `canonical_query.py:308,710` citing a copied verdict, no import) |
| `dataset_api_service.py:667,674` | `_delete_datasets_sync` (`:588`) ← `delete_datasets` `:715` | as above; Go owns dataset delete (`service/dataset/crud.go:523`) |
| `api/db/services/storage_artifact_gc.py:44,117` | `collect_vision_image_ids` ← `collect_referenced_artifacts` `:141` ← `_collect_kb_artifact_inventory` `:227` | no canonical caller (codegraph) |
| `api/db/services/document_service.py:67,103,127,159,185,273,808` | `_vision_collection_names`, `delete_vision_points_by_doc_id`, `update_vision_doc_availability`, `delete_vision_regions_by_chunk_ids`, `update_vision_regions_availability`, `sync_vision_points_to_chunk`, `delete_chunk_images` | callers are REST modules (`chunk_api.py`, `document_api.py`, `document_api_service.py`, `canvas_app.py`, `agent_api.py`), `scripts/audit_vision_image_refs.py:143`, `DocumentService._purge_document_chunks` (← `remove_document` `:759`, `_sync_progress` `:1770`) and the overridden `cleanup_partial_document_index`. No canonical module calls these (grep of `canonical_*.py` for `DocumentService.`/`remove_document`/`_sync_progress`: only `get_by_id`/`get_by_ids`/`update_by_id` adapters, `canonical_abstain.py:273,285`, `canonical_enrich.py:893-894`, `canonical_query.py:562`) (INFERRED: no dynamic call traced) |
| `visual_graph.py` `refresh_depicted_in_for_kb` (`:2461`, calls `_load_vision_points` `:2509`) | — | caller `_refresh` has only test callers (codegraph) |
| `scripts/backfill_vision_structural.py:492` (assert gen-0), `scripts/audit_vision_image_refs.py:86-87`, `scripts/backfill_vision_{frames,structural,page_sizes}.py:476,942,250` (`endswith("_vision")` listing) | — | scripts; no canonical import (INFERRED) |

### Suffix-class vendored predicates (same class as Q5)

`rag/utils/qdrant_conn.py:146-147` `_is_vision_index` = `endswith("_vision")`, used at `:157,828,876,918,955,977,1229,
1248,1301,1346,1550,1562,1735,1776,1782,1802`; `rag/utils/text_lexical_migration.py:155` (text = not `_vision`). Both
accept a `_g{N}_vision` name as vision; neither parses an id.

## Q4. Lab-owned Python, harness and test sites outside `vendor/` that build or parse vision names

Command: `git grep -nE 'vision_index_name|_vision(["'"'"'/)]|\$|\\))|endswith\(.?.?_vision|VISION_COLLECTION_SUFFIX'
-- 'vision_sidecar/*.py' ':!vision_sidecar/vendor/*'`, false hits removed by reading each line (module names
`test_canonical_index_vision`, codes `resource_unavailable_vision`, variables `refused_vision`, `docling_vision`).

PRODUCTION (`canonical_*.py`): NONE. No `canonical_*.py` builds, parses or compares a vision collection name; they
check only the text name (`canonical_index.py:240`, `canonical_enrich.py:300`, `canonical_vg.py:96`) and hand the
task's `tenant_id`/`kb_id` to vendored code (Q3).

| Site | Class | What it does |
|---|---|---|
| `harness/gen_fork_settings_golden.py:321-323` | harness | `define("vision_index_name", vision_rag, ...)` extracts the vendored function into the golden generator; `:1420-1425` cites it for helper `_apply_vision_store_changes` (vendored REST code, not reached at runtime, Q3) |
| `testdata/fork_settings_golden.json:1850,1855,1994` (+ 13 occurrences in total: 8 per-KB, 5 legacy) | golden | placeholders `ragflow_<tenant>_<kb>_vision`, `ragflow_<tenant>_vision` as recorded by the generator; read by `internal/forksettings/golden_test.go`, `service/dataset/fork_guard_golden_test.go`, `test_fork_settings_golden.py`, `test_canonical_validate.py` |
| `harness/f_h_acceptance.py:212` | harness | builds `"%s_%s_vision" % (text, kb)` |
| `harness/gen_retrieval_goldens.py:304,315,329` | harness | builds per-KB and legacy names; `:354` `"_vision" in name` (kind); `:495` `endswith("_vision")` (text vs vision) |
| `harness/q1_fake_gateway.py:194,202,211,226,252` | harness | builds per-KB and legacy names; `:250` `"_vision" in name`; `:428-430` legacy = exact `ragflow_{TA}_vision`/`{TB}`, else `endswith("_vision")` = per-KB (`collection_kind`) |
| `harness/q1e_driver.py:1393` | harness | builds `"%s_%s_vision" % (TEXT_COLLECTION, kb)`; `:2158,3276,3768` `endswith("_vision")`; `:2345-2348` `S25_PATH` regex `[A-Za-z0-9_-]+_vision/points` (accepts `_gN`); `:3576` legacy exists path |
| `harness/q1e3_mutation_check.py:137` | harness | same `S25_PATH` regex as a mutation string |
| `harness/q1e_data_gates.py:295` | harness | builds `"%s_%s_vision"` |
| `harness/q1e_prodbug.py:41` | harness | text = not `endswith("_vision")` |
| `harness/probe_harness.py:125` `is_vision` | harness, NOT a collection name | `name.endswith("vision")` on a probe case name |
| `harness/oracle_export.py:85-89` | harness, NOT a vision site | text and doc_meta collections only |
| `test_canonical_enrich.py:1209` | test | `VISION_INDEX = vision_rag.vision_index_name("tenant", "kb")` (vendored call, 2 args) |
| `test_canonical_index.py:114` | test | negative case: request `collection="ragflow_tenant_vision"` must be refused |
| `test_canonical_index_vision.py:1542` | test | `index.endswith("_vision")` selects vision inserts |
| `test_canonical_query.py:220,1317` (`PER_DATASET`), `:1318` (`LEGACY`), `:238`, `:1106` | test | literal per-KB/legacy names; `:136,1239` use `fg.collection_kind` (`legacy_vision`) |
| `test_canonical_vg.py:704-705` | test | expects GET exists on `ragflow_{TENANT}_{KB}_vision` then `ragflow_{TENANT}_vision` (the `_load_vision_points` order) |
| `test_prodbug_qdrant_write.py:24` | test | `VISION = "ragflow_tenant1_kb1_vision"` |
| `test_q1e3.py:24,25,391,571,683,693`, `test_q1e3_prodbug.py:30`, `test_q1e_prod.py:1222,1504,1524` | test | literal `ragflow_t_kb_vision` paths/keys; `:571` legacy exists path |
| `test_q1e_servers.py:133` | test | `C = "ragflow_abc123_vision"` |

JSON fixtures with literal vision names. Repo-wide `git grep -lE 'ragflow_[A-Za-z0-9<>]+(_[A-Za-z0-9<>]+)?_vision' --
'*.json'` outside `docs/` finds exactly the 5 files below, including `probe_maps/` and `q1_retrieval_fixtures/`, which
hold none; `docs/` holds 218 audit evidence JSONs, not listed. Counts are from `grep -oE` over `vision_sidecar/testdata`,
`internal/forkquery/testdata`, `internal/ingestion/forkindex/testdata`, `internal/service/dataset/testdata`):
`vision_sidecar/testdata/probe_retrieve_goldens.json` (15), `internal/forkquery/testdata/recorded_requests.json` (135),
`internal/forkquery/testdata/rc247_stages3_requests.json` (30), `internal/ingestion/forkindex/testdata/vision_qdrant_bodies.json`
(11, `ragflow_t_k_vision`), `fork_settings_golden.json` (placeholders, above). None in `enrich_resource_wire.json` (its
`_vision` hits are the codes `resource_rejected_vision`/`resource_unavailable_vision`), `answer_requests.json`,
`vision_collection_info.json`, `fork_settings_update_vision.json`, `q1_retrieval_goldens.json`.

## Q5. Go suffix-only predicates (`name_sites.txt` `HasSuffix(..., "_vision")` rows)

A `_g{N}_vision` name ends in `_vision` and matches `engine/qdrant/connector.go:26` `collectionName`
(`^[A-Za-z0-9_-]+$`), so every row below accepts it exactly as it accepts gen 0. `git grep` for
`TrimSuffix|TrimPrefix|Split|SplitN|Cut|Index|LastIndex` on a collection/name variable in `engine/qdrant`, `forkquery`,
`forkindex`, `forkrun`, `service/dataset` (non-test) finds no name parsing (only `@` model-name splits in
`forkquery/route/models.go:281,399`). No row parses an owner id.

| Row | Enclosing fn | Predicate use | gN | Mis-classification |
|---|---|---|---|---|
| `connector.go:308` | `CreateVisionCollection` | refuse unless vision | accepted | none |
| `connector.go:384,406` | `validatePoint` | vision point shape | accepted | none |
| `connector.go:471` | `buildPoint` | vision vs text body | accepted | none |
| `connector.go:635` | `QueryPoints` | vision flag | accepted | none |
| `connector.go:686` | `queryFilter` | vision filter | accepted | none |
| `docengine.go:107` | `TextCollection` | text = `ragflow_` prefix, not doc_meta, not `_vision` | gN is not text (correct) | none for gN. Pre-existing, independent of gN: a tenant id that itself ends in `_vision` would make its text collection read as vision, since `collectionName` admits `_`; prod ids are 32-hex (INFERRED, not checked against lab rows) |
| `query_advanced.go:22` | `QueryHybrid` | refuse on vision | refused (correct) | none |
| `query_advanced.go:47` | `QueryVisionCascade` | refuse unless vision | accepted | none |
| `storage.go:206` | `RetrieveVisionVectors` | refuse unless vision | accepted | none |
| `storage.go:391` | `DeleteSparseVectorsByDataset` | refuse unless vision and dataset set; filter by `kb_id` payload (`:394`) | accepted | none; its callers pass gen-0 names (Q1h) |
| `storage.go:510` | `validateNamedVectorPatch` | vision flag | accepted | none |
| `vision.go:69` | `InspectVisionCollection` | refuse unless vision | accepted | none |
| `vision.go:193` | `VisionCollectionState` | refuse unless vision | accepted | none |
| `forkquery/labdata/importer.go:1264` | `Importer.verify` | page size 32 for vision | accepted | none |

Exact-match gates that are NOT suffix tests (they refuse a gN name because the expected name is built gen-0):
`forkindex/visiongateway.go:57`, `forkindex/gateway.go:899,901,905` (path group compared with the built names; the
route patterns `gateway.go:649-662` capture `([^/]+)`), `forkquery/gateway.go:142,159` (`collectionPath` captures
`([^/]+)`, then registry lookup), `forkquery/labdata/guard.go:64` (`qdrantRoute` `[A-Za-z0-9_\-]+`, admits gN).
