# U12 design review: sol r1

Reviewer: codex gpt-6.2-sol (profile: default; binary 0.175.0). The reviewer checked each Codex finding against the code at the cited lines and added its own verified findings (marked R).
Scope: `inputs/u12/design_u12.md` against worktree `/home/jo/rf/ragflow_go-wp17` (`wp17/merge-v110`, HEAD `de0b38110`). Read-only. No tests, builds or Qdrant queries were run. `git status --short` showed both trees unchanged after the Codex run.

## Impact checked

- `sameLexicalFieldSet` (codegraph callers + impact): the only production caller is `planSearch` (chunkstore_search.go:88), reached from `ChunkStore.Search` :246. The test caller is `TestChunkStorePayloadSelectorSkipsEngineFunctions`. Impact stops at `ChunkStore.Search`. The interface hop was traced by hand: `forkQdrantRouter.Search` (fork_qdrant_router.go:257-271) sends a text-collection request for a dataset without a fork profile to `store.Search`. Everything else goes to `bounded.Search`, which refuses any MatchExprs (docengine.go:357-358).
- `lexicalOf` (callers + impact): writers are `datasetPoint` (chunkstore.go:315, stamp :320) and `UpdateChunks` (chunkstore_update.go:234, stamp :239). The other callers are 16 qdrant tests.
- `lexicalFields` (callers): `isLexicalSource` :52, `lexicalOf` :104, `sameLexicalFieldSet` :155.
- `lexicalSpecVersion`: it is read at chunkstore.go:320, chunkstore_update.go:239 and chunkstore_write_test.go:101, the last comparing the stamp to the constant. No query-path reader.
- `QueryBuilder.queryFields` / `SetQueryFields`: `SetQueryFields` has one caller, a test (query_builder_test.go:442). `queryFields` is set at query_builder.go:78 (`InitQueryBuilder`) and :112 (`NewQueryBuilder`) and read at :409, :623 and :661. Runtime wiring: bootstrap/retrieval.go:75 `bm25Adapter.SetQueryBuilder(nlp.GetQueryBuilder())`. `QueryTokenizer` has one implementer, `QueryBuilder`.
- `MatchTextExpr` producers: every non-test `MatchTextExpr{` literal (24 sites) plus every later `.Fields =` assignment (skill_search.go:387/:535 openGauss only, memory.go:1561 `["content"]`).
- `git diff v1.1.0 -- nlp/query_builder.go nlp/query_builder_test.go`: only the four boost hunks and `WeighsTerms`. This confirms §1 and D5.

## Findings

### F1 (Codex 1), Medium: the re-parse done criterion counts stamps only, so lost chunks pass as done
- UNIT: U12 §5 (the U13 reindex step)
- VERDICT: CHANGE
- REASON: `StartParseDocuments` clears the old output before it enqueues and returns once the job is enqueued. If the ingest then fails, the old-stamp count is 0 while the document has no chunks, and §5 reports done.
- EVIDENCE: document_parse.go:180-183 (`clearParseResults` under `RerunWithDelete`) then :198-204 (`IngestDocuments`, enqueue only); design_u12.md §5 "Done = 0 old-stamp points".
- SCOPE: design §5 / U13 row only. Done = 0 old-stamp points **and** each re-parsed document is DONE with a chunk count greater than 0 (or equal to its count before the re-parse).
- Severity: Codex said High; lowered to Medium because the lab has 0 points today and fail state (d) does not cover this case.

### F2 (Codex 2), Low: a failed rename after cutover can leave a v1 vector under a v2 stamp
- UNIT: U12 §5
- VERDICT: CHANGE (cheap)
- REASON: the lexical `UpdateChunks` path writes payload (`lex_terms`, the v2 stamp) in a `set_payload` batch and the vectors in a later separate write. If the second write fails, a point keeps its v1 vector under a v2 stamp, and the stamp filter no longer counts it.
- EVIDENCE: chunkstore_update.go:233-262 (stamp in `changed`, then the separate `vectors` write); `TestChunkStoreUpdateSecondWriteFails` (chunkstore_write_test.go:510) pins that partial state.
- SCOPE: design §5. Take the old-stamp inventory (point ids and doc ids) before the binary install, with ingestion stopped. Writers on the old binary produce only v1, so that list is complete. Drive the re-parse from that list, then recount. Alternatively, run the recount before the API accepts user writes. This partial-write state already exists without U12 (L60 says "a re-run repairs"); U12 only makes the stamp filter blind to it.
- Severity: Codex said High; lowered because it needs a v1 point (none exist today) plus a failed second write inside the cutover window.

