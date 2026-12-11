# RC-644 fix design: review r1 (sol, TIER regular)

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.177.1, read-only sandbox, exit 0; findings verified against the code by the codex-code-reviewer agent (Claude) before recording.
Document: `docs/develop/audits/rc644_fix_design_20261211.md` at `7d5b6adc01`. Scope: named questions Q1-Q5 only. No tests or mutants run.

## Impact checked

CodeGraph initialized. `codegraph impact/callers/explore` plus Serena `find_referencing_symbols` (walk callback, `graphTextQueryRE`, `MatchTextExpr`, router `AdmitCreate` method value, task callback, Wiki worker registration).

- `datasetStructureSupported` / `WriteMergedStructure` / `DeleteStructureForDocs` / `DeleteMergedForVariant`: structure merge, delete + disable branches of `processBatch` (`consumer.go:743-777`), full and structure-variant clear; `RebuildDataset` has 0 callers; `DeleteMerged` passes wiki only. Service guard reaches `GetDatasetStructure` via `ListStructures`.
- `datasetArtifactIDs` / `datasetArtifactRows` / `WalkRows`: readers are structure cleanup, wiki graph projection/drop, variant clear; dispatch to ES `Walk` (`elasticsearch/scroll.go:71-113`) or offset `Search` through the router and `ChunkStore`.
- `planSearch` / `sameLexicalFieldSet` / `lexicalFields` / `lexicalOf`: `ChunkStore.Search` is the only production caller; inserts and lexical updates write the combined index. Text consumers checked: Qdrant, ES, OpenSearch, Infinity, OceanBase, SereneDB, openGauss, Vastbase. Bounded `DocEngine` refuses scored requests before reading the expression (`docengine.go:385-391`).
- `graphTextQueryRE` / `nameMatchesQuery` / `keywordSubgraph` / `parseQueryString` / `LowerCaseQueryText`: the regex output (`structure_graph.go:1239`) feeds BOTH the name scan (`:1279`, `nameMatchesQuery`) and the lexical fallback (`:1311-1316`), on the dataset and document graph routes. `LowerCaseQueryText` is called only from `BuildQueryStringQuery` (ES and OpenSearch).
- `runForkDocument` / `forkPipelineResult` / `stagePendingCompileEvent` / `documentKnowledgeCompileTypes` / `MarkWikiDocumentDirty`: both branches reach staging; delete and status changes read persisted compile variants; chunk mutations schedule Wiki dirty work separately (`chunk/chunk.go:1875`).

## Findings

### Q1 / C2 (RC-648)
- UNIT: C2
- VERDICT: FAIL (High)
- REASON: Store-derived marker kinds fix the normal path and the retry, and the per-kind entity check keeps a marker whose kind still has an entity or relation; but the design points C2 at the request `datasetArtifactIDs` uses, and that helper swallows read errors (`datasetArtifactRows` returns nil when the walk fails with no rows, and a partial set otherwise), so a failed marker read looks like "no markers" and the batch returns nil with the orphaned marker left in place and no retry: the RC-648 symptom again.
- EVIDENCE: `writer.go:1724-1763` (error dropped, `:1760-1762`); `datasetArtifactIDs` projects ids only, the kind is in `datasetArtifactRows` (`SelectFields id,type_kwd,compile_kwd`, `:1753`). Visibility of `available_int=0`: neither engine adds an availability clause unless the filter carries the key: ES `chunk.go:1909-1934`, Qdrant `chunkstore_filter.go:70-80`; ES walk `scroll.go:90-113`, Qdrant offset `Search` `chunkstore_search.go:334-369`. So the read does see `available_int=0` rows on both. VERIFIED.
- SCOPE: C2 only: an error-returning marker scan projecting id + `compile_kwd`; an incomplete scan fails the batch. Existing best-effort history callers (F5) keep their contract. Add a pin (see Q4).

### Q2 / C3 (O13-c, `fields_cover_rows`)
- UNIT: C3
- VERDICT: FAIL (Low)
- REASON: The key is inert everywhere else, but it is an assertion the store cannot check: the planner would serve any strict subset from the combined 7-field index whenever a caller sets it, so a future caller over rows that carry `title_tks`/`important_kwd` gets matches on fields it did not ask for, silently. At today's single call site the invariant holds (structure rows: `writer.go:778-779`; tree/doc compiled rows from `productsToChunkDocs` set only `ContentLtks`/`ContentSmLtks`, `component.go:409-439`), so this is a contract-hardening gap, not a live defect.
- EVIDENCE: Inert: ES/OS read only `minimum_should_match`/`boost` (`esoscommon/chunkfuncs.go:59-98`); Infinity reads only `original_query`/`minimum_should_match` (`infinity/chunk.go:1141-1161`); OceanBase `search.go:346-347,738-739`; SereneDB `search.go:358-363`; openGauss `search.go:374`; Vastbase `search.go:727,751`. Qdrant planner today refuses every unknown option (`chunkstore_search.go:91-101`), so the key must be added to that switch. Combined index: `chunkstore_lexical.go:104-124`. VERIFIED (inertness, call-site invariant); the misuse scenario is SUSPECTED (no second caller exists).
- SCOPE: C3 + the planner. Either pin the call-site invariant (a unit pin that structure and tree producers write no lexical field outside the two content fields, so a new field there fails it), or bind the acceptance to a compiler-owned row scope in the request filter (e.g. require `scope_kwd`/`knowledge_graph_kwd` entity predicate alongside the key) rather than a bare boolean.

