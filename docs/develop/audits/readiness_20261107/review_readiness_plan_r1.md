# Review: readiness_plan.md, round 1 of 2 (2026-11-07)

Reviewer: codex gpt-6.1-sol (profile: default), TIER regular. Every finding below was re-checked against the code by
the codex-code-reviewer agent; F9-F12 come from the agent's own spot-checks, not from Codex. Raw Codex output:
`/tmp/claude-1000/-home-jo-rf-ragflow-go/a65a56b5-e316-4d81-b4ca-23edb48eaddb/scratchpad/codex_readiness_r1.out`.
Read-only: Codex ran with `-s read-only`. Afterwards `git status` showed one new untracked file,
`handover_r72_readiness.md`. The read-only sandbox blocks Codex writes, so another session most likely created it.

## Impact checked

CodeGraph index present (Codex: "CodeGraph is initialized").

| Symbol / surface | Tool | Found |
|---|---|---|
| Qdrant `DocEngine.InsertChunks`, `CreateChunkStore`, `Search`, `DeleteChunks`, `UpdateChunks`, `RunSQL` | CodeGraph explore/node/callers/impact (Codex); Read (agent) | Insert/CreateChunkStore/RunSQL reject (`docengine.go:82-98`); Search serves only `{doc_id}` lifecycle reads and rejects MatchExprs (`:355-380`); Delete/Update accept a fixed shape set. Impact reaches compile storage, dataset navigation, chunk edits, connectors, memory and skill indexes. |
| `engineWriter.datasetStructureSupported` and service `datasetStructureSupported` | CodeGraph node/callers (Codex); Read (agent) | Two guards: `knowledge_compile/writer.go:182-194` and `service/dataset_structure_graph.go:670-678`, read at `:986`. |
| `defaultRunDocumentTask` | CodeGraph + Serena refs (Codex) | Fork-profile branch returns at `ingestion_service.go:1290-1293`, before the pipeline executor and compile staging. Assigned as the `runDocumentTask` callback. |
| `forkRefusals` | CodeGraph (Codex); Read (agent) | Refusals at `chat_fork.go:339-346` (no-store, pass-all-history, `llm_id`) are outside WP4's lift list. |
| `NewForkGuard` writers | grep for the literal (agent) | Guards on chat_pipeline, chat_channel, chunk, dataset, nlp retrieval, agent retrieval_nlp/dataset_navigation, dify, document PATCH; `ErrForkPipeline` at `dataset/fork_routes.go:210`. |
| Upstream doc-engine consumers outside datasets: `MemoryMessageService`, `SkillIndexer`, `wikisearch.engineWikiService`, `nlp/datasetnav` | grep for `InsertChunks`/`CreateChunkStore` literals (agent); not CodeGraph | `memory_message_service.go:392`, `skill_indexer.go:934`, `datasetnav.go:879,933,958,1331`, `wikisearch/engine_service.go:54,104`. |
| Router, agent, search apps, TTS (`chat_audio.go`), sessions, connectors | CodeGraph node (Codex); ls (agent) | The surfaces exist. WP3-WP5 and WP11 cover the integrations they name. Memory, skill spaces and custom ingestion pipelines are not named anywhere. |

Gap: the agent's reach check for the memory/skill/wiki/nav writers used grep. A CodeGraph `impact` on
`DocEngine.CreateChunkStore` and `InsertChunks` belongs in WP1's enumeration.

## Findings

