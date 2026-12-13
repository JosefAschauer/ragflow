# X1 inventory r2 review (Terra, lead-verified by reviewer agent)

Reviewer: codex gpt-6.1-terra (profile: default), verdict SHIP, no findings; reviewer agent re-verified independently (go/ast scan + targeted reads) and adds one MINOR.

## Impact checked
- Codex: grep sweep of 147 scope files, codegraph callers/node on helpers, embedding checks, pipeline construction; >25 classes checked.
- Reviewer agent: (a) grep `\.(verbs)\(|engine\.(Get|WalkRows|VisitChunkGroups|CompileStore)\(` over the 147 files: 167 hit lines; 163 = rows, 5 = comments already in Excluded (tool_graph_explore.go:64, tool_navigate_structure.go:195, datasetartifact/service.go:57, datasetnav.go:103, wikisearch/engine_service.go:41); structure_graph.go:108 has 2 sites. (b) stdlib go/parser+go/ast scan (scratch tool, same forms as P1.2, recursive, var-decl func literals included): 163 KEYs, exact match with the table on KEY (path|func|verb|n) and LINE; zero method values. (c) codegraph callers: storedVectorDimension, sampleRandomChunksWithVectors, CheckEmbedding, validateEmbeddingSwitch, loadDocumentCompiledState, reconcileDocumentCompiledProducts, dropUserChunkStore, applyDocumentRename, imageDocumentID, UpdateDataset.
- Counts: per class, per file (36 files), per verb recomputed from rows: all match section 5. Section 2 owner tallies sum to 119 = compile 91 + source 13 + both 15.

## Findings
UNIT: X1 inventory row `service/dataset/embedding.go|DatasetService.storedVectorDimension|Search|1` (:345) and `|GetChunk|1` (:368)
VERDICT: MINOR
REASON: class `unreachable-on-fork` is correct, but the cited guard is the wrong route. storedVectorDimension is not reached from CheckEmbedding; its only caller is validateEmbeddingSwitch (embedding.go:309), reached from DatasetService.UpdateDataset (update.go:163), whose only production caller is handler UpdateDataset (handler/dataset.go:616), guarded by the fork dispatch at handler/dataset.go:539-543 (UpdateForkDataset). R7 requires each row to carry its guard as evidence.
EVIDENCE: internal/service/dataset/embedding.go:309, internal/service/dataset/update.go:154-163, internal/handler/dataset.go:539-543, :616 (VERIFIED)
SCOPE: EVIDENCE cell of the two rows only (cite handler/dataset.go:539-543 via UpdateDataset -> validateEmbeddingSwitch).

## Verified clean
Completeness, KEYs/ordinals/lines, Excluded list, section-5 counts, owner tallies; sampled classes: purge.go x4 (R8), fork_document.go:104 (only Purger uses the handle), user_delete.go:556/563 (qdrant continue :553-555), :702/:708 (R7), :671 (X8 page lines 9-10), :246/:580/:587 (X8), crud.go:684/:881/:1262 (X8, R3), document_dataset_update.go:1175 (ES/OpenSearch guard :1174) and :1183, pipeline_executor.go x5 (callers processOutput only), embedding.go CheckEmbedding rows (handler :1066-1069), agent.go:74/:80/:94, tool_graph_explore.go:155, compiled_evidence.go:249 (not-engine), wiki_refresh x5, document_crud x2, document_artifact.go:166, knowledge_compile_status.go:74 (R3).

## Verdict
SHIP WITH FIXES (one MINOR evidence fix; no class change, no row change).