### Q3 / C4 (literal query text)
- UNIT: C4
- VERDICT: FAIL (Medium)
- REASON: The parse question passes: no surviving shape errors on Qdrant or ES after lower-casing + escaping a leading `+`/`-` (a lone `-` becomes `\-`, parsed as term `-`; `+++` becomes `\+++`, parsed as `+++`; a trailing backslash cannot survive because `\\` is in `graphTextQueryRE`; `!`, `/`, `:`, `^`, `~`, `*`, `?`, `&`, `|`, brackets, quotes, `=`, `<>` are all stripped; `LowerCaseQueryText` copies `\` and the next byte verbatim, so ES sees the escape). The defect is placement: the design lists `structure_graph.go:1239`, whose output also feeds the name scan (`nameMatchesQuery`, `:1279`); escaping there would turn `-foo` into `\-foo` for name matching and change which entities match by name on every engine.
- EVIDENCE: `structure_graph.go:1177,1179-1197,1239,1279,1311-1316`; `chunkstore_query.go:208-235`; `esoscommon/chunkfuncs.go:526-565`. Also, pre-existing and not introduced by C4: an ideographic space (U+3000) survives the regex; Lucene splits on it, Qdrant's `isQuerySpace` (`chunkstore_query.go:46`) does not, so Qdrant searches one term where ES searches two (Low, record only). VERIFIED.
- SCOPE: C4 only: apply the lower-case + escape to `MatchingText` at `:1311-1316`, leave the name-scan input unchanged; optionally fold U+3000 to ASCII space in the fallback text and pin it.

### Q4 / §3 pins and §4 acceptance
- UNIT: §3, §4
- VERDICT: FAIL (Medium)
- REASON: Several pins cannot bite as written:
  - P11c expects "`foo` searched" from `-foo`, but the escape makes the term the literal `-foo` on both engines (`chunkstore_query.go:218-224`; ES whitespace-analyzed field gets `-foo`), so the expectation is wrong.
  - P11d asserts only "no error", which passes on an empty graph or when the fallback is never reached; it needs a fixture with a content hit and an asserted entity.
  - P15's mutant "one set edited" cannot exist once C1 makes one shared set; removing `qdrant` from the shared set keeps both definitions equal and P15 green. It must assert that `qdrant` is admitted.
  - P17's "alias expansion bypassed" mutant survives if every fixture row is written by the current writer, which stamps canonical kinds (`writer.go:775`); a persisted raw-alias fixture is needed (SUSPECTED, not run).
  - P16-P16c cover no failed discovery read, and nothing pins the marker's removal-history record (`recordArtifactRemovals`, `writer.go:1151`).
  - §4 runs without a live LLM, but it leaves implicit that structure compilation also calls `Embed.Encode` (`structure/compile.go:270-279`), which the chat stub does not serve (`vision_sidecar/harness/chat_stub.py:468-471`); the lab embedding service must be named. For RC-645 the run must render a populated timeline before the no-match query on the same view.
- EVIDENCE: design `:96-121,127-139`; code as cited above. VERIFIED except P17 (SUSPECTED).
- SCOPE: design §3/§4 text only; pins added: P16d (marker read fails, batch errors, retry removes the marker and records it), P11c expectation, P11d hit fixture on both routes, P15 admission assertion, P17 alias fixture.

### Q5 / §0, §6 F10, RC-650
- UNIT: §0, §6
- VERDICT: FAIL (Low)
- REASON: The call path supports the narrower claim (a successful fork-profile parse stages no compile event, so G1/G2 are not reached from parsing, and G5 answers the bounded refusal; F10 holds for that), but "fork-profile documents never compile" overstates it: a fork-profile document with a compilation template group is refused at admission with `structure_compile` (an explicit FAILED, not silence), and chunk mutations on any document schedule Wiki dirty work through `MarkWikiDocumentDirty`, which has no dataset-kind gate, so the dirty worker can be entered for a fork-profile document and may fail on the bounded store.
- EVIDENCE: `fork_document.go:296-297,305-319`; `ingestion_service.go:1641-1655`; `vision_sidecar/CANONICAL.md` admission table (`structure_compile` row); `vision_sidecar/canonical_plan.py:419-423`; `forkrun/admit.go:289-308`; `service/chunk/chunk.go:1875,2298-2305`; `knowledge_compile/wiki_dirty.go:97-126` (no kind gate). The staging and admission claims are VERIFIED; the dirty-worker failure on the bounded store is SUSPECTED (worker path not run).
- SCOPE: §0/§6 wording; RC-650 stays open and records the admission refusal and the Wiki dirty entry. If the dirty-worker failure is confirmed, it goes to the register as its own entry; it does not ride this unit.

## Overall verdict

REVISE. The fixes are local to the design text and pins: the C2 read contract (Q1, High), where C4 applies (Q3), the pin corrections (Q4), the C3 invariant pin or scope (Q2), and the §0/F10 wording (Q5). No change to shape (a).