| # | UNIT | VERDICT | Sev | REASON | EVIDENCE | SCOPE | Status |
|---|---|---|---|---|---|---|---|
| F1 | Q1 scope: upstream memory and skill spaces | FAIL | High | The lab is Qdrant-only, and Qdrant rejects `CreateChunkStore`/`InsertChunks` for every index. Upstream memory (message store and search) and skill-space search create and write their own tenant- or space-level indexes, so both fail on the cutover stack. No WP names them. WP1 scopes `InsertChunks` "for fork-profile datasets" only. | `docker/compose.go-lab.yml:1`; `qdrant/docengine.go:82-87`; `memory_message_service.go:385-394`; `memory.go:1342,1622` (Search with match exprs); `skill_indexer.go:934`; `handler/skill_search.go:192-202`; `readiness_plan.md:39` | WP1 (non-dataset collections, Search match shapes) plus a new memory/skills slice and acceptance cell | VERIFIED |
| F2 | Q1 scope: wiki search and dataset navigation writers | CONCERN | Medium | `wikisearch` reads through `DocEngine.Search` with match/filter shapes that Qdrant rejects. The `datasetnav` builder writes nav/cluster rows through `InsertChunks`. WP2 "wiki" and WP3 "dataset_navigation" name the compile and read halves, but not these engine paths. The plan's "lookup table items 1-11" is not in the repo, so coverage cannot be checked. | `service/wikisearch/engine_service.go:54,104`; `service/nlp/datasetnav.go:879,933,958,1331`; `readiness_plan.md:39-41` | WP1 enumeration: list every non-dataset `InsertChunks`/`Search` caller (CodeGraph impact) | SUSPECTED (reach not traced end to end) |
| F3 | Q1 scope: custom ingestion pipelines and `paper` | FAIL | High | Creating a fork dataset with a non-empty `pipeline_id` is refused, and fork documents bypass the upstream pipeline executor. No WP schedules custom ingestion canvases on fork datasets. WP6's list of upstream chunkers leaves out `paper`, an upstream builtin. | `dataset/fork_routes.go:210-212`; `ingestion_service.go:1290-1293`; `ingestion/pipeline/builtin_registry.go:28` (`paper`: 4); `readiness_plan.md:44` | WP6 (+`paper`), dataset admission, ingestion dispatch; needs a design for pipeline canvases vs the fork parse path | VERIFIED |
| F4 | Q1 scope: API completion options | FAIL | Medium | Three refusals are outside WP4's lift list: `store_history_messages=false`, `pass_all_history_messages` and the per-request `llm_id` override. Upstream Go supports them and so does the fork's chat API. WP5's alias work does not restore them. | `chat_fork.go:339-346`; upstream `handler/chat_session.go:168,175,267`, `service/chat_session.go:1625`; `vision_sidecar/vendor/api/apps/restful_apis/chat_api.py:1701-1710,1768-1773` (Codex) | WP4 lift list and size; WP5 acceptance | VERIFIED (Go side read; Python lines per Codex) |
| F5 | Q5: GraphRAG without community reports | FAIL | High | §1.5 measures only against upstream. The fork's GraphRAG (A1 52-54, in scope under rule 2) produces community reports and retrieves them for `use_kg`. Fresh deployment copies no graph data, so without a producer the fork feature is absent. | `readiness_plan.md:20-23`; `vendor/rag/graphrag/general/index.py:2046-2060` (CommunityReportsExtractor); `vendor/rag/graphrag/search.py:309-328` (`_community_retrieval_`) | WP2 (community-report build + storage via WP1) and WP4 `use_kg`; scripted/local-model pins; resize WP2 | VERIFIED |
| F6 | Q5: R10 cut under D11 | FAIL | Medium | R10 is not only a prod-data layout. It covers settings that are refused at runtime: legacy `tenant_vision_retrieval_id` models and sparse modes or models other than SPLADE. Re-creating datasets on jina-v4 avoids converting old data, but a new dataset can still choose those settings. D11 would remove a fork capability, which rule (2) does not allow. | `vision_sidecar/canonical_plan.py:354-365`; `status_A5.md:69`; `readiness_plan.md:26-27,131` | Drop the D11 cut option, or have the operator explicitly retire those settings, ideally removing them from the settings UI as well | VERIFIED |
| F7 | Q5: `sql` as a named refusal | CONCERN | Medium | The reason given is wrong. The fork itself, also on Qdrant, refuses SQL (`qdrant_conn.py:2000-2001`), and every upstream engine has SQL retrieval. The capability is lost because the lab chose Qdrant, not because "upstream cannot serve it". Under rule (2) that is a scope exception the operator has to grant: BP (rule 4) cannot drop scope. Otherwise it needs a design and a size, for example SQL over the MySQL-side rows. | `readiness_plan.md:24-25,130`; `qdrant/docengine.go:97-98`; `vendor/rag/utils/qdrant_conn.py:2000-2001`; `engine/elasticsearch/sql.go:89-105` (Codex) | §1.5 and D10: state that this is an operator scope exception, or add a WP row with a size | VERIFIED |
| F8 | Q1/Q5: D6 makes fork behaviour conditional on upstream | FAIL | Medium | D6 keeps the pinned deviation (cancel on disconnect, no partial persist) if upstream also cancels. A1 24 and 76y are fork features: the fork persists in a detached task. Rule (2) requires them whatever upstream does. | `readiness_plan.md:42,126`; `status_A1.md:42,96`; `chat_fork_stream.go:108-122,185` | D6 row: implement unconditionally in WP4 (already sized there) | VERIFIED |
| F9 | Q2: WP1 names one of two structure guards | FAIL | Medium | WP1 changes only the writer's guard. A separate service-side guard still rejects Qdrant before dataset-structure reads and deletes, so compiled structures stay unreadable through the API. | `knowledge_compile/writer.go:182-194`; `service/dataset_structure_graph.go:670-678,986-988`; `readiness_plan.md:39` | WP1: both guards plus an API read-back pin | VERIFIED |
| F10 | Q3: tag freeze is not gated on all feature WPs | FAIL | Medium | WP14 depends on "WP2-WP7, WP5; WP10", and WP15 on WP13 and WP14. WP8, WP11 and WP12 hold required rows (vendored tests, connectors/syncer, register items) but gate neither. After the freeze only register fixes are allowed (risk 8, D13), so required feature work could miss the cutover build. | `readiness_plan.md:46,49-53,68-71,113,133` | Dependency column and §3 diagram: tag freeze waits for WP8, WP11 and WP12, plus WP9 (directly or via WP10) | VERIFIED |
| F11 | Q3: second critical chain not stated | CONCERN | Low | WP3 → WP9 → WP10 sums to 31 agent-days, the same as WP0 → WP1 → WP2 (4.5 + 10 + 16.5 = 31). Both feed the freeze, and WP10 also needs an operator browser pass. §3 names only one longest chain. | `readiness_plan.md:41,47,48,52,67-75` | §3 text: two co-critical chains; start WP3 as early as WP1 | VERIFIED (arithmetic) |
| F12 | Q4: missing schedule risk, upstream merges | CONCERN | Medium | The window is 3-7 months. The last upstream merge (rc2 → rc3, D15) needed a reviewed merge plan, two astra rounds and a redeploy. Upstream v1.0 GA and later releases will land in the window, and rule (2) is "every upstream Go capability", a moving target. The plan has no WP or risk row for upstream merges or for the scope they add. | `git log`: `5b8b2c0d4` (rc3 merge plan r2, astra r1 NO-SHIP), `0aef34f67`, `c71bb283b`; `readiness_plan.md:102-115` (no rebase row) | §5 risk row + a recurring WP (per-merge budget) or a pinned upstream base for the cutover | VERIFIED |
| F13 | Q4: growth allowance applied only to the pessimistic case | CONCERN | Low | §2 expects rows to grow on enumeration (+15%, total 182), but the optimistic and expected scenarios use 158. With F1-F8 now adding scope, the expected case should use the grown figure: 182 / 10 per week + 2 weeks ≈ 20.2 weeks, about 2027-03-29 instead of 2027-03-12. | `readiness_plan.md:55-56,91-95` | §4 table, recomputed after the scope fixes | VERIFIED (arithmetic) |

