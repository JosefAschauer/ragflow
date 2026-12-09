# U12 design: title boosts ^2/^2 on the Qdrant ChunkStore (DB, R3, C45)

Branch `wp17/merge-v110` (worktree `/home/jo/rf/ragflow_go-wp17`, HEAD `de0b38110`). Lead: lab session, 2026-12-09.
PLAN row: §7 U12. Reindex: approved by the operator on 2026-12-09 (PLAN §8).

## 1. Hard facts (verified this session)

- The merge commit keeps `title_tks^10`, `title_sm_tks^5` in `internal/service/nlp/query_builder.go:79-80, 113-114`
  and `query_builder_test.go:33-34, 386-387`. `git diff v1.1.0` on those two files shows only these boost lines
  and the lab's `WeighsTerms` (`query_builder.go:126-131`).
- The divergence pin is `TestInitQueryBuilderGlobalQueryFields` (`query_builder_init_lab_test.go:27`, check at
  `:54`), and the record is `go_lab_rebase_prompt.md:4941-4944` and PLAN §2 `:139`.
- The Qdrant ChunkStore bakes boosts into each point's sparse `lexical` vector at write time
  (`chunkstore_lexical.go:104-122` `lexicalOf`). Writers: `datasetPoint` (`chunkstore.go:315`, stamp `:320`) and the
  lexical update path (`chunkstore_update.go:233-240`). Nothing reads `lexical_spec_kwd` on the query path.
- The gate is `planSearch` (`chunkstore_search.go:86-89`), which calls `sameLexicalFieldSet`
  (`chunkstore_lexical.go:155-180`). It needs the exact names and boosts, and an empty list counts as the indexed
  set. `planSearch` is its only non-test caller (codegraph).
- Fork datasets never reach the gate: `DocEngine.Search` (`docengine.go:357-358`) refuses every `MatchExprs` request
  with `forkRetrievalRoute`. Fork ranking comes from the sidecar's own Python query builder. U12 changes no
  fork-parity ranking.
- Import graph: `internal/service/nlp` depends on `internal/engine/qdrant` (`go list -deps`). So a package-`qdrant`
  test cannot import `nlp`, but an external `qdrant_test` package can.
- **Lab data (read 2026-12-09, `qdrant-go` at its container IP, not localhost):** there is no `chunks_*`
  collection. The collections are `ragflow_*` fork text, `*_vision`, `ragflow_doc_meta_*` and
  `ragflow_trial-tenant`. Today the reindex covers **0 points**.

## 2. Enumeration: `MatchTextExpr` producers vs the gate (non-test, `grep 'MatchTextExpr{'`)

| Producer | Fields | Reaches the gate today | After U12 |
|---|---|---|---|
| `nlp/query_builder.go:408, :622, :660` (`Question`, `Paragraph`, third) | `qb.queryFields` | served (^10/^5 = spec) | served only if the spec is ^2/^2; otherwise **every QueryBuilder text match is refused** (R3) |
| `agentic_rag/bm25_service.go:186, :190` (no tokenizer, or `Question` nil) | empty | served (empty = indexed set) | same; see §3 D2 |
| `agentic_rag/bm25_service.go` with a tokenizer | `Question` → queryFields | as QueryBuilder | as QueryBuilder |
| `skill_search.go:371, :508, :524` | empty | skill index: `DatasetCollection` refuses non-`ragflow_<tenant>` names | unchanged |
| `datasetartifact/service.go:1335` | `title_tks^10, title_sm_tks^5, content_ltks^2, content_sm_ltks` (4 fields; upstream, same at the tag `:1329`) | refused (not the 7-field set) | refused; pre-existing, not U12 |
| `datasetnav.go:601`, `structure_graph.go:1312`, `wikisearch/engine_service.go:103`, `graph/search.go:141, :178`, `graph/pipeline.go:205, :267`, `kg_service.go:469`, `memory.go:1542` | other field sets | refused or other index | unchanged |
| `opengauss`, `vastbase`, `oceanbase`, `infinity` internal plans | engine-internal | other engines | unchanged |

