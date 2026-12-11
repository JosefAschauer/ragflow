# RC-644 diff review r2 (sol) - final round

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.177.1, read-only sandbox (`git status` unchanged after the
run); every finding and answer re-verified against the code by the invoking reviewer agent.
Scope: `git -C /home/jo/rf/ragflow_go-rc644 diff 10063a428f..01858999fe` (560a46e5c5 r1 F1/F3/F4/F5 fixes,
01858999fe test + comment only; 8 files, +318/-39). Round-1 findings: `audits/rc644_diff_review_sol_r1.md`.
Fix log: `audits/rc644_fix_round_r1_log.md`. Pins, mutants and runs are the implementer's evidence; nothing re-run.

## Impact checked

CodeGraph CLI (index present, HEAD 01858999fe): `codegraph impact`/`callers` run by Codex for every symbol, and
`codegraph callers` re-run by the reviewer agent for the four central ones. Serena not activated.

| Symbol | Callers / writers / readers |
|---|---|
| `graphFallbackMatchText` (structure_graph.go:1207) | `keywordSubgraph` (:1373) + 4 unit pins (structure_fallback_text_test.go) |
| `keywordSubgraph` (:1253) | `GetDatasetStructure` (:1013, handler `ListStructures`) and `GetDocumentGraph` (:754, handler `GetDocumentGraph`); both handlers resolve the dataset through `datasetOwner` first (dataset_artifact.go:520, :737) |
| new KB read in `keywordSubgraph` (:1363) | `KnowledgebaseDAO.GetByID` (dao/kb.go:153, valid-status filter); same pattern already in the sibling keyword search (service.go:1322) |
| `structureMarkers` / `structureMarkerKind` (writer.go:1173) | sole caller `DeleteStructureForDocs` (:1115) <- `Consumer.processBatch` via the `Writer` interface, under the per-dataset write lock |
| `datasetArtifactIDs` (one caller fewer) | `ProjectWikiGraph`, `dropWikiGraph`, `DeleteMergedForVariant` - unchanged |
| `lexicalFieldSubset` (chunkstore_lexical.go:194) | sole caller `planSearch` (chunkstore_search.go:96) <- `ChunkStore.Search`; `coverRowsPlan` (test helper) + 7 `TestCoverRows*` |
| fixtures `forkmode.Set(true)` | two integration fixtures, test-only |
| `MatchingText` / `original_query` consumers (Q3) | qdrant chunkstore_query.go; infinity chunk.go:1145/1270; oceanbase search.go:344 (`fullTextExpressions`), :707 (hybrid); opengauss search.go:586 + bm25.go:66; vastbase search.go:305/366 (chunk), :748 (memory); serenedb search.go:347, common.go:206 |

## Q1 - closure of r1 findings

| r1 | Status | Evidence |
|---|---|---|
| F1 (MAJOR, literal minus vs tokenized content) | CLOSED | structure_graph.go:1207-1217 tokenizes with `tokenizer.New(kb.Language)` before the guard, falls back to the guarded raw text on error/empty (mirrors `tokenizeWikiGraphContent`). P11c now reads Gamma's `content_ltks` back (has `foo`, no `-foo`) with a real pool open in the fixture (rc644_structure_qdrant_integration_test.go:73-82, 256-268); P11g covers `foo-bar`; P11b's Delta matches only via `and` (closes the r1 NIT). Unit pins U1-U4 cover tokenizer-output/guard order, error and empty paths. |
| F3 (MINOR, marker history ids from best-effort read) | CLOSED | `structureMarkers` keeps ids per canonical kind from the strict `WalkRows` scan (writer.go:1186-1199); the loop records `marker.ids` after a successful delete (:1147-1151); `datasetArtifactIDs` no longer called here. Pin `TestDeleteStructureForDocsRecordsMarkerIDsFromTheStrictScan` (artifact_version_test.go:434) fails every per-kind read and still expects both ids, raw-alias stamp included. |
| F4 (MINOR, full set admitted under the claim) | CLOSED | `lexicalFieldSubset` refuses `len(fields) >= len(lexicalFields)` (chunkstore_lexical.go:195), so the full list must pass `sameLexicalFieldSet` even with `fields_cover_rows`; pin `TestCoverRowsFullSetForeignBoostRefused` + control `...IndexBoostsServed`. |
| F5 (MINOR, forkmode left on) | CLOSED | both fixtures `t.Cleanup(forkmode.Set(true))` (knowledge_compile/rc644_qdrant_integration_test.go:81, datasetartifact/...:73); `Set` returns the exact-restore closure (forkmode.go:57-65). |

## Q2 - document-route language

