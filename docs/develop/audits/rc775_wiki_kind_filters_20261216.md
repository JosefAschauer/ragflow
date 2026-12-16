# RC-775: chunk-store filters that name `compile_kwd` / `compilation_template_kind_kwd` (read-only enumeration, 2026-12-16)

Question: which non-test Go sites build a chunk-store condition (search, list, count, update, delete, aggregate) with
`compile_kwd` or `compilation_template_kind_kwd`, or with a role that `CompilationFilter` rewrites to them, such that
the two RC-775 residue rows can match? Enumeration only; no code changed. Nothing was run against an engine.

## Residue row shape (read)

`wiki_map_store.go:271-282` (extract) and `:83-93` (active):

| field | `wiki_map_cache` (extract) | `wiki_map_active` |
|---|---|---|
| `doc_id` | `wiki_map_cache:<doc>` (`:272`, `:296`) | `wiki_map_active:<doc>` (`:85`) |
| `compile_kwd` | `wiki` (`:274`) | `wiki` (`:87`) |
| `type_kwd` | `wiki_map_extract` | `wiki_map_active` |
| `scope_kwd` | `doc` | `doc` |
| `source_doc_ids` | `[<doc>]` | `[<doc>]` |
| `source_chunk_ids` | `[<chunk>]` | not set |
| `available_int` | 0 | 0 |
| absent | template kind, `knowledge_graph_kwd`, `page_type_kwd`, `entity_type_kwd`, vector, tokenised text | same |

Correction to the brief: the stored `compile_kwd` is `wiki` for both rows; `wiki_map_extract` / `wiki_map_active` are the
`type_kwd` values. Consequence for `wikiRoleFilter` (`compilation.go:296-301`): `compile_kwd` or `type_kwd` =
`wiki_map_extract|wiki_map_active` becomes `(compile_kwd=wiki AND type_kwd=role) OR compile_kwd=role`, which matches the
residue. No non-test code passes either role in a `compile_kwd` value (sweep 3; the exported aliases
`WikiMapExtractRowType` / `WikiMapActiveRowType` at `restore_state.go:32-33` have no use in `internal/` or `cmd/`).

## Rewrite rules that decide a match (`engine/types/compilation.go`, read)

- `compile_kwd` / `compilation_template_kind_kwd` = `wiki` -> `compilationKindFilter("wiki")` (`:232-237`, `:303-330`):
  `compile_kwd=wiki AND template kind missing`. MATCHES the residue.
- `compile_kwd` / `type_kwd` = `wiki_page|wiki_section|wiki_entity|wiki_relation|wiki_contribution_state` -> `wikiRoleFilter`:
  does NOT match (residue `type_kwd` is `wiki_map_*`).
- `compile_kwd` / `type_kwd` = `wiki_map_extract|wiki_map_active` -> matches its own residue type.
- `compile_kwd` = `wiki_page_graph|wiki_alter|skill_all|dataset_nav|tree|page_index|...`: exact match; does not match.
- `exists: compile_kwd` matches (field present). `must_not{exists: compile_kwd}` excludes the residue.
- `page_type_kwd` rewrites to `(compile_kwd=wiki AND entity_type_kwd=v) OR (page_type_kwd=v ...)` (`:270-273`): the residue has neither field: no match.

Availability default differs by engine, so an EXCLUDED verdict only cites an explicit key. Elasticsearch/OpenSearch apply
`available_int` only when the filter names it (`elasticsearch/chunk.go:1909`); Infinity adds `available_int=1` on MATCH
queries unless `IncludeUnavailable` (`infinity/chunk.go:1531`); SereneDB when scored (`serenedb/search.go:189-194`);
Qdrant `Search` adds nothing (`qdrant/docengine.go:386-388`) and accepts only `doc_id`/`id`/`available_int` conditions
(`parseChunkCondition`, `docengine.go:217-243`; unknown keys, incl. `exists` and `compile_kwd`, are refused). This is
the bounded DocEngine only; the lab router's ChunkStore surface (upstream-kind datasets) translates `exists` and
adds no availability default (see "Lead verification").

## Method and hit counts (audit trail)

Run from `/home/jo/rf/ragflow_go`; non-test `.go` only. The sites are all literal-keyed, so grep is the complete method
for enumeration; `codegraph callers` was run for the one MATCHES-WITH-EFFECT building function and its store (below).

