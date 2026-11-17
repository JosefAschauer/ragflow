# Unit 7 code review r1 (astra)

Reviewer: codex gpt-6-astra (profile: default). The raw Codex report was checked by the invoking Claude reviewer:
every cited file:line was opened and confirmed (Step 4). Two Low observations were added by the verifier and are
marked as such.

Scope: `git diff spike/go-qdrant-rc1...lab/u7-create-forms -- internal/ cmd/ web/src` (worktree
/home/jo/rf/ragflow_go-u7, HEAD f41898b0d; 9978-line patch). No builds or tests were run. Codex left the tree
unchanged (`git status --short` shows only the untracked `.codegraph/` and `.serena/` directories).

## Impact checked

CodeGraph was initialized in the worktree. Codex used `impact`, `callers`, `callees`, `explore` and `node`.
Serena `find_referencing_symbols` (Go only) added the callback and interface readers CodeGraph missed. TypeScript
was checked with CodeGraph and by reading the source.

| Symbols | Tool | Callers, writers and readers reached |
|---|---|---|
| `InitDocEngine`, `newQdrantEngine`, `newForkQdrantRouter` | CodeGraph | server main → init → router → bounded `DocEngine` + `ChunkStore` |
| `surfaceOf`, `surfaceOfDataset`, `surfaceOfScope`, `forkOnly`, `database`, `searchesDatasetIndex` | CodeGraph | the 6 single-dataset chunk methods, `Search`, `GetChunk`, the 3 fork-only optional interfaces, `RefuseDatasetFeature` |
| `admitCreate`, `ChunkStore.AdmitCreate`, `admit`, `ensureStore` | CodeGraph + Serena | one production assignment (`newQdrantEngine`); reached from `CreateChunkStore` and `InsertChunks` (create or recreate). The knowledgebase-row read takes no lifecycle lock |
| `CreateChunkStore`, `InsertChunks` | CodeGraph + Serena | tenant `CreateChunkStore`; ingestion insert and final insert; `AddChunk`; compiler `WriteMerged`, `WriteMergedStructure`, `insertWikiGraphChunks`, wiki map and contribution writers, `replaceDirtyWikiProducts`; navigation `UpsertDoc`, `maybeSplitCluster`; memory and skill callers (still routed to bounded) |
| `UpdateChunks` | CodeGraph + Serena | `SwitchChunks`, `UpdateChunk`, `applyDocumentRename`, `updateDatasetPagerankChunks`, `updateChunkWeight`, `updateDocumentChunkAvailability`, `UpdateWikiPage`, `StripMergedSources`, the navigation cluster writers, memory |
| `DeleteChunks`, `DropChunkStore`, `ChunkStoreExists` | CodeGraph + Serena | document, dataset and user delete; connector cleanup; chunk removal; graph and artifact delete; compiler and navigation cleanup; pipeline compensation; fork purge; rename probe; tenant, memory and skill cleanup |
| `Search`, `GetChunk`, `KNNScores` | CodeGraph + Serena | all 60 production `Search` callers, 25 request builders and 11 compiler and vector readers; `KNNScores` → `scoreSearchResult` |
| `DocumentChunksIndexed`, `ScrollAvailableIDs`, `DetachDocumentOwner` | CodeGraph | rename probe, fork embedding sampler, fork purge `detachUnderMutex` (each now behind `forkOnly`) |
| `WipeVisualGraph`, `VisionStore` | CodeGraph | dataset delete and post-delete wipe, ingestion `wipeIfGone`, `forkrun.VisualGraph`, vision purge and settings |
| `GetFields`, `scoreSearchResult`, `selectsVectorColumn` | CodeGraph | retrieval shaping and rerank. Infinity and SereneDB `KNNScores` never return an error, so the new hard failure cannot fire on them (verifier) |
| `RefuseDatasetFeature` and its 10 gate entries | CodeGraph + Serena | chat graph and SQL, deep researcher, Dify retrieval, wiki service and tool, graph explore, wiki-graph keyword search, navigation keyword search (`ListClusters`, `ListChildren`) |
| `ensureInfinityChunkStore`, `fetchScoped` | CodeGraph + Serena | wiki map writers; agentic list and deep-read paging |
| `createDatasetKind`, `CreateDataset`, `forkDatasetOf`, `ForkDataset` (×2), `UpdateDataset`, `CheckEmbedding`, `uploadNameRefusal`, `UpdateDatasetDocument`, `validateDocumentName`, `checkRename` | CodeGraph + Serena | routes → discriminator or profile read → chosen service; raw-body forwarding; all three upload paths |
| `CreateForkDataset`, `deleteDataset`, `deleteExternalData`, `dropUserChunkStore` | CodeGraph + source | knowledgebase and profile rows created in one transaction; dataset cleanup; user cleanup for owned and other tenants |
| Web: `DatasetKindCreatingDialog`, `ForkDatasetCreatingForm`, `useSaveDatasetOfKind`, `createDatasetOfKind`, `useUpdateForkKnowledge`, `useUpdateKnowledge`, `useRenameDataset` | CodeGraph + source | datasets page → form → `?dataset_kind` query; rename chooses the hook by `fork_profile` |
| ChunkStore internals (plan, search, update, filter, lexical, query parser) | CodeGraph (per file) | search admission, projection, totals, paging, scores, filtered mutation, lexical writers |

