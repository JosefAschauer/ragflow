# Review U14-V diff-check fixes, commit 001eaf238 (sol r1)

Reviewer: codex gpt-6.2-sol (profile: default), exit 0, tree untouched; every Codex finding re-read at 001eaf238 by the agent, plus the agent's own per-claim table below.
Scope: `git -C /home/jo/rf/ragflow_go-wp17 show 001eaf238 -- docs/develop/go_lab_rebase_prompt.md` (parent fde54cfcd). Docs-only verified: `git diff --stat fde54cfcd..001eaf238 -- . ':!docs'` empty. Tree left clean (only untracked .codegraph/, .serena/).

## Impact checked (CodeGraph CLI in the wp17 tree, plus git grep for value references)
- `MigrateLegacy`: callers `migrateLegacy` (migration/legacy.go:12) + two integration tests. `migrateLegacy` 0 callers in CodeGraph; method-value use found by grep at migration/runner.go:85, inside `withMigrationLock` (:84). No other non-test `migrate(`/`MigrateLegacy(` site.
- `RunMigrations`: caller `MigrateLegacy` (database.go:749) + tests.
- `migrateConversationReferences`: `MigrateLegacy` database.go:808 + tests. `migrateResourceUserIDs`: `MigrateLegacy` database.go:811 + test. `migrateColumnWidths`: `RunMigrations` migration.go:87 + tests.
- `NewPipelineExecutor`: only non-test caller `defaultRunDocumentTask` (ingestion_service.go:1557); the only non-test `PipelineExecutor{` literal is inside it (pipeline_executor.go:279).
- `defaultRunDocumentTask`: method value at ingestion_service.go:271 (`runDocumentTask`), called at :1060 (`runTask`); tests.
- `reconcileDocumentCompiledProducts`: `processOutput` pipeline_executor.go:504.
- `clearWikiActiveStates`: `replaceLockedDirtyWikiProducts` wiring.go:623. `dropWikiGraph`: `ProjectWikiGraph` writer.go:1666,1685, `DropWikiGraph` :1877. `engineWriter.DeleteMergedForVariant`/`DeleteStructureForDocs`: via `Writer` interface from consumer.go:422 / :777.
- `newQdrantEngine`: `newDocEngine` backends_default.go:84 (router is the qdrant DocEngine).

## Per-claim checks (all at 001eaf238)

| Unit | Verdict | Evidence |
|---|---|---|
| L18 `PLAN.md:718` | HOLDS | PLAN.md:718 "The two migrate lock names do not exclude each other at cut-over; the deploy stops the app first." |
| L30 "no lab fork step adds `structure_published`" | HOLDS | dao/fork_steps.go:19-31 runs settings_generation, vision_generation, settings backfill; migration/fork_steps.go:21-35 adds the verdict conversion. `structure_published` appears only in entity/dataset.go:204 and forkquery/labdata/columns.go:282 (non-test). |
| L41 `MigrateLegacy` :808/:811, `migrateColumnWidths` :166 called :87 in `RunMigrations`, all under L18 lock | HOLDS | database.go:719 func, :749 RunMigrations, :808, :811; runner.go:84-89 lock; only production path to MigrateLegacy is runner.go:85 under the lock. |
| R09 `:2604-2605` store comment | HOLDS | service/chunk/chunk.go:2604-2605 "Every mode holds / the same per-chunk lock". |
| Q-TT three of R21 merge-added; four earlier cites | HOLDS | Off-count diff 72032afa81 (pre-merge lab parent of 4d904b8ed) vs 001eaf238: tag-file additions only doc_state_test.go, retrieval_batch_test.go, bootstrap/retrieval_test.go (= R21); other additions are lab files (chat_fork_test.go, forkmode_off_test.go, absent at tag). Four cites (create_test.go:38, dataset_list_test.go:34, document_applykb_chain_test.go:301, list_test.go:430) each `forkmodetest.Off(t)`, blamed to 20f3a335b, ancestor of the pre-merge parent, files exist in tag 43ee1ef65. |
| L108 five refused sites | HOLDS | Router DeleteChunks fork_qdrant_router.go:186-195 -> bounded docengine.go:315-322: `parseChunkCondition` before `assertTextWritable`/HTTP; default case :230-231 refuses `scope_kwd` (writer.go:1144,1961), `type_kwd` (:1976, wiring.go:637), `compile_kwd` (writer.go:1711 via wikiGraphDeleteFilter). surfaceOf does a DB read only (:100-120). Gate: datasetStructureSupported :364-376 false for "qdrant" (router GetType :366 -> docengine.go:75); checked at writer.go:1041 (1150) and :1949 (1967). Each returns its error (:1151, :1968, :1980, :2007-2008, wiring :641-643). |
| L108 sixth site unreachable for fork-profile docs | HOLDS | pipeline_executor.go:967-970 `{id, kb_id}`; only constructor path ingestion_service.go:1557, after the fork-profile branch :1520-1526 returns (runForkDocument or profile-read error). Error returned :977-978. |
| L30 step bodies (not just the literal) | HOLDS | migration.go:1520-1550 single `ALTER TABLE fork_dataset_profile ADD COLUMN settings_generation`; vision_generation_migration.go: explicit per-column DDL for `vision_generation` (:107-120); backfill (:1552-1666) and enrichment_migration.go carry no AutoMigrate/AddColumn. |
| Engine the compile paths hold | HOLDS | `qdrant.NewChunkStore`/`qdrant.NewDocEngine` are built only in `newQdrantEngine` (fork_qdrant_router.go:62-63, non-test); compile writer/reader take the process engine (knowledge_compile/service.go:87-91), wiring `kcWiringDeps.Engine` (:362, :464), executor `s.deps.Engine` (:888, :945). No raw ChunkStore reaches them. |
| Router Search for wiring.go:610 premise | HOLDS | fork_qdrant_router.go:257-260 + surfaceOfScope :221-237: ForkAll -> bounded. |

