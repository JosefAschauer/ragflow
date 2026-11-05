# Review r1: vg_followup_enumeration.md (commit 387ddd9e1)

Reviewer: codex gpt-6-astra (profile: default), with every finding re-verified by the main reviewer against code;
items R1-R6 are the main reviewer's own. Also reviewed against D27 (decisions.md:94, commit b152b8b7c).
Read-only: no code, lab or production state changed; codex left the tree untouched.

Verdict: **NEEDS FIXES** (enumeration is substantially right on the fork build, the S24/S25 readers and the
source_name object-key analysis; it is incomplete on lab purge/delete paths, the D27 owner-field scope, the
in-flight trigger semantics and lock reuse).

## Impact checked

CodeGraph is initialized (`.codegraph/`). Codex: CodeGraph callers/explore/node on every symbol the enumeration names
(full table in the codex run log); Serena confirmed the Go func-field sites (`SourceAddress` in `newForkRunner`,
`fork_admission.go`); Serena on vendored Python failed (path ignored), so Python reach is CodeGraph + source reads.
Main reviewer: `codegraph callers PurgeDocument` / `Purge`, plus reads below.

- `EnginePurger.PurgeDocument` (purge.go:66): `Runner.Run` (runner.go:298), `Guard.Purge` (purge.go:386),
  `purgeForkDocument` (service/fork_document.go:382, from `sweepForkPurges` :337 = failed/stopped parse).
- `Guard.Purge` (purge.go:384): dataset delete crud.go:511; admin user delete user_delete.go:240; document delete
  document_crud.go:292 (deleteDocumentFull) and :349 (RemoveDocumentKeepFile); re-parse clear document_parse.go:471
  (clearParseResults, after PrepareForkReparse admission); fork config reset fork_document_update.go:384; connector
  connector.go:1263.
- KB-wide text deletes: `deleteDatasetEngineData` crud.go:899-912 (doc_id IN only); `DropChunkStore`
  docengine.go:634-640 (kb_id) from tenant.go:358; admin user delete user_delete.go:372 (kb_id).
- Qdrant `parseChunkCondition` docengine.go:177-256: keys kb_id/doc_id/id/available_int only.
- Importer: `Importer.write`/`verify`/`rollback` (importer.go:1192), `assertNoLabWork` (:1243-1287).
- Fork: `_maybe_queue_visual_graph` (document_service.py:1842), `run_index`/`delete_index`/`trace_index`
  (dataset_api_service.py:1101/1440/1164), `refresh_depicted_in_for_kb` (visual_graph.py:2461, test callers only),
  `detach_document_qdrant_ownership` (document_service.py:951; callers `_purge_document_chunks:1597` <- `remove_document:759`,
  failed purge `:1770`; dataset delete reaches it via `remove_document`, dataset_api_service.py:533).

## Findings