Other literals: `esoscommon/chunkfuncs.go:73` (the ES/OS empty-Fields default, ^10/^5) and `infinity/chunk.go:1230-1231`
(^10/^5) are upstream at the tag and not touched. `bm25_service.go:33` already says ^2.

## 3. Decisions

- **D1. Mirror QueryBuilder.** Set `lexicalFields` to `title_tks` 2 and `title_sm_tks` 2. Rewrite the comment at
  `:40-41`: the set is QueryBuilder's `queryFields`. It no longer equals the Elasticsearch empty-Fields default
  (`esoscommon/chunkfuncs.go:73`, still ^10/^5 at the tag).
- **D2. Empty Fields stays "the indexed set".** Refusing it would break the BM25 fallback (`bm25_service.go:186, :190`).
  The only difference from ES's empty default is the two title boosts, which is the tag's own QueryBuilder ranking.
  The `sameLexicalFieldSet` doc line is kept.
- **D3. Bump `lexicalSpecVersion`** to `u7-lexical-2-fnv1a32`. Hash and tf rules are unchanged; only the boosts
  move.
- **D4. No read-side stamp check and no backfill writer.** Lab data has 0 ChunkStore points (§1). A point on the old
  stamp can only come from an ingest on the pre-merge binary before U13. So the reindex is a **U13 step**, not U12
  code (§5). A backfill writer would be new code with no data to run on.
- **D5. Take the tag's boost lines** in `query_builder.go` and `query_builder_test.go`. After U12,
  `git diff v1.1.0 -- internal/service/nlp/query_builder.go internal/service/nlp/query_builder_test.go` shows only
  `WeighsTerms`.

## 4. Changes (one commit)

1. `internal/service/nlp/query_builder.go:79-80, 113-114` → `^2`/`^2`; `query_builder_test.go:33-34, 386-387` → `^2`/`^2`.
2. `query_builder_init_lab_test.go`: the pin asserts `title_tks^2`, `title_sm_tks^2`. The comment drops "recorded
   divergence" and says the global equals NewQueryBuilder's list at the tag's boosts. This pin guards
   `InitQueryBuilder` against drift from `NewQueryBuilder`, which is still lab-useful, so it is kept.
3. `internal/engine/qdrant/chunkstore_lexical.go`: `lexicalFields` titles 2/2, the D1 comment, D3 version.
4. `chunkstore_search_test.go:36`: `textExpr` builds `title_tks^2`, `title_sm_tks^2`.
5. `chunkstore_write_test.go:640-646` `TestLexicalSpecFixture`: `guide` = `2*1 + 2*1 + 30*1 + 2*(1/2.2)`.
6. **New cross-package pin** (external test package, no cycle): `internal/engine/qdrant/export_test.go` exposes
   `SameLexicalFieldSet = sameLexicalFieldSet`. `internal/engine/qdrant/lexical_querybuilder_test.go`
   (`package qdrant_test`) asserts that `nlp.NewQueryBuilder().Paragraph("", []string{"k"}, 0).Fields` passes it.
   This makes a future drift on either side red, and it executes R3's "refused" claim, which was only inferred.
   Alternative, if the extra native deps in the qdrant test binary are a problem: put the pin in
   `internal/service/nlp` against an exported `qdrant.LexicalFieldSpec()`. That needs one exported accessor (a
   production API used only by a test), so it is not preferred.
