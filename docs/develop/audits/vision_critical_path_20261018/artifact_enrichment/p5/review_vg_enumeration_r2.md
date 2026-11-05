# Review r2 (final, cap 2): vg_followup_enumeration.md v2 (commit e6af8cc86)

Reviewer: codex gpt-6-astra (profile: default); every codex item re-verified by the main reviewer against code;
items N4-N5 are the main reviewer's own. Read-only; codex left the tree untouched; nothing committed.

Verdict: **READY WITH RECORDED GAPS.** All 13 r1 findings are folded (F3 partially). D27, RC-113, L24 and L27 are
represented accurately; RC-112's reach is slightly misattributed. One new design requirement (N1) must enter the
design as an explicit input. The rest are small text corrections that can be made in the design doc.
(Codex's own verdict was NEEDS FIXES, driven by N1. N1 is a missing design requirement for a writer that does not
run in the lab yet, so it is recorded here as a gap rather than another enumeration round.)

## Impact checked

CodeGraph initialized. Codex ran CodeGraph callers/node on every symbol v2 names, and Serena for method-value and
func-field sites. Main reviewer: `codegraph callers clearParseResults`, `clearDocumentParseResults`, plus source reads.

- `EnginePurger.PurgeDocument`: `Runner.Run:298`, `Guard.Purge:386`, `purgeForkDocument:382` (<- `sweepForkPurges` <-
  `startForkPurgeSweep`).
- `Guard.Purge`: the 7 sites in v2 E2 (crud.go:511, user_delete.go:240, document_crud.go:292/349,
  document_parse.go:471, fork_document_update.go:384, connector.go:1263).
- `clearParseResults` (document_parse.go:428): `StartParseDocuments:158` (re-parse with delete, from Ingest
  `document_ingest.go:156-176`, chunk re-parse `chunk.go:787-813` through the `prepareForkReparseFunc`/
  `startParseDocumentsFunc` method values (Serena; CodeGraph misses them), connector sync `sync_document.go:162,248,414`) and
  `clearDocumentParseResults:383` (delete-only clear). All converge on `Guard.Purge` -> `PurgeDocument`.
  `file_delete.go:78,159` reaches document delete under `WithGuard`.
- `deleteDatasetEngineData`, `DropChunkStore` (tenant.go:358), `parseChunkCondition` (Search/UpdateChunks/DeleteChunks).
- `Importer.write:840`/`verify:1100`/`rollback:1192`/`assertNoLabWork:1243`; `CollectionLock` (Index:201, Enrich:278,
  wired newForkRunner:98); `GetDocumentStorageAddress` func-field sites fork_document.go:113, fork_admission.go:96.
- Fork: two `_delete_document_indexes_for_reparse` definitions (document_api.py:88, callers 1671/1797/1939;
  chunk_api.py:263, callers 369/426); detach <- `_purge_document_chunks` <- `remove_document`/failed settle;
  `remove_dataset_nav_doc_sync` <- detach and `rerun_agent`; `refresh_depicted_in_for_kb` test callers only;
  `run_index`/`trace_index`/`delete_index`.

## Fold check

| Item | Status | Evidence |
|---|---|---|
| F1 | FOLDED | E2 table matches the CodeGraph caller set (one label gap, N5) |
| F2 | FOLDED | crud.go:899-912 (doc_id), docengine.go:634-640 + tenant.go:358 (kb_id), user_delete.go:372 |
| F3 | PARTIAL | owner table present; GraphRAG graph/subgraph/community_report rows and nav's `doc_ids_kwd` missing (N2) |
| F4 | FOLDED | document_service.py:1826-1886; the update_progress re-sweep is enrichment-only |
| F5 | FOLDED | enrich.go:278 lock across CallEnrich:310; Index:201 same lock |
| F6 | FOLDED | parseChunkCondition:177-256 |
| F7 | FOLDED | importer write/verify/rollback; `task` absent from assertNoLabWork |
| F8 | FOLDED | docling_parser.py:1189,1361-1372; naive.py:1284-1285 |
| F9 | FOLDED | separate writer, test callers only |
| F10 | FOLDED (one omission) | integration pin and contract row added; sample-string list misses chunk_reparse_test.go:172,234 (N4) |
| F11 | FOLDED | dataset_api_service.py:1480-1499, :1591 |
| F12 | FOLDED | task_executor.py:917, :1495 |
| F13 | FOLDED | visual_graph.py 2195-2259, 1760, 1778; purge.go comment flagged |
| D27 | FOLDED | E6 Q2 matches decisions.md:94; misses the build/purge publication race (N1) |
| RC-112 | PARTIAL | "5 callers" attached to one helper; there are two (N3) |
| RC-113 | FOLDED | E1 and E6 Q3 match the register (2375-2385) |
| L24 | FOLDED | E3/E6 Q7 name the doc lease and the new KB lease |
| L27 | FOLDED | read-back verification carried into E3/E6 Q2 |