| # | Sev | Where (enumeration / code) | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | E2 l.117-120, Impact l.296-297 / list above | D27 purge-path inventory incomplete: the enumeration names only `Guard.Purge`/`purgeForkDocument`, not the 7 `Guard.Purge` callers (dataset delete, user delete, two document deletes, re-parse clear, config reset, connector) nor the failed-parse sweep by name. Good news to record: every per-document lab purge converges on `PurgeDocument`, so one detach step there reaches all of them. | Add the full caller list with path type (re-parse / delete / failed / reset / connector) and state that PurgeDocument is the single insertion point. | VERIFIED |
| 2 | High | E2 l.119, E6 Q9 / crud.go:899-912, docengine.go:634, tenant.go:358, user_delete.go:372 | Q9 is settleable: dataset delete removes text rows by `doc_id IN docs` only, so VG rows survive as orphans in the tenant collection. Fork differs: dataset delete -> `remove_document` per doc -> detach removes them (fork `delete_idx(idx, kb_id)` is a no-op, qdrant_conn.py:1250-1252). `DropChunkStore` (tenant.go:358) and admin user delete do remove them (kb_id). | Record the three KB-wide paths and the dataset-delete gap; under D27 the per-doc detach in PurgeDocument (run by `forkGuard.Purge` at crud.go:511) closes it, or add a kb-scoped marker delete. | VERIFIED |
| 3 | High | whole doc vs D27 | Owner-field / family coverage absent: D27 needs every owner field (`source_id`, `source_doc_ids`, `doc_ids_kwd`) and family listed with lab presence and lab writer. Verified state: VG (source_id) is the only owner-field family present in lab TCM (E5: 0 other derived rows); GraphRAG (source_id), wiki/structure (source_doc_ids), dataset nav (doc_ids_kwd; fork detach also calls `remove_dataset_nav_doc_sync`) have no lab writer (sidecar refuses raptor/structure_compile/llm_extras; copier `TextFilter` copies only doc_id rows, selection.go:45-57); enrichment groups carry `doc_id` and already go with the doc_id purge. Payload indexes for all three owner fields exist (gateway.go:627-631, RC-40). | Add an owner-field x family x (lab present? lab writer? purge reach) table; E6 Q2 ("should the lab mirror detach?") is decided by D27 and should be restated as a requirement. | VERIFIED |
| 4 | High | E6 Q7 l.280-281 / document_service.py:1870-1874 | "A later tail queues another build after the in-flight one ends" is wrong: a tail that settles during a running build returns at the in-flight guard and records nothing; no replay exists (the `update_progress` resweep is enrichment-only). Docs finishing during a 16 h build stay out of the graph until some later settle or a manual run. Also the gate fires only on a successful finisher (`finished and not bad and not cancelled`, :1826): a batch whose last finisher fails queues nothing. | Correct the claim; list "pending/due after in-flight" as an explicit design decision (the marker/backfill row in E3 is the natural carrier). | VERIFIED |
| 5 | Medium | E3 l.164,167 / enrich.go:278-312, sidecar.go:201, visual_graph.py:2196-2208 | E3 calls the tenant `CollectionLock` reusable while requiring the run not block parses for hours; the enrichment template holds that lock across the whole sidecar call (`hold(...CollectionLock...)` then `CallEnrich`), and parse indexing takes the same lock. The fork computes/embeds outside its lease. | Mark the lock as NOT reusable unchanged; the design must hold the collection lock only around the write window (or accept serialisation explicitly). | VERIFIED |
| 6 | Medium | E3 l.166, E6 Q6 / docengine.go:177-256 | Missing engine fact for D27 and the VG write: the Qdrant DocEngine admits only kb_id/doc_id/id/available_int conditions and has no owner-array update; neither the detach (scroll by owner field, rewrite or delete) nor a `visual_graph_kwd` marker delete can go through it today. | Add to the reuse-vs-new table as new (engine primitive or direct client with read-back verification, as L27 requires for purge steps). | VERIFIED |
| 7 | Medium | E2 l.117-118 / importer.go:1192-1287 | Copier listed only via export selection; its writer (`write`), reader (`verify`) and deleter (`rollback`, drops whole journalled collections) and the rollback guard are not enumerated. `assertNoLabWork` checks `ingestion_task`, `pipeline_operation_log`, `document`, `knowledgebase`, not `task`: a dataset-level VG ledger row (or a VG rebuild with no new parse) would not block a rollback that drops the rows it describes. | Enumerate the importer paths; flag the guard gap as a design input. | VERIFIED |
| 8 | Medium | E4 l.210-221, E6 Q10 / docling_parser.py:1361-1372, canonical.py:28 | "The name is never a path" is false for admitted Docling (`LOCAL_LAYOUT_PARSERS = {DeepDOC, Docling}`): `parse_pdf` writes the source to `<output_dir>/Path(filepath).name`. With `/` this is the basename (here " Encyclopedia of Traditional Chi - Zhou, Jiaju.pdf"), so no traversal, but the claim and the analysis of option (b) need it. Option (b) also changes title tokens, not only `docnm_kwd` (naive.py:1284). | Correct the sentence; keep option (a) analysis with the basename boundary noted. | VERIFIED |
| 9 | Medium | E1 l.34, 46-48 / visual_graph.py:2461, 2617+ | `refresh_depicted_in_for_kb` is not a third queue trigger; it is a separate writer (own lease, replaces shared-space depicted_in edges, updates entity `rank_flt`) with test-only callers. | List under writers, not triggers; note it needs its own gateway surface if ever wired. | VERIFIED |
| 10 | Medium | E4 l.178-179 / admit_integration_test.go:82-106 (`//go:build integration`), CANONICAL.md:314 | Change inventory misses the Go integration pin that requires `["visual_graph"]` when the flag is on, and the CANONICAL.md refusal row (which also carries the stale `document_service.py:1654`). Go unit tests use "visual_graph" only as a sample refusal string (forkrun/admit_test.go:87, runner_test.go:505, document_reparse_test.go:367,443,542,637,662, visioncanonical/admit_test.go:27-90): they keep passing but become fiction once the stage is admitted. | Add both to the pin/contract list; decide whether the sample strings move to a still-refused stage. | VERIFIED |
| 11 | Low | E1 (Fork delete_index) / dataset_api_service.py:1480-1494,1591 | Fork `delete_index(kb, "visual_graph")` is an unlisted control surface: it sets the Redis cancel flag, deletes the task row and clears `visual_graph_task_id`, without wiping rows. | List with run_index/trace_index. | VERIFIED |
| 12 | Low | E2 l.137-140, E6 Q5 | Q5 settleable from source: page point ids are `xxh64("vision::<doc>::<page>")` (task_executor.py:1495), region ids `xxh64("vision::<doc>::region::<chunk id>")` (:917). Page ids survive a re-parse (old edges resolve to possibly different content); region ids survive only if the chunk id does. | Replace NOT CHECKED with this. | VERIFIED |
| 13 | Low | E1/E2 citations | visual_graph.py write-window lines are ~20 off (same in ragflow_p1 fb44e9f4d): index_name 2195 (not 2215), delete 2220-2222, leftover check 2223-2229, insert 2231-2242, count verify 2244-2259, outside-lease build 2196-2206, crash note 2214-2215, 6b 2126-2164, harvest 2166-2180, clusters 2182-2189, `_kb_build_lock` def 1760 / key 1778 (not 1678-1828 / 1780-1786). Also purge.go:32-37 comment cites `_purge_document_chunks (document_service.py:1406-1470)`; it is at 1587 and contains the detach. | Fix citations. | VERIFIED |