7. Records in the same commit: `go_lab_rebase_prompt.md:4941-4944` (DB: "U12 took ^2/^2; Qdrant lexical spec v2;
   reindex at U13 by stamp count"); L60's lexical-spec bullet (`go_lab_rebase_prompt.md:3644-3647`) gets the D1/D2 sentence
   and the v2 version; PLAN §2
   `:139` and §7 U12 row.

## 5. Reindex = U13 step (added to the U13 row)

After the binary install and before the smoke, with no ingestion task RUNNING:
- For each `chunks_*` collection in `qdrant-go` (container IP), count points whose `lexical_spec_kwd` is not
  `u7-lexical-2-fnv1a32`.
- 0 → done. N > 0 → re-parse the owning documents. They are throwaway lab datasets: the existing ingest path writes
  the v2 stamp. Then recount.
- Done = 0 old-stamp points. The step can be re-run by its filter.

## 6. Pins and mutants

| Pin | Mutant | Expected |
|---|---|---|
| `TestInitQueryBuilderGlobalQueryFields` | `InitQueryBuilder` title back to ^10 | red |
| `query_builder_test.go` `TestNewQueryBuilder` | `NewQueryBuilder` ^10 | red |
| new `qdrant_test` cross pin | `lexicalFields` title 10 (QB ^2) | red |
| new `qdrant_test` cross pin | QB ^10 (spec 2) | red |
| `TestLexicalSpecFixture` | `lexicalFields` title 10 | red |
| `chunkstore_search_test` lexical cases | `lexicalFields` title 10 | red (gate refuses `textExpr`) |

## 7. Verification

`bash build.sh --test ./internal/engine/qdrant/... ./internal/service/nlp/... ./internal/agentic_rag/...`, then the
full unit tier, `bash build.sh --go`, `--api`/`--ingestor` help, and `ld.lld` checked. Tagged tier: `qdrant`
integration (`chunkstore_integration_test.go`, `textvectors_integration_test.go`) if it compiles against the lab
Qdrant; otherwise UNVERIFIED and carried to U13.

## 8. Failure states

- (a) A producer that sends the 7-field set with other boosts turns up: stop and report.
- (b) A mutant survives: strengthen the pin.
- (c) The external test package pulls a cycle or fails to link: use the §4.6 alternative and record it.
- (d) The U13 recount is non-zero after the re-parse: no smoke; back to U12.

## 9. Review r1 dispositions (sol, `review_u12design_sol_r1.md`, APPROVE WITH CHANGES; lead-verified)

All accepted. Where they differ, these override §2-§5.

- **F1, F2, F3 → §5 runbook.** These steps replace §5:
  1. Before the binary install, with ingestion stopped: list every `chunks_*` point whose `lexical_spec_kwd` is not
     `u7-lexical-2-fnv1a32` (id, `kb_id`, `doc_id`). The list is what gets re-parsed, so a point that a rename left
     with a v2 stamp over an old vector is caught too (F2: `chunkstore_update.go:233-262` writes the stamp and the
     vector in two separate writes).
  2. After the install, re-parse each listed document.
     - Rows with `doc_id == kb_id` are wiki-graph compiler rows (`knowledge_compile/writer.go:768-770`). Re-run that
       dataset's compile, or delete the rows (F3).
  3. Done means all of these hold:
     - every re-parsed document is DONE with a chunk count above 0 (F1: `document_parse.go:180-204` clears the old
       chunks and then only enqueues);
     - every re-run compile is DONE;
     - a recount finds 0 points off the v2 stamp.
  - With 0 `chunks_*` collections today, step 1 is expected to be an empty list.
- **F4.** PLAN U13a and U13 rows get U12 as a dependency. U12 lands, since the operator approved the reindex.
- **F5. §2 corrections** (no producer was missing):
  - Skill searches send `name^10…`; the bounded engine refuses them.
  - `Paragraph` has no production caller; the production paths go through `Question`.
  - The only empty-Fields producers that reach the gate are the raw BM25 fallbacks (`bm25_service.go:186, :190`).
- **F6.** The cross pin first asserts `len(Fields) == 7`, then checks `SameLexicalFieldSet`, because an empty list
  passes. It builds Fields through `Question`, which is the production path. If `Question` needs resources the unit
  tier lacks, the pin falls back to `Paragraph`, and the report records the fallback.
- **F7.** `chunkstore_write_test.go:101` (or a new pin) asserts the literal `u7-lexical-2-fnv1a32`. Mutant: the
  version constant is not bumped → red.
- **F8. Two commits:**
  - (a) On `wp17/merge-v110`: the code, the tests, and `go_lab_rebase_prompt.md` there (L60 `:3895`; DB `:4941`).
  - (b) On `spike/go-qdrant-rc1` in the main checkout: PLAN §2 `:139`, the U12 row, the U13 and U13a dependencies,
    and the U13 runbook step.