Not a defect under normal ingestion (VERIFIED). The premise "pipeline lang, default English, differs from the KB
language" does not hold on the ingestion path: `PipelineExecutor.runPipelineWithDSL` seeds `inputs["lang"] =
*KB.Language` (pipeline_executor.go:1584-1585, the only runner that sets it), `lang` is a run global
(globals.go:69, `GlobalOrInput` :137), and `productsToChunkDocs` reads it (knowledge_compiler/component.go:256,
409). The "English" default applies only when `KB.Language` is nil, and then the fallback's `""` also maps to
English (tokenizer.go:533). So compiled document rows and the fallback query use the same analyzer language. The
fix-log comment in structure_graph.go:1179-1182 ("in the pipeline's lang") is accurate but does not describe a
mismatch.

The only divergence is a dataset language changed after compile (Codex's finding, below as N1): `UpdateDataset`
writes `language` without re-tokenizing rows (dataset/update.go:96-101). That applies equally to the structure
route, the sibling keyword search (service.go:1322) and main retrieval (nlp/retrieval.go:1053), all of which
tokenize the query in the current KB language. What the fallback should use: the current KB language, as it does -
that is the repo-wide convention; storing the index-time language per row is a separate, cross-cutting change.

### N1 - fallback query uses the current KB language for rows tokenized under an earlier one
- UNIT: C4 / F1 fix (`keywordSubgraph` fallback)
- VERDICT: LOW - not a fix item for this diff (narrow regression cell inside a pre-existing class)
- REASON: rows compiled under English, dataset switched to Czech/Slovak (diacritic fold) or to another Snowball
  language, no recompile: the fallback now sends the new analyzer's terms. Example (Codex, verified against
  rag_analyzer.cpp:755-781 and :1495-1511): `café` indexed as `café` under English (non-ASCII skips the
  lemmatizer/stemmer), queried as `cafe` under Czech; Qdrant needs an exact `lex_terms` match
  (chunkstore_query.go:272) -> miss, where the base sent raw `café` and hit. Likewise, in principle, a Snowball language whose stem differs
  from the English one for a word (illustrative, stems not run here). For most stemmed English words the base already missed (raw vs
  stemmed), which is F1.
- EVIDENCE: structure_graph.go:1363-1373; dataset/update.go:96-101; service.go:1322-1333 (same pattern, sibling
  search); nlp/retrieval.go:1053.
- SCOPE: none in RC-644. If wanted, a register entry for "dataset language change does not re-tokenize compiled /
  structure rows" (pre-existing, all lexical query paths).

Also checked: the new `GetByID` cannot turn a working public request into an error - both handlers resolve the
dataset first (`datasetOwner`); only a concurrent dataset delete between the handler check and the fallback
surfaces the DAO error (server error / data error), which is acceptable. Nil `Language` -> `""` -> English.

## Q3 - Infinity and SQL engines

No injection, no over-escaping on the tokenized path (VERIFIED for the Go side; Infinity server internals from the
pinned upstream source as read by Codex, not re-read here). Successful rag-analyzer output replaces `\W+` with a
space before segmentation (rag_analyzer.cpp:1870-1871), so it carries no leading `+`/`-`; the backslash branch of
the guard runs only on raw passthrough, empty output or tokenizer error.

| Engine | Path | Result |
|---|---|---|
| Qdrant | `MatchingText` parsed by chunkstore_query.go:210-224; `\-` = literal | correct; F1 closed |
| Infinity | Go `Tokenize` passes text through on engine infinity, so the guarded raw text goes in `MatchText` (chunk.go:1270-1274) and Infinity analyzes it with the index analyzer | backslash handling on `\-`/`\+` remains SUSPECTED (carried from r1, introduced by the earlier RC-644 diff, not this round); `original_query` is appended raw to the SDK's semicolon-delimited option string - option injection is pre-existing (base 10063a428f and the sibling search send the same) |
| OceanBase / SeekDB | text-only path prefers `original_query` (search.go:344-347), bound `MATCH ... AGAINST (? ...)` | parameter-bound, no injection; ignores the tokenized text (unchanged by this diff) |
| openGauss | `fullTextQuery` strips boost suffixes (search.go:586-588), bound BM25 operand (bm25.go:66-75) | bound, correct |
| Vastbase | chunk path strips boosts, bound `@~@` / `plainto_tsquery` (search.go:305, :366) | bound, correct |
| SereneDB | prefers `MatchingText`; `stripESQuery` + quote-doubled literal (common.go:34, :206) | correct on tokenized text; raw-path lone `\` noise pre-existing (r1) |

## Other findings in the diff

None. F3 edge cases checked: rows without `compile_kwd` skipped (as before), rows without `id` contribute no id but
keep their kind; the scan and the delete run under the same write lock, so no marker appears between them.

## Verdict

APPROVE WITH NOTES. F1, F3, F4, F5 closed; no new defect of MEDIUM or higher introduced by 560a46e5c5/01858999fe.
(Codex said SHIP WITH FIXES on N1; downgraded after verification: the ingestion path seeds the KB language, and the
fallback follows the same current-language convention as every other lexical query path.)

## Remaining risk (final round)

| Item | Class |
|---|---|
| N1: language changed after compile -> fallback query in the new analyzer language misses old rows (diacritic/stemming cells that the raw query hit by accident) | regression (narrow cell) inside a pre-existing class shared by all lexical paths |
| Infinity: guarded raw text `\-foo` / `\+x` handling by Infinity's query lexer unverified | regression from the earlier RC-644 diff (r1 open risk), SUSPECTED, low impact |
| Infinity: raw `original_query` in the semicolon-delimited option string can alter match options | pre-existing (register candidate) |
| OceanBase/SeekDB text-only path uses raw `original_query`, not the tokenized text | pre-existing |
| SereneDB lone `\` token on the raw path | pre-existing (r1) |
| Real-analyzer CJK through the fallback: unit pin only (P11f does not bite on the guard split) | test gap, not a defect |
| ES scroll partial page (RC-651) | pre-existing, registered |
