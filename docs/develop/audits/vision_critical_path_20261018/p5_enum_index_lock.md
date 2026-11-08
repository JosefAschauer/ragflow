# Enumeration: tenant index lock `forkindex_<collection>` (read-only, 2026-11-08)

Scope: ragflow_go worktree /home/jo/rf/ragflow_go. No code proposed. Method: codegraph callers/node/explore
for symbols; ripgrep by method name for non-test call sites (DocEngine is an interface, so codegraph
misses interface dispatch; the name sweep covers it); Serena is not among the tools available to this run,
so closure and method-value sites were found by grep for `CollectionLock`, `VisionLock`, `IndexLockKey`,
`forkindex_`, `NewLock(`, `HoldLease`, `hold(`. Lines are read from disk.

Lock identities in use (all Kvrocks DistributedLock):

| Key | Holder(s) | Where |
|---|---|---|
| `forkindex_ragflow_<tenant>` (IndexLockKey) | ProcessSidecar.Index; enrichment; visual-graph build (lazy); dataset settings route (try-acquire); tools/golabforkindex coordinator | sidecar.go:205; enrich.go:278; visualgraph.go:171 and :330; fork_vision_settings.go:73,251; tools/golabforkindex/main.go:187 |
| `fork_vision_runtime` (VisionRuntimeLease) | ProcessSidecar.Index, vision ranges only | sidecar.go:76, 175 |
| `forkrun_<doc>` (run lease, L24) | run, purge, guard | lease.go:38, 48 |
| `forkvg_<kb>`, `forkvg_fence_<kb>`, `forkvg_detach_<kb>` | visual-graph build, VG fence, detach mutex | vg_lease.go:61, 82, 92 |

## 1. What the tenant lock protects inside Index (sidecar.go:162-294)

Lock taken: sidecar.go:205 (`hold(runCtx, p.CollectionLock(attempt.Collection), ...)`), released by
`defer release()` at :209. Wiring of the closure: fork_document.go:98-101 (`IndexLockKey(collection)`,
TTL 5 min, wait `forkrun.IndexBudget`). Everything below runs while `held` is live, unless marked "before".