| # | command | hits |
|---|---|---|
| 1 | `grep -rnE 'compile_kwd\|compilation_template_kind_kwd' internal cmd`, minus `engine/types/compilation.go` | 214 lines, 43 files. (`_test.go`: 586 lines, not read.) `cmd/`: 0. |
| 2 | `grep -rnE 'CompilationFilter\(\|compilationKindFilter\(\|wikiRoleFilter\('`, minus `knowledgeCompilationFilter` | 19 lines: 11 adapter call lines (`opengauss/filter.go:83,122`, `qdrant/chunkstore_filter.go:24`, `elasticsearch/chunk.go:700,901,1843`, `opensearch/chunk.go:579,752,1794`, `infinity/chunk.go:3184`, `infinity/common.go:394`) + 8 inside `compilation.go`. No builder calls it directly. |
| 3 | `grep -rnE 'wiki_map_(active\|extract\|cache)\|wikiMap(Extract\|Active)CompileKWD\|WikiMapCacheDocID\|WikiMap(Extract\|Active)RowType'` | 24 lines; role used as a filter value only at `wiki_map_store.go:59,196` (exact `id` + `type_kwd`) and `knowledge_compiler_wiring.go:669` |
| 4 | `grep -rnE '"page_type_kwd"\s*:'` (rewrite key) | 5 non-compilation sites, each with `type_kwd=wiki_page` (`file_commit.go:1302`, `datasetartifact/service.go:269,334,1168,1196`) |
| 5 | `grep -rnE '"(source_doc_ids\|source_chunk_ids)"\s*:'` | filter uses: `writer.go:1401`, `knowledge_compiler_wiring.go:1301`, `compiled_serve.go:143`, `compiled_evidence.go:292`; rest are row writes/projections |
| 6 | `grep -rn 'IncludeUnavailable'` | 23 lines (each filter-relevant one is in the tables) |
| 7 | `grep -rnE '\.(DeleteChunks\|UpdateChunks)\('` outside `internal/engine/` | 56 call sites; every condition read (table D) |
| 8 | `grep -rnE '"exists"\s*:'` outside `internal/engine/` | positive `exists compile_kwd` at `compiled_knowledge.go:78`, `compiled_serve.go:142`, `reader.go:338` (doc-scoped); the other hits are `must_not` |
| 9 | `grep -rnE '"scope_kwd"\s*:\s*"doc"'` | filter uses `writer.go:1898` (+`type_kwd` wiki_page), `datasetnav.go:508` (nav roles); rest are row writes |
| 10 | API reach: `c.Query("kind")`, `KnowledgeCompilationScope` | `handler/dataset.go:1157` (DB-only, see below), `handler/dataset_artifact.go:525`, `service/dataset/search.go:39,334,429` |
| 11 | `codegraph callers datasetsHaveCompiledKnowledge`, `toolsForRun`, `NewWikiMapVersionStoreWithVectorSizeResolver` | 1 non-test caller each for the first two (`toolsForRun` <- `agent.go:760`); store has 5 non-test constructors (`wiki_dirty_fork.go:279`, `fork_compile_run.go:181`, `knowledge_compiler_wiring.go:733,899`) |

A missed site would be a filter whose kind key is built from a constant or key set elsewhere. Constants were followed
(`compileKwdWiki*` `writer.go:1639-1645`, `CompileKwd*` `datasetartifact/service.go:44-50`, `compileKwdForVariant` `writer.go:1657`);
none builds a key by concatenation. Callback or method-value construction of a condition was not searched with Serena.

## A. Filters that name a compile kind (verdicts: MWE = MATCHES-WITH-EFFECT, MH = MATCHES-HARMLESS, EX = EXCLUDED, UN = UNSURE)

