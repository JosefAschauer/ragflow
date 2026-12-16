# RC-775 Wiki kind-filter audit: review r1 (2026-12-16)

Reviewer: codex gpt-6.1-terra (profile: default). Codex answered Q1 and the register check. It returned Q2 as "not
established" and Q3 as "unverified". The reviewer agent completed both in-model; those sections are marked IN-MODEL.
Codex's own verdict, verbatim: "Overall verdict: REWORK. The register omits the audit's conditional A1 effect, and the
last-document baseline and independent completeness check remain unresolved. These findings do not establish that
class C is wrong; they prevent me from endorsing it as the completed review conclusion."
This file's final verdict differs (SUPPORTS WITH CAVEATS). Q2 and Q3 were resolved in-model, and the register defect
is a docs update, not a class change.
Scope: docs/develop/audits/rc775_wiki_kind_filters_20261216.md (7563f031d7, 0dd8679d6d), register RC-775.
Codex left the tree unchanged (git status: only the pre-existing AGENTS.md, .codegraph/, .serena/).

## Impact checked

- `datasetsHaveCompiledKnowledge` <- `toolsForRun` (compiled_knowledge.go:95-115) <- `Run` (agent.go:760, `engine.Get()`). codegraph callers (Codex).
- `engine.Get()` = `globalEngine` (engine/global.go:66) = `newQdrantEngine` router (backends_default.go:84, fork_qdrant_router.go:62-67). Read.
- `forkQdrantRouter.Search` (:262-277), `surfaceOfScope` (:226-243), `searchesDatasetIndex` (:347). Read.
- `ChunkStore.Search`/`targets`/`datasetFilter`/`translateCondition` (qdrant/chunkstore_search.go:220-275, chunkstore_filter.go:17-33, :97-102). Read.
- `CompileStore` (engine/compile_store.go:19-27): MAP rows land in the dataset's ChunkStore collection whatever the profile. Read.
- Delete path: `DeleteDocument` -> `deleteDocEngineData` (document_crud.go:408, :695-747) -> `sweepDocumentChunks` `{doc_id}` (:753-760) -> `deleteDocRecordWithCounters` doc_deleted (OnlyIfScheduled) -> consumer retraction (consumer.go:917-1000) -> `StripMergedSources` -> `stripSources` (writer.go:1344, :1381-1491). codegraph callers + read.
- Dataset-level wiki writers: `mergedChunkMap` (writer.go:1249-1272), wiki graph entity/relation rows (writer.go:2254-2271, :2313-2320). Read.
- Q3 sweep: indexed-key assignments `(filter|cond|condition|Filter)[k] =` outside internal/engine; `SearchRequest` fields; agent retrieval `MetaDataFilter`. grep (literal sweep), each hit read.

## Findings

### Q1. A1 surface split
- UNIT: Q1 A1 surface. VERDICT: CONFIRMED (Codex + verified).
- REASON: `Run` passes `engine.Get()`, which on the lab is the router. Router Search: all datasets fork-profiled -> bounded
  DocEngine (refuses `exists`, probe false, pinned X9P93c rc650_x9_qdrant_integration_test.go:100-101, control :107-108);
  none profiled -> `r.store.Search`, where `datasetFilter` applies `CompilationFilter` and `translateCondition` maps
  `exists` to `must_not is_empty` (chunkstore_filter.go:97-102). No available_int default on that path. The MAP rows
  are written through `CompileStore` into the same ChunkStore collection, so the upstream-kind probe sees them.
