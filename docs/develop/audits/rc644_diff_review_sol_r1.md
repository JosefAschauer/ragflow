# RC-644 diff review r1 (sol)

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.177.1, read-only sandbox; every finding re-verified
against the code by the invoking reviewer agent.
Scope: `git -C /home/jo/rf/ragflow_go-rc644 diff 1532bf000c..10063a428f` (659958f5ae, 6210ef1093, 10063a428f;
16 files, +1304/-58). Contract: `audits/rc644_fix_design_20261211.md` (r1), `audits/rc644_enumeration_20261211.md`.
Pins, mutants and unit runs are the implementer's evidence; nothing was re-run here.

## Impact checked

Codex ran `codegraph impact`, `codegraph callers` and `codegraph callees` from the worktree (HEAD 10063a428f) for
each symbol; the reviewer agent cross-checked the guard and ExtraOptions reach with grep (literals) and reads.

| Symbol | Callers / writers / readers |
|---|---|
| `engineWriter.datasetStructureSupported` | gates `WriteMergedStructure` (writer.go:698), `DeleteStructureForDocs` (:1035), `DeleteMergedForVariant` all-variants (:1938) and Structure/Mindmap (:1987). `RebuildDataset` (only caller of the all-variants branch) has no production caller; `DeleteMerged` passes `VariantWiki` only (matches enumeration G3/G4). |
| `datasetartifact.datasetStructureSupported` | one call site, `GetDatasetStructure` (structure_graph.go:951), handler `ListStructures`. |
| `types.DatasetStructureSupported` | read by both guards only. |
| `DeleteStructureForDocs` | `Consumer.processBatch` retraction (consumer.go:776, own `withWriteLock` section after `StripMergedSources` :765) on every delete/disable batch, wiki-only included. |
| `structureMarkerKinds` | sole caller `DeleteStructureForDocs`. Marker writer: `WriteMergedStructure` (writer.go:818-828, canonical stamp, under the same per-dataset write lock via `mergeStructureDataset`, consumer.go:884). Marker removers: retraction and the clear branches. No reader of markers outside these. No other `kg_build_meta` producer in Go or the sidecar (sidecar `vectorless_rows.py:17-19`: no writer since invariant 230). |
| `graphTextQueryRE`, `graphFallbackMatchText`, `keywordSubgraph` | `keywordSubgraph` is called by `GetDatasetStructure` and `GetDocumentGraph` (no engine guard on the document route). New helper feeds only the fallback `MatchingText`; the name scan keeps the stripped text (design F3 kept). |
| `lexicalFieldSubset`, `fieldsCoverRows`, `planSearch` | `planSearch` sole production caller `ChunkStore.Search`. |
| `types.MatchTextFieldsCoverRows` | one setter (structure_graph.go:1334), one semantic reader (qdrant `fieldsCoverRows`), plus the planner allowlist. All other engines read only named `ExtraOptions` keys (grep of `ExtraOptions` over `internal/engine`: esoscommon `minimum_should_match`/`boost`, infinity `original_query`/`minimum_should_match`, oceanbase, serenedb, opengauss, vastbase named keys only) - the new key is inert there. |
| `NewQdrantEngineForIntegration`, `InstallForIntegration`, `WriteMergedStructureForIntegration` | `//go:build integration` only; callers are the two rc644 fixtures. |
| compile_kwd filter | `types.FilterClauses` -> `compilationKindFilter` (compilation.go:303) expands a canonical kind to its aliases, so `structureMarkerKinds` canonicalising the kinds still deletes a raw-alias marker and checks raw-alias rows (verified). |

## Findings

### F1 - C4 literal minus does not match tokenized content (pin passes only untokenized)
- UNIT: C4 / P11c
- VERDICT: MAJOR
- REASON: `graphFallbackMatchText` turns `-foo` into `\-foo`, which the Qdrant parser reads as the exact term `-foo`
  (chunkstore_query.go:210-224, exact `lex_terms` match :272). With a tokenizer pool the writer stores
  `content_ltks` through `RAGAnalyzer::Tokenize`, which first replaces `\W+` with a space
  (rag_analyzer.cpp:1870-1871), so the indexed term is `foo`, never `-foo`. In production the keyword `-foo` therefore
  hits nothing on Qdrant (and on ES/OS the escaped term is analysed against the same tokenized field). P11c is green
  only because the test runner has no tokenizer pool and stores the description raw. The same holds for any
  `+`/`-` inside a word (`foo-bar`). P11b also does not prove the operator word is kept as a term: it would pass if
  `AND` were dropped (NIT inside this finding).
- EVIDENCE: structure_graph.go:1185-1192; writer.go:761/772-773 (`tokenizeWikiGraphContent`);
  rag_analyzer.cpp:1870; rc644_structure_qdrant_integration_test.go:228-236 (P11c).
- SCOPE: `graphFallbackMatchText` only (bring the query terms to the indexed representation, e.g. treat `+`/`-` as
  the word break the tokenizer makes, or tokenize the fallback text with the same analyzer); P11c rewritten so its
  expected hit holds on tokenized content (a unit pin on the produced string is enough if the runner stays
  tokenizer-less). Name scan untouched.

### F2 - C2 "incomplete scan fails the batch" is not true on Elasticsearch scroll (pre-existing)
- UNIT: C2 / WalkRows (ES)
- VERDICT: MINOR (pre-existing, register; not a fix-loop item for this unit)
- REASON: `structureMarkerKinds` relies on `engine.WalkRows` returning an error for an incomplete read. On ES the
  `RowWalker` scroll decoder reads only `_scroll_id` and `hits` and ignores `_shards.failed`/`timed_out`, so an
  HTTP-200 partial scroll is treated as complete. Shared by every WalkRows caller; not introduced here; the lab
  engine is Qdrant.