| # | file:line | function | op | other narrowing keys | residue can match | effect | verdict |
|---|---|---|---|---|---|---|---|
| A1 | `agentic_rag/compiled_knowledge.go:77-81` | `datasetsHaveCompiledKnowledge` (<- `toolsForRun` `:101` <- `Run` `agent.go:760`, `engine.Get()`) | search, Limit 1, existence probe | `exists: compile_kwd`, `KbIDs`, `IncludeUnavailable`. No `doc_id`, role, `available_int` | YES on ES, OpenSearch, Infinity, OpenGauss (field present; this is `engine.Get()`, and the MAP rows are written through `engine.CompileStore(eng)` which is the same engine except on the Qdrant router, `compile_store.go:19-27`; engines other than Qdrant: INFERRED). On the Qdrant router (lead-verified, see "Lead verification"): NO on fork-profile datasets (bounded surface refuses `exists`, probe false, pinned by X9P93c); YES on upstream-kind datasets (ChunkStore surface translates `exists`, no availability default). | A dataset whose only compiled rows are residue reports "has compiled knowledge"; compiled-knowledge tools are added to the agent (`:101-107`). Nothing is returned, counted or changed. | **MWE** (minor, behavioural; non-Qdrant engines and lab upstream-kind datasets) |
| A2 | `agentic_rag/compiled_serve.go:139-150`, used `:165-173` | `buildCompiledFilter` / `fetchCompiledProducts` | search | `exists: compile_kwd`, `source_chunk_ids IN recalled ids`, optional `compile_kwd IN env kinds` (`common/environments.go:597`), optional `entity_type_kwd`; `IncludeUnavailable` | Only if a recalled chunk id equals the residue's `source_chunk_ids` (chunk ids are `xxhash(text+docID)`, `pipeline_executor.go:760-770` comment; a deleted doc's chunks are not recalled), and if kinds include `wiki` the rewrite also matches. | Even then `parseCompiledRow` (`:201-222`) drops it: the extract payload is `wikiExtract{entities,concepts,claims,relations,topics,mode}` (`wiki/wiki.go:119-126`), with no `name`/`description` key; the active payload is `{chunks,plan}` (`wiki.go:128-131`). | MH (read) |
| A3 | `service/dataset/search.go:553-566`, applied `:429` | `knowledgeCompilationFilter` (dataset search API, `knowledge_compilation_scope`, `include_compiled_chunks`) | ranked search | scope `all`: no filter; `document`: `or[must_not exists compile_kwd, scope_kwd=doc]`; `dataset`: `or[..., scope_kwd=dataset]`. `RetrievalService.Search` then sets `available_int=1` when the filter has none (`nlp/retrieval.go:865-868`) and adds `kb_id`/`doc_id` (`GetFilters` `:1198-1215`). | No: explicit `available_int=1` on every engine | none | EX (`available_int=1`, `retrieval.go:866-868`) |
| A4 | `service/datasetartifact/structure_graph.go:984-1004`, `:1038-1045`, `:1064-1070` (route `GET .../artifacts/structure?kind=`, `handler/dataset_artifact.go:525`) | `GetDatasetStructure` | count, aggregate, keyword subgraph | `knowledge_graph_kwd`, `scope_kwd=dataset`, `compile_kwd=Canonical(kind)`, `compilation_template_ids`. User `kind` passes `resolveDatasetStructureKind` (`:723-739`): graph, mind_map, session_*, timeline only (`structure_kinds_lab.go:5`); `wiki` -> 400 | No | none | EX (`knowledge_graph_kwd`, `scope_kwd=dataset`, kind whitelist) |
| A5 | `datasetartifact/structure_graph.go:1139-1143` | `resolveGraphBucket` legacy scope | search | `compile_kwd=<own row kind>`, `must_not exists compilation_template_ids`, inside a `knowledge_graph_kwd` bucket search | No | none | EX (`knowledge_graph_kwd` from `:1062-1070`) |
| A6 | `ingestion/knowledge_compile/writer.go:885-890` | `mergeExistingStructureBuckets` | search | `kb_id`, `scope_kwd=dataset`, `compile_kwd IN structure kinds`, `knowledge_graph_kwd IN entity,relation` | No | none | EX (`scope_kwd`, `knowledge_graph_kwd`) |
| A7 | `writer.go:1126-1131` | structure meta check | search Limit 1 | `kb_id`, `scope_kwd=dataset`, `compile_kwd=<marker kind>`, `knowledge_graph_kwd IN entity,relation` | No | none | EX (same) |
| A8 | `writer.go:1140-1148` | structure meta cleanup | **delete** | `kb_id`, `scope_kwd=dataset`, `compile_kwd=<kind>`, `knowledge_graph_kwd=kg_build_meta`; kind from `structureMarkers` (`:1174-1200`) | No | none | EX (`knowledge_graph_kwd=kg_build_meta`, `scope_kwd=dataset`) |
| A9 | `writer.go:1787-1796`; used `:1841-1844` (`datasetArtifactIDs`->`datasetArtifactRows` `:1816`), `:2085` (`dropWikiGraph`) | `wikiGraphDeleteFilter` | search (history ids) + **delete** | `kb_id`, `compile_kwd IN wiki_entity, wiki_relation, wiki_page_graph` | No: the wiki roles rewrite to `compile_kwd=wiki AND type_kwd=wiki_entity\|wiki_relation` or exact role; residue `type_kwd` is `wiki_map_*`. `wiki_page_graph` is exact. | none | EX (rewritten `type_kwd` role) |
| A10 | `ingestion/knowledge_compile/reader.go:684-699` | `SearchSimilar` | kNN | `available_int=1`, `compile_kwd=wiki` for the wiki variant (`writer.go:1657-1661`), `type_kwd=wiki_page`, dense match | No | none | EX (`available_int=1`, `type_kwd=wiki_page`) |
| A11 | `dataset/search.go:554` ordinary leg; `agent/tool/retrieval_nlp.go:505,539`; `agentic_rag/bm25_service.go:109`; `grep_service.go:170,258` | ordinary-chunk retrieval, BM25, grep | search | `must_not exists compile_kwd` (+ `available_int=1` at `grep_service.go:166-170`) | No: the exclusion drops the residue (intended) | none | EX (`must_not exists compile_kwd`) |
| A12 | `service/chunk/chunk.go:1121`, `:1968` | chunk list; next chunk order | search | `doc_id`, `must_not exists compile_kwd` (`:1968` + `exists doc_type_kwd`) | No | none | EX (`doc_id`, `must_not`) |
| A13 | `engine/qdrant/fork_reads.go:64`; `forkquery/shapes.go:246-266` | fork chunk list / retrieval leaves | scroll/search | `doc_id`, `is_empty compile_kwd` (or empty-required lists) | No | none | EX (`is_empty compile_kwd`) |
| A14 | `datasetartifact/service.go:223`, `:1824`, `:1861`, `:1900`, `:1918` | skill existence/list/read/delete reads | search | `compile_kwd=skill_all` (+ `kwd`) | No (exact, not wiki) | none | EX (value `skill_all`) |
| A15 | `service/nlp/datasetnav.go:942-947`, `:982`, `:1133`, `:1158`, `:1401`, `:1527`, `:1769`, `:1807` | nav upsert/read/update | search, update | nav `type_kwd`; `compile_kwd` only `tree`/`page_index` (validated `:946`) | No | none | EX (`type_kwd` nav roles, kind whitelist) |

