# RC-650 enumeration delta, 2026-12-13: the 12-11 enumeration and its sol r1 review against HEAD

Status: **delta for review** (auditor, read-only, 2026-12-13). No design. Not yet reviewed. Findings N1-N5 are not yet
in the register (the lab session owns it).

Base: `rc650_enumeration_20261211.md` (tree `619894b37d`) and `rc650_enumeration_review_sol_r1.md` (tree
`ea88312ed7`). `git diff --stat 619894b37d..ea88312ed7 -- internal/ vision_sidecar/` is empty, so both read the same
code. This note reads them against `spike/go-qdrant-rc1` HEAD `c671e7a7af`. Operator decisions not reopened: shape X,
compile on every parse, wiki rows out of fork retrieval. Marks: **READ** = read at HEAD in this run; **DIFF-EMPTY** =
the cited file has no change since `ea88312ed7` (`git diff --shortstat` empty), so a cite into it still holds by
line and its verdict keeps its original grade (lead-read, *explorer* or SUSPECTED); **INFERRED** = derived from reads,
not traced to the end. Line cites in changed files were relocated mechanically: the old line's text
(`git show ea88312ed7:<file>`) found with `grep -nF` at HEAD.

## 0. What changed since the review tree

`git diff --name-only ea88312ed7..HEAD` (non-test, `internal/`): `dao/fork_steps.go`,
`dao/knowledge_compile_claim_attempts_migration.go`, `engine/qdrant/chunkstore_lexical.go`,
`engine/qdrant/chunkstore_search.go`, `engine/qdrant_integration.go` (new, `integration` tag),
`engine/types/{structure,types}.go`, `entity/knowledge_compile_doc.go`, `handler/dataset.go`,
`ingestion/knowledge_compile/{consumer,event,reader,restore_lease,scheduler,service,structure_integration,wiki_contribution,wiki_dirty,writer}.go`,
`ingestion/service/ingestion_service.go`, `ingestion/task/knowledge_compiler_wiring.go`, `router/router.go`,
`service/dataset/compilation_status.go`, `service/datasetartifact/structure_graph.go`,
`service/document/{document,document_crud,document_dataset_update,document_parse,knowledge_compile_status,wiki_refresh}.go`,
`service/ingestion_task_service.go`. `internal/ingestion/component/` gained one test file only
(`structure_lexical_fields_test.go`).

**DIFF-EMPTY** (every cite into them still holds by line): `engine/fork_qdrant_router.go`, `engine/qdrant/docengine.go`,
`engine/qdrant/chunkstore.go`, `engine/qdrant/chunkstore_update.go`, `engine/group.go`,
`ingestion/service/fork_document.go`, `ingestion/forkrun/`, `forksettings/`, `forkquery/`, `forkindex/`,
`service/chunk/chunk.go`, `ingestion/task/pipeline_executor.go`, `ingestion/knowledge_compile/wiki_map_store.go`,
`ingestion/knowledge_compile/dataset_log.go`, `service/document/document_ingest.go`,
`service/document/fork_document_update.go`, `service/user_delete.go`, `service/dataset/crud.go`,
`service/dataset/search.go`, `service/datasetartifact/service.go`, `service/agentic_rag/compiled_serve.go`,
`service/nlp/datasetnav.go`, `service/chat_pipeline.go`, `dao/migration.go`, `vision_sidecar/`.

## 0.1 Impact pass (READ: `codegraph callers`, plus grep where CodeGraph misses a callback)

