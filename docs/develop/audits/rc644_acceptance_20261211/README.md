# RC-644 §4 acceptance on the live lab binary (2026-12-11, lab session)

Binary `214c2c5d6b96108a` in api, ingestor and admin (checked before the run). No live LLM: every model call went
to the chat stub in script mode. The run was `rc644acc`, with no default reply, so a miss would have failed loudly.
Result: 10 requests, 10 hits, 0 misses (`res/stub_end.txt`). Embedding model: the lab's
`jinaai/jina-embeddings-v4@default@HuggingFace`, pinned in every template config and dataset. Scripts: `build.sh`,
`lib.sh`, `rows.sh`, `browser_rc645.py`, `stub_script.json`. Ids: `res/ids.env`. Qdrant was read only through the
qdrant-go container IP.

Fixture (throwaway, upstream kind, pipeline canvases from the F9 recipe):

| Dataset | Language (MySQL read-back) | Binding | Document |
|---|---|---|---|
| W `15a1a955…` | English | canvas pinned to one wiki template id (F9 stub replies) | `kestrel.txt` |
| S `4e6b3c53…` | English | canvas with `compilation_template_group_id` → [knowledge_graph, timeline] (builtin configs plus `llm_id`/`embedding_model`) | `doc_struct.txt` |
| C `66e33474…` | Chinese | group → [knowledge_graph] | `doc_zh.txt` |

All three documents parsed (progress 1, 1 chunk each), and all three compile rows reached `completed`. The group
path (several templates on one canvas) works at runtime.

## Results

| Step | Check | Result |
|---|---|---|
| 1 U8 runtime compile | `GET /datasets/S/artifacts/structure?kind=knowledge_graph` / `timeline` | **PASS**: code 0; graph 3 entities and 2 relations, timeline 4 and 3 (`res/step1_S_*.json`) |
| 2 P0 runtime (G2) | delete W's only document (a wiki-only batch with a deleted document) | **PASS**: the `doc_deleted` batch was claimed, `batch merge complete deleted_docs 1`, acked, state `completed` within 1 s; 0 `unsupported on doc engine` lines (the literal is the guard's message at `writer.go:380` and `structure_graph.go:694`) |
| 3 RC-645 re-check | timeline view populated, then a keyword with no match (`browser_rc645.py`) | the populated timeline showed 4 nodes (`res/browser/p1_timeline.png`). After `nonexistentzq` the pane showed "The pipeline compiler is not configured, or no artifact was extracted." with 0 x6 nodes and the template selector gone (`p2_nomatch.png`). **No stale graph**; see below |
| 4 log scan and smoke | api, ingestor and admin since the build start | 0 `unsupported on doc engine`, 0 `byte drift/traceback/panic`, 0 error-level lines. Positive control: 4 `Knowledge compilation completed` lines in the ingestor (`res/log_*_final.txt`). Retrieval smoke: Psychology, music and TCM each 200 with 30 chunks, FAILS=0 (`res/smoke_retrieval.txt`) |
| RC-648 runtime (extra) | delete S's only document | **PASS**: before, one `available_int=0` marker per kind (graph, timeline); after, 0 points in S's collection (`res/rows_S_*`) |

### Keyword cases (expectations written before the run: `res/keyword_expectations.txt`)

No keyword is a substring of an entity name, so the name scan finds nothing and the content fallback
(`fields_cover_rows`) serves the request. Each case ran on both routes, `artifacts/structure` and
`documents/:id/structure/graph`, with the same result on both.

| Case | Query | Result (seed first, then relation neighbours) |
|---|---|---|
| K1 foo-bar | `zorblax-veneer` | code 0, Orvanta Foundry |
| K2 -foo | `-quixel` | code 0, Lumen Pump (before RC-644, Qdrant refused a leading `-`) |
| K3 CJK on an English KB | `冷却` | code 0, Lumen Pump (the English analyzer segments CJK too: the stored row reads `热循环 冷却`) |
| K4 name-scan control | `Lumen` | code 0, Lumen Pump |
| K5 no match | `nonexistentzq` | code 0, none |
| K6 uppercase operator | `ORVANTA AND tartu` | code 0, no error |
| K7 non-English cell | `冷却技术` on C | code 0, 云帆水泵. The stored row is segmented (`热循环 冷却 技术`), so a raw single term would not match: the fallback query was tokenized |
| K8 non-English cell | `杭州` on C | code 0, 青松研究所 (description only) |

Limit of the non-English cell: the English and Chinese analyzers both segment CJK, so K7 shows that the query was
tokenized. It does not show which of the two analyzers did it. A mismatch that only changes how Latin terms are stemmed
is not covered.

## Observations (new register entries)

- **RC-645 does not reach the stale-graph state on this path in the lab.** A no-match document search makes
  `GetDocumentGraph` build empty template shells (`structure_graph.go:757-763`). The handler's
  `filterDocumentStructureSources` (`handler/dataset_artifact.go:179-191`) then drops them, and the response is
  `templates: []` with `total_entities: 0` (`res/kw_K5_doc.json`). `RepresentationContent` takes its
  `templates.length === 0` branch. The hook defect (`use-x6-graph.ts:69`) is still in the source, so RC-645 stays C.
  The no-match state is misleading in its own right (RC-660).
- **RC-659:** a deleted document's wiki MAP rows (`doc_id` `wiki_map_active:<doc>` and `wiki_map_cache:<doc>`,
  `available_int=0`) stay in the store after the delete batch (`res/rows_W_after_delete.json`).
- **RC-661:** on the dataset route, `template_name` carries the template id (`res/step1_S_*.json`). The document
  route shows the name.
- Already registered (dataset-delete orphans): after cleanup the 3 `knowledge_compile_docs` rows of the deleted
  datasets remain, idle (`res/post_cleanup_counts.txt`).

## Cleanup

Before the delete, the scheduler had 0 backlog and 0 inflight rows for the three datasets, and `wiki_document_dirty`
was empty (`res/pre_cleanup_sched.txt`). The stub run was ended. Then the datasets (success 3), the canvases and the
groups (soft delete, status 0) were deleted. After cleanup there were 0 canvases, 0 backlog and 0 inflight rows, and
no qdrant collection of the three datasets was left. The pre-existing `visual_graph_due` sentinel tasks on the test
datasets and the earlier smokes' groups were left as they were.