## B. Wiki-role filters without the `compile_kwd` key (they still run through the rewrite)

| # | file:line | function | op | keys | residue can match | effect | verdict |
|---|---|---|---|---|---|---|---|
| B1 | `wiki_map_store.go:56-61`, `:190-199` | `GetWikiMapActiveState`, `GetWikiMapVersions` | search | `id IN keys`, `type_kwd=wiki_map_*`, `available_int=0` | Yes, by design: these are the residue's own readers | keyed by hashed doc id; a deleted doc's keys are never asked again (register, `wiki_map_cache.go:48-86`, not re-read) | MH |
| B2 | `knowledge_compiler_wiring.go:666-676` | `clearWikiActiveStates` | **delete** | `kb_id`, `type_kwd=wiki_map_active`, `available_int=0`, `source_doc_ids=[doc]` | Yes: the active row of the document being compiled | intended cleanup of a live doc; a deleted doc is never compiled again | MH |
| B3 | `writer.go:1387-1403` (`stripSources`; via `StripMergedSources`, `StripStructureSources`) | update + delete | `available_int=1`, `source_doc_ids IN docs`, (+`scope_kwd=dataset`, `knowledge_graph_kwd`) | No | none | EX (`available_int=1`) |
| B4 | `writer.go:1988-2007` (`DeleteMergedForVariant`, empty variants) | delete x2 | `kb_id` + `or[type_kwd nav; type_kwd wiki_page,wiki_section AND available_int=1]`; then `kb_id`+`scope_kwd=dataset` | No (residue `scope_kwd=doc`, `available_int=0`, other role) | none | EX (`type_kwd`, `available_int=1`, `scope_kwd=dataset`) |
| B5 | `writer.go:2018-2026` (wiki variant); `:2038-2062` (structure/nav) | delete | `kb_id`, `available_int=1`, `type_kwd IN wiki_page,wiki_section` / `scope_kwd=dataset`+`knowledge_graph_kwd` / nav roles | No | none | EX (same keys) |
| B6 | wiki page reads: `writer.go:566-572`, `:2118-2128`; `datasetartifact/service.go:215,263,330,452,524,673,744,1296-1297,1464` (all `type_kwd=wiki_page|entity|relation` + `available_int=1`), `:202`, `:1193` (`type_kwd` only); `wikisearch/engine_service.go:53-60` | search/count/group | `type_kwd` wiki role (+ `available_int=1`) | No (role differs) | none | EX (`type_kwd` role) |
| B7 | `file_commit.go:1302`; `datasetartifact/service.go:269,334,1168,1196` | `page_type_kwd` filters (`page_type` is a user parameter of the wiki list route) | search | `type_kwd=wiki_page` + `page_type_kwd`/`entity_type_kwd` | No (residue lacks both fields) | none | EX (`type_kwd=wiki_page`) |
| B8 | `knowledge_compiler_wiring.go:507-517`, `:1219`, `:1272`, `:1296-1301`; `writer.go:1892-1900` | wiki dirty-compile page reads | search | `type_kwd` wiki_page/section (+ `doc_id`, `available_int`, `scope_kwd=doc`) | No (role) | none | EX (`type_kwd`) |
| B9 | `wiki_contribution.go:109-115`, `:152-158`; delete `:244-258` | contribution state read/clear | search; delete | `type_kwd=wiki_contribution_state`, `available_int=0` / `id` | No (role) | none | EX (`type_kwd`, `id`) |