## Verified clean (spot-checked, correct)

- §0.1: VG rows lack doc_id; PurgeDocument deletes by doc_id (purge.go:107-111); fork re-parse deletes by doc_id
  (document_api.py:88-103); detach callers 759/1597/1770.
- E1 settle gate (document_service.py:1826-1830, 1842-1886, 1855, 1856-1866, 1870-1874, 1880-1883); task type map
  task_executor.py:211; fan-out hydration :355-362; unresolvable settle :376-391; handler task_handler.py:299-300,
  627-688 (kb parser_config, vision model fail-closed); kNN batch 16, limit 2k+1, fail-before-write :2032-2063.
- E2 readers: `_expand_visual_neighbors` (search.py:699-725); S24 shape and gate (shapes.go:68-82, 391-396, 840-845);
  registry.go:55-60; only fork readers of the marker are graphrag/search.py, nlp/search.py, dataset_api_service.py
  (marker-excluding text-graph wipe) and visual_graph.py (also in ragflow_p1, plus an operator repair script that
  excludes vg1). No Go-native reader leaks VG rows: Qdrant `Search` admits only doc-scoped lifecycle reads.
- E4: refusal at canonical_plan.py:430-432 (KB config), callers plan/judge; source_name rule canonical.py:173-179;
  Python pins as listed; rebase invariants go_lab_rebase_prompt.md:1300, 1743, 2116; Go object key containing `/`
  via `GetDocumentStorageAddress`; admit order (Invalid refused before `checkSource`, admit.go:289-294).
- Not independently re-verified: the live counts in E5 and the production cost/timing figures in E1 (no service
  queried, by brief).

## Tests touched

None (review of an enumeration document; no code).

## Further rebase-invariant anchors the design will move

L24 (go_lab_rebase_prompt.md:1144, single fork purge under run lease) and L27 (:1477, purge/dataset/user delete
coverage) are where the D27 detach lands; the enumeration cites neither.
