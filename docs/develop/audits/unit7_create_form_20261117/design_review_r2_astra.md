# Unit 7 design v2 review, round 2 of 2 (astra) (2026-11-17)

Reviewer: codex gpt-6-astra (profile: default). Scope: `design.md` at `ea3da635e` (v2), diff against `cf091a881`
(v1.1), with `design_review_r1_astra.md` and `../seam_audit_20261114/all_dataset_decisions.md` at `1003adc56`
(defaults 5 and 6). Read-only; no builds, tests or service probes. Codex left the tree unchanged (`git status`).
Every finding was re-read at the cited lines by the reviewing agent. N5 comes from that check, not from Codex.

## Impact checked

CodeGraph index initialized and up to date. Tools: CodeGraph `explore/node/callers/callees/impact`; Serena
`find_referencing_symbols` for interface dispatch (it found `WikiQueryTool.InvokableRun` → `QueryPages` and compile's
`StripMergedSources` closure, both missing from CodeGraph's interface caller lists). Reviewing agent: grep for type
assertions on the engine and literals only.

| Symbol / mechanism | Tool | Callers, writers, readers checked |
| --- | --- | --- |
| Router, `InitDocEngine`, `DocEngine` | CodeGraph callers/impact/node | server init → global engine → dataset/document services, ingestion, retrieval, cleanup; every `docEngine.(...)` assertion (grep): `visualGraphWiper`, `indexedChunkProbe`, `forkEmbeddingStore`, `chunkPagerankAdjuster`, `regexpSearchable`, `VisionStore()` (`purge.go:70`, `fork_vision_settings.go:57`) |
| `datasetFeatureGate` (new) | CodeGraph; design | not implemented; five proposed entries traced plus agentic KG and the wiki tool |
| SQL chat | CodeGraph callers/node | `AsyncChat` → field map (`chat_pipeline.go:517-539`) → `useSQL`; error logged, continues |
| GraphRAG chat / deep research / Dify | CodeGraph callers/node; Serena | `chat_pipeline.go:862-873`; `deep_researcher.go:399-401` (no production `Research` caller found, tests only); `dify_retrieval_handler.go:359` |
| Wiki search | CodeGraph; Serena | `WikiQueryTool.InvokableRun` (`agent/tool/wiki_query.go:94-102`) → `Service.QueryPages`; the tool swallows the service error |
| Agentic KG | CodeGraph node/callers/callees | file is `internal/agentic_rag/kg_service.go`; `graph_explore` → `Explore` → `seedSearch` → `kgSearch`/`kgSearchRaw` (errors → nil) |
| `deleteDataset` drop | CodeGraph callers/callees/impact | `DeleteDatasets` → object cleanup → `deleteDatasetEngineData` → `DropDatasetVision` → visual-graph wipe → SQL transaction (`crud.go:520-660`) |
| `UpdateChunks` | CodeGraph callers/node; Serena | rename, chunk edit/availability, feedback, dataset pagerank, wiki edits/availability, navigation, `StripMergedSources`; memory off-dataset |
| Vectorless first write / wiki MAP pre-create | CodeGraph; Serena | ingestion, compile writers, wiki state/version/contribution, navigation, `AddChunk`; `ensureInfinityChunkStore` serves MAP state and version writes; both constructor paths supply vector-size resolvers |
| Text-only `Total` | CodeGraph callers/node | `ChunkService.List` keyword path (`chunk.go:936-951, 1127-1128`) |
| Table-parser create / update (default 5) | read | create `crud.go:101`; update writes `parser_id` (`update.go:133, 281`) |

## Round-1 findings status

RESOLVED means resolved in the design text, not implemented or runtime-verified.

| Finding | Status | Path checked |
| --- | --- | --- |
| F1 `tag_feas` via `GetFields` | RESOLVED | `qdrant/docengine.go:1108` → `reranker.go:992`; JSON as `elasticsearch/chunk.go:2727`. design:321-326, pin F1 |
| F2 keyword paging `Total` | RESOLVED | `chunk/chunk.go:936-951, 1127`; exact filtered count, window not capped by `TopN`. design:345-350, pin F2 |
| F3 fixed field set | RESOLVED for the sets read; see N2 for a further set (`content_ltks, content_sm_ltks`) | `types.go:145`, `wikisearch/engine_service.go:98`. design:309, 313-320 |
| F4 swallowed refusals | PARTIAL | five entries specified; agentic KG deferred (N2); wiki tool swallows the new refusal (N3) |
| F5 drop path | RESOLVED | `crud.go:579-598, 635-642`; drop before the row transaction, also without documents. design:256-268 |
| F6 rename before first parse | RESOLVED | `document_dataset_update.go:928-961`; `infinity/chunk.go:599-606`; `update.go:603`. No checked caller needs a missing-collection error (chunk edit and feedback fetch the chunk first) |
| F7 vectorless first write | RESOLVED | `wiki_map_store.go:80, 114-148, 232`; no collision: the refusal applies only while the collection is missing, and the pre-create runs first |
| F8 failed `KNNScores` | RESOLVED | `retrieval.go:605-620, 864-866`; `reranker.go:236-248`. design:357-363 |
| R1 embedding / optional interfaces | PARTIAL | named fields fix promotion; the optional-interface table omits `VisionStore()` (N1) |
| R2 profile-less admission | RESOLVED | design:217-222; knowledgebase-row check on the creating methods, residual stated |
| R3 fork-mode-off branch | RESOLVED | `forkmode.go:31-39`; R5 kept as unit pin |
| R4 hit `_id` | RESOLVED | `retrieval.go:576-579`; design:343-344, pin C2c |

## New findings

### N1. The explicit router drops the fork's `VisionStore()` capability
- UNIT: C3 (router optional interfaces, §3.2 table)
- SEVERITY: High (regression on fork datasets)
- VERDICT: fold in before C3
- REASON: design:197-199 says the router implements only the listed optional interfaces; `VisionStore()` is not
  listed, so `engineVision` and `forkVisionStoreOf` get nil through the router. Scenario: deleting a fork dataset
  returns success but leaves its vision collection and legacy vision points (`DropDatasetVision` returns nil when the
  store is nil); disabling a fork document leaves its vision points available (`SetVisionDocAvailability`, same
  early return); every fork vision-settings change is refused with `fork_vision_store`.
- EVIDENCE: `internal/engine/qdrant/docengine.go:1243`; `internal/ingestion/forkrun/purge.go:66-76, 278-301`;
  `internal/service/dataset/fork_vision_settings.go:52-62, 336-339`; design.md:197-210. Pin R11 would force a
  decision but allows the "withheld" list, which is the wrong answer here.
- SCOPE: §3.2 table: `VisionStore()` passed on (kind-neutral; the consumers already gate by profile at
  `purge.go:298`, `:283`); pin through the router for dataset delete, availability and settings planning.
- VERIFIED

### N2. Agentic graph search is a sixth feature entry that swallows the refusal
- UNIT: C0/C3 (`datasetFeatureGate`, §3.4b)
- SEVERITY: High (contract: "nothing falls back silently")
- VERDICT: fold the entry into §3.4b now, not into C0
- REASON: `kgSearch` sends `Fields = [content_ltks, content_sm_ltks]`, a set design:313-320 refuses by name, and
  `kgSearchRaw` turns any engine error into nil; a document-scoped empty walk returns a plain empty result. Scenario:
  `graph_explore` over an upstream Qdrant dataset with a vector-less seed (keyword fallback) or any refused shape
  renders a successful empty graph.
- EVIDENCE: `internal/agentic_rag/kg_service.go:325, 384, 445-447, 458-463`;
  `internal/agentic_rag/tool_graph_explore.go:145-160`; design.md:404-406 defers it.
- SCOPE: gate `graph_search` at the `graph_explore` tool entry (or `KgAdapter.Explore`) before seed encoding; add the
  field set to §3.4's known sets; pin the public tool result (keyword fallback and document scope).
- VERIFIED

### N3. The wiki refusal is swallowed one level above the gate
- UNIT: C3 (wiki entry, §3.4b row 5)
- SEVERITY: High (default 6's "refused by name" would not be visible in the agent path)
- VERDICT: fold in
- REASON: `WikiQueryTool.InvokableRun` converts any `QueryPages` error to `emptyWikiResult(), nil`, and its
  `AvailableFor` preflight can return empty before `QueryPages` runs. Scenario: an agent's wiki query over an upstream
  dataset gets an empty result, not the named refusal; pin F4e at `QueryPages` stays green.
- EVIDENCE: `internal/agent/tool/wiki_query.go:94-102`; design.md:378, 391-393, pin F4e (design.md:686).
- SCOPE: the gate call (or error pass-through) at the tool entry before the preflight; pin F4e on the tool result.
- VERIFIED

### N4. Default 5 (table parser refused at create) is not in the design; §10 still asks it
- UNIT: D1 (create admission), §3.4b, §10
- SEVERITY: Medium
- VERDICT: fold in
- REASON: default 5 refuses an upstream table-parser dataset at create on Qdrant and says "not refused at every chat";
  v2 lets the create succeed and refuses the chat (design:397-399, pin F4a), and §10 (design:730-734) lists both the
  table parser and wiki search as open, though defaults 5 and 6 now settle them. Default 6 is reflected in behaviour
  (§3.4b, gap 6) but not recorded as a default with its follow-up unit.
- EVIDENCE: `all_dataset_decisions.md:61-63`; design.md:26-27, 397-402, 719-734; create path `crud.go:101`.
- SCOPE: §5.1 create guard (upstream kind, qdrant engine, table parser → named refusal, nothing written) and pin;
  §0 and §10 list defaults 5 and 6 as recorded.
- VERIFIED

### N5. A create-only table-parser guard is bypassed by update (reviewing agent)
- UNIT: D1 (update), §3.4b SQL-chat gate
- SEVERITY: Medium
- VERDICT: fold in with N4
- REASON: upstream `UpdateDataset` writes `parser_id` (`update.go:133, 281`), so an upstream dataset created with
  another parser can switch to the table parser afterwards; if N4 is applied by replacing the chat gate, that dataset
  reaches SQL chat, whose failure falls through silently (`chat_pipeline.go:523-539`).
- EVIDENCE: `internal/service/dataset/update.go:133, 281`; `internal/service/chat_pipeline.go:517-539`.
- SCOPE: either the same refusal on update to the table parser (default 5's intent), or keep the `text_to_sql` chat
  gate as a backstop and say so in §3.4b; pin the update path. (Also check pipeline-based datasets that produce a
  field map, in C0.)
- VERIFIED (update path); SUSPECTED for pipeline-produced field maps

## Remaining risks

- Regression, if not folded in: N1 (fork vision cleanup, availability and settings through the router); N2, N3
  (silent degradation despite the new refusal contract).
- Pre-existing: dataset delete is not atomic across object storage, engine and SQL. A failed collection drop stops
  before the rows, but objects and chunks may already be gone (`crud.go:549-580`); retry converges, no rollback.
- Pre-existing design limits: C0 capability gates, the full first-writer and swallowing-caller enumeration, and
  ranking parity remain unexecuted. Exact text-only `Total` holds under the design's boolean lexical filter; parity of
  that filter with Elasticsearch is not established.

## Verdict

SHIP WITH FIXES. N1-N5 are design-table and entry-list fold-ins with pins, small enough for the implementation units
(C3, D1); no third design round.