- CAVEATS (wording, not verdict):
  1. Mixed scope (a run bound to fork and upstream datasets) -> `ErrForkMixedRetrieval` (fork_qdrant_router.go:240-241)
     -> probe false. The audit names only the two pure cases.
  2. The upstream-kind "true" leg is lead-read, not pinned; no test covers it (X9P93c covers only the fork leg).
  3. Non-Qdrant engines: each search builder handles `exists` (elasticsearch/chunk.go:710-712, :944-946, :1942-1943;
     infinity/common.go:438; opengauss/filter.go:125)
     and IncludeUnavailable suppresses Infinity's default; still INFERRED (not run), as the audit says. These engines are
     not the lab's deployment engine.
  4. Effect also needs no explicit tool selection and a non-strict template (compiled_knowledge.go:97).
  5. Index name: `IndexNamesFor` builds `ragflow_<tenant>` (tenant_index.go:30, :110). That name satisfies
     `qdrant.TextCollection` (docengine.go:108-109), so the router takes the profile branch, not the bounded default.
- SCOPE: audit "Lead verification" bullets and the A1 row.

### Q2. Baseline after the last Wiki document's delete (IN-MODEL; Codex: not established)
- UNIT: Q2 baseline. VERDICT: no dataset-level Wiki merged row survives on the normal path; A1 is attributable to RC-775.
- REASON / EVIDENCE:
  - The delete sweep removes every row with `doc_id=<doc>` (document_crud.go:753-760), covering the per-document
    Wiki rows (available_int 0, plain doc_id). Only the namespaced MAP rows escape (RC-775).
  - The committed doc_deleted (document_crud.go:785-845) reaches the consumer retraction, which runs
    `StripMergedSources` for every deleted doc (consumer.go:942-946).
  - `stripSources` selects `available_int=1 AND source_doc_ids IN docs`, drops the deleted ids and deletes each row
    whose list becomes empty (writer.go:1398-1402, :1435-1453, :1480-1488).
  - Every dataset-level Wiki row is written with `available_int=1` and `source_doc_ids`: merged wiki_page/section rows
    via `mergedChunkMap` (writer.go:1253-1264, type_kwd `wiki_<kind>` :1270-1271), wiki_entity rows (writer.go:2256-2267,
    `capSourceDocs`), wiki_relation rows (writer.go:2313-2321, `source_doc_ids: srcDocs`). After the last Wiki document,
    each list is empty, so the rows are deleted.
  - `StripMergedSources` passes no extra filter and no match function (writer.go:1344-1347), so wiki_entity and
    wiki_relation rows are in its scan.
  - The doc_deleted is `OnlyIfScheduled` (event.go:160-165). A dataset with merged Wiki rows is always scheduled:
    the ingestor calls `EnsureScheduled` before any completion that carries a compile event (ingestion_service.go:1115-1128).
    Merged rows only come from that consumer.
  - The contribution-state row is cleared (A-D evidence: d6 lost `wiki_contribution:`).
  - The `kg_build_meta` marker (writer.go:815-827, doc_id=kb, available_int 0, no source_doc_ids) is written only for
    structure buckets, not for Wiki, and is cleaned by `DeleteStructureForDocs` (consumer.go:965-972).
- CAVEATS:
  1. Transient: between the delete and the consumer's retraction, the merged rows still exist; and a failed or
     superseded consumer batch (consumer.go:944-951) leaves them until a retry. In those windows the probe is true
     regardless of RC-775.
  2. "Last Wiki document" must read "the dataset holds no other compile_kwd row of any kind": any live graph, nav
     (nav_cluster rows have compile_kwd and doc_id=kb, datasetnav.go:1524-1530), skill or other compiled product keeps
     the probe true without RC-775. The audit's wording ("only `compile_kwd` rows") already says this; the register
     should too.
  3. NOT TRACED: whether an emptied nav tree leaves its root or cluster row behind. `removeNavLocked` ->
     `NavService.RemoveDoc` -> `cleanupEmptyCluster` (consumer.go:2134-2150, datasetnav.go:1868-1894) was not followed to the root.
     This matters only for a dataset that also has navigation (a separate compile kind), which caveat 2 already covers.
  4. Whether the scheduling row can be removed while merged rows remain was not read.
- SCOPE: audit "Baseline" bullet ("Open: whether the dataset-level merged rows ... survive") can be closed with the
  evidence above, marked read-not-run.