| Operation done under the lock | Where | Scope |
|---|---|---|
| Settings-generation fence `checkSettingsGeneration` (reads dataset generation) | sidecar.go:212; def :295-307 | collection-wide (settings of the tenant's vision collection) |
| `newGateway` builds the gateway (rows, objects, vision settings, chat cache) | sidecar.go:216; def :346-393 | per-document (its rows/objects) |
| Vision settings gate `visionSettingsGate`, called by gateway before every vision create/upsert | sidecar.go:387-410 (closure), :450 `collectionExists`; invoked from gateway route check `visionSettings: true` (gateway.go:571-580, :578-579) | collection-wide (create/record) and per-doc (upsert) |
| Gateway HTTP listener serving the sidecar's Qdrant traffic | sidecar.go:220-229 | both |
| Qdrant `PUT /collections/<name>` create (text and vision) and `PATCH` sparse patch | gateway.go:571-573 (routes); checkCreate, checkSparsePatch | collection-wide (schema) |
| Qdrant `PUT /collections/<name>/index` (payload index), `PUT .../vectors/<name>` | gateway.go:575-577 | collection-wide (schema) |
| Qdrant `PUT /collections/<name>/points` (upsert, text and vision) and `POST .../points/payload`, `.../payload/delete` (enrichment only) | gateway.go:578-579, 591-594 | per-document (point ids of one doc) |
| Qdrant `POST .../points/delete` (rollback of own journal) | gateway.go:583-584 | per-document |
| Qdrant read routes `count`, `scroll`, `exists`, `GET /collections/<name>` | gateway.go:569-570, 581-582 | read |
| Migration state `/state/<name>` GET/POST/PUT/DELETE (system_settings row; phase of the text lexical migration) | state.go:41-80 (serveState), state.go:319-321 (forward) | collection-wide (schema state) |
| Task checkpoint `/task/chunk_ids` (SetChunkIDs) | gateway.go:400; state.go:124-166 | per-document (one task) |
| MinIO object put (`/objects/put`, vision JPEG) | visiongateway.go:486 (serveObjectPut); journal and inventory before put | per-document |
| MinIO object get `/objects/get` (read-only) | visiongateway.go:455 | per-document read |
| MinIO object delete `/objects/delete` (own attempt objects only) | state.go:184-200; RemoveObj from fork_document.go:94-96 | per-document |
| Document status read `/document/status` | state.go:213 | per-document read |
| LLM cache get/set `/llm_cache` | llmcache.go:141 | per-document (shared cache keyed by model) |
| `gateway.Stop` drains in-flight mutations, then Compensate deletes journalled points in both collections and restores checkpoint, and deletes put objects | sidecar.go:235-238 (Stop, Shutdown), :287 (Compensate); forkindex/state.go:248-260 (Compensate) | per-document (own journal) |
| Sidecar call `visioncanonical.CallIndex` (Python child, renders vision, calls gateway) | sidecar.go:232 | both |
| `checkTOCResult`, cache-refusal and backend-failure logging | sidecar.go:244-270 | per-document |
| Lease-lost check `LeaseLost(held, callErr)` skips compensation | sidecar.go:280-285 | — |

Notes:
- Qdrant collection-wide schema steps (create, index, sparse patch, vectors, migration state) and
  per-document point writes are all admitted by the same gateway, so the tenant lock is the only thing
  serialising them across documents. Nothing in the gateway itself takes a lock.
- Two steps run before the tenant lock, under the vision lease only: `checkSettingsGeneration` (sidecar.go:189)
  and `earlySettingsCheck` (sidecar.go:192; def :431-456, which reads Qdrant `exists` and the recorded settings).
  A vision range therefore reads Qdrant before it takes the tenant lock.
- The TOC step and the checkpoint are inside the lock (no separate lock).
- The 2026-10-07 plan (`gate_v_plan_v3.md:107-111`) says the tenant lock "spans the index call"; the code agrees.

## 2. Every other holder of IndexLockKey or forkindex_<collection>

| Holder | Takes it how, and for how long | What it assumes the lock excludes | Where |
|---|---|---|---|
| Index (ProcessSidecar) | `hold` per index call, after the vision lease for vision ranges | Other index calls of the same tenant, enrichment, VG build, settings change | sidecar.go:205-209 |
| Enrichment run (`ProcessSidecar.Enrich`) | `hold` for the whole enrich call, after reading the vision settings and before the gateway | Index calls and settings change of the tenant; same-collection text writes | enrich.go:278-283 (checkSettingsGeneration), :278 hold, :285-287 gateway |
| Visual-graph build (`vgLease`) | `lock: CollectionLock(collection)`, acquired lazily by the gateway's `acquire` route (`waitCtx` up to IndexBudget) and released by `release`; no vision lease | Index calls and settings change; the VG wipe and rows of the dataset | visualgraph.go:167-171; acquire :330-350; gateway route `/vg-lease/` forkindex/visualgraph.go:419-455 |
| Dataset settings route (`updateForkDatasetVision`) | `HoldLease` try-acquire with `SettingsLockWait` (5 s), refuses with `refusalVisionBusy` if busy | No index call, enrichment or VG build of the tenant is mid-write while the vision collection is dropped, quantization changed, or the sparse vectors removed, and the generation is current | fork_vision_settings.go:68-74 (key, wait), :251 (acquire), :272-276 (plan and run steps under `held`), :420 (runForkVisionSteps) |
| Settings route, active-run refusal | Not a lock: `refuseActiveForkRuns` counts active ingestion tasks by dataset before the lock and again under it | No run in flight on the dataset | fork_vision_settings.go:229-241, :256, :263 |
| tools/golabforkindex coordinator (lab tool, not the ingestor) | Own Kvrocks client, `NewLock("forkindex_"+collection, ..., 5 min)`, renewed each minute, held for the whole gateway run; fails if held | Same as Index: one attempt per collection | tools/golabforkindex/main.go:165-216 (lockCollection :176-216, key :187, TTL :161-163, renew :198-212) |

Holders that do NOT take the tenant lock (listed because they write the same collection):
- Purge, L23 (`EnginePurger.PurgeDocument`, purge.go:72) and guard, L24 (`forkrun_<doc>` only).
- Dataset delete, user delete, connector delete, document delete: forkrun.Guard (run leases) and their own writes.
- Dataset delete does not take the tenant lock at all (crud.go:585, 591, 695, 1000-1003).
- Upstream chunk edit, pagerank, wiki, memory, dataset-nav writes (see section 3).

## 3. Writers to the same Qdrant collections outside the tenant lock

Method: `rg` for each Qdrant engine write method (names listed in the table) over non-test code
outside internal/engine/qdrant, plus codegraph callers for the engine's write methods. A missed site
would be an interface call under a name not in the list; the list covers every `DocEngine` mutator
(engine.go and docengine.go) and every `qdrant.Client` mutator.

Text collection `ragflow_<tenant>` (indexName = `TenantCollection`, sidecar.go:106; the upstream
engine uses the same index name for dataset chunks, INFERRED from the comment at sidecar.go:104-105).

| Writer (file:line) | Operation | Lock held | Guard that applies |
|---|---|---|---|
| forkrun/purge.go:118 | `DeleteChunks(doc_id)` text | none | run lease L24 (`forkrun_<doc>`); TextWriteFence (docengine.go:59-63) |
| forkrun/purge.go:123 | `DeleteVisionDocumentPoints` (vision) | none | L24 |
| forkrun/purge.go:137 | `DeleteMetadata` (metadata collection) | none | L24 |
| forkrun/purge.go:280 | `SetVisionDocAvailability` (vision payload toggle) | none | L24 (document_dataset_update.go:145, :216 and document_parse.go:1019 also call it) |
| forkrun/purge.go:295 | `DropDatasetVision` (vision collection drop) | none | L24 per document; dataset delete path |
| service/dataset/crud.go:585 | `DropDatasetVision` on dataset delete | none | Guard (crud.go:525-530) |
| service/dataset/crud.go:591, 695 | `WipeVisualGraph` (text collection) | none | VG lease `forkvg_<kb>` |
| service/dataset/crud.go:1000-1003 | `DeleteChunks`, `DeleteMetadata` by doc_ids | none | Guard earlier in the function? INFERRED only; not traced |
| service/dataset/fork_vision_settings.go:42-44, 423, 428, 434 | `DeleteSparseVectorsByDataset`, `DropVisionCollection`, `SetVisionQuantization` | the tenant lock (settings route) | settings route (lock is its own) |
| service/dataset/update.go:588, 590 | `UpdateChunks` pagerank over dataset | none in function body | none seen (no fork guard in 560-592) |
| service/chunk/chunk.go:1105 | `UpdateChunks` (chunk edits, batch) | none | none seen in UpdateChunk body (1120-1283); forkGuard at chunk.go:208-211 is retrieval only |
| service/chunk/chunk.go:1283 | `UpdateChunks` (single chunk edit) | none | same as above |
| service/chunk/chunk.go:1353 | `DeleteChunks` (chunk delete) | none | not traced |
| service/chat_session.go:989 | `UpdateChunks` (chunk weight) | none | not traced |
| service/document/document_crud.go:489, 494 | `DeleteChunks(doc_id)` (delete path) | none | Guard at :290-295, :355-360 (GuardForkDocuments) |
| service/document/document_dataset_update.go:145, 216, 960 | `SetVisionDocAvailability`, `UpdateChunks` (availability) | none | :252 `dao.NewForkGuard(ErrForkDocumentPatch)` for the patch path; :960 guard not traced |
| service/document/document_parse.go:1019 | `SetVisionDocAvailability` | none | not traced |
| service/document/wiki_refresh.go:51, 186, 205 | `UpdateChunks`, `DeleteChunks` (wiki) | none | not traced |
| service/document/document_metadata.go:68, 100, 137 | `UpdateMetadata`, `DeleteMetadataKeys`, `DeleteMetadata` | document metadata lock (`documentMetadataLockKey`, metadata_lock.go:56), not forkindex | document lock only |
| service/connector.go:1315 | `DeleteChunks(doc_id)` | none | Guard at :1295-1320 |
| service/nlp/datasetnav.go:805, 1059, 1250, 1275, 1448, 1594, 1641, 1747 | `UpdateChunks`, `DeleteChunks` (navigation/cluster tree) | none | not traced |
| service/tenant.go:255 | `DropChunkStore(ragflow_<tenant>, kb)` | none | not traced |
| service/memory.go:988, 1032, 1187 | `DropChunkStore`, `UpdateChunks` (memory index, a different index name) | none | n/a (memory index) |
| service/skill_* (skill_indexer.go, skill_space.go) | `DropChunkStore` (skill index) | none | n/a (skill index) |
| service/dataset_artifact_service.go:406, 968, 1093 | `UpdateChunks`, `DeleteChunks` (wiki index `wikiIndexName`) | none | n/a (wiki index; verify name) |
| handler/dataset.go:1012 | `DeleteChunks` (handler path) | none | not traced |
| admin/user_delete.go:399, 415 (`DropDatasetVision`), 426, 450, 462, 521, 527 (`DeleteChunks`, `DeleteMetadata`, `DropChunkStore`) | user delete | none | forkGuard `HoldGuard` at :475-513 (run leases) |
| ingestion/task/pipeline_executor.go:134, 143, 177, 626 | `InsertChunks`, `DeleteChunks` (upstream pipeline) | none | Qdrant `InsertChunks` is unsupported (docengine.go:85-86); DeleteChunks live |
| ingestion/task/knowledge_compiler_wiring.go:373, 395 | `DeleteChunks` (wiki/compile) | none | not traced |
| ingestion/knowledge_compile/writer.go:167, 643, 896, 920, 1068, 1146, 1159, 1508-1585 | `DeleteChunks`, `UpdateChunks` (compile) | none | not traced |
| ingestion/knowledge_compile/wiki_contribution.go:140, 148 | `DeleteChunks` | none | not traced |
| ingestion/forkrun/visualgraph.go:256 | `WipeVisualGraph` (VG failure wipe) | VG lease (forkindex tenant lock via vgLease) | under the tenant lock while held |
| ingestion/service/fork_visual_graph.go:512 | `WipeVisualGraph` | VG lease | VG |
| service/dataset/crud.go:703 (inside WipeVisualGraph caller) | `WipeVisualGraph` | none listed | not traced |
| service/metadata.go:82; tenant.go:166, 177 | `CreateMetadataStore`, `DropMetadataStore` (metadata collection) | none | not traced |
| forkquery/labdata/textvectors.go:471 (DeleteTextSimilarityVectors) | lab data tool, writes text vectors | none | not traced; check if runtime |
| syncer/connector/rest_api.go (listed by name sweep, no write method hit) | n/a | | |

Vision collection `ragflow_<tenant>_<kb>_vision` writers outside the tenant lock: the purge and
settings rows above, plus `qdrant.Client` writers in internal/engine/qdrant/vision.go:14-29
(`CreateVisionCollection`, `UpsertPoint(s)`, `DropVisionCollection`, `SetVisionQuantization`,
`DeletePoints`, `DeleteMatchingPoints`, `UpdateNamedVectors`, `DeleteSparseVectorsByDataset`,
`SetPayloadFields`, `DeletePayloadFields`). Callers of those in non-test code: forkrun/purge.go:25-27,
service/dataset/fork_vision_settings.go:42-44 (under the settings lock), and the forkindex gateway.

Qdrant DocEngine text writes are fenced, not locked: `TextWriteFence` (forkindex/fence.go:19-40) reads the
migration state row and refuses unless its phase is `complete` (docengine.go:41-63; wiring global.go:80-84).
The fence is a read before the write, not a lock, so it does not exclude a concurrent index call.

## 4. Rebase-invariant text that fixes the current scope

File: docs/develop/go_lab_rebase_prompt.md. Note: "L24, L25, L26" read as invariant headings. Lines
24-26 of the file are the vendored-sidecar exception (not lock text).

Binding sentences:
- L22 (heading :1104, "The ingestor runs the sidecar as a local child process (operator, 2026-10-04)"), line 1110-1111:
  "Index mode serves a `forkindex.Gateway` on a loopback port for the call, under the per-collection
  Kvrocks lease. Contention waits up to a whole index call; D5 narrows the lease to schema steps."
  This is the only "D5 narrows" sentence in the file (grep for "D5 narrow", "schema step": only line 1111).
- L23 (:1149): no lock sentence. Its purge steps run without the tenant lock (L24 governs).
- L24 (heading :1182, "Gate D5, 2026-10-05"): lease is `forkrun_<doc>` (line 1184). Line 1201-1203:
  "After a lost lease, `ProcessSidecar.Index` stops the gateway but does not compensate". Line 1205:
  "Other datasets run unleased, as before." No mention of the tenant lock.
  Line 1253: "The dataset's visual-graph build holds its own lease `forkvg_<kb>`, not the documents' run leases (L40)."
- L25 (:1319-1356): no lock or lease sentence (grep for lock/lease/forkindex in the span: no hits).
- L26 (heading :1416, "Gate V slice 2/4a, 2026-10-07"):
  - line 1455-1457: "A range with vision holds the lab-wide Kvrocks lease `fork_vision_runtime` (`VisionRuntimeLease`)
    for its whole index call; the lab shares production's Jina runtime with at most one vision range in flight."
  - line 1457-1459: "Order inside `ProcessSidecar.Index`, one cancel context: run lease (L24, taken by the caller),
    `fork_vision_runtime`, tenant lock `forkindex_<collection>`; released in reverse."
  - line 1459-1460: "The wait is bounded by `VisionWait` = `IndexBudget` (one holder keeps the lease for at most its index call)".
  - lines 1449-1452 (Gate F-f paragraph): the settings generation is compared "right after it took the tenant lock and before the gateway exists".
  - no sentence in L26 narrows the tenant lock. "D5 narrows" is not repeated.
- Line 707 (L22 coordinator text, "Coordinator (tools/golabforkindex)"): "It holds a per-collection Kvrocks lock
  (`forkindex_<collection>`, renewed) for the whole attempt."
- Line 931: "lock (Kvrocks `forkindex_ragflow_<tenant_id>`, L26) around its whole transaction" (in the settings section).

Dated decisions:
- 2026-10-07 vision lease (operator, quoted in code): sidecar.go:71-75 (comment on `VisionRuntimeLease` in the source):
  "at most one vision range in flight, because the lab shares production's jina-hf-runtime. A range with vision holds
  it for its whole index call; the order is run lease (L24), then this lease, then the tenant lock forkindex_<collection>
  (rebase invariant L26)."
- docs/develop/audits/go_vision_points_20261007/gate_v_plan_v3.md:109-111: "held by a range only while its vision step runs
  (acquired by Go before the index call when the range has vision, renewed, released after); a second range waits (R2-4).
  Pinned with two tenants." Contradicts L26 and the code on the hold extent (plan says "only while its vision step runs";
  code and L26 say "whole index call"). Code follows L26.