## C. Selects of `compile_kwd` under an exact document id

The residue's `doc_id` carries a `wiki_map_cache:` / `wiki_map_active:` prefix, so an exact-id filter does not reach it
unless a caller passes a prefixed id; none was found (doc ids come from the document table or the live task).

| file:line | function | op | narrowing | verdict |
|---|---|---|---|---|
| `ingestion/knowledge_compile/reader.go:193`, `:248-250`, `:338` | `LoadDocProducts`, `loadDocProductTypes`, `loadDocProductsBatch` (+`exists compile_kwd`) | search/group | `doc_id` | EX (`doc_id`) |
| `reader.go:428`, `:403`, `:464` | merged wiki page loads | search | `:428` `available_int=1`+`scope_kwd=dataset`+`type_kwd=wiki_page`; `:403` `id`+`available_int=1`+`scope_kwd=dataset`; `:464` `available_int=0`+`type_kwd=wiki_page`+`slug_kwd` | EX (`type_kwd`/`scope_kwd`/`id`) |
| `ingestion/task/pipeline_executor.go:907` (`loadCompiledState`) | list | search | `doc_id` | EX |
| `pipeline_executor.go:775`, `:1044`, `:1086`; `forkrun/enrich.go:415`; `fork_compile.go:238` | in-memory checks on rows already read by doc | none (no query) | n/a | not a condition |
| `knowledge_compiler_wiring.go:402-416` | source chunks | search | `doc_id`, `available_int=1` | EX |
| `fork_compile.go:215-238` | fork source | search | `doc_id` | EX |
| `service/document/knowledge_compile_status.go:37-60` | status | group | `doc_id`, `RequireAnyField` | EX |
| `service/document/wiki_refresh.go:90`, `:182` | refresh/ids | search | `doc_id`, `IncludeUnavailable` | EX |
| `service/document/document_parse.go:1106` | delete scan | search | `doc_id` | EX |
| `agentic_rag/tool_navigate_structure.go:214-218` | structure read | search | `doc_id`, `knowledge_graph_kwd` | EX |
| `agentic_rag/compiled_evidence.go:290-306`, `:500-526` | claims | search | `entity_type_kwd=claim`, `scope_kwd`, `source_chunk_ids`, `doc_id` | EX |
| `agentic_rag/kg_service.go:400-450` | KG rows | search | `knowledge_graph_kwd`, `scope_kwd`, `doc_id` | EX |
| `forkrun/purge.go:290` | image refs | search | `doc_id` | EX |