| Symbol | Definition at HEAD | Production callers at HEAD |
|---|---|---|
| `runForkDocument` | `ingestion/service/fork_document.go:266-307` | `defaultRunDocumentTask` `ingestion_service.go:1530` |
| `forkPipelineResult` | `fork_document.go:309-320` (no `CompiledVariants`) | `runForkDocument` `:296` |
| `stagePendingCompileEvent` | `ingestion_service.go:1646-1661` | `defaultRunDocumentTask` `:1612`; `runForkDocument` `fork_document.go:297` (tests: `run_task_test.go:29`, `fork_done_gate_test.go:131`) |
| `publishPendingCompileEvent` | `ingestion_service.go:1669-1683` | `runTask` `:1117`, only when `settled == DONE` (`:1116-1120`) |
| `clearParseResults` | `service/document/document_parse.go:441-560` | `StartParseDocuments` `:181` (re-parse); `clearDocumentParseResults` `:396` ← `document_ingest.go:303` (delete-only) |
| `documentKnowledgeCompileTypes` | `knowledge_compile_status.go:67-118` | `clearParseResults` `document_parse.go:521`; `deleteDocumentFull` `document_crud.go:401`; `RemoveDocumentKeepFile` `:453`; `publishKnowledgeCompileStatusChange` `knowledge_compile_status.go:38` |
| `publishKnowledgeCompileStatusChange` | `knowledge_compile_status.go:37-48` | `BatchUpdateDocumentStatus` `document_dataset_update.go:177`; `updateDocumentStatusOnly` `document_parse.go:1152` (← `document_dataset_update.go:559` and the fork PATCH `fork_document_update.go:210`) |
| `publishRevertedStatus` (new, RC-653 P3) | `document_dataset_update.go:283-290` | `revertStatusToggle` `:239`, `:264` |
| `deleteDocEngineData` | `document_crud.go:629-679` | `deleteDocumentFull` `:405`; `RemoveDocumentKeepFile` `:480` |
| `loadWikiCompilerParams` | `ingestion/task/knowledge_compiler_wiring.go:276-294` | `compileDirtyWikiDocument` `:214` |
| `compileDirtyWikiDocument` | `knowledge_compiler_wiring.go:190-274` | installed as a callback in `init` `:87` (`SetWikiDirtyCompiler`); run by `processWikiDirty` `wiki_dirty.go:241-280` |
| `replaceDirtyWikiProducts` | `knowledge_compiler_wiring.go:420-457` | `compileDirtyWikiDocument` `:212`, `:223`, `:235`, `:273` |
| `DeleteDocLevelForDocs` | **GONE** (`codegraph`: symbol not found; `grep -rn` over `internal/`: 0 hits) | none |
| `ProjectWikiGraph` | `knowledge_compile/writer.go:1734` | `processBatch` `consumer.go:1390` |
| `loadActiveDocumentWikiPages` | `writer.go:1881-1952` | `ProjectWikiGraph` `:1735` |
| `enabledDocumentIDs` | `reader.go:88-98` | `loadActiveDocumentWikiPages` `writer.go:1886` only (RC-710 removed the reader's use) |
| `selectWikiPagesForMerge` (new, RC-710) | `wiki_contribution.go:539-610` | `processBatch` `consumer.go:1045` |
| `documentStatuses` (new, RC-653) | `consumer.go:688-701` | `processBatch` `:811`; `selectWikiPagesForMerge` `wiki_contribution.go:580` |
| `prepareWikiContributionDiff` | `wiki_contribution.go:416-` | `processBatch` `consumer.go:895` (first engine call of the batch) |
| `markWikiDirty` (chunk) | `service/chunk/chunk.go:2298-2309` | `SwitchChunks` `:1427`; `UpdateChunk` `:1740`; `RemoveChunks` `:1875`; `AddChunk` `:2275` |
| `MarkWikiDocumentDirty` | `knowledge_compile/wiki_dirty.go:84-87` | `chunk.go:2305`; `markDocumentWikiDirty` `wiki_refresh.go:271` (itself without callers: grep 0) |
| `removeNavLocked` | `consumer.go:2134-2150` | `processBatch` `:980` (retraction), `:1057` (completion without nav input) |
| bounded refusals | `engine/qdrant/docengine.go` (DIFF-EMPTY): `searchFilter` `:353-382`, `Search` `:385-452`, `parseChunkCondition` `:179-259`, `CreateChunkStore`/`InsertChunks` `:84-89`, `ChunkStoreExists` `:126-131`, `DropChunkStore` `:669-675` | via `forkQdrantRouter` (DIFF-EMPTY) for every fork-profile dataset |
| `forkrun` plan/admit refusal of `structure_compile` | DIFF-EMPTY: `vision_sidecar/canonical_plan.py:419-423`, `forkrun/runner.go:388-389`, `forkrun/admit.go:292-293` | unchanged |
| `forksettings` normalise / apply_dataset | DIFF-EMPTY: `normalise.go:36-106`, `apply_dataset.go:46-65` | unchanged |

Engine wiring (READ): the consumer's reader, writer and contribution store all take one engine
(`knowledge_compile/service.go:86-95`, `WithStorage`), passed from `ingestion_service.go:572` as `e.deps.Engine`, which
is `engine.Get()` (`ingestion/ingestor/server.go:118-119`), the `forkQdrantRouter` in the lab. The dirty-wiki
compiler takes `kcWiringDeps.Engine` = `engine.Get()` (`server/bootstrap/agent.go:80`). No `knowledge_compile` file and
neither status publisher has a fork-profile gate (grep `fork` over `knowledge_compile/*.go`: 0 production hits).

## 1. Fact table

Status column values: STILL HOLDS, MOVED, CHANGED, GONE. "E" = enumeration cell, "R" = review unit.

| # | Source | Fact as cited | Status | HEAD evidence |
|---|---|---|---|---|
| F1 | E H1 | router picks a surface per dataset; mixed reads refused | STILL HOLDS | DIFF-EMPTY `fork_qdrant_router.go:100-124`, `:221-238`, `:257-272` |
| F2 | E H2 | bounded refuses `CreateChunkStore` / `InsertChunks` | STILL HOLDS | DIFF-EMPTY `docengine.go:84-89` |
| F3 | E H3 | bounded `Search` serves `{doc_id}` or `{doc_id, kb_id}` only, no availability filter | STILL HOLDS | DIFF-EMPTY `docengine.go:353-382`, `:385-452`; READ |
| F4 | E H4 | bounded `DeleteChunks` keys `kb_id`, `doc_id`, `id`, `available_int` (with `doc_id`) | STILL HOLDS | DIFF-EMPTY `docengine.go:179-259`, `:315-346`; READ |
| F5 | E H5 | fork result has no `CompiledVariants`; staging deletes the pending entry | MOVED | `fork_document.go:296-297`, `:309-320` (DIFF-EMPTY); staging now `ingestion_service.go:1646-1661` (was `:1641-1656`) |
| F6 | E H6, B7 | a fork document with a pipeline id is refused before the run | STILL HOLDS | DIFF-EMPTY `forkrun/admit.go:144-152` |
| F7 | E H13, A1 | plan refuses `structure_compile` for any group id; Go fails run and re-parse admission | STILL HOLDS | DIFF-EMPTY `canonical_plan.py:419-423`, `runner.go:388-389`, `admit.go:292-293` |
| F8 | E H9, T1 | variant read `VisitChunkGroups {doc_id}` is served by the bounded engine and reads the tenant collection | MOVED | `knowledge_compile_status.go:67-118` (was `:59-110`); `engine/group.go:42-64` DIFF-EMPTY; READ |
| F9 | E H10 | fork binding key only `compilation_template_group_id` | STILL HOLDS | DIFF-EMPTY `forksettings/` |
| F10 | E H11 | lab census: 0 bindings | NOT RE-CHECKED | no container access in this run |
| F11 | E H14 | Go cannot write a fork text point | MOVED | `connector.go:485-486` DIFF-EMPTY; `document_dataset_update.go:1003-1010` (was `:968-975`) |
| F12 | E H15, R U9 | upstream wiki schema; `writer.go:183-185` is a delete filter; merged stamp in `mergedChunkMap` | MOVED | `writer.go:184-186`, `:1639` (was `:1560`); `mergedChunkMap` `:1249-1272` (was `:1193-1216`) |
| F13 | E A2 | `compileDirtyWikiDocument` builds the component and calls `Invoke`; store sites in the wiring | MOVED | `knowledge_compiler_wiring.go:190-274` unchanged; deps `:870-885` (was `:866-881`); page-store searches `:1206`, `:1252`, `:1276` (were `:1202`, `:1248`, `:1272`) |
| F14 | E A3, R U1 | `loadWikiCompilerParams` reads `doc.ParserConfig`, then the canvas DSL | STILL HOLDS | `knowledge_compiler_wiring.go:276-294`; READ (§3 b) |
| F15 | R U1 | group keys deleted and `compilation_template_id` set per template | STILL HOLDS | `knowledge_compiler_wiring.go:241-246`; READ |
| F16 | E A4, R U4 | source loader filter `{doc_id, available_int: 1}`, refused on bounded; Qdrant scroll order | STILL HOLDS | `knowledge_compiler_wiring.go:361-400` (filter `:376-379`); READ |
| F17 | E A6, H8, T4 (half) | pipeline `processOutput` writes, reconciles, returns variants | STILL HOLDS | DIFF-EMPTY `pipeline_executor.go` |
| F18 | E A7 | `publishPendingCompileEvent` fires at task completion | CHANGED | fires only when `completeTask` settled DONE (`ingestion_service.go:1116-1120`, RC-654 `e6293b4e2b`); `MarkCompleted` returns the persisted status (`ingestion_task_service.go:731-746`, `4b996378f1`); READ |
| F19 | R U3 | event published after a STOPPED settle | CHANGED (fixed) | as F18; the fork DONE-gate refusal clears the staged event (`failVisionGenerationChanged` `ingestion_service.go:1137-1138`); READ |
| F20 | R U3 | a failed publish is only logged; the event lives in memory | STILL HOLDS | `ingestion_service.go:1680-1682`; READ. RC-649 U7 (durable publish) not built |
| F21 | R U3 | second producer `replaceDirtyWikiProducts` keeps its dirty row through a publish failure | CHANGED | publish moved to `knowledge_compiler_wiring.go:456`; the write and publish now require revision, `running` state and claim owner (`:436-447`, `421e064d8a`); the dirty row is still deleted only on a nil compiler result (`wiki_dirty.go:263-266`); READ |
| F22 | E C1 | first engine call of a wiki completion batch is `LoadDocProductsByDocs {doc_id, exists: compile_kwd}`, refused | MOVED | `prepareWikiContributionDiff` `wiki_contribution.go:416`, call `:441`; `reader.go:278-298`, filter `:338`; READ |
| F24 | E C2-C4, §2.6 | refused/served verdicts per site | MOVED | sites relocated (e.g. `reader.go:144-149`, `:190`, `:245`, `:400`, `:424`; `wiki_contribution.go:105`, `:185`, `:203`, `:245`, `:253`; `writer.go:498`, `:843`, `:2362`); verdicts not re-run, still *explorer* grade |
| F25 | E C5 | `datasetArtifactRows` swallows the `WalkRows` error | MOVED | `writer.go:1829` (was `:1750`); not re-read |
| F26 | E C7 | a failing batch retries without a cap | CHANGED | cap `maxClaimAttempts = 3`, then `failed` (`scheduler.go:65-68`, `:456-472`); `failed` is terminal until a re-arming event (`doc_deleted`, `doc_enabled`, `doc_disabled`; **not** `doc_completed`, `:72-79`) or `POST /datasets/:id/compilation/retry` (`router.go:396`); READ |
| F27 | E T2 | status publisher `document_parse.go:1106` | MOVED | `:1152`; plus a new corrective publisher `document_dataset_update.go:283-290` (no variant lookup, nil variants) |
| F28 | E T2, R U5 | delete reaches `deleteDocEngineData`, which deletes `{doc_id}` and publishes only with variants | CHANGED | `document_crud.go:629-679`: bump B1, `{doc_id}` sweep, bump B2, final sweep, then `doc_deleted` through `publishDocumentCleanup` (detached, 15 s) when the caller's snapshot is non-empty (RC-649 F1, `d88d3c6215`); READ |
| F29 | R U5 | full delete purges fork output before the variant read; keep-file reads variants first | MOVED | `deleteDocumentFull` purge `:384`, read `:401`; `RemoveDocumentKeepFile` read `:453`, purge `:465`; READ |
| F30 | E T3 | consumer `DeleteDocLevelForDocs {doc_id}` (served) | GONE | RC-649 U1 `0c5e079cf6`; the consumer never deletes by `doc_id` (`consumer.go:917-923` comment, retraction block `:932-986`); READ |
| F31 | E T3 | `StripMergedSources` and structure ghost scan refused on bounded | STILL HOLDS (verdict) / MOVED | `consumer.go:932-986`; `writer.go:1344`; new `StripStructureSources` for `replaced` (RC-672, `:954-957`) is one more write scope; verdicts INFERRED from §2.6 shapes, not re-run |
| F32 | E T4, X15 | old per-document compile rows survive the purge until the new compile | GONE (contradicted) | re-parse deletes the document's compiled rows synchronously, twice (`document_parse.go:530`, final `:549`), and publishes `doc_deleted` first (`:521-528`); READ (§3 a) |
| F33 | E T5, R U6 | bounded `DropChunkStore` deletes `{kb_id}`, never a per-dataset store | STILL HOLDS | DIFF-EMPTY `docengine.go:669-675`, router `:197-206` |
| F34 | R U6 | admin user delete publishes `doc_deleted` with nil variants, which `PublishDeleted` drops | STILL HOLDS / MOVED | DIFF-EMPTY `user_delete.go:301`; `event.go:125-135` (was `:124-131`) |
| F35 | E S5, §3.3 | upstream store per dataset; `admitCreate`; missing collection is empty for `Search` | MOVED | `chunkstore.go:56-67`, router `:126-140` DIFF-EMPTY; `chunkstore_search.go:227-229` (was `:219-222`) |
| F36 | E S6 | fork purge deletes `{doc_id}` in the tenant collection | STILL HOLDS | DIFF-EMPTY `forkrun/purge.go` |
| F37 | E E1 | artifact, navigation, skills routes | MOVED | `router.go:399-417` (was `:398-416`) |
| F38 | E E2 | `GET /compilation/status`, DB only | MOVED / CHANGED | `compilation_status.go:44` (was `:41`); new route `POST .../compilation/retry` `router.go:396` |
| F39 | R U7 | kind-filtered status resets state and error to idle when it counts no entries | STILL HOLDS (narrowed) | `compilation_status.go:87-93`; a `failed` dataset keeps its backlog (`scheduler.go:441-443`, `:452-456`), and an entry counts for a kind by its task types, else by its variants, and an entry with neither counts for every kind (`compilation_status.go:142-175`). So the reset hides `failed` only when every remaining entry names other kinds; READ |
| F40 | R U7 | a later `doc_completed` can overtake a failed `doc_deleted`; the reclaimed delete matches by doc id | CHANGED | U0/U2: unacked entries retried first, in order (`93853ee221`); U1: the consumer no longer deletes by doc id (F30). Lead decision in the register: prerequisite met |
| F41 | E E6, R U8 | RC-644 P14 pins the bounded refusal on `artifacts/structure` | MOVED | merged: `service/datasetartifact/rc644_structure_qdrant_integration_test.go:370-388` (`TestRC644P14ForkProfileDatasetRefusedByName`) |
| F42 | E §5 tiers | RC-644 asks for a narrow test seam for the router | CHANGED | exists: `engine.NewQdrantEngineForIntegration` / `InstallForIntegration` (`engine/qdrant_integration.go:17-53`, `integration` tag) |
| F43 | R U8 | a wiki completion with no nav input calls `removeNavLocked` → `RemoveDoc` (`nav_cluster`, refused) | CHANGED | `consumer.go:1052-1061`: a completion whose variants are exactly `["wiki"]` keeps its nav unless the batch also retracted it (`completedDocsWithoutNavInput` `:1423-1440`, RC-672); retraction still removes nav (`:980`); `datasetnav.go:240` DIFF-EMPTY |
| F44 | R U8 | `ChunkStoreExists` answers from the tenant collection | STILL HOLDS | DIFF-EMPTY `docengine.go:126-131` |
| F45 | R U10 | switch and remove call `markWikiDirty`; only add and update refuse fork datasets | STILL HOLDS | DIFF-EMPTY `chunk.go:1427`, `:1875`, `:2298-2309`; refusals `:1494`, `:1952`, `:2046` |
| F46 | R U10 | `MarkWikiDocumentDirty` at `wiki_dirty.go:79`; `markDocumentWikiDirty` has no callers | MOVED | `wiki_dirty.go:84`; `wiki_refresh.go:268` still without callers (grep) |
| F47 | R U5 | status paths update availability through the current engine (tenant collection for a fork dataset) | STILL HOLDS | `updateDocumentChunkAvailability` `wiki_refresh.go:41-62` (source rows and non-wiki final compiled rows, `:64-70`); READ |
| F48 | R U2 | B1 re-parse admission under the lease (`admitForkReparseAs`) | STILL HOLDS | `document_parse.go:409-418`; DIFF-EMPTY `fork_document_update.go`, `forkrun/admit.go` |
| F49 | R U4 | bounded `Search` returns scroll order | STILL HOLDS | DIFF-EMPTY `docengine.go:430-482` |
| F50 | E §2.6 note | `consumer.go:540` method-value call | MOVED | `consumer.go:630` (`load := c.reader.LoadDocProductsByDocs`) |
| F51 | R U7 | `consumer.go:743-776` reconcile and retraction | CHANGED | classification now `consumer.go:722-865` with a status read (RC-653, §3 c) |
| F52 | E A5 | `ResolveDeps` on a fork dataset | STILL HOLDS (SUSPECTED) | DIFF-EMPTY `component/`; not re-read |

Counts (Status column, leading value; 51 consolidated rows): STILL HOLDS 23 (two of them with a MOVED half), MOVED 16
(one with a CHANGED half), CHANGED 9, GONE 2, NOT RE-CHECKED 1. F24's per-site verdicts were relocated, not re-run.

Cells without a row: H7, H12, R1-R15 (prod and vendored `ragflow_p1` cites), S1-S4, A8, B1-B8, E3-E5, and the
evidence cites of review U1, U2, U6 and U9 not listed above all point into DIFF-EMPTY files (§0) or into `ragflow_p1`
and the vendored tree, which this run did not re-read (§6). They stand at their original grade.

## 2. Fold of the review units against HEAD

| Unit | Review verdict | Does HEAD change the finding? | Resulting requirement on the shape X design |
|---|---|---|---|
| U1 binding read | BLOCKER | **No.** `loadWikiCompilerParams` still reads `doc.ParserConfig` then the canvas (F14); `ParseParam` and the component DIFF-EMPTY; `GetWikiAlteration` eligibility DIFF-EMPTY | Unchanged: one binding read from `fork_document_config` (profile fallback), list/scalar/`ext` normalisation as the fork's, resolved to template ids before the component; dirty recompile and alteration eligibility use the same read. Census re-run owed (F10) |
| U2 interim entries | MAJOR | **No.** `forksettings/`, `fork_document_update.go`, `forkrun/admit.go`, handler create/update unmoved (`handler/dataset.go:284` and `:307` relocate to the same lines; the file's additions are after them) | Unchanged writer list: create, update, bulk apply, upload / link snapshot, migration backfill, frontend serializer |
| U3 completion publication | BLOCKER | **Partly.** STOPPED settle and the fork DONE-gate refusal no longer publish (F18, F19). A failed publish is still only logged and the staged event is in memory (F20); RC-649 U7 is not built and the lead ruled it non-blocking. The dirty producer's write is now gated by revision, state and owner (F21) | A post-run compile in `runForkDocument` stages through `stagePendingCompileEvent` and inherits the DONE-only publish. The lost-publish residual is inherited, named, not fixed by X. Pins for STOPPED and DONE-gate refusal reuse RC-654's G-pins pattern |
| U4 source selection | MAJOR | **No** (F16, F49) | Unchanged: prod's selection (available rows, no `compile_kwd`, no `artifact_group_kind`, chunk order, page, top, mislabelled `wiki_doc_page_source` recovery) in Go, on the fork store |
| U5 lifecycle cells | BLOCKER | **Yes, the contract moved.** Re-parse and both delete paths now own the document's compiled rows themselves, under the RC-649 fence (F28, F32); the consumer never deletes by doc id (F30); X15's expectation is now plainly wrong. Status events reconcile to `document.status` and load all products (F51). Availability toggles still run on one engine (F47) | Every per-document cleanup pass that touches compiled rows (`documentKnowledgeCompileTypes`, `deleteDocumentCompiledChunks` ×2, the `ChunkStoreExists` gate, `deleteDocEngineData`'s `{doc_id}` sweeps and its fence) must address the compile store for a fork dataset, while the source passes stay on the fork store (N3). X15 is replaced by: after the cleanup, no compiled row of the document in the compile store, then the new generation. Status toggles must also flip non-wiki final compiled rows in the compile store (F47) |
| U6 dataset and admin deletion | MAJOR | **No** (F33, F34) | Unchanged: a fork dataset delete must drop the compile collection explicitly; admin user delete publishes nil variants that `PublishDeleted` drops, so per-document cleanup for a surviving fork dataset is the design's |
| U7 sequencing with RC-649 | BLOCKER | **Settled for ordering** (F40): U0/U2 ordered retry, U1 no doc-id delete in the consumer, U3 cap and `failed`. Residuals: the kind-filtered status still answers `idle` for a `failed` dataset whose remaining entries all name other kinds (F39); `doc_completed` does not re-arm `failed` (F26) | Design written against RC-649's landed contract: the synchronous publisher owns per-document deletion (`clearParseResults`, `deleteDocEngineData`). Pin: fork dataset × `failed` × new parse (no re-arm) × retry route |
| U8 read and write scopes | MAJOR | **Partly.** Nav removal for a wiki-only completion is now skipped unless retracted (F43); retraction still calls `RemoveDoc` (`nav_cluster`, refused on bounded). RC-672 adds `StripStructureSources` (F31); RC-710 adds contribution `GetMany` in `selectWikiPagesForMerge`. The other scope facts DIFF-EMPTY (F44) | Selector scope list grows by: `StripStructureSources`, the contribution store's `GetMany`, `NavService` (`UpsertDoc`, `RemoveDoc`), and the per-document cleanup passes of U5. A missed site still does not always fail closed (`{doc_id}` reads served on the fork store, F3) |
| U9 reference corrections | MINOR | **Lines only** (F12) | none beyond the cited cells |
| U10 chunk switch / remove trigger | MAJOR | **No for the trigger** (F45); **worse than stated**: the dirty worker fails on a fork document even with no binding, and retries without a cap (N1) | Serve (dirty recompile on the compile store with the fork binding read of U1) or refuse by name; either way the unbound case must stop looping (N1) |
| U11 citation accuracy | NIT | Line drift now exists in every changed file; relocated in §1 | none |

## 3. Questions

### (a) What a fork-profile re-parse publishes and deletes today (READ)

`StartParseDocuments` → `clearParseResults(..., &reparseClear{...})` (`document_parse.go:181`, body `:441-560`):

1. Refuse a RUNNING/STOPPING task (`:455-457`); take the fork guard and lease (`:461-465`); admit the re-parse under
   the lease unless the token admits it (`:466-476`); pre-purge hook (`:478-482`).
2. Bump 1 of the document's Wiki dirty revision (`:488-490`, RC-649 U1).
3. `forkGuard.Purge()` (`:491`): the fork output, objects and ledger; its `{doc_id}` delete in `ragflow_<tenant>` is
   the enumeration's grep-grade cite (`forkrun/purge.go:191`, DIFF-EMPTY, body not read here).
4. Task rows reset, counters released, preview artifacts removed (`:496-503`).
5. `ChunkStoreExists("ragflow_<tenant>", kb)` (`:510`): on the bounded engine this is the tenant collection's existence
   (`docengine.go:126-131`), so true for any indexed fork tenant.
6. `documentKnowledgeCompileTypes` (`:521`) scans `{doc_id}` in the tenant collection (served). The purge already ran
   and the fork writes no compile rows (H7), so it finds no variants: **no `doc_deleted` is published** and a Warn
   "skip document cleanup event … no routing metadata" is logged (`:525-526`) on every such re-parse (N4).
7. `deleteDocumentCompiledChunks` (`:530`), `deleteDocumentGeneratedChunks` `{doc_id, kb_id, available_int: 0}`
   (`:533`), `deleteDocumentChunkImages` (`:536`), `deleteSourceChunks` (`:539`), bump 2 (`:546`), final
   `deleteDocumentCompiledChunks` (`:549`). All scans are `{doc_id}` with `kb_id` repeated and an `id`-list delete
   (`wiki_refresh.go:163-226`), shapes the bounded engine serves; after the purge they find nothing. RC-649 pinned
   these shapes on the bounded engine: `TestRC649R2CleanupOnTheBoundedEngine`
   (`rc649_cleanup_qdrant_integration_test.go:162-`).

**So a fork-profile re-parse today publishes nothing:** no `doc_deleted` (step 6) and no `doc_completed`, because
`forkPipelineResult` stages no variants (F5). It deletes the fork output by the purge and finds nothing else to delete.

U5 (status read) and U6 (settle before publish) do not touch the re-parse cleanup; they act on the events. Under X a
re-parse puts `[doc_deleted, doc_completed]` for one document in the backlog. The consumer status-reads a completion
winner too (`consumer.go:801-816`, `isStatusRead` includes `doc_completed`): row missing and a `doc_deleted` seen →
`deleted`; row missing otherwise → dropped; `"0"` → retraction; any other status → `completed` with the completion's
variants, plus `replaced` (structure strip first) and `navRetracted` (`consumer.go:824-847`). U6 then guarantees the
`doc_completed` exists only for a DONE task. The order U1 fixed for
upstream-kind datasets is: variants read → `doc_deleted` published → compiled rows deleted → sources deleted → final
compiled delete. Then the run's completion publishes `doc_completed` only if it settles DONE (F18). Under shape X the
same order holds only if steps 5-7's compiled passes read and delete in the compile store (N3).

Delete paths (READ): `deleteDocumentFull` purges the fork output, then reads variants (`document_crud.go:384`, `:401`);
`RemoveDocumentKeepFile` reads first (`:453`), then purges (`:465`); both run `deleteDocEngineData` (`:629-679`): bump,
`{doc_id}` sweep of the tenant collection, bump, final sweep, `doc_deleted` only with a non-empty snapshot. For a fork
document today: no variants, no event.

### (b) Does `loadWikiCompilerParams` still read only `doc.ParserConfig`? (READ)

Yes, `doc.ParserConfig` first, then the canvas DSL by `doc.PipelineID` (`knowledge_compiler_wiring.go:276-294`). It
never reads `fork_document_config` or the fork profile. The only caller is `compileDirtyWikiDocument` (`:214`).
`doc.ParserConfig` is the upstream column for a fork document (`document_crud.go` `InsertDocument` comment: "doc.
ParserConfig stays the upstream column"). U1 stands unchanged.

### (c) RC-710 and the status reads under shape X for fork-profile documents (READ, behaviour INFERRED)

- **Which status:** fork-profile documents use the same `document.status` column (`entity.Document`, table
  `document`). Writers: `BatchUpdateDocumentStatus` (`document_dataset_update.go:125`) and `updateDocumentStatusOnly`
  (`document_parse.go:1121-1132`), which the fork PATCH reaches (`fork_document_update.go:210`). The fork-specific
  part of a toggle is the vision availability (`forkrun.SetVisionDocAvailability`, `:163`, `document_parse.go:1143`),
  not another status field. `fork_document_config` holds config, not status.
- **Single status decision per batch:** `processBatch` reads `document.status` once for every status and completion
  winner (`consumer.go:801-816`, `documentStatuses` `:688-701`, raw `Table("document")`). Same table, so a fork
  document classifies like an upstream one. Correct under X provided the batch's engine calls are scoped (it reads
  no engine).
- **Contribution-keyed page load:** `LoadDocumentWikiPagesBySlugs` no longer filters by status (`reader.go:443-461`);
  `selectWikiPagesForMerge` keeps a page by the batch's contribution, then the stored contribution
  (`contributions.GetMany`, engine), then `document.status` for documents without one (`wiki_contribution.go:539-610`).
  The status half is fork-neutral; the contribution half is an engine read that must be on the compile store.
- **`ProjectWikiGraph`:** `loadActiveDocumentWikiPages` reads `enabledDocumentIDs` (`reader.go:88-98`, `document`
  `kb_id = ? AND status <> '0'`) at projection time, a live read kept by RC-710 decision D4 (`rc710_fix_design.md`
  line 230; staleness registered as RC-712). Fork-neutral on the status side. Its engine read has five filter keys and
  an `OrderBy` (`writer.go:1897-1912`), refused on the bounded engine, so it needs the compile store.
- Conclusion: none of the three status reads needs a fork branch; all three sit next to engine reads that need the
  selector.

### (d) Which store the consumer would use for a fork dataset today, and where it refuses (READ)

The consumer's reader, writer and contribution store hold `engine.Get()`, the `forkQdrantRouter` (§0.1). Every call
names `ragflow_<tenant>` and the dataset, so the router sends it to the bounded engine (`surfaceOf`,
`fork_qdrant_router.go:100-124`). No compile store exists or is consulted. First refusal:

- batch with a completion or a status winner on the enable path: `LoadDocProductsByDocs`
  `{doc_id: [...], exists: compile_kwd}` (`reader.go:338`) → `searchFilter` refuses a two-key filter without `kb_id`
  (`docengine.go:353-372`) → batch error;
- retraction-only batch: `LoadDocProductsByDocs` returns early on an empty list (`reader.go:282-284`), then
  `contributions.Get` `{id, type_kwd, available_int}` (`wiki_contribution.go:105-117`) is refused the same way.

After three failed claims the dataset goes `failed` (F26).

## 4. New findings (not in the enumeration or the review)

- **N1. Dirty-wiki loop on any fork-profile document, bound or not.**
  - UNIT: dirty-wiki worker × fork-profile dataset.
  - VERDICT: MAJOR, pre-existing (lab Go), reach today without any binding.
  - REASON: `SwitchChunks` and `RemoveChunks` mark the document dirty on a fork dataset (F45). The worker runs
    `compileDirtyWikiDocument`: no template from `doc.ParserConfig` (or a disabled document) → `replaceDirtyWikiProducts(
    ..., fullReplace=true)` → `replaceLockedDirtyWikiProducts` searches `{doc_id, type_kwd, available_int}`, which the
    bounded `searchFilter` refuses (three keys). `processWikiDirty` re-pends the row with `run_after = now + 20 s` and
    no attempt cap, so every switched or removed fork document is retried every 20 s forever with a Warn.
  - EVIDENCE (READ): `chunk.go:1427`, `:1875`, `:2298-2309`; `wiki_dirty.go:84-87`, `:102-155` (no gate),
    `:241-280` (no cap); the worker is started by `Provision` (`knowledge_compile/service.go:157-165`), called from
    the ingestor (`ingestion_service.go:543`, `--ingestor` mode); `knowledge_compiler_wiring.go:210-223`, `:473-486`;
    `docengine.go:353-382`. Runtime
    INFERRED: a read-only `SELECT document_id, error_msg FROM wiki_document_dirty` joined to `fork_dataset_profile`
    in the lab DB would confirm it (not run: no container access in this brief).
    **Lead check 2026-12-13:** lab `wiki_document_dirty` holds 0 rows in total, so no loop is running now; N1 is a
    reachable path, not an observed one. Lead-read on HEAD: `markWikiDirty` (`chunk.go:2298-2309`) has no dataset
    gate and is called after switch (`:1427`) and remove (`:1875`); bounded `searchFilter`
    (`engine/qdrant/docengine.go:353-376`) refuses any filter of three keys; `processWikiDirty`
    (`wiki_dirty.go:241-280`) re-pends with no attempt cap.
  - SCOPE: the dirty-mark callers in `chunk.go` or the worker's dataset predicate; a register entry (lab session).
    Shape X's U10 answer must cover the unbound case too.
- **N2. A reverted status toggle on a fork-profile document fails the dataset's compile.**
  - UNIT: RC-653 P3 corrective event × fork-profile dataset.
  - VERDICT: MINOR, regression from `9c04d6159f` (before it, no lookup result meant no event).
  - REASON: `publishRevertedStatus` publishes with nil variants and no engine read (`document_dataset_update.go:283-290`),
    so it enqueues an event for a fork document that has no compiled product. `Publish` creates the dataset's scheduling
    row (`publishEntry`, `scheduler.go:313-357`, `FirstOrCreate` `:334`). The consumer's first engine read is refused (§3 d), three claims
    fail, and the fork dataset shows a terminal `failed` compile (U3c UI). A later successful toggle publishes nothing
    for a document without variants (`knowledge_compile_status.go:44-46`), so it cannot re-arm; only another corrective
    event or the retry route re-arms it, and the batch fails again. The U5 delta's R2 ("no data changes") assumed an
    upstream store.
  - EVIDENCE (READ): `document_dataset_update.go:228-266`, `:283-290`; `event.go:137-155`; `scheduler.go:313-357`,
    `:441-472`; enable path `reader.go:338`, disable path `reader.go:282-284` then `wiki_contribution.go:105-117`. Consumer outcome INFERRED (not run). Reach: a
    status toggle whose text or vision availability update fails after the status commit.
  - SCOPE: the corrective publish for datasets without a compile store, or shape X's consumer scope (which makes the
    event correct). Register entry.
- **N3. The per-document cleanup now lives in the publisher, on one engine.**
  - UNIT: shape X requirement (RC-649 U1 consequence).
  - VERDICT: MAJOR for the design (not a defect today).
  - REASON: after U1 the re-parse and delete paths delete the document's compiled rows themselves and gate the passes
    on `ChunkStoreExists` of the tenant collection. Every one of them uses `s.docEngine` with `ragflow_<tenant>`, which
    the router sends to the fork store. Under X the compiled-row passes, their gate and the RC-649 fence sweeps must
    run on the compile store too, or the compile rows survive a re-parse and a delete with no `doc_deleted` (the
    variant read also misses them). The enumeration's T1/T2 named the variant read and delete only.
  - EVIDENCE (READ): `document_parse.go:509-552`; `wiki_refresh.go:197-265`; `document_crud.go:629-679`.
  - SCOPE: selector scope list; pins replacing X12/X15 (re-parse and delete of a compiled fork document: no compiled
    row left in the compile store, one `doc_deleted` with the stored variants, source passes untouched on the fork
    store, fence order intact).
- **N4. Misleading Warn on every re-parse of a document without compiled products.**
  - UNIT: `clearParseResults` log.
  - VERDICT: NIT, pre-existing, not fork-specific.
  - REASON: an empty variant read logs "existing knowledge products have no routing metadata" whenever the collection
    exists, including the ordinary case of no products.
  - EVIDENCE (READ): `document_parse.go:521-526`.
  - SCOPE: the log condition only.
- **N5. A `failed` fork dataset does not compile new parses until re-armed.**
  - UNIT: shape X × RC-649 U3.
  - VERDICT: design note (not a defect; upstream-kind datasets behave the same).
  - REASON: "trigger on every parse" meets `rearmsFailed`, which excludes `doc_completed`; new parses append to the
    backlog of a `failed` dataset and wait for a delete, a toggle or the retry route.
  - EVIDENCE (READ): `scheduler.go:72-79`, `:441-443`.
  - SCOPE: the design's statement of the trigger; a pin.

## 5. Open for the design

1. Selector mechanism and full site list, now including: the per-document cleanup passes and their gate (N3), the
   RC-649 fence sweeps, `StripStructureSources`, contribution `GetMany`, `NavService`, the dirty worker's product
   search and write, `ProjectWikiGraph`'s projection read, and `updateDocumentChunkAvailability` for non-wiki final
   rows (F47).
2. The binding read (U1) for the post-run step, the dirty recompile and alteration eligibility; census re-run including
   `fork_document_config` (F10 not re-checked).
3. Where the post-run compile sits relative to the fork DONE gate and the vision stamp (`runForkDocument` stages before
   `docState.apply`; the gate runs in `completeTask`). Requirement (INFERRED): rows a post-run compile has already
   written stay in the compile store when the staged event is cleared (STOPPED settle, DONE-gate refusal, lost lease,
   `ingestion_service.go:1061`, `:1108`, `:1119`, `:1138`), and the fork purge sweep covers only the fork store; the
   design names who removes them.
4. N1: serve or refuse the dirty trigger on fork datasets, and stop the unbound loop either way.
5. N2: whether the corrective event is suppressed for datasets with no compile store or made correct by X's scope.
6. `failed` × every-parse trigger (N5) and the kind-filtered `idle` answer for a `failed` dataset whose remaining
   entries all name other kinds (F39).
7. Inherited lost-publish residual (RC-649 U7, OQ11) named in the design, not fixed.

## 6. Not verified in this run

- Lab census (F10) and N1's runtime state: no container or DB access in this brief.
- `ragflow_p1` cites of the enumeration (§1 R-cells): not re-read; p1 HEAD not compared with `1a4f1a6d00`.
- §2.6 per-site verdicts: relocated, not re-run (F24). `ResolveDeps` (F52) not read.
- Serena was not used; CodeGraph `callers` plus grep covered the callback (`SetWikiDirtyCompiler`) and method-value
  (`consumer.go:630`) sites named here, not a full method-value sweep of `DocEngine`.

## 7. Fold of the delta review (Terra r1, `rc650_delta_review_terra_r1.md`): APPROVE WITH CHANGES

Lead verdicts after checking against HEAD. This round is round 2 of the enumeration's review cap, the last one;
the remaining items bind the shape X design.

- **D1 (MAJOR, lead-verified): the fork settings PATCH reset is a missed cell of U5.** `forkPatchEffects.Reset`
  (`internal/service/document/fork_document_update.go:396-420`) runs the purge and `resetForkDocument` and never calls
  `clearParseResults`: there is no variant read, no `doc_deleted` and no compiled-row delete. Under X a template-group
  change through PATCH would leave the old compile rows and retract nothing. The design must give the reset the same
  compiled-row pass and retraction as the re-parse (§5 item added here), with a pin.
- **D2 (MINOR): N3/§5.1's pass list adds `deleteDocumentGeneratedChunks`** (`{doc_id, kb_id, available_int: 0}`), which
  removes the hidden staged wiki rows and the `nav_doc` leaf; under X it must also run on the compile store.
- **D3 (MINOR): N5's pin holds for a first parse only.** A re-parse of a compiled document publishes `doc_deleted`,
  which re-arms a `failed` dataset. §3(a)'s `[doc_deleted, doc_completed]` pair needs two conditions: stored variants
  and a DONE settle.
- **D4 (NIT): N3 wording.** Only `clearParseResults` has the `ChunkStoreExists` gate; `deleteDocEngineData` has none.
- **D5 (NIT): F21 wording.** The revision, state and owner check runs inside the transaction; the publish runs after
  the commit.
- **D6 (MINOR, SUSPECTED, design item; lead-read that the fork rename is SQL-only, `document_dataset_update.go`
  `checkRename`):** under X, compile-store rows would keep the old `docnm_kwd` after a fork rename. The design must
  either rename the compile-store rows or show the field is not read from them.
- Killed: a claim that other documents' events re-arm N2's failed dataset. In a fork dataset no document has variants,
  so nothing is published.

N1 and N2 are registered (RC-713, RC-714). Next: the shape X design, folding §5, U1-U11 and D1-D6.
