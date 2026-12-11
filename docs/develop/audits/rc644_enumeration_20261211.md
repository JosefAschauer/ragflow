# RC-644 enumeration (2026-12-11, lab session): dataset-structure compiles on the Qdrant engine

Status: **enumeration only, for review.** RC-644 is class C, and its trigger has not fired (§0). No fix code is
written until the operator issues a work order (`feedback_fix_all_branch_bugs.md`: a C entry needs one before a
fix unit). Every cell is **lead-read** with file:line unless it says *not read* or *explorer* (the explorer sweep,
`rc644_sweep_explorer_20261211.md`, which the lead re-checked only where it says so) or *r1* (a sol r1 finding: lead
re-read for F1-F4, F7 and S2; taken from the reviewer's citation, *not lead-read*, for F5 except `:1910`/`:1966`, F6,
F8, F10's docengine cite and F12).

## 0. Trigger state (re-queried 2026-12-11, lab MySQL `ragflow_go`)

- Binding lookup: a compile is configured by `compilation_template_id` or `compilation_template_group_id`, in a
  dataset's `parser_config` (`internal/forksettings/normalise.go:36`) or a canvas Compiler component
  (`internal/ingestion/component/knowledge_compiler/common/types.go:161-174`).
- `knowledgebase` rows whose `parser_config` holds either key: **0**.
- `compilation_template`: 3 rows, all `kind = wiki`. `compilation_template_group`: 3 rows, all `status 0` (soft-deleted
  U3/U13 fixtures).
- `knowledge_compile_docs`: 3 rows, all `completed`, all for datasets that no longer exist (the U13 F9/F21 and U3
  wiki fixtures; RC-582 orphans).
- The trigger ("a lab dataset bound to a structure template, or a go-live requirement") has **not fired**.

## 1. Which surface a structure compile lands on

| Fact | Evidence |
|---|---|
| The lab engine type is `qdrant`, served by `forkQdrantRouter`. | `internal/engine/fork_qdrant_router.go:33-66` |
| A dataset **without** a fork profile goes to the upstream `qdrant.ChunkStore` (one collection per dataset). | router `:107-122`, `:164-195`, `:257-272` |
| A **fork-profile** dataset goes to the bounded `qdrant.DocEngine`, which refuses `InsertChunks` outright and serves `Search` only for `{doc_id}` (+ the scope `kb_id`). | `internal/engine/qdrant/docengine.go:87-89`, `:355-378` |
| Control: wiki compiles run on Qdrant today, and every one ran on an **upstream-kind** dataset (`?dataset_kind=upstream`). | `inputs/u13/f9/f9_build.sh:45`; checklist F9 and F21 (`inputs/u13/checklist.md:65,75`) |
| So any compile (wiki or structure) on a fork-profile dataset fails at the first `InsertChunks`. That is not RC-644's guard; it is the bounded engine's scope. | docengine `:87` (not probed at runtime) |

Consequence: "implement the structure writes on Qdrant" means **the upstream `ChunkStore` surface only**. A fork-profile
dataset stays refused, as for wiki.

## 2. Guard sites (five, two definitions)

| # | Site | Definition | What it blocks |
|---|---|---|---|
| G1 | `WriteMergedStructure` `writer.go:704` | `engineWriter.datasetStructureSupported` `writer.go:364-377` (injected `w.eng`; `nil` → supported; `""` → supported) | the structure merge write; called from `mergeStructureDataset` `consumer.go:1789`, under the write lock at `consumer.go:884-891`. Returns before the guard when `len(buckets) == 0` (`:701-703`). |
| G2 | `DeleteStructureForDocs` `writer.go:1041` | same | the ghost cleanup. Called from `processBatch` `consumer.go:775-786` **for every batch that retracts a deleted or disabled document** (`:743`), whatever template the dataset uses. Returns before the guard only when `deletedDocIDs` is empty (`:1038`). |
| G3 | `DeleteMergedForVariant`, empty variant set `writer.go:1900` | same | the whole "clear all outputs" branch, wiki and nav rows included. Its only caller is `Consumer.RebuildDataset` `consumer.go:422`, which has **no non-test caller** (codegraph `callers RebuildDataset`: 0; grep: only comments in `restore_state.go:42,73`, `scheduler.go:145,307`). |
| G4 | `DeleteMergedForVariant`, `VariantStructure`/`VariantMindmap` `writer.go:1949` | same | the per-variant structure clear. **No non-test caller** (r1 F1): `RebuildDataset` passes `nil` (G3 only), and `DeleteMerged` (`writer.go:1886`) passes `VariantWiki` only. |
| G5 | `GetDatasetStructure` `internal/service/datasetartifact/structure_graph.go:958` | package-level `datasetStructureSupported` `structure_graph.go:687-694` (process global `engine.GetEngineType()`) | `GET /datasets/:id/artifacts/structure` (`router.go:405` → `handler/dataset_artifact.go:536`). Its comment says it "keeps the API delete path in agreement", but G5 is its only call site. |

**New reach fact (wider than the register line):** G2 fires for wiki-only datasets too. On an upstream Qdrant dataset
with a wiki compile, deleting or disabling a compiled document makes `processBatch` return
`dataset structure graph unsupported on doc engine "qdrant"` after `StripMergedSources` has already run
(`consumer.go:765-786`). The batch fails and is retried with no cap (§5). Precondition: the document carries compile
variants, since the delete and status publishers emit only then (`document_crud.go:638`,
`knowledge_compile_status.go:43`; r1). Lead-read; **not probed at runtime**.

**Unguarded, ahead of G2 (r1 F2):** `StripMergedSources` (`writer.go:1327-1418`, called at `consumer.go:765`) searches
`available_int=1` rows by `source_doc_ids`, structure entity and relation rows included. It updates each row's
`source_doc_ids` by id and deletes every row whose sources are all gone. Its ops are S1-S3 in §3.

**Engine-independent defect found by r1 F3 (registered as RC-648):** because the strip already deletes every
all-sources-gone structure row, the G2 ghost scan finds none. It returns at `len(ghostIDs) == 0` (`writer.go:1111-1113`)
before the `kg_build_meta` loop. The marker is `available_int=0` (`:828`), so the strip never removes it either. A
kind's marker outlives its last entity on every engine.

Not guarded, not read: the document-level structure routes (`router.go:459-461`). Compiled-product serving
(`internal/agentic_rag/compiled_serve.go:153-172`, r1 F6) reads compiled rows, structure rows included, by
`source_chunk_ids` with `IncludeUnavailable: true`, without G5 (§4).

## 3. Engine operations behind the guards, upstream `ChunkStore` surface

The `ChunkStore` filter translation is generic: every unknown key becomes a keyword `match` or `match.any`
(`chunkstore_filter.go:126-133`, `:198-221`). `knowledge_graph_kwd` expands to `type_kwd OR knowledge_graph_kwd`
(`:103-116`), `id` maps through `StorageID` to `has_id` (`:224-248`), and `or`/`and` accept `[]map[string]any`
(`types/compilation.go:332-346`). Both translations go through `types.CompilationFilter` first (`:22`), which every
engine shares.

| Op | Call | Filter / row shape | ChunkStore handling | Verdict |
|---|---|---|---|---|
| O1 | G1 load existing, `mergeExistingStructureBuckets` `writer.go:882-898` | filter-only `Search`; `kb_id`, `scope_kwd`, `compile_kwd` (list), `knowledge_graph_kwd` (list); `Offset`/`Limit` 500; 13 `SelectFields` | `list` without order: count, then `scrollUpTo(offset+limit)`, then window (`chunkstore_search.go:334-371`) | expected OK; offset paging re-scrolls from 0 for each page (quadratic, not wrong). `compile_kwd` rewrite by `CompilationFilter` `types/compilation.go:225-245`: *not traced per kind.* |
| O2 | G1 insert, `writer.go:842-856` | string ids (`dataset_build_meta_<hash>`, `datasetLevelStructureID`); list payloads (`source_doc_ids`, `source_chunk_ids`, `compilation_template_ids`); one optional `q_<dim>_vec`; build marker rows carry **no vector** | `InsertChunks` `chunkstore.go:338`; `denseVectorOf` `:238-261` accepts zero or one dense key | expected OK. Wiki rows use the same shapes (F9/F21 PASS). A vector-less row is stored without a dense vector (`datasetPoint` `chunkstore.go:300-330`, `:326-328`); a batch with no vector into a **missing** collection is refused `ErrStoreMissing` (`:375-382`), which needs a dataset that never wrote a chunk. Pin R1: the marker row round-trips. |
| O3 | G1 stale delete `writer.go:858-860` | `{id: [..], kb_id}` | `idMatch` → `has_id` | expected OK |
| O4 | G2 ghost scan `writer.go:1061-1079` | as O1, 3 fields, no `compile_kwd` | as O1 | expected OK |
| O5 | G2 ghost delete `writer.go:1114` | `{id: [..], kb_id}` | as O3 | expected OK |
| O6 | G2 marker check `writer.go:1124-1138` | as O1 with scalar `compile_kwd`, `Limit 1` | as O1 | expected OK |
| O7 | G2 marker delete `writer.go:1145-1153`, after a `WalkRows` id read `:1142-1144` | `{kb_id, scope_kwd, compile_kwd, knowledge_graph_kwd: "kg_build_meta"}` | `DeleteChunks` `chunkstore_update.go:19` | shape expected OK; **not reached on the normal path** (RC-648, §2). O5 and O6 are reached only for rows without source tracking that the strip skipped. |
| O8 | G3 clear `writer.go:1909-1925`, after the `datasetArtifactClearIDs` reads (nav and dataset-scope scans, `:1910`) | `{kb_id, or: [{type_kwd: [nav_doc, nav_cluster]}, {type_kwd: [wiki_page, wiki_section], available_int: 1}]}`, then `{kb_id, scope_kwd: dataset}` | `or` → `should` | expected OK; **unreachable** (G3 has no caller) |
| O9 | G4 clear `writer.go:1958-1968`, after a `WalkRows` id read `:1966` | `{kb_id, scope_kwd, knowledge_graph_kwd: [entity, relation, kg_build_meta]}` | as O7 | expected OK; **unreachable** (G4 has no caller) |
| S1 | strip scan `writer.go:1327-1340` (unguarded) | `{kb_id, available_int: 1, source_doc_ids: [..]}`, offset paging, 4 fields | list-valued keyword `match.any` on a list payload | expected OK; wiki rows already take this path on Qdrant. *Not observed with deleted docs at runtime.* |
| S2 | strip update `writer.go:1381-1382` | `UpdateChunks {id: [one]}` → `{source_doc_ids: [..]}` | `parseChunkUpdate` (`chunkstore_update.go:62-116`): `source_doc_ids` falls to the default `set` branch (`:109-111`) and is not a lexical source | expected OK |
| S3 | strip delete `writer.go:1411-1416` | `{id: [..], kb_id}` | as O3 | expected OK |
| O10 | G5 counts `structure_graph.go:750,969,978` | filter-only, `Limit 1`, `Total` used | `list` total = `count` (`:351-356`) | expected OK |
| O11 | G5 full load ordered by `id` `structure_graph.go:508-515,602-603` | `OrderBy Asc("id")`, filter-only | the planner drops an `id` order key, as Elasticsearch does (`chunkstore_search.go:76-82`), so this is the unordered `list` branch: scroll in point order up to the limit (r1 F4) | expected OK; the rows come back in point order, not id order |
| O12 | G5 name scan `structure_graph.go:1295` | offset paging 1000 | as O1 | expected OK |
| O13 | **G5 keyword fallback** `structure_graph.go:1309-1318` | `MatchTextExpr{Fields: [content_ltks^10, content_sm_ltks]}` | `sameLexicalFieldSet` refuses any set other than the full 7-field `lexicalFields` (`chunkstore_search.go:87-90`, `chunkstore_lexical.go:43-51,155-175`) | **REFUSED.** A keyword search with no entity-name match answers an error. Red-pin R2. |
| O14 | G5 expansions `structure_graph.go:1382,1430,1467` | filter-only with entity/relation keyword lists | as O1 | expected OK; conds *not read individually* |
| O15 | G5 grouping `structure_graph.go:104` (`engine.VisitChunkGroups`) | adds `kb_id`, pages `Search` | as O1 (RC-619's helper; the upstream store has no `kb_id` refusal) | expected OK |

"Expected OK" means the shape matches a translation branch read above, not that it ran.

## 4. Readers of the same collection (explorer, Task A)

Full table: `rc644_sweep_explorer_20261211.md` §TASK A. Summary:

- Structure rows and wiki merged rows look the same to every reader: `compile_kwd` set, `scope_kwd = dataset`,
  `doc_id = kb`, `available_int = 1` (wiki: `writer.go:1196-1217`). So structure on Qdrant needs **no new exclusion**.
  Wherever a wiki row is kept out today, a structure row is kept out by the same predicate.
- Excluded by `must_not exists compile_kwd`: the document chunk list (`chunk.go:1119-1122`), chunk get (`:787-789`),
  the source-order lookup (`:1908-1912`), and the agent tool's `ExcludeCompiled`/`OnlyOriginalText`
  (`retrieval_nlp.go:504-506,537-540`).
- **Included by design**, as for wiki: `/api/v1/retrieval` by default. Lead-checked: `knowledgeCompilationFilter`
  (`internal/service/dataset/search.go:553-566`) answers `or[ordinary, scope_kwd = dataset]`. Chat retrieval sets no
  compile filter, and `PruneDeletedChunks` keeps dataset compile chunks (`retrieval.go:1537-1542`, explorer). Whether
  structure entity rows *should* rank in chat answers is a product question. It is the same on Elasticsearch today
  (*not compared*).
- Document delete (`{doc_id}`, `document_crud.go:621`) does not match `doc_id = kb` rows. The dataset delete drops
  every row of the dataset.
- Chunk counts are carried deltas, with no engine count query (explorer).
- Compiled-product serving (`agentic_rag/compiled_serve.go:153-172`, r1 F6) reads compiled rows by `source_chunk_ids`
  with `IncludeUnavailable: true`. It reads structure rows exactly as it reads wiki rows today, so no new exclusion
  is needed.

## 5. Binding entry points and batch failure (explorer, Task B)

Full tables: `rc644_sweep_explorer_20261211.md` §TASK B.

- **Binding entries:**
  - the dataset-level apply-parser-config route (`router.go:392` → `forksettings/apply_dataset.go:46`);
  - the fork document update (`forksettings/document.go:424,548`);
  - the canvas Compiler component (`knowledge_compiler/common/types.go:160-175`, `component.go:326-352`);
  - the dataset PUT (*not read*);
  - dataset create, which builds `parser_config` per pipeline component from the DSL defaults
    (`service/dataset/crud.go:268,328-342`, `pipeline_params.go:342-364`; r1 F8). Whether a Compiler component's
    template id lands there is SUSPECTED.

  §0 query form, re-run after r1 F8: a substring match `like '%compilation_template%'` over `knowledgebase.parser_config`,
  `document.parser_config`, `fork_dataset_profile.parser_config` and `user_canvas.dsl`. All four are **0**, so a
  key nested under a component id is covered too.

  None checks the engine type, so under shape (b) every one of them would need a refusal and a pin.
- **Palette:** structure kinds in `web/src/constants/compilation.ts:19-24`. The ee-stub palette's `StructureKinds` is
  empty (`web/src/ee-stub/pages/dataset/compilation/constants.ts:2`). Which module the build resolves is *not
  verified*.
- **Enqueue:** completed, enabled, disabled and deleted events (`ingestion_service.go:1675`,
  `knowledge_compile_status.go:49-51`, `document_crud.go:655`, `document_parse.go:529`) plus the MySQL backlog
  (`scheduler.go:231-252`). None checks the engine type.
- **Batch failure** (lead-checked `consumer.go:287-311`, `:1780-1789`):
  - a batch error writes `error_msg`, finishes the compile log FAILED and does not Ack;
  - corrected by r1 F7 (`scheduler.go:352-384,640-663,691-730`): after the lease expires, `TryClaim` can claim the
    same dataset again from its remaining backlog while the failed entries stay in inflight. `reclaimOne` moves them
    back to the backlog tail only when nothing else is claimable. Later events therefore run ahead of the failed
    ones, and `claimRow` clears `error_msg` on every claim (`:384`), so the error is visible only until the next
    claim;
  - no attempt counter or terminal state exists (r1 confirmed), so a G1 or G2 failure **retries without end**;
  - G1 runs at `:884` before the wiki write at `:1168`, so a batch that holds a structure product also loses its
    wiki products;
  - G2 at `:776` runs before both.

## 6. Prod parity (read-only, `ragflow_p1` on `feat/artifact-enrichment-p1`)

- Prod's doc engine is Qdrant: `docker exec ragflow_test printenv DOC_ENGINE` → `qdrant` (2026-12-11, bounded probe).
- Prod's structure merger has **no engine gate**. `dataset_structure_merger.py:238-271` (`_index_search`) calls
  `settings.docStoreConn.search` with the condition as given, after `index_exist_strict`.
- Prod's `qdrant_conn._build_filter` walks condition keys generically (`rag/utils/qdrant_conn.py:575` onward). Whether
  it accepts every structure filter, and whether prod's keyword fallback serves the two-field set: *not read.*
- So implementing the writes on the lab's upstream store is **parity at engine level**, not a new feature. Prod has no
  matching fix to carry over (the guard is Go-only, upstream-authored).
- Qualifier: prod's own datasets correspond to the lab's **fork-profile** kind (a plain create is fork-profile;
  `reference_lab_dataset_kind_upstream.md`). Under (a) those stay refused by the bounded engine, so a prod-shaped
  dataset gets no structure compile in the lab, and no wiki compile either. Shape (a) still wins on cost (§7).

## 7. Proposal (for the operator's work order; revised after sol r1)

Two shapes were named in the register line. Costed against §2-§5:

**(a) Serve dataset structure on the upstream `ChunkStore` (recommended).**
- Change: admit `qdrant` in both guard definitions (G1-G5).
- Fork-profile datasets under (a) (r1 F10): the guards then pass, so the first failure is the bounded engine's.
  - For G1 that is the `Search` refusal of the existing-row load (`docengine.go:353-375`), not `InsertChunks`.
  - For G5 it is the read refusal.
  - Reach is low: a fork-profile document gets no compile variants (r1, SUSPECTED low).
  - The fix unit pins which refusal answers and that it names the fork route.
- O13 needs a design decision; the fix-unit design settles it before code:
  - The store bakes field boosts into one sparse vector at insert (`lexicalOf`, `chunkstore_lexical.go:104-124`), so
    `content_ltks^10, content_sm_ltks` cannot be served exactly.
  - Structure rows carry no other lexical field (`writer.go:778-779`), so the default field set matches the same rows,
    weighted 2:1 instead of 10:1.
  - Open points (r1 F12): the query parser rejects bare uppercase `AND`/`NOT` (`chunkstore_query.go:91-92`), and
    whether `textQuery` can carry them is SUSPECTED. Prod's Qdrant fallback scores fields differently (cited by r1 as
    `ragflow_p1 qdrant_conn.py:428-444,1771-1789`, *not lead-read*).
- Fixes the G2 failure on wiki datasets in the same change. Engine-level parity with prod (§6, with its qualifier).
- Pins (integration tier, real Qdrant `ChunkStore`, no mocks). One assertion and one killed mutant per cell:

  | Pin | Cell | Input | Expected |
  |---|---|---|---|
  | P0 (red first) | G2 on a wiki dataset | upstream dataset, wiki rows with `source_doc_ids [d1]`, then `DeleteStructureForDocs([d1])` | nil error (today: unsupported) |
  | P0b | G2 on a disabled document | as P0 through the disabled branch (`consumer.go:743`) | batch completes |
  | P1 | O1 | existing entity row, re-merged bucket | sources unioned from the stored row |
  | P2 | O2 entity / relation | write | rows read back with `type_kwd`, `name_kwd` / `from_entity_kwd`, `to_entity_kwd` |
  | P3 | O2 marker | write | the vector-less `kg_build_meta` row is stored |
  | P4 | O3 | re-keyed bucket | the stale id is gone |
  | P5 | S1+S2 | a row with sources `[d1, d2]`, `d1` deleted | `source_doc_ids == [d2]` |
  | P6 | S3 | a row with sources `[d1]`, `d1` deleted | the row is gone |
  | P7 | O4+O5 | an untracked row next to a tracked ghost | the untracked row survives |
  | P8 | O10 | 3 entities, 2 relations | totals 3 and 2 |
  | P9 | O11 | ordered load | every row is returned (order not asserted) |
  | P10 | O12 | more than one page of names | every name is seen |
  | P11 | O13 | keyword with no name match, one description hit | that entity is returned, no error |
  | P12 | O14 | a relation expansion from a seed entity | its neighbours are returned |
  | P13 | O15 | grouped read | each group is returned once |
  | P14 | fork-profile under (a) | a fork-profile dataset | the named bounded refusal, not a silent empty answer |
  | P15 | guard agreement | unit | both definitions admit the same engine set |

  O6, O7, O8 and O9 get no pin: O7 waits on RC-648, and O8/O9 have no caller (G3/G4). P0 needs a fixture with a deleted
  document.
- Acceptance:
  - U8's runtime compile: a structure template is bound to a throwaway upstream dataset, the compile completes, and
    `GET /datasets/:id/artifacts/structure` answers 200 with entities. That closes U8's UNVERIFIED runtime compile.
  - The P0 scenario at runtime: delete a compiled document from a wiki dataset; the compile log reaches COMPLETED.
- RC-645 (r1 F13): its re-check trigger is RC-644's trigger (a dataset bound) or a timeline binding, not the guard
  change. The acceptance probe binds a structure template, so it fires that trigger, and RC-645 is re-checked with
  that probe.

**(b) Refuse up front.**
- Hide the structure kinds from the palette on Qdrant.
- Refuse every binding entry in §5: apply-parser-config, fork document update, the canvas Compiler, dataset PUT and
  dataset create, with one pin each.
- G2 still has to change for wiki datasets. Its filters translate on the store (O4-O6), so under (b) it would also
  admit `qdrant` (r1 F9). (b) therefore includes G2's guard change and P0/P0b/P5-P7, plus five or more refusals.
- It diverges from prod, which serves structures on Qdrant.

**Recommendation:** (a). (b) needs the same G2 change and pins, plus the refusals, and loses parity with prod.

**Class:** stays **C**. Prod census use is 0 for wiki and every structure kind
(`audits/readiness_20261107/prod_usage_census.md:38,148`), and no lab binding exists at any nesting level (§0, §5).
The wider G2 reach is the only new fact. If wiki on Qdrant is a go-live requirement, G2 alone is an A-candidate, and
that is the operator's call.

## 8. Review record

- Sol r1 (`rc644_review_sol_r1.md`, final report only): REVISE, F1-F13. All are folded above.
  - F3 is registered separately as RC-648.
  - Round 2 is not run. The folds are corrections against code the reviewer cited, which the lead re-read for F1,
    F2 (including the strip loop body `writer.go:1327-1395`: no type skip), F3, F4, F7 (`scheduler.go:352-390,
    636-733`) and S2. The remaining risk is listed as open: O13's design, and the SUSPECTED or not-lead-read cells
    (F5 in part, F6, F8, F10 reach, F12). The pin table is reviewed with the fix-unit design.
- Runtime check 2026-12-11 (advisor): `knowledge_compile_docs_backlog` and `_inflight` both hold 0 rows. The raw
  ingestor log (`rtk proxy docker logs --since 72h`) has 57 lines and 0 hits for `dataset structure graph
  unsupported|batch processing failed`. The container is younger than the U13 fixtures, and those deleted
  datasets, not compiled documents. So there is **no runtime evidence either way**, and the G2 wiki reach stays
  lead-read.
- Register sweep: the uncapped compile retry (F7) is engine-independent, and no entry covers it. Registered as RC-649.