## D. Update and delete completeness (sweep 7: 56 call sites outside `internal/engine/`)

Condition keys per site; none names a wiki kind except A8/A9/B2 above. Dataset-wide conditions with no kind key are
marked: they reach the residue but by design (drop dataset) or inertly.

| site | condition keys | residue reached | verdict |
|---|---|---|---|
| `forkrun/purge.go:156`; `service/connector.go:1382`; `document/document_crud.go:755,760`; `dataset/crud.go:1269`; `user_delete.go:612,625`; `chunk.go:1886` | `doc_id` (exact) | No (prefixed doc ids) | EX (`doc_id`); this is the RC-775 origin |
| `service/user_delete.go:588`; `handler/dataset.go:1046` (graph kinds + `kb_id`) | `kb_id` only (drop dataset); `knowledge_graph_kwd IN graph,subgraph,entity,relation,community_report` + `kb_id` | `user_delete.go:588`: yes, by design (dataset removal). `dataset.go:1046`: no. | MH / EX (`knowledge_graph_kwd`) |
| `service/dataset/update.go:713` | `kb_id` only, update pagerank on every row | yes: residue gets a pagerank field | MH (inert field) |
| `update.go:715` | `exists pagerank` remove | only rows carrying pagerank | MH |
| `ingestion/service/doc_state.go:150`; `pipeline_executor.go:292,980`; `fork_compile_run.go:222`; `knowledge_compiler_wiring.go:642`; `wiki_contribution.go:245`; `writer.go:184,851,1101,1491`; `document/wiki_refresh.go:230`; `datasetartifact/service.go:791,1775,1936`; `nlp/datasetnav.go:1273,1489,1856` | `id IN ...` (+`kb_id`, some `doc_id`, `available_int`, `scope_kwd`, `type_kwd`) | only if the id list names a residue id; ids come from searches in A/B/C | EX (`id`) |
| `document/wiki_refresh.go:272` | `doc_id`, `kb_id`, `available_int=0` | No (prefixed doc id) | EX (`doc_id`) |
| `datasetartifact/service.go:564,953`; `writer.go:272,1460`; `datasetnav.go:1019,1464,1663,1809,1962`; `chunk.go:1448,1500,1754`; `chat_session.go:1016`; `memory.go:1057,1212`; `document_dataset_update.go:1279`; `wiki_refresh.go:61` | `id` (+`kb_id`/`doc_id`) updates | No | EX (`id`) |
| `writer.go:1990,2001,2020,2046,2058,2085`; `knowledge_compiler_wiring.go:667`; `wiki_contribution.go:253`; `writer.go:1148` | A8, A9, B2, B4, B5, B9 | see above | EX / MH |

## Lead verification (2026-12-16): A1 on the lab's Qdrant router, by dataset profile

The A1 row's "NO on Qdrant" holds for fork-profile datasets (the lab default) and is wrong for upstream-kind
datasets. The enumerator inferred the verdict from `parseChunkCondition`; the router decides the surface first.

- `forkQdrantRouter.Search` (`engine/fork_qdrant_router.go:262-277`) asks `surfaceOfScope` (`:226-243`):
  - every dataset fork-profiled (`dao.ForkAll`) → `surfaceBounded` → the bounded DocEngine, whose `searchFilter` /
    `parseChunkCondition` refuse `exists`. The probe errors and answers false. Pinned live by
    `agentic_rag/rc650_x9_qdrant_integration_test.go` X9P93c (`:100-101`: router probe false on a fork dataset; control
    `:107-108`: the same planted row is found through `engine.CompileStore`).
  - no dataset profiled (`dao.ForkNone`, a `?dataset_kind=upstream` create) → `surfaceUpstream` → `r.store.Search`
    (the ChunkStore).
