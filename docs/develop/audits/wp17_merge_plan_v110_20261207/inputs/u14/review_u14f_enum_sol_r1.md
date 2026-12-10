# Review r1 of u14f_enumeration.md (TIER regular, 2026-12-10)

Status: DONE. Reviewer: codex gpt-6.2-sol (profile: default, codex-cli 0.175.0, exit 0, tree unchanged) plus reviewer-side verification.
Raw Codex output: /tmp/claude-1000/s/332428074180/scratchpad/codex_u14f.out (scratch, not durable).

Scope: /home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u14/u14f_enumeration.md
against worktree /home/jo/rf/ragflow_go-wp17, BASE 72032afa8, TIP 0e2a67c02.

## Impact checked
- VisitChunkGroups (codegraph callers): visitGraphTemplateGroups (structure_graph.go:104), visitReadableSourceGroups (service.go:1139),
  loadDocProductTypes (reader.go:249), documentKnowledgeCompileTypes (knowledge_compile_status.go:66), ListWikiTopics (service.go:1005),
  GetWikiAlteration (service.go:1451), SkillSourceDocGroups (service.go:1807). Filters passed into visitGraphTemplateGroups
  (structure_graph.go:781, :886, :984) all carry knowledge_graph_kwd.
- WalkRows (codegraph callers): walkCompiled (service.go:144; callers :736, :1064, :1194), datasetArtifactRows (writer.go:1750;
  callers datasetArtifactIDs :1149/:1683/:1966/:1978/:2004 and datasetArtifactClearIDs :1792-1793). Every filter carries kb_id plus
  type_kwd/scope_kwd/compile_kwd or the wiki-graph filter.
- forkQdrantRouter.Search (fork_qdrant_router.go:257-275): bounded when every KbID is fork-profiled; len(KbIDs)==0 on a text index is
  refused (ErrSearchWithoutDatasets). Router has no Walk / GroupChunks (grep), so both helpers page Search.
- DocEngine.Search (qdrant/docengine.go:356-421): served only for MatchExprs/RankFeature/OrderBy empty, 1 index, 1 KbID,
  Filter == {doc_id} exactly, parseChunkCondition(shapeSearch) (kb_id refused for shapeSearch at :188-191), Limit > 0,
  no "*" or "*_vec" projection (:385-388).