### Q3. Completeness (IN-MODEL; Codex: unverified)
- UNIT: Q3 missed sites. VERDICT: no code-built missed site found. The method is limited: two literal sweeps (below),
  with no codegraph callers pass over every DocEngine verb and no Serena method-value search.
- REASON / EVIDENCE: every indexed-key filter assignment outside internal/engine was read:
  - `reader.go:699` (`type_kwd=wiki_page`, A10);
  - `writer.go:1404` (extraFilter into stripSources, B3, `available_int=1`);
  - `writer.go:1901` (doc_id, B8);
  - `datasetnav.go:1221-1226` (`type_kwd` from the row, but only when `typ=="nav_doc"`);
  - `document_artifact.go:179` (`img_id`+`doc_id`);
  - `structure_graph.go:1464-1465`, `:1512`, `:1549` (`knowledge_graph_kwd` relation/entity);
  - `datasetartifact/service.go:267,332` (wiki_page list, B7), `:2049-2054` (template ids, source chunks);
  - `chunk.go:1125-1135` (chunk list, doc_id + must_not compile, A12);
  - graph search / memory / metadata keys (no kind).
  `SearchRequest` has no kind-bearing field besides `Filter` (types.go:48 `IncludeUnavailable` only). The agent
  retrieval `MetaDataFilter` (agent/tool/retrieval.go:194, :436) is named as a document-metadata filter. It was not
  followed to the engine, so the claim that it is not a chunk-store condition is SUSPECTED. No string constant holds a kind key name (grep `= "compile_kwd"` etc.: 0).
- Second sweep: non-literal `Filter:` arguments (`Filter:\s+<ident>`) outside internal/engine. These are the
  helper-built sites:
  - covered: datasetartifact/service.go:105,155, structure_graph.go:87, datasetnav.go:204 (`merged` = scope +
    caller literals), compiled_serve.go:167 (A2), retrieval.go:915 (A3 path);
  - not kind-bearing: memory.go:1369,1657.
- Pass-through (informational, class-neutral, VERIFIED): the search-bot and mind-map routes hand a configured
  `meta_data_filter` map to `RetrievalTestRequest.Filter` raw (handler/searchbot.go:607, handler/mindmap.go:163,
  ask_service.go:220, retrieval.go:296). `GetFilters` copies every key into the engine filter (retrieval.go:1204-1212),
  and `available_int=1` is added only when the map lacks it (:865-868). A user-authored map naming
  `compile_kwd`+`available_int=0` could return the residue, like any other unavailable staging row. That is a choice
  by the user, not a code-built Wiki filter. `guardFork` (:856) runs first; what it admits was not read.
- Residual gap (not a finding): Serena method-value search was not run by either path. Kind-less dataset-wide
  conditions (count or list by `kb_id` only) are outside Q3. Table D covers the update/delete side, not the read side.
- SCOPE: none.

### Register entry (Codex finding, verified)
- UNIT: register RC-775 effect line. VERDICT: DEFECT (Low, docs).
- REASON: the register still says "No correctness effect was found ... Re-class if the full filter list finds a
  dataset-scoped Wiki count or a read that uses these rows" and lists the full filter list as "Not done". The audit
  now records A1 (an existence read that uses these rows) and closes the enumeration. The entry must be updated with
  A1, its profile split and the Q2 baseline before "provisional -> reviewed".
- EVIDENCE: production_bug_register.md:13816-13821 vs audit :74, :173-178.
- SCOPE: register RC-775 entry only.

## Verdict on the proposed class

SUPPORTS WITH CAVEATS. Lab C holds: the residue changes one boolean (tool injection), and only when the dataset holds
no other compiled row. The Qdrant router reaches it on upstream-kind datasets only. Nothing is returned, counted,
updated or deleted. Before marking it reviewed:
- update the register with A1, the mixed-scope case and the Q2 baseline;
- note that the upstream-kind leg is unpinned.
Prod D is outside this review's evidence; the entry itself leaves the prod delete sweep unread.