## Notes (pre-existing, outside the commit's six "new" sites; no finding against 001eaf238)
Full non-test `DeleteChunks(` sweep of internal/ingestion/knowledge_compile and internal/ingestion/task at 001eaf238 (18 sites). Refused-by-key on the bounded engine: writer.go:183 (`scope_kwd`,`type_kwd`), :1911 (`or`), :1922 (`scope_kwd`), :1941 (`type_kwd`), wiki_contribution.go:196 (`type_kwd`). Accepted shapes, all present at pre-merge 72032afa81:
- writer.go:1114 `{id, kb_id}`: behind the qdrant gate :1041. Not reached.
- wiring.go:610 `{id, kb_id}`: preceded by a Search with a 3-key filter (:477-481) that bounded `searchFilter` (docengine.go:358-375) refuses; returns at :483-485. Not reached.
- writer.go:856 `{id, kb_id}` (structure merge; preceded by InsertChunks :848 and kg rows with scope_kwd), writer.go:1412 `{id, kb_id}` (StripMergedSources), wiki_contribution.go:188 `{id: [state id], kb_id}`, writer.go:1294 `{doc_id: list}` (DeleteDocLevelForDocs, called from consumer.go:753 for deleted docs), pipeline_executor.go:292 (deleter closure inside NewPipelineExecutor, unreachable as for :967).
  Reach for a fork-profile dataset needs a knowledge-compile queue entry for it; the delete path enqueues by the document's own compile rows (`documentKnowledgeCompileTypes`, knowledge_compile_status.go:59-95, called from document_crud.go:402) and structure compile is refused in the lab (doc L1159-1165). Not traced end to end here: SUSPECTED unreachable, pre-existing, not a defect of 001eaf238. If the lead wants it closed, it is a separate enumeration unit, not this commit.

## Findings

F1
- UNIT: L108 six-site verdict (doc :5273-5277)
- VERDICT: Low, VERIFIED (outcome holds, the stated mechanism is inexact)
- REASON: "the first five are refused by the bounded engine before any HTTP (their filters carry scope_kwd, type_kwd or compile_kwd, docengine.go:230-231)" says the delete filter is refused, but for three of the five the delete call is never made: writer.go:1150 and :1967 return earlier at the qdrant gate (:1041, :1949; the text says they "also" stop there), and wiring.go:635's only caller `replaceLockedDirtyWikiProducts` returns at :483-485 when its Search with a 3-key filter (`doc_id`, `type_kwd`, `available_int`, :477-481) is refused by bounded `searchFilter` (docengine.go:358-375, refusal :399-401). Only :1979 and :2006 reach `parseChunkCondition`. No delete happens in any case.
- EVIDENCE: writer.go:1041-1043, :1949-1950, :364-376; fork_qdrant_router.go:366; docengine.go:75; knowledge_compiler_wiring.go:469-485, :623, :635-643; docengine.go:230-231, :315-322, :399-401.
- SCOPE: the L108 sentence only: say the gate (1150, 1967) or the earlier Search refusal (635) stops three sites first, and the delete-filter refusal is the stop for 1979 and 2006 and the backstop for the other three.

F2
- UNIT: Q-TT (doc :5253-5257)
- VERDICT: Low, VERIFIED
- REASON: "the tag tests that the merge put under forkmodetest.Off are the three of R21" and "Other tag-file tests already ran under it before the merge" miss a tag test that the merge brought in and that runs under Off via a lab helper: `TestCreateDataset_EnrichmentBuiltins` is in tag 43ee1ef65c (:74), absent at pre-merge 72032afa81, and at 001eaf238 (:79) calls `testDatasetCreateService(t)` in each subtest, which calls `forkmodetest.Off(t)` (:38, lab line from 20f3a335b; the tag's helper has no Off). The four cites themselves are correct.
- EVIDENCE: `git show 43ee1ef65c:internal/service/dataset/create_test.go` :74; `git show 72032afa81:...` no such func; 001eaf238 create_test.go:79-95, :34-38. The agent's check of the other merge-added tests in tag files using Off helpers (create_test.go, dataset_list_test.go, dataset files using testDatasetCreateService) found no other case; `TestUpdateDataset_ClearsVersionWhenLeavingPipeline` uses setupDatasetUpdateTestDB, which has no Off. Not exhaustive across every lab helper.
- SCOPE: the Q-TT sentence: R21 = the three direct insertions; add that merged tag tests calling a lab helper (at least TestCreateDataset_EnrichmentBuiltins) also run under Off.

## Codex note outside the six (not a finding against this commit)
Codex reports that admin user deletion (admin/service.go:328 -> user_delete.go:587) can send a second engine delete for a document in a surviving fork-profile dataset after the guard is released, after the guarded pre-stage has already purged that document's rows. Not verified by the agent; pre-existing; candidate for the lead's register check only.

## Verdict
APPROVE WITH CHANGES (two Low precision fixes; no false safety conclusion, no unguarded fork-profile delete among the six).
