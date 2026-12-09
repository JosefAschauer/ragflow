# U12 diff review r1 (sol)

Reviewer: codex gpt-6.2-sol (profile: default), Codex app 0.175.0, read-only sandbox; findings verified by the
codex-code-reviewer agent against the worktree. Raw output: `/tmp/ragflow-go-codex-review-u12.out`.

Scope: `git -C /home/jo/rf/ragflow_go-wp17 show 99224a4cd` (parent `de0b38110`, 9 files). Binding design:
`inputs/u12/design_u12.md` (§9 overrides §2-§5). No tests, builds or Qdrant queries were run.

## Impact checked

| Symbol | Tool | Callers / writers / readers |
|---|---|---|
| `lexicalFields` | codegraph impact/callers/callees, rg | `lexicalOf` (sparse vector build: `datasetPoint` insert path, lexical `UpdateChunks`), `isLexicalSource` (update recompute decision), `sameLexicalFieldSet` (search gate) |
| `sameLexicalFieldSet` | codegraph impact/callers, rg | `planSearch` <- `Search` (only non-test caller); test alias `SameLexicalFieldSet` in `export_test.go` for the `qdrant_test` pin |
| `lexicalSpecVersion` | codegraph (0 refs, constant readers missed), grep | writers `chunkstore.go:320` (`datasetPoint`) and `chunkstore_update.go:239`; no query-path reader; test literal `chunkstore_write_test.go:103` |
| `NewQueryBuilder` | codegraph callers, rg | chunk-list and memory-message fallbacks; cross pin; child-process global pin |
| `InitQueryBuilder` | codegraph callers, rg | `InitQueryBuilderFromTokenizer` at bootstrap; global read by retrieval, chunk list, BM25 bootstrap |
| old literals `title_tks^10`, `title_sm_tks^5`, `u7-lexical-1` | grep (repo, excl. .codegraph/node_modules) | `u7-lexical-1`: 0 hits. `^10/^5`: `esoscommon/chunkfuncs.go:73`, `infinity/chunk.go:1230-1231` (other engines, tag code), `datasetartifact/service.go:1336` (4 fields, refused before U12 too), opengauss/vastbase tests (own engines), historical audits only |

## Q1 design conformance (§4 + §9 F6/F7)

UNIT: U12 code+tests. VERDICT: PASS. REASON: all seven §4 items present, nothing extra; F6 (Question path, len==7
before gate) and F7 (stamp literal) implemented; `git diff v1.1.0` on the two QueryBuilder files shows only the
`WeighsTerms` hunk (6 insertions). EVIDENCE: `chunkstore_lexical.go:28,40-46`, `lexical_querybuilder_test.go:15-27`,
`chunkstore_write_test.go:101-103`, `query_builder.go:79-80,113-114`. SCOPE: none.

## Q2 pins

UNIT: U12 pins. VERDICT: PASS. REASON: cross pin goes through production `Question` (English branch returns
`Fields: qb.queryFields`, `query_builder.go:408-409`), the length guard defeats the empty-list default
(`chunkstore_lexical.go:157-159`), the gate compares names and numeric boosts in any order, so title drift on either
side is red. Fixture `guide` = 2*min(2,1) + 2*1 + 30 + 2*(1/2.2) matches the spec; restoring either old title boost
changes it. Stamp literal catches the unbumped-constant mutant. `chunkstore_search_test.go:405` (`title_tks^9`)
still a valid refusal case. Integration fixture (`chunkstore_integration_test.go:133-137`) carries no title fields,
so its ranking assertions are title-boost independent (live run still UNVERIFIED, carried to U13).
EVIDENCE: as cited. SCOPE: none.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | `docs/develop/go_lab_rebase_prompt.md:4949-4950` | DB record states the reindex as "re-parse every document with a `chunks_*` point off the v2 stamp"; the accepted runbook (design §9 F1-F3, PLAN U13 row :342) lists point ids before install (a rename can leave a v2 stamp over an old vector, `chunkstore_update.go:233-262`), treats `doc_id == kb_id` compile rows by re-compile or delete, and requires DONE with chunks > 0 | Reword to point at the U13 runbook (or state list-before-install + compile rows) | VERIFIED |
| 2 | Low | `internal/engine/qdrant/chunkstore_write_test.go:101-102` | Comment says a spec change without a version bump "fails here together with TestLexicalSpecFixture"; a boost change plus an updated fixture with the v2 stamp kept passes both. Only the "constant not bumped from v1" mutant is caught | Narrow the comment to what it pins (the stamp equals the literal v2) | VERIFIED |
| 3 | Low | `docs/develop/go_lab_rebase_prompt.md:4946-4947` | DB record cites `query_builder_init_lab_test.go:27`; this commit removed a comment line above the test, so `TestInitQueryBuilderGlobalQueryFields` is now at `:26` (Codex reported the refs as correct; agent-verified by grep) | `:27` -> `:26` | VERIFIED |

UNIT: U12 records. VERDICT: CHANGE (findings 1, 3). REASON/EVIDENCE: above. SCOPE: the DB record lines only.
UNIT: U12 F7 comment. VERDICT: CHANGE (finding 2). SCOPE: the two comment lines only.

## Q3 rebase-prompt texts

L60 bullet (`:3895-3902`): accurate. Version literal, boosts, tf rules, ES default `^10/^5` at
`esoscommon/chunkfuncs.go:73`, empty Fields = indexed set (`chunkstore_lexical.go:157`) keeping the raw BM25
fallbacks (`bm25_service.go:186,:190`, no `Fields`) served, pin name and file all match code. DB record: query_builder
line refs correct (`:79-80,113-114`; test `:33-34,386-387`); see findings 1 and 3.

## Q4 made false elsewhere

Nothing. No other test asserts the v1 stamp or the ^10/^5 ChunkStore boosts; `COVERAGE.md`/`CONFORMANCE.md` make no
claim on ChunkStore title boosts or stamp; no other doc repeats the old "equals the Elasticsearch default" claim;
no non-test producer sends the 7-field set with other boosts (failure state (a) not hit).

## Verdict

APPROVE WITH CHANGES (three Low text fixes; no code defect).