### F3 (Codex 3), Low: dataset-level compiler rows have no owning document to re-parse
- UNIT: U12 §5
- VERDICT: CHANGE
- REASON: wiki-graph compiler rows store the dataset id as `doc_id`, so "re-parse the owning documents" cannot rewrite them. Fail state (d) would block the smoke, so the error is visible, but §5 gives no repair path and sends the work back to U12, where there is nothing to fix.
- EVIDENCE: knowledge_compile/writer.go:768-770 (`"doc_id": kb`).
- SCOPE: design §5. Group the recount by `doc_id`. When `doc_id == kb_id`, re-run the dataset compile (or delete those rows, since the datasets are throwaway). Today the gap is theoretical: there are 0 `chunks_*` collections.

### F4 (R), Medium: the PLAN order does not make U13 depend on U12, yet §5 puts the recount in U13
- UNIT: U12 §5 / PLAN §7 U13, U13a rows
- VERDICT: CHANGE
- REASON: U13 lists `U3, U4, U10, U11, U13a, U14` and U13a lists `U3, U4, U10, U11, U14`; neither lists U12. U14 covers U12 "only if it landed". If U13 runs without U12, the deployed binary still writes `u7-lexical-1`, and a recount against the v2 literal fails on every new point. If U12 lands after U13a's build, the deployed binary does not contain it.
- EVIDENCE: PLAN.md U12/U13/U13a/U14 rows (around :341-345 in the main checkout).
- SCOPE: the PLAN U13/U13a rows and the U14 note. Add U12 to both dependency lists now that the reindex is approved, or make the §5 step conditional on "the installed binary contains U12" and name the stamp literal from the installed build.

### F5 (Codex 4 + R), Low: §2 table errors (no producer is missing)
- UNIT: U12 §2
- VERDICT: CHANGE (text only)
- REASON: (a) The skill rows are not empty. All three literals send `name^10, tags^5, description^3, content^1`. The skill index is not a text collection, so the router sends it to `bounded.Search`, which refuses MatchExprs. The `DatasetCollection` reason given is the wrong refusal point. With this fixed, `bm25_service.go:186/:190` are the **only** empty-Fields producers that can reach the gate, which is what D2 depends on. (b) `Paragraph` (:660) has no production caller. The production 7-field consumers are `Question` (:408/:622): retrieval, keyword chunk listing (chunk/chunk.go:1063) and BM25 with the tokenizer (bootstrap/retrieval.go:75). (c) Wiki graph (datasetartifact/service.go:1281), wiki pages and navigation hit feature gates before they build their expression, so "refused (not the 7-field set)" is the wrong refusal point. It is still refused, so the conclusion stands.
- EVIDENCE: skill_search.go:371-383, :508-517, :524-532; fork_qdrant_router.go:257-280; codex output (wiki/nav gates, not re-verified line by line: SUSPECTED for (c)).
- SCOPE: design §2 table only. No new producer sends the 7-field set with other boosts, so fail state (a) is not triggered.

### F6 (Codex 5 + R), Low: the cross pin passes vacuously on empty Fields
- UNIT: U12 §4.6 / §6
- VERDICT: CHANGE
- REASON: `sameLexicalFieldSet(nil)` returns true (chunkstore_lexical.go:157-159). If `queryFields` were emptied, the pin would still pass. Both one-sided boost mutants do turn it red while the builder emits seven fields.
- EVIDENCE: chunkstore_lexical.go:155-159; query_builder.go:660-664.
- SCOPE: the new test. Assert `len(Fields) == 7` (or non-empty) before calling `SameLexicalFieldSet`. Optionally build the expression with `Question` (the production path) rather than `Paragraph`.
- Buildability (Q3): sound, no cycle. There is precedent: `docengine_assert_test.go` and `vision_state_names_test.go` are already `package qdrant_test`, and the first imports `ragflow/internal/engine` (which imports qdrant). `engine` already pulls in `internal/tokenizer` (esoscommon/chunkfuncs.go:18, opengauss), so importing `nlp` adds no new native library to the qdrant test binary. The §4.6 alternative is therefore unnecessary. `NewQueryBuilder()` only warns on missing resource files (term_weight.go:68-91, synonym.go:52-80). It does not fail. The pin covers `NewQueryBuilder`. The runtime global (`GetQueryBuilder`) is covered transitively by `TestInitQueryBuilderGlobalQueryFields`'s DeepEqual against `NewQueryBuilder` (query_builder_init_lab_test.go:58). Say so in the test comment.

