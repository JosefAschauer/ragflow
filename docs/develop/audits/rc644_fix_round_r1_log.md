# RC-644 fix round r1 log (implementer, 2026-12-11)

Worktree `/home/jo/rf/ragflow_go-rc644`, branch `rc644/qdrant-structure`, base tip `10063a428f`.
Inputs: `rc644_diff_review_sol_r1.md` (REVISE F1, F3, F4, F5), `rc644_fix_design_20261211.md`.

## Impact (codegraph, before any edit)

| Symbol | Callers / impact |
|---|---|
| `graphFallbackMatchText` (structure_graph.go:1184) | sole caller `keywordSubgraph`; impact reaches `GetDatasetStructure`, `GetDocumentGraph` (handlers `ListStructures`, `GetDocumentGraph`) |
| `keywordSubgraph` | `GetDatasetStructure` (:1010), `GetDocumentGraph` (:751); tests: rc644 P11d |
| `structureMarkerKinds` (writer.go:1163) | sole caller `DeleteStructureForDocs`; tests P7, failfast, artifact_version marker-removal test, writer_test no-ghost tests |
| `datasetArtifactIDs` (kept, one caller fewer) | `ProjectWikiGraph`, `dropWikiGraph`, `DeleteMergedForVariant` (unchanged) |
| `lexicalFieldSubset` (chunkstore_lexical.go:191) | sole caller `planSearch` -> `ChunkStore.Search`; tests cover_rows, payload-selector |
| `forkmode.Init` in two rc644 fixtures | test-only |

## Facts established

- Tokenizer pool in the test runner: the builder image ships `/usr/share/infinity/resource` (has `rag/`), and
  `TestTokenizerComponent_Invoke_HappyPath` (integration tag, `tokenizer.Init(nil)`) PASSES in the runner (0.13s), so
  the "no pool" fact only meant that no rc644 fixture called `tokenizer.Init`. A real-tokenizer integration pin is
  possible.
- Without a pool, `Tokenizer.Tokenize` returns the error `tokenizer pool not initialized` (tokenizer.go
  `withAnalyzerResult`); on engine `infinity` it returns the input unchanged. The writer
  (`tokenizeWikiGraphContent`) then stores the raw text; `productsToChunkDocs` leaves the content fields empty.
- `--api`, `--ingestor` and standalone init the pool (`cmd/ragflow_server.go:628,657`, `InitializeAgentTokenizer`).
- The rag analyzer lower-cases and stems, `\W+` -> space first (rag_analyzer.cpp:1870); no stop-word drop, so `and`
  survives as a term.
- Writer tokenizes the dataset language (integration seam: "English"); fixture KB has no language -> tokenizer
  default "English" (tokenizer.go:81). Same analyzer language.

## Shape table (F1: rows = input shapes, columns = paths)

Paths: T = tokenizer succeeds (pool), E = tokenizer errors (no pool), Z = tokenizer returns empty.

| Shape | T (unit, fake tokenizer) | T (integration, real pool) | E (unit) | Z (unit) |
|---|---|---|---|---|
| canned output with upper-case word and leading `-` | U1: built from output, guard after | - | - | - |
| `-foo` | U2 | P11c (Gamma; content_ltks read back has no `-foo`) | U3 | - |
| `foo-bar` | U2 | P11g (Gamma via `foo`) | U3 | - |
| `+x AND y` / `zephyr AND quokka` | U2 (`and` kept) | P11b (Delta matched only via `and`) | U3 (`\+x and y`) | - |
| CJK + U+3000 | U2 | P11f (ASCII terms with U+3000) | U3 | - |
| `---` (tokenizes to nothing) | - | - | - | U4 (raw text, guarded) |

Other units: F3 pin (marker ids from the strict scan while the best-effort read fails), F4 pin (full set, foreign
boost, claim -> refused) + control (full set, index boosts, claim -> served). F5: no pin (fixture hygiene).

## Running log

All runs through `WT=/home/jo/rf/ragflow_go-rc644 bash .../wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh`
(build root `ragflow-go-lab/build-wp17`). Integration env: `GO_LAB_TEST_NETWORK=ragflow-go-lab_qdrant-go-private`,
`BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=integration -e U7IT_QDRANT_URL=http://172.20.0.2:6333 -e U7IT_RUN=<unique>"`, one
package per run. Every integration run exits 1 on the known `deepdoc/native` PNG failures (13 tests); the gate is the
package `ok` line and the `--- PASS` lines.

1. Probe: `test -v -run '^TestQueryBuilder_Question_FoldingLanguage$' ./internal/service/nlp/` -> "no tests to run"
   (file is `//go:build manual`). `RAGFLOW_GO_TAGS=integration test -v -run '^TestTokenizerComponent_Invoke_HappyPath$'
   ./internal/ingestion/component/` -> `--- PASS` (0.13s), pool initialises in the runner.