## Findings

| # | Sev | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | internal/engine/qdrant/chunkstore_update.go:198-229 | A lexical or dense `UpdateChunks` reads the payloads, merges them and writes them back with `overwrite_payload`. A concurrent write to another field between the read and the write is lost | write only the changed keys with `set_payload` (the `u.set` keys, the edited array fields, `lex_terms` and the lex-spec key) and delete `removeField` separately, instead of overwriting the whole payload | VERIFIED |
| 2 | Medium | internal/service/dataset/crud.go:595-599 vs :638; internal/engine/qdrant/chunkstore.go:155-163 | The upstream dataset delete drops the collection before the SQL transaction removes the knowledgebase row. In that window `AdmitCreate` still finds the row, so a write in flight can recreate and fill the collection | drop again after the transaction commits (log a failure), or drop only after the commit. Correct design §3.2's residual: the window lasts until the commit and can leave points, not only an empty collection | VERIFIED |
| 3 | Low | internal/admin/user_delete.go:465-480 | For a dataset the user created in another tenant, user delete only runs `DeleteChunks`, then removes the rows. On qdrant the dataset's `chunks_…` collection is left behind, empty | for an upstream dataset on qdrant, call `DropChunkStore` per dataset (as `dropUserChunkStore` does) before the profile rows go | VERIFIED |
| 4 | Medium | internal/engine/qdrant/chunkstore_search.go:125-131; internal/ingestion/knowledge_compile/reader.go:147 | `planSearch` matches only exact `q_<n>_vec` names. The compiler's `q_*_vec` falls through as a payload field, so no vector is returned and no refusal is raised. Per reader.go:136-140, merged wiki rows then carry no embedding and KNN dedup can never match (duplicates accumulate) | in `planSearch`, resolve `q_*_vec` to the collection's dense vector (as Infinity's `expandSelectWildcards` does), or refuse the wildcard by name. Add a pin | VERIFIED |
| 5 | Low (verifier) | internal/engine/qdrant/docengine.go:1092-1098 | `GetFields` on the bounded engine now renders a nested map as JSON instead of `%v`. That changes the output bytes for fork datasets too, so Q1's "byte-for-byte" does not hold for map-valued fields (e.g. `tag_feas`). The change is an improvement (the reranker parses JSON; Python returns an object) | accept and record as an intended Q1 deviation, or move the change to `ChunkStore` only | VERIFIED |
| 6 | Low (verifier) | web/src/hooks/use-knowledge-request.ts:383-385 | The restored upstream v1.0.0 body sets `name` from the global `window.name`, because `name` is not destructured. It is latent: both callers pass `name`, which the later spread overrides | destructure `name` from `params`. This is an upstream defect and goes to the bug register | VERIFIED (latent, upstream code) |

Shape of each finding (UNIT / VERDICT / REASON / EVIDENCE / SCOPE):

1. UNIT: ChunkStore mutation. VERDICT: REGRESSION (new store). REASON: a rename (`applyDocumentRename`,
   document_dataset_update.go:975) reads `available_int=1`. A concurrent `SwitchChunks` (chunk.go:1165) disables the
   chunk. The rename's overwrite then sets `available_int=1` again, silently. Elasticsearch's per-document
   update scripts do not lose the other write this way. EVIDENCE: chunkstore_update.go:198 (scroll), :207 (merge),
   :221 (overwrite_payload), :229 (batch). SCOPE: `ChunkStore.UpdateChunks` only.
2. UNIT: upstream dataset delete / store admission. VERDICT: REGRESSION. REASON: `GuardForkDocuments` returns an
   empty guard for a dataset without a profile (forkrun/purge.go:345). `AddChunk` (chunk.go:1635) holds no lease.
   Interleaving: drop at crud.go:596, then `InsertChunks` → `ensureStore` → admit (row still present) → PUT
   collection → points, then the transaction commits. Points of a deleted dataset stay in Qdrant. EVIDENCE: as in
   the table. SCOPE: `deleteDataset` ordering, design §3.2 wording.
3. UNIT: admin user delete. VERDICT: REGRESSION (the leak exists only with the new per-dataset store; the Infinity
   analogue predates this diff). REASON: an empty collection is left for each such dataset. EVIDENCE:
   user_delete.go:216 (datasets by `created_by`), :446 (owned tenant drops per dataset), :479 (other tenants:
   `DeleteChunks` only). SCOPE: `deleteExternalData` other-tenant loop.
4. UNIT: ChunkStore projection / knowledge compile. VERDICT: REGRESSION. REASON: a silent mis-serve (Q2): no
   vector, no refusal. EVIDENCE: chunkstore_search.go:128 (`denseVectorKey` exact match), :261 `vectors()`, :278
   `row`; reader.go:147, :488. SCOPE: `planSearch` plus a pin.
5. UNIT: bounded `GetFields`. VERDICT: REGRESSION against Q1's strict reading, intended in substance. SCOPE:
   docengine.go `GetFields`, or a ledger note.
6. UNIT: web `useUpdateKnowledge`. VERDICT: PRE-EXISTING upstream (verbatim v1.0.0, restored by W1). SCOPE: one
   line; production bug register.

## Answers to the narrow questions

1. Fork datasets. Requests and engines are unchanged, with three exceptions. (a) Every routed call now first reads
   the profile, and a read error fails the call (design R4, D6, line 237, accepted). (b) The handlers' profile
   read on update, check-embedding, upload and document PATCH sends an unknown or foreign id in fork mode to the
   upstream route, so its error text changes (design D1f, accepted). (c) `GetFields` map rendering (finding 5).
   A search without kb_ids now fails with `ErrSearchWithoutDatasets` instead of the bounded `ErrUnsupported`. No
   production caller branches on `ErrUnsupported`, checked with grep (verifier). Fork create writes the
   knowledgebase and profile rows in one transaction (fork_routes.go:342-359).
2. Upstream on Qdrant. Findings 1 and 4 (silent) and findings 2 and 3 (delete lifecycle). No other silent
   Total, paging, field-set or score-scale defect was found across the 60 `Search` callers. Exponent boosts and
   the named feature refusals were accepted, not reported as findings.
3. Races. Finding 2 (delete versus write). Fork create is atomic. The `WipeVisualGraph` pass-through is needed
   for the post-delete wipe (crud.go:667-668, after the profile row is gone). It addresses only the bounded tenant
   collection by dataset scope, under the fence. No defect.
4. Wire. `dataset_kind` goes from the Axios `params` to `createDatasetKind`, which reads the raw query and refuses
   a repeated, unknown or off-mode `fork` value. The body never carries the kind. Fork routes still forward the
   raw body (L31 intact: `readForkSettingsBody` comes after the query check). Rename picks the fork hook when the
   list row has `fork_profile`. No defect apart from latent finding 6.

## Verified clean

Router dispatch table (every DocEngine method written out; memory, skill and empty-id calls stay bounded). Mixed
fork and upstream scope refused by name. `forkOnly` refusals on the three fork-only interfaces. Infinity and
SereneDB are unaffected by the `selectsVectorColumn` hard failure. The `fetchScoped` paging loop stops on an
engine that returns nothing short of Total. The fork dataset delete keeps its drops before the profile row goes
(R8 pin). The create discriminator's error paths.

## Tests touched

Not run (read-only review). Pins asked for: one for finding 4 (`q_*_vec` returns the vector, or a named
refusal), one for finding 1 (a concurrent payload key survives a lexical update; fake-store interleaving), and
one for finding 3 (other-tenant upstream collection is dropped).

## Verdict

SHIP WITH FIXES. Fix findings 1, 2 and 4 before merge, and finding 3 with them, as it is cheap. Findings 5 and 6
are recorded (ledger note and production bug register). All six are regressions of this diff except finding 6,
which is upstream code restored here.