### F7 (R), Low: no pin catches a missing D3 version bump
- UNIT: U12 §6
- VERDICT: CHANGE
- REASON: the only stamp assertion compares the payload to the constant itself (chunkstore_write_test.go:101). The mutant "boosts changed, version left at `u7-lexical-1-fnv1a32`" survives every pin in §6. The U13 filter hard-codes the v2 literal, so that mutant would surface only at deploy, through fail state (d).
- EVIDENCE: chunkstore_write_test.go:101; design §6 table (no version row).
- SCOPE: `TestLexicalSpecFixture` or a new test. Assert `lexicalSpecVersion == "u7-lexical-2-fnv1a32"` next to the fixture weights, so a future boost edit without a bump forces the author to touch both.

### F8 (R + Codex), Low: the records span two trees, and one cite uses the wrong tree's line numbers
- UNIT: U12 §4.7
- VERDICT: CHANGE (text only)
- REASON: §4 says "one commit", but PLAN.md exists only in the main checkout (`spike/go-qdrant-rc1`), not in `wp17/merge-v110`. The DB record (`go_lab_rebase_prompt.md:4941`) exists only in the wp17 tree. The L60 cite `:3644-3647` uses main-checkout numbering. In the wp17 tree, where the code commit lands, the lexical-spec bullet is at `:3895-3898`.
- EVIDENCE: `ls` of PLAN.md in the wp17 worktree: no such file; `grep -n 'DB title boosts'` matches only in wp17 (:4941); `grep -n '^- Lexical spec'` gives wp17 :3895 and main :3644.
- SCOPE: design §4.7. The code commit carries the rebase-prompt edits (cite L60 by heading or by the wp17 line). PLAN §2 :139 and the U12 row get a separate commit on the main checkout.

## Verified clean

- D1/D2/D3/D5: the change set and its rationale are correct. `chunkstore_lexical.go:11-14` (header: "the seven token fields of QueryBuilder") stays true; only :40-41 needs the rewrite. Fixture arithmetic §4.5 (`2+2+30+2/2.2` for `guide`) is correct.
- `TestChunkStoreTextOnly` still orders x2 (title, 2) before x1 (content_ltks, about 0.91) at boost 2. The `title_tks^9` refusal case (chunkstore_search_test.go:405) still refuses.
- No other `title_tks^10` / `title_sm_tks^5` / `u7-lexical-1` literal needs a U12 edit. The remaining ones are upstream (esoscommon :73, infinity :1230-1231, datasetartifact :1336, other engines' tests) or fork parity. `vision_sidecar/vendor/rag/utils/text_lexical.py:29-30` and `rag/nlp/query.py:36-37` are the fork's `text_lexical` spec for `ragflow_*` collections and must **not** change. `types.go:147` is a generic comment example. The qdrant `COVERAGE.md`/`CONFORMANCE.md` do not state ChunkStore boosts.
- D4 premise: old-stamp points can only come from a writer on a pre-U12 binary. A successful lexical update recomputes from the merged payload and restamps v2. The fork route never reaches the gate.

## Answers

1. §2 is complete: no missed producer. Several rows are wrong (F5). D2 rests on BM25's raw fallbacks being the only empty-Fields producers that reach the gate, and that holds.
2. D2 is sound. D4 (no read-side check, no backfill writer) is sound, but the U13 step needs F1-F4.
3. §4.6 builds without a cycle and bites both one-sided mutants. Add a non-empty assertion (F6). Keep it in `qdrant_test` and drop the alternative.
4. Missing touches: a version-literal pin (F7), the PLAN U13/U13a dependency edit (F4), and corrected cites and commit split (F8). No other test or doc asserts ^10/^5 or the old version.

## Verdict

APPROVE WITH CHANGES. Codex said REVISE. Its two "High" findings concern the U13 runbook's done criterion, not the U12 code. The lab holds 0 ChunkStore points today, so they are runbook amendments (F1, F2) rather than a redesign. Only F4 and F1 need a decision before implementation; the rest are text and pin edits.