Sizing (Q2): Codex and the agent both find no >2x error in WP1, WP2, WP4 or WP6 as scoped. The cited blockers are
real: `docengine.go:85` InsertChunks reject, `:355-380` Search shapes, `COVERAGE.md` text_lexical refusal,
`ingestion_service.go:1290-1293` fork early return. The scope additions above (F1, F3, F4, F5) add work on top. F1 and
F5 together plausibly add 5-10 agent-days to WP1/WP2 (judgment), so re-size those WPs after the fixes.

## Verified clean

- WP1 code claims: Qdrant InsertChunks/IndexDocument/RunSQL reject; filtered Search limited to `{doc_id}`; writer guard
  at `writer.go:182-194` lists only infinity/elasticsearch.
- WP2 trigger claim: `ingestion_service.go:1288-1293` is the fork-profile early return before canvas/compile.
- WP3/WP5 anchors exist: `forkquery/route/route.go:95` `Shell.Serve`; `chunk/chunk.go:150` `RetrievalTest`;
  `dao.ErrForkChat` on chat_pipeline/chat_channel guards.
- WP4 refusal list matches `forkRefusals` for the 12 named lifts.
- WP sum = 158.0; scenario dates follow from the stated rates.
- Q4 method (three scenarios, J labels, re-ingest excluded and flagged as risk 1) is sound apart from F12 and F13.

## Tests touched

None (plan review).

## Verdict

**REWORK.** The method and code anchors hold. Scope is incomplete against rule (2): upstream memory and skill spaces
(F1), custom pipelines and `paper` (F3), API completion options (F4) and fork community reports (F5) are missing. Three
of the interpretive calls (F6, F7, F8) use upstream behaviour or BP to drop scope that rule (2) keeps. The freeze gate
(F10) lets required WPs miss the cutover build. Fix these, re-size WP1/WP2/WP4/WP6 and recompute §4. Round 2 then
checks only those deltas.
