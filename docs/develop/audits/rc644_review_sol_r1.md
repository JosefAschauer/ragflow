# RC-644 enumeration review, sol r1 (codex gpt-6.2-sol, read-only, 2026-12-11)

Final report only. The full stdout transcript (14,926 lines) was not retained.

## Impact checked

Codegraph CLI was initialized on `spike/go-qdrant-rc1`. I used `callers`, `callees`, and `explore`, then checked interface implementations, assignments, and route registrations in source. This was a read-only review. Runtime tests and census queries were outside the evidence gathered.

| Symbols | Tool and reach found |
|---|---|
| G1 `WriteMergedStructure`, `mergeStructureDataset`, `mergeExistingStructureBuckets`, `datasetLevelStructureID` | `callers`, `explore`. `processBatch` calls the merge under the write lock. `Writer` dispatches to `engineWriter`, which loads, inserts, and deletes superseded rows. `internal/ingestion/knowledge_compile/consumer.go:884,1789`, `internal/ingestion/knowledge_compile/writer.go:713,728,848,856` |
| G2 `DeleteStructureForDocs`, `StripMergedSources`, `artifactRowAfterUpdate` | `callers`, `explore`. `processBatch` calls both writer methods in sequence. The strip already searches, updates, reads back, and deletes matching rows. `consumer.go:765,776`, `writer.go:1327,1381,1412,1434` |
| G3–G4 `DeleteMergedForVariant`, `DeleteMerged`, `RebuildDataset`, `datasetArtifactIDs`, `datasetArtifactClearIDs`, `datasetArtifactRows`, `WalkRows` | `callers`, `callees`, `explore`. Rebuild passes `nil`. The `DeleteMerged` wrapper passes wiki only. The clear and marker-delete paths read IDs through `WalkRows` before deleting. `consumer.go:422`, `writer.go:1149,1724,1750,1885,1910,1966` |
| G5 `GetDatasetStructure`, both `datasetStructureSupported` definitions, `graphRowSearch`, `buildBucket`, `structureSourceOrder`, `keywordSubgraph`, `visitGraphTemplateGroups`, `VisitChunkGroups` | `callers`, `explore`. Four writer guard calls and one service guard call. The dataset route reaches G5. Document graph and claims readers share graph helpers without calling G5. `internal/router/router.go:405,459`, `internal/service/datasetartifact/structure_graph.go:508,602,750,758,958,984,1049`, `internal/service/datasetartifact/service.go:1981` |
| `forkQdrantRouter`, `newQdrantEngine`, `GetType`, `surfaceOfDataset`, `surfaceOfScope`, `admitCreate`, `Search`, `InsertChunks`, `DeleteChunks`, `UpdateChunks`, `GetChunk`, `ChunkStoreExists`, `DropChunkStore` | `callers`, `callees`, `explore`. The constructor assigns the concrete `ChunkStore` and the bounded `DocEngine`, and installs the `AdmitCreate` method value. The router selects the surface at dispatch. `internal/engine/backends_default.go:84`, `internal/engine/fork_qdrant_router.go:48,61,107,164,175,186,197,208,221,240,257` |
| `ChunkStore.Search`, `InsertChunks`, `DeleteChunks`, `planSearch`, `sameLexicalFieldSet`, `lexicalOf`, `denseVectorOf`, `datasetPoint`, `CompilationFilter`, `FilterClauses`, `idMatch`, `StorageID`, `scrollUpTo` | `callers`, `explore`. Search reaches planning and listing. Insert reaches payload and vector encoding. Search and delete share `datasetFilter`. `internal/engine/qdrant/chunkstore_search.go:88,223,246,360`, `internal/engine/qdrant/chunkstore.go:300,356`, `internal/engine/qdrant/chunkstore_update.go:19`, `internal/engine/qdrant/chunkstore_filter.go:23,47,225` |
| `processClaim`, `TryClaim`, `SetError`, `Ack`, `reclaimOne`, `requeueInflight` | `callers`, `explore`. Consumer calls the scheduler through its interface. MySQL `TryClaim` reaches lease recovery after its ready-work check. `consumer.go:205,211,302,312`, `internal/ingestion/knowledge_compile/scheduler.go:492,632,654,712` |

### UNIT 1 / §§1–2 and 4

**VERDICT** FAIL · **Severity** High · **VERIFIED**