- EVIDENCE: writer.go:1163-1184; engine/walk.go:58-59; elasticsearch/scroll.go:217-224 (`decodeScrollPage`).
- SCOPE: bug register entry against `elasticsearch/scroll.go`; nothing in this diff.

### F3 - marker history IDs still come from the best-effort read
- UNIT: C2 / artifact history
- VERDICT: MINOR
- REASON: the strict scan projects `id` but discards it; the per-kind delete then names the marker through
  `datasetArtifactIDs` (writer.go:1145), which keeps a partial/empty set on a failed read (writer.go:1786-1787). A
  failed history read followed by a successful delete leaves no tombstone and a retry cannot recover the id. C2 now
  reaches this on ordinary last-row retractions. Impact is bounded: a marker restored without rows is dropped again
  by the next retraction now that C2 reads the store.
- EVIDENCE: writer.go:1139-1149, 1163-1184, 1762-1797.
- SCOPE: `structureMarkerKinds` returns kind -> ids and the marker loop records those ids instead of calling
  `datasetArtifactIDs`; `datasetArtifactRows` unchanged for its other callers (design F5).

### F4 - C3 opt-in accepts the full field set with foreign boosts
- UNIT: C3 / Qdrant planner
- VERDICT: MINOR
- REASON: design §2 (O13-c) admits a **strict** subset under `fields_cover_rows`. `lexicalFieldSubset` accepts any
  subset, the full set included, so all seven names with boosts that differ from the index (refused without the
  claim by `sameLexicalFieldSet`) are served with the claim at the stored weights. Only one caller today, which sends
  two fields, so no live misbehaviour; the planner contract is wider than reviewed.
- EVIDENCE: chunkstore_lexical.go:191-207; chunkstore_search.go:88-97; design rc644_fix_design_20261211.md:66.
- SCOPE: `lexicalFieldSubset` (require `len(fields) < len(lexicalFields)`) and one planner pin for the full-list
  boost mismatch with the claim.

### F5 - forkmode left "on" in the test process
- UNIT: P-fixtures (deviation 7)
- VERDICT: MINOR
- REASON: both rc644 fixtures call `forkmode.Init("qdrant")` and never restore it, although
  `forkmode.Set(true)` returns a restore closure (forkmode.go:57-65) and `forkmode.On()` distinguishes unset from on.
  Every later test in the same integration binary runs in fork mode. No failure observed.
- EVIDENCE: knowledge_compile/rc644_qdrant_integration_test.go:81; datasetartifact/rc644_structure_qdrant_integration_test.go:71.
- SCOPE: the two fixtures: `t.Cleanup(forkmode.Set(true))`.

## Deviations

| # | Verdict | Reason |
|---|---|---|
| 1 Unicode-space split | Accept | Joins on ASCII space, which every engine's parser splits on; name scan untouched. |
| 2 any subset, boosts included | Accept subset/boosts, reject the full-set case | F4. Boosts parsing then ignored is the recorded weighting deviation. |
| 3 `WriteMergedStructureForIntegration` | Accept | integration build tag only; routes the fixture through the real writer. |
| 4 hand-inserted rows P11d / P17 | Accept P17 (the writer canonicalises, an alias row cannot come from it). P11d accepted as a reader-shape pin only | P11d does not prove the fallback hits what the compiler indexes (see F1: untokenized). |
| 5 guard takes engine type | Accept | the call site still passes `engine.GetEngineType()`; pin exercises the shared set. |
| 6 skip when env unset | Accept | same convention as `engine/qdrant/chunkstore_integration_test.go:38`; partial config fails. A skipped run is no evidence. |
| 7 forkmode not restored | Reject | F5. |

## Open risks

- C4 engine reach. Structure route: upstream Qdrant, ES, OS, Infinity (guard). Document route (no guard): also
  OceanBase/SeekDB, SereneDB, openGauss, Vastbase. Qdrant parser consumes the escape correctly (F1 is the
  representation, not the syntax). ES/OS `query_string`: Lucene escape correct. Infinity: backslash forwarded
  unchanged; whether Infinity's parser unescapes `\-`/`\+` is UNVERIFIED (Codex: its documented escape set omits
  them) - SUSPECTED, low impact (the RAGFlow query builder already escapes with backslash for Infinity). SereneDB:
  `stripESQuery` drops the sign and leaves a lone `\` token (Codex, serenedb/common.go:209) - SUSPECTED harmless
  noise term, not re-verified. openGauss/Vastbase: backslash is data, no SQL quoting effect (bound/escaped
  operand), literal-term semantics unverified. OceanBase uses `original_query` on this text-only path.
- C2 concurrency/ordering: the strip, the ghost/marker cleanup and the structure merge each run under the same
  per-dataset `withWriteLock` with the generation check inside (consumer.go:752-784, 884), and the marker is written
  in the same insert sequence after its rows. No new race between the existence check and the delete was found.
  The only ordering gap is F3 (history id read is best-effort). No strong concurrency pass needed.
- Housekeeping: after the Codex run the worktree shows a new untracked `.serena/` (was not present before the run).
  Check/remove it before staging (memory rule: Serena activation can rewrite `.serena/project.yml`).

## Verdict

REVISE - F1 (MAJOR) must be fixed and its pin made representative; F3, F4, F5 are small and local; F2 goes to the
bug register as pre-existing.