## New findings

| # | Sev | Where (enum / code) | Issue | Fix | Status |
|---|---|---|---|---|---|
| N1 | High | E3 l.207, E6 Q2/Q3/Q7 / visual_graph.py:2201-2208 (compute outside lease, then write), purge.go:66 (takes no KB VG lease) | The enumeration lacks a publication fence between a build's snapshot and a later purge. Sequence: the build reads doc A, A is purged and detached (D27), then the build writes rows that name A again. With the "graph due" flag a later rebuild repairs a deleted *document*. A deleted *dataset* is never rebuilt, so its rows stay orphaned. Re-parse leaves a window of rows on dead chunk ids. The fork has the same race (pre-existing): `remove_document` never takes `visual_graph_build:{kb}`. | Add as a design requirement with a pin for this sequence. Options: at write time, drop/abort when a purge of a source doc happened after the snapshot (due-flag epoch); purges take the KB VG lease; or dataset delete fences out in-flight builds. | VERIFIED (static control flow) |
| N2 | Low | E2 l.162-165 / graphrag/utils.py:614-634 (graph/subgraph `source_id`), graphrag/general/index.py:2089-2094 (community_report `source_id`), dataset_nav.py:494-498 (nav_cluster `doc_ids_kwd`) | The owner table limits GraphRAG to entity/relation and gives nav no owner field. The detach is keyed by field, not family, so the design is unaffected, but fixtures built from the table would miss these row kinds. All are absent from the lab (E5). | Add the rows and nav's `doc_ids_kwd`. | VERIFIED |
| N3 | Low | E1 §0.1 l.25-26 (and register RC-112 l.2369-2371) / document_api.py:88 (callers 1671/1797/1939), chunk_api.py:263 (callers 369/426) | The fork has two `_delete_document_indexes_for_reparse` definitions. The chunk-API one also skips the metadata delete. The "5 callers" all share the RC-112 defect but split 3/2. This does not affect the lab insertion point (`PurgeDocument`); it matters for the fork fix. | Cite both definitions in v2 and in RC-112's reach. | VERIFIED |
| N4 | Low | E4 l.228-231 / chunk/chunk_reparse_test.go:172,234 | Sample-refusal-string list is incomplete. | Add. | VERIFIED |
| N5 | Low | E2 table l.141 / document_parse.go:383 | The `clearParseResults` row is labelled re-parse only. It is also the delete-only clear (`clearDocumentParseResults`, no admission). Its upstream entry points (Ingest, chunk re-parse through method values, connector sync) are not named. They converge, so the insertion point holds; the D27/RC-112 pin set should cover them. | Relabel; list the entry points for pins. | VERIFIED |

## Remaining risk

| Risk | Regression or pre-existing |
|---|---|
| N1 snapshot/publication race (fork has it too); unresolved by the v2 requirements | pre-existing (fork design); missing requirement in the enumeration |
| N2 owner-family table incomplete | pre-existing gap, partially folded |
| N3 RC-112 reach misattributed to one helper | regression in description (introduced with v2 / RC-112 reach text); the duplicate helpers are pre-existing |
| N4, N5 inventory labels | pre-existing omissions |
| Lab lacks owner detach; dataset-delete VG orphans; engine conditions; importer rollback guard | pre-existing, correctly recorded in v2 |
| E5 live counts, cost/timing, model placement | not re-verified (no service queried, by brief) |

## Tests touched

None (document review).