2. Code (commit `560a46e5c5`):
   - F1 `structure_graph.go`: `graphFallbackMatchText(text, tokenize)`; `keywordSubgraph`'s fallback branch reads the
     KB language (`dao.NewKnowledgebaseDAO().GetByID`, error returned) and passes `tokenizer.New(language).Tokenize`.
     Tokenizer error -> guarded raw text + `common.Warn`; empty output -> guarded raw text. Guard (lower-case, escape
     leading +/-, split on every Unicode space) runs on the result either way.
   - F3 `writer.go`: `structureMarkerKinds` -> `structureMarkers` (kind -> ids, canonical kind, alias stamps grouped,
     empty-kind rows skipped); the marker loop records `marker.ids`; `datasetArtifactIDs` unchanged for its 3 other
     callers.
   - F4 `chunkstore_lexical.go`: `lexicalFieldSubset` requires `len(fields) < len(lexicalFields)`.
   - F5: both fixtures `t.Cleanup(forkmode.Set(true))` (Init("qdrant") == Set(true): mode on).
   - datasetartifact fixture opens the real pool (`tokenizer.Init{MinSize:1,MaxSize:2}`, Fatal on error, Close in
     cleanup only if it opened it). P11b adds Delta ("salt and pepper", shares only `and`); P11c reads Gamma's
     `content_ltks` back (has `foo`, no `-foo`); new P11g (`foo-bar`); P11d's hand-inserted rows tokenized like
     `productsToChunkDocs` (Tokenize + FineGrainedTokenize).
3. Unit: `test ./internal/service/datasetartifact/ ./internal/ingestion/knowledge_compile/ ./internal/engine/qdrant/`
   -> ok, ok, ok (EXIT 0). gofmt -l: clean.
4. Integration: datasetartifact `-v -run '^TestRC644'` -> ok, 12/12 `--- PASS: TestRC644*` (P10 128.5s);
   knowledge_compile `-v -run '^TestRC644'` -> ok, 14/14.
5. Mutants (read-only overlays from the scratchpad; source untouched), final pin set:

| Mutant | Killed by |
|---|---|
| M1 tokenizer output ignored (raw text) | U1, U2 (unit); P11c, P11g (integration) |
| M2 guard removed after tokenizer | U1, U3, U4 |
| M3 lower-casing removed | U1, U3 (integration P11b does not kill it: the analyzer lower-cases) |
| M4 leading-sign escape removed | U1, U3, U4 |
| M5 empty tokenizer output used as-is | U4 |
| M6 `and` dropped | U1, U2, U3; P11b (integration) |
| M7 marker ids via best-effort `datasetArtifactIDs` | TestDeleteStructureForDocsRecordsMarkerIDsFromTheStrictScan |
| M8 full set admitted as subset | TestCoverRowsFullSetForeignBoostRefused |
| M9 fixture without pool (untokenized content) | P11c, P11g, P11d |

6. Build: `wp17run.sh build --go` EXIT 0 -> `build-wp17/bin-rc644/ragflow_server` sha256 `214c2c5d6b96108a...`
   (previous `8de167a0776f71b8` replaced); `readelf -p .comment`: Ubuntu LLD 20.1.8; `--api --help` and
   `--ingestor --help` print usage (exit 0).
7. P10 timing check: P10 without the pool (M9 overlay) 130.05s vs 128.5s with it -> the slowness is pre-existing,
   not the pool.
8. Follow-up (advisor check), commit `01858999fe`:
   - U2's CJK case had canned output equal to the guard's result on the raw text (M1 failed only 3 of 4 cases). New
     case `西湖龙井　好茶` -> canned `西湖 龙井 好 茶`; M1 re-run: all 4 U2 cases fail.
   - M10 (split on ASCII space only): killed by U3 (`西湖　龙井` with a failing tokenizer); **P11f does not kill it**
     with the pool open (the analyzer normalises U+3000 itself). The guard's Unicode split is pinned by U3 only.
   - `TestCoverRowsFullSetIndexBoostsServed` is a control (no mutant).
   - `productsToChunkDocs` tokenizes in the pipeline's `lang` global (`component.go:256`, default "English"), not
     necessarily the KB language the fallback uses; comment corrected (comment-only change in `structure_graph.go`, the
     binary built at `560a46e5c5` has the same code). Open risk for the document route.
   - datasetartifact unit package re-run: ok; U1-U4 4/4 PASS.

## Design deltas for the lead

- Design §2 C4 table: "CJK unchanged" and "plain words unchanged" no longer hold. Every engine now receives the rag
  analyzer's tokens (lower-cased, stemmed, CJK segmented) on both structure routes (ES/OS included).
- §3 P11c fixture wording changed (content read back tokenized); P11g is new; P11f no longer bites on the guard split
  (U3 does).

## Process disclosures

- Serena `find_referencing_symbols` was not run; substitute: codegraph callers/impact plus repo grep for the changed
  symbols (`structureMarkerKinds` has no reference left) and compilation under unit and integration tags.
- `writer.go` (marker loop), the cover-rows test append and this log were edited by script/heredoc, not Edit/Write.
- `bin-rc644/ragflow_server` `8de167a0776f71b8` was overwritten by `214c2c5d6b96108a`.

## Not verified

- Real-analyzer CJK through the fallback (unit pin only); Infinity and the SQL engines with the tokenized text; §4
  acceptance; the pipeline-lang vs KB-language match on the document route.
- P10 takes ~130 s with or without the pool: pre-existing, not investigated.