**REASON** G1–G5 are the five explicit guard sites. They do not cover every path that touches dataset-structure rows. `StripMergedSources` updates and deletes available structure rows before G2. Full dataset deletion drops the upstream collection. The optional compiled-product reader can read structure rows by source-chunk lineage without G5. The separate dataset `/graph` GET also bypasses G5, but selects the legacy `graph` role. Its companion delete handler is unregistered. The three document routes are document-ID scoped. Their graph GET shares O13.

G2 has no template check and does reach wiki-only batches. The document’s last event must be deletion or disablement, the earlier steps must succeed, and the write lock must still hold the claim token. G4’s claimed rebuild reach is wrong. `RebuildDataset` supplies an empty variant set and reaches G3 only.

**EVIDENCE** `consumer.go:633–659,700–707,743–784,353–359,422`; `writer.go:1334–1338,1381–1393,1412–1418,1897–1935`; `internal/service/dataset/crud.go:677–685`; `internal/agentic_rag/compiled_serve.go:134–172`; `internal/router/router.go:380,405,459–461`; `internal/handler/dataset.go:950–960,1005–1046`; `structure_graph.go:746–760`; `internal/service/datasetartifact/service.go:1680–1699,1967–1982`.

**SCOPE** Correct the guard and reader inventories, the G2 reach condition, and the G4 caller cell.

### UNIT 2 / §3, O1–O15

**VERDICT** FAIL · **Severity** High · **VERIFIED**

**REASON** The source supports the following dispositions. These are static checks of request shape and control flow.

| Cells | Disposition and evidence |
|---|---|
| O1, O4, O6, O10, O12, O14, O15 | The filter-only request shapes are accepted. `CompilationFilter` expands canonical kinds and aliases into nested predicates that Qdrant translates. O14’s endpoint and name lists translate. O15 falls back to paged `Search`. O10 should attribute `:750` to the document route and include the per-template bucket count at `:508`. `internal/engine/types/compilation.go:225–245,303–329`, `internal/engine/qdrant/chunkstore_filter.go:46–69,81–116,196–221`, `structure_graph.go:508,750,969,978,1378–1382,1427–1430,1464–1467`, `internal/engine/group.go:33–64` |
| O2 | Accepted for the reported row shapes when the collection and dense dimensions are compatible. The store rejects mixed dense dimensions in one batch and rejects a dense-vector-free batch whenever the collection is missing. Prior writes are irrelevant to that existence check. Markers carry `available_int=0`, which also qualifies §4’s row-equivalence claim. `writer.go:801–834,839–852`, `internal/engine/qdrant/chunkstore.go:315–329,360–385` |
| O3, O5, O7, O8, O9 | The delete predicates translate. O7’s selector support does not prove end-to-end marker cleanup. On the normal retraction path, `StripMergedSources` can delete the last entity or relation first. G2 then has no ghost row from which to populate `affectedKinds` and returns before marker cleanup. `internal/engine/qdrant/chunkstore_filter.go:46–79,103–118,225–248`, `writer.go:1084–1124,1369–1376,1412–1418,1911–1925,1959–1967` |
| O11 | The plan drops `Asc("id")`. Qdrant counts and uses the unordered listing branch, which scrolls in point-ID order up to the requested limit. The bucket still requests the whole result and sorts its logical IDs in the service. The source-order lookup builds an ID-keyed map. `internal/engine/qdrant/chunkstore_search.go:76–82,334–369`, `internal/engine/qdrant/chunkstore_update.go:282–305`, `structure_graph.go:508–526,602–611` |
| O13 | Refusal confirmed once fallback is reached. The two-field request fails `sameLexicalFieldSet` before querying Qdrant. The empty field list is also accepted by that function. The dataset route can return before fallback when no template IDs are discovered. `structure_graph.go:997–1000,1309–1320`, `internal/engine/qdrant/chunkstore_search.go:87–105`, `internal/engine/qdrant/chunkstore_lexical.go:154–162` |

The table omits the pre-delete reads for O7 and O9 and the separate navigation and dataset-scope scans for O8. These use `WalkRows` and supply IDs for history. A read failure can leave a partial ID set while deletion proceeds. The upstream router uses the offset fallback for these reads. The unguarded strip’s search, update, readback, and delete also belong in the retraction inventory.

**EVIDENCE** `writer.go:1142–1153,1327–1344,1381–1418,1430–1437,1724–1794,1910,1966`; `internal/engine/walk.go:51–61,70–99`; router method set in `internal/engine/fork_qdrant_router.go`.