- docs/develop/audits/go_vision_points_20261007/review_gate_v_plan_v1.md:125 (R2-4): "Not yet stated: lock order, how long
  the lease is held, the wait bound and failure semantics ...". Later L26 states them.
- docs/develop/go_migration_execution.md:1274: "one vision range at a time (lab-wide `fork_vision_runtime` lease)".

Status of "D5 narrows the lease to schema steps": no code, test or later invariant implements it. The code comment at
fork_document.go:99-100 repeats it ("the lock covers the call; D5 narrows it to schema steps"). sidecar.go:138-139
says the lock "serializes the fork's collection create and readiness steps" while the code holds it for the whole call.
Both comments are stale against the code and the L26 text.

## 5. Existing tests that pin the lock order or scope

| Test | File:line | What it pins |
|---|---|---|
| TestIndexLockKeyIsTheTenantCollectionLock | internal/ingestion/forkrun/settings_fence_test.go:18-22 | key string `forkindex_ragflow_t1` |
| TestIndexFencesASettingsChange | settings_fence_test.go:30-67 | generation read after the tenant lock (heldAtRead, :52); events `acquire`/`release forkindex_ragflow_t1` (:64) |
| TestIndexFencesAStaleVisionRange | settings_fence_test.go:98 | stale vision range fenced |
| TestVisionLeaseOrderIsRunVisionTenant | internal/ingestion/forkrun/vision_test.go:633-657 | order `acquire fork_vision_runtime`, `acquire forkindex_ragflow_t1`, releases in reverse (:641); text-only takes the tenant lock alone (:653) |
| TestLostVisionLeaseStopsTheRange | vision_test.go:660 | lost vision lease stops the range |
| TestVisionRuntimeExcludesTwoTenants | vision_test.go:703-755 | second tenant returns ErrVisionRuntimeBusy (:721), takes no tenant lock (:727-733), Qdrant untouched (:735); reacquires after release (:741-752) |
| TestIndexRefusesWhatItCannotRunSafely | vision_test.go:756 | vision range without lease refused before any lock |
| TestIndexSkipsCompensationAfterALostLease | internal/ingestion/forkrun/sidecar_test.go:157 | no compensation after lost lease |
| TestIndexCompensatesACancelledAttempt | sidecar_test.go:171 | cancel compensates |
| TestIndexNamesTheGatewayRefusal | sidecar_test.go:211 | named refusal |
| TestIndexRefusesChangedVisionSettingsBeforeAnyCall | sidecar_test.go:272 | settings fence before the call |
| TestEarlySettingsCheckLeavesUnclearStatesToTheGateway | sidecar_test.go:322 | early check |
| TestIndexReturnsTheGatewayCacheRefusals | sidecar_test.go:542 | cache refusals |
| TestIndexChecksTheResultsTOCAgainstTheAdmittedPoint | sidecar_test.go:639 | TOC check |
| Lock-event fixtures using `forkindex_ragflow_t1` | sidecar_test.go:226, 256-257, 304, 346 | tenant lock taken by index calls (`reg.lock("forkindex_"+collection)`) |
| flakyLock fixtures | sidecar_test.go:554, 673 | lock failure paths |
| visualgraph lock fixture | internal/ingestion/forkrun/visualgraph_test.go:450-456 | VG uses CollectionLock and VisionLock stubs |
| VG no-vision-lease pin | visualgraph_test.go:565 | VG takes no vision lease (V10) |
| enrich lock fixture | internal/ingestion/forkrun/enrich_test.go:416 | enrich uses CollectionLock |
| failure_message_test | internal/ingestion/forkrun/failure_message_test.go:155-173 | compensation after message failure |
| Manual replay | internal/ingestion/forkrun/vision_replay_manual_test.go:391-394 | real Kvrocks lock (manual tier) |
| Settings route tests | internal/service/dataset/fork_vision_settings_test.go:147-150; fork_vision_settings_integration_test.go:80-86 | forkSettingsLock stubbed |
| Concurrency pin for the lock itself | none found | no test asserts two index calls of the same collection serialise (other than the lock-event tests above) |

Searched: `rg -l "forkindex_|IndexLockKey|CollectionLock|VisionLock|fork_vision_runtime|VisionRuntimeLease|forkSettingsLock" --glob '*_test.go'`.
Hits in internal/ingestion/forkrun, internal/service/dataset only. No hit in internal/ingestion/forkindex tests,
internal/ingestion/service tests, or tools tests. Tests named by "forkindex" are under forkrun (the package
that owns the lock), not under the forkindex directory.

## Gaps and things a reviewer should check first

- No test asserts that two different documents' index calls on the same collection are serialised by the tenant
  lock end-to-end; the pins above are lock-event sequences on fakes.
- The VG build and enrich acquire the same key with different holds (VG lazy per mutation window; enrich whole call).
- Purge (L23) and dataset/user delete do not take the tenant lock; the L24 run lease and the Guard are what separates them
  from an index call of a different document. Several upstream text writers in section 3 show no guard in their body.
- The `forkindex_` key is also taken by the lab coordinator (tools/golabforkindex) with a separate Kvrocks client.