- Not run: Serena (no method-value callers needed beyond the reader's `load = reader.loadDocProductTypes`, consumer.go:542, found by grep).

## Independent sweeps (not dependent on the doc's -G call-line sweep)
1. BASE-served Search set: every BASE Search literal whose Filter is exactly {doc_id} (python AST-ish scan of map literals + git grep):
   purge.go:323, document_parse.go:933, knowledge_compile_status.go:67, wiki_refresh.go:74/:137, pipeline_executor.go:567,
   reader.go LoadDocProducts (BASE :159; projection carries "q_*_vec" -> refused at BASE already). At TIP all are unchanged
   (purge.go, wiki_refresh request lines, document_parse.go:1011, pipeline_executor.go:896) except knowledge_compile_status (RC-619).
2. Per-file count of Search/GetChunk/WalkRows/VisitChunkGroups call sites BASE vs TIP: differences only in reader.go, writer.go,
   knowledge_compiler_wiring.go, chunk.go, datasetartifact/*, embedding.go - all in the doc's 16 files.
3. New/renamed files with engine calls: only datasetartifact/{service,structure_graph}.go and user_delete.go (+ cli parsers, not engine).
   restore_state.go RebuildWikiContributionBaselines: 0 callers (codegraph + grep).
4. Map-literal scan at TIP: no literal anywhere outside internal/engine with keys exactly {doc_id, kb_id}; literals with keys exactly
   {doc_id}: the BASE-served set above plus DeleteChunks conditions (writer.go:1294, connector.go:1382, user_delete.go:587,
   document_crud.go:621/626, dataset/crud.go:1262, document_dataset_update.go:1150) - none are Search.
5. engine.Get(): global.go now calls newDocEngine -> backends_default.go:84 newQdrantEngine (router) and registerChunkHistory /
   registerMetadataHistory, which are no-op stubs here (engine/stub.go:23,27). qdrant/connector.go changed only error/log shapes.
6. Document delete path additions (recordDocumentRemovalEE, recordDeleteVersion, park*State, recordDocumentMetadataState): all
   non-ee stubs in service/document/stub.go; no new engine reach.

7. Delete/Update call texts BASE vs TIP (normalized, all non-test files outside internal/engine): additions are
   service.go:784/946 (no prod caller), doc_state.go:150 (fork early return), writer.go filter refactors (markerFilter, navFilter,
   structureFilter, wikiGraphDeleteFilter: kb_id plus compile/scope/graph keys, refused at BASE and TIP), writer `{id, kb_id}`
   update, and chunk.go:1404/1448 availability updates whose value map is {id, available_int} (2 keys -> default branch, docengine.go:607).
   No delete/update served at BASE is refused at TIP.
8. Metadata call texts BASE vs TIP: new DeleteMetadata {id, kb_id} (document_metadata.go:625), DeleteMetadataKeys, UpdateMetadata,
   and FetchDocMetaByKB SearchMetadata {kb_id: []string, id: []string} (metadata.go:411-421). parseMetadataCondition
   (docengine.go:809-832) accepts id/kb_id as string or list; matches() checks membership. All served at TIP; BASE wrapper sent
   {kb_id: string, id: [..]} (served). No metadata regression.
9. Dynamic doc_id filters (13 `filter["doc_id"] =` sites) and kb_id injectors (`["kb_id"] =`): every base map carries another key
   (img_id, type_kwd, available_int+must_not, entity_type_kwd+scope_kwd, knowledge_graph_kwd), or the path adds available_int
   (retrieval.go:865-868 after guardFork :856).

## Findings (lead-side)

| # | UNIT | Severity | VERDICT | REASON | EVIDENCE | SCOPE | Status |
|---|---|---|---|---|---|---|---|
| 1 | Q2 / table row reader.go:249 loadDocProductTypes | Low | REVISE (reason only) | The cited refusal of RebuildDataset step 3 is wrong: DeleteMergedForVariant(nil) returns errDatasetStructureUnsupported from the engine-type gate before any DeleteChunks, so the `{kb_id, or}` delete never reaches the router. Conclusion (step 4 not reached) holds, and holds for every dataset on a qdrant deployment, not only fork ones. | writer.go:1898-1900 -> datasetStructureSupported writer.go:364-376 (cases infinity/elasticsearch/opensearch/""); router GetType fork_qdrant_router.go:366 -> docengine.go:75 "qdrant"; BASE writer.go:1505-1507 same gate | enumeration row + "Result" paragraph text | VERIFIED |
| 2 | Q1 / Method step 1 (surface) | Low | REVISE (doc completeness) | The surface omits the metadata methods the router forwards to the bounded engine for every dataset. Checked: no metadata regression (sweep 8). | fork_qdrant_router.go:288-320 | Method step 1 + one verdict row | VERIFIED |
| 3 | Q1 / Method step 3 (-G sweep) | Low | REVISE (method argument) | A -G sweep over engine-call lines cannot see a new caller reaching an unchanged engine call. The completeness claim is better carried by the finite BASE-served set: Search served at BASE only for Filter == {doc_id}; that set is 7 sites, 6 unchanged at TIP, 1 is RC-619 (sweep 1); plus delete/update/metadata text diffs (sweeps 7-8). Outcome unchanged. | sweeps 1, 7, 8 above | Method section | VERIFIED |
| 4 | Q3 / Flip set kb_id mergers | Low | REVISE (list) | The list of kb_id mergers omits NavService.navSearch (datasetnav.go:186-195) and RetrievalSearchRequest.GetFilters (retrieval.go:1195-1200). Neither flips: every navSearch filter carries type_kwd (navFilter :177) or knowledge_graph_kwd or MatchExprs; retrieval adds available_int (:866-868). | datasetnav.go:243-1922 navSearch call sites | Flip set paragraph | VERIFIED |

Q3 condition: the flip verdict holds when the accept is gated to shapeSearch. parseChunkCondition is shared with delete/availability;
no Delete/Update condition outside internal/engine carries a kb_id list (grep `"kb_id":\s*\[\]`), so a list-tolerant kb_id case
in all shapes would not flip a delete/update either, but each shape still needs its own mutant per the doc's open item.

Verified clean (lead): handler/dataset.go:538-565 fork dispatch returns before UpdateDataset :616, the only non-test caller
(grep); validateEmbeddingSwitch only from update.go:163. doc_state.go:138-148 returns for a fork or unreadable profile before
DeleteChunks :150. datasetartifact :784/:946/:963, ListWikiTopics, AllWikiPageStates: no non-test caller (grep). chunk List BASE
carries OrderBy + must_not. restore_state.go RebuildWikiContributionBaselines: 0 callers. LoadDocProductsByDocs (new batch read,
wiki_contribution.go:366) refused at BASE (LoadDocProducts projects "q_*_vec", docengine.go:385-388) and TIP ("exists" key + vec).

## Codex gpt-6.2-sol findings (each re-checked at file:line by the reviewer)

| # | UNIT | Codex sev | Reviewer sev | VERDICT | REASON | EVIDENCE | SCOPE | Status |
|---|---|---|---|---|---|---|---|---|
| C1 | Metadata surface | Medium | Low | same as lead #2 | Router forwards metadata methods; FetchDocMetaByKB batches {kb_id: [], id: []}; accepted. No regression. | fork_qdrant_router.go:295-320; metadata.go:411-421; docengine.go:809-832 | Method step 1 | VERIFIED |
| C2 | RC-619 summary wording | Medium | Low | REVISE (wording) | "Result: RC-619's two callers" reads as a count of affected paths; there are four direct callers (delete :402, keep-file :454, re-parse clear document_parse.go:510, status publish knowledge_compile_status.go:38). Status publish only logs and returns (:38-42), so on a fork dataset an enable/disable silently skips the compile event: a quiet symptom with no pin. | document_crud.go:402,454; document_parse.go:510; knowledge_compile_status.go:37-42; u14f_enumeration.md:66 | Result paragraph; red-pin list | VERIFIED |
| C3 | RebuildDataset step 3 | Medium | Low | same as lead #1 | Engine-type gate, not the bounded delete. | writer.go:364-376, :1898-1900; consumer.go:422 | table row | VERIFIED |
| C4 | Compile writer/reader rows | Medium | Low | REVISE (reasons) | writer.go:271 is an UpdateChunks (value keys outlinks/related, not one-key) behind the refused read :223; :1434 is a GetChunk (served shape) behind refused update/scan; :1327 scan carries available_int+source_doc_ids at BASE and TIP. reader.go pageThrough callers (e.g. LoadMergedWikiPages :422-433) DROPPED the BASE OrderBy, so "same requests as BASE's inline loops" is false; still refused (filter keys + q_*_vec projection). | writer.go:223-232, :262-272, :1327-1340, :1425-1438; reader.go:428-433; BASE reader.go:257-260 (OrderBy Asc id) | table rows reader.go:169, writer.go | VERIFIED |
| C5 | Dataset artifact writes | Medium | Low | REVISE (reasons) | DeleteWikiPages :783 builds {id: []string, kb_id: string}, a shape the bounded delete SERVES (docengine.go:186-215); verdict holds only because it has no production caller. UpdateWikiPage :549-557 can send one key (title_kwd or outlinks_kwd), refused by the default branch (not "2+ keys"), and sits behind the refused searchCompiled at :521. | service.go:516-557, :776-786; docengine.go:583-609 | table row datasetartifact | VERIFIED |

No Codex finding was killed. Codex confirmed: handler fork dispatch (dataset.go:539) and doc_state guard (:138) reasons are correct;
no additional regression; no additional flip.

## Verdict
REVISE (document text only). The enumeration's conclusions stand: RC-619 (documentKnowledgeCompileTypes) is the only
BASE-served -> TIP-refused shape on the bounded surface, and the flip set is {documentKnowledgeCompileTypes, loadDocProductTypes
(unreachable)}. Corrections: lead #1-#4, C2, C4, C5. None needs a second review round unless the edits change a verdict.