- `ChunkStore.Search` (`qdrant/chunkstore_search.go:254`) scopes each target with `datasetFilter(req.Filter, ds)`
  (`:231`), and `translateCondition` turns `exists` into `must_not is_empty` (`chunkstore_filter.go:97-102`). No Qdrant
  search path reads `IncludeUnavailable`, and neither `planSearch` nor `datasetFilter` adds an `available_int`
  default (`IncludeUnavailable` occurs in `internal/engine/qdrant` only in a comment, `docengine.go:389`).
- So on an upstream-kind lab dataset (and, INFERRED, on ES, OpenSearch, Infinity and OpenGauss) the residue makes the
  probe true. On a fork-profile lab dataset the probe is false whatever is stored (by RC-650 X9 design).

Baseline (read, not run): the probe can only change because of RC-775 when residue is a dataset's *only*
`compile_kwd` rows, that is after its last Wiki document is deleted.
- The A-D after-snapshot (`ragflow-go-lab/build-wp17/u7deploy-evidence/v6/ad/snap_after.json`, 72 rows, 67 with
  `compile_kwd=wiki`) still holds 5 live documents. It confirms the shape: d6 (`16f12e7c…`) lost its
  `wiki_contribution:` row and kept its `wiki_map_active:` and `wiki_map_cache:` rows. It cannot answer the
  last-document case.
- Open: whether the dataset-level merged rows (`doc_id = kb_id`, `wiki_page`/`wiki_entity`/`wiki_relation`/
  `wiki_section`) survive the last document's delete. If they do, the probe is true without RC-775 and A1 adds nothing.

`service/dataset/compilation_status.go` (the "compilation status" route, `handler/dataset.go:1157`): MySQL only.
`countCompilationStatusEntries` (`:142-157`) calls `dao.CountKnowledgeCompileEntries` /
`dao.ListKnowledgeCompileEntries`, and the file has no engine read. It is not a chunk-store count. Cleared.

## Sites with effect

1. **A1** (`agentic_rag/compiled_knowledge.go:77-81`): `exists: compile_kwd` + `IncludeUnavailable`, no role/doc/availability. On ES, OpenSearch,
   Infinity and OpenGauss a dataset whose only compiled rows are residue is reported as compiled, and the compiled-knowledge tools are injected.
   Behavioural only. This is the only site where the residue changes a result. On the lab's Qdrant router it reaches
   upstream-kind datasets only; fork-profile datasets refuse the probe (see "Lead verification" above).

No dataset-scoped Wiki count, list, aggregate or delete matches the residue. Every filter-delete is keyed by `id`,
`doc_id`, `type_kwd`, `scope_kwd`, `knowledge_graph_kwd` or `available_int=1`; the two dataset-wide conditions
(`user_delete.go:588`, `update.go:713`) carry no kind key and are by design or inert.

## Tally

By table row (grouped rows count once; D rows group several call sites):

| verdict | rows | which |
|---|---|---|
| MATCHES-WITH-EFFECT | 1 | A1 |
| MATCHES-HARMLESS | 6 | A2, B1, B2, D `user_delete.go:588`, D `update.go:713`, D `update.go:715` |
| EXCLUDED | 53 | A3-A15 (13), B3-B9 (7), C (13 query rows), D (9 rows incl. `handler/dataset.go:1046`, doc_id, id and the A8/A9/B2/B4/B5/B9 row) |
| UNSURE | 0 | none by match question (open assumptions below) |

(C also has 1 row of in-memory checks that build no condition; not counted.)

## Open / UNSURE

- No site is UNSURE on the match question. The assumptions below are what the verdicts rest on.
- A1 engine split rests on: engines other than Qdrant sharing the store between `engine.Get()` and `CompileStore` (INFERRED from `compile_store.go:19-27`),
  and, on the Qdrant router, on the dataset's profile: refused on fork-profile (pinned by X9P93c), matched on
  upstream-kind (lead-read, not run). Also open: whether the merged rows survive a dataset's last document delete.
- A8: `structureMarkers` yields `wiki` only if a `kg_build_meta` row has `compile_kwd=wiki`; the marker writers were not each read (grep found none).
- OceanBase, Vastbase and SereneDB filter builders do not call `CompilationFilter` (sweep 2); no site above depends on their kind rewrite except A1 (plain `exists`).
- Callback/method-value construction of conditions was not searched with Serena; every condition found is a map literal in the files above.
- This file sits at the brief's `docs/develop/audits/` path (untracked), not the scratchpad.