**SCOPE** Correct the operation verdicts and add the omitted reads, retraction operations, and marker-cleanup prerequisite.

### UNIT 3 / §2, `RebuildDataset`

**VERDICT** PASS · **Severity** Low · **VERIFIED**

**REASON** The checked tree has no non-test call, interface declaration naming the method, or method-value assignment. `Consumer` is constructed in the ingestor and used there through `Run`. `Writer.DeleteMergedForVariant` is an outgoing dependency of rebuild.

**EVIDENCE** `codegraph callers RebuildDataset` returned zero. The Go identifier check found the declaration and comments. `consumer.go:382,422`; `internal/ingestion/service/ingestion_service.go:152,547,569–584`.

**SCOPE** Keep the no-caller conclusion. Correct the variant reach in G4 as described in Unit 1.

### UNIT 4 / §5, batch failure

**VERDICT** FAIL · **Severity** Medium · **VERIFIED**

**REASON** An ordinary G1 or G2 error returns before Ack and attempts the diagnostic and FAILED-log writes. Those writes are best effort. There is no retry cap on this path. Expiry makes inflight entries eligible for reclaim. `TryClaim` prefers ready backlog, and reclaim appends expired entries after existing backlog before selecting a fresh claim. The text overstates both the timing and the guarantee that the same batch retries indefinitely. The stated G1/G2 ordering relative to the wiki write is correct.

**EVIDENCE** `consumer.go:287–312,776–784,884–891,1167–1169`; `scheduler.go:204–225,352–381,492–505,632–663,691–730`.

**SCOPE** Describe eligibility after expiry, best-effort recording, and uncapped recovery of entries.

### UNIT 5 / §§0, 5–7, costing and pins

**VERDICT** FAIL · **Severity** High · **VERIFIED**

**REASON** The tables do not support equal cost. Option (a) leaves O13 design work, the omitted scans, and production parity unresolved. Changing the field list alone leaves the query parser in play. A fallback query containing bare uppercase `AND` or `NOT` still errors. The production source tokenizes the query and its Qdrant connector scores the requested fields by weighted substring hits and a phrase bonus. A fixed sparse-vector query therefore has an unproven match set as well as a different weighting. Also, admitting `qdrant` in both global guards admits fork-profile requests to the guarded operations. G1’s existing-row search precedes insert and the bounded engine refuses that filter shape.

Option (b)’s binding inventory omits dataset create. The upstream create and update paths both build component-scoped configuration from the pipeline DSL, including defaults. The audit’s reported zero-key census gives no query evidence that it covered those nested settings or selected pipeline versions. The claim that (b) **must** skip the G2 scan is unsupported. G2 is independent of structure binding, and its upstream filter translates. The register calls for rechecking RC-645 on RC-644’s trigger or a timeline binding. It does not identify enabling the engine guard as a trigger by itself.

The pins are grouped scenarios without one independently identifiable assertion or mutant per operation. R1 groups O1–O3, R3 groups O4–O7, R4 groups O8–O9, and R5 groups O10–O12 and O14–O15. Missing cells include disabled-document retraction, the normal strip-then-marker-cleanup path, the pre-delete history reads, and dataset create for (b). R2 needs a defined fallback input and asserted result to establish what “answers” covers.

**EVIDENCE** `structure_graph.go:1239,1309–1320`; `internal/engine/qdrant/chunkstore_search.go:87–107`; `internal/engine/qdrant/chunkstore_query.go:84–103`; `/home/jo/rf/ragflow_p1/api/apps/services/structure_graph_common.py:434–444`; `/home/jo/rf/ragflow_p1/rag/utils/qdrant_conn.py:428–444,1771–1789`; `writer.go:713,848,882–898`; `internal/engine/qdrant/docengine.go:353–375`; `internal/router/router.go:379,418`; `internal/service/dataset/crud.go:268,330–342`; `internal/service/dataset/update.go:389–414,496–507`; `internal/ingestion/pipeline/pipeline_params.go:342–364`; `docs/develop/audits/rc644_enumeration_20261211.md:8–18,147–171`; `docs/develop/production_bug_register.md:11620–11621`.

**SCOPE** Revise the binding and census evidence, cost both options against the completed operation inventory, and give each required cell its own assertion and mutant. RC-644 remains class C pending an operator work order.

**Overall verdict — REVISE**
