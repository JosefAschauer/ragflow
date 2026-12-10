# U14-R review, sol r1 (2026-12-10)

Reviewer: codex gpt-6.2-sol (profile: default; binary 0.175.0), each finding re-verified by the reviewer agent.
Codex raw output: /tmp/ragflow-go-codex-review.out (CodeGraph index failed to open inside Codex, SQLITE_CANTOPEN;
the reviewer agent ran `codegraph callers` in /home/jo/rf/ragflow_go-wp17 successfully).
Scope: uncommitted register/ledger/PLAN diff + inputs/u14/u14r_facts.md + inputs/u14/rc68_connectors.md.
All cites checked at /home/jo/rf/ragflow_go-wp17 @ 0e2a67c02.

## Impact checked
- VisitChunkGroups (codegraph callers): structure_graph.go:104, service.go:1005/1139/1451/1807, reader.go:249,
  knowledge_compile_status.go:66 — matches the register list. Downstream: SkillSourceDocGroups -> DeleteSkills /
  DeleteSkill handlers (dataset_artifact.go:658, :715); documentKnowledgeCompileTypes -> deleteDocumentFull
  (document_crud.go:402), clearParseResults (document_parse.go:510), RemoveDocumentKeepFile (:454),
  publishKnowledgeCompileStatusChange.
- recoverStoppingTasks: ingestion_service.go:333 (+tests). finalizeStoppingTask: recoverStoppingTasks :1783,
  sweepForkStoppingTasks fork_document.go:413. FinalizeStoppingTask: finalizeStoppingTask, ingestion_task_service.go:424.
  Sweep goroutine only via startForkSweeps (fork mode) -> startForkPurgeSweep.
- Sync path: Run -> collectResults (:177) -> CompleteSync (:184) -> CompleteSyncTask (dao/sync_task.go:414);
  errors -> task_worker.go:197 HandleTransientFailure.
- Migration: Migrate -> migrate (readVersion, baseline only when no version row) -> migrateForkSteps ->
  dao.MigrateForkSteps (settings_generation, vision_generation on knowledgebase+task, backfill).
- guardForkDocuments: preStage :217; nil check :651-652; EnginePurger :654.

## Findings

| # | Sev | Unit | Issue | Status |
|---|-----|------|-------|--------|
| 1 | High | RC-503 / "no class changed, no new gate" | New merge regression: VisitChunkGroups adds `kb_id` to the filter (group.go:44); the fork router sends fork-profile datasets to the bounded engine (fork_qdrant_router.go:257-270), whose Search refuses any filter other than exactly `{doc_id}` (qdrant/docengine.go:367-369). Pre-merge documentKnowledgeCompileTypes passed `{doc_id}` only (72032afa8 knowledge_compile_status.go:73). So deleteDocumentFull fails at document_crud.go:402-405 AFTER forkGuard.Purge (:385) and task cleanup (:391): the fork document is purged but its row survives. Reparse (document_parse.go:510-512) aborts after purge and counter reset. No test drives VisitChunkGroups through the router. Needs its own RC entry (A-candidate, census path: document delete/reparse on fork datasets) and a U13a gate decision. | VERIFIED by code read; not runtime-probed |
| 2 | Medium | PLAN U14 row | The DONE text inserts newlines inside a Markdown table row (PLAN.md:345-349): the row breaks, its failure and dependency cells fall outside the table. | VERIFIED |
| 3 | Medium | RC-617 | Trigger "U13 preflight re-probes (a) and (b)" is not in PLAN U13/§6 (grep: no `database_version`/RC-617 in PLAN outside the DONE line), so the trigger cannot fire. Also the B trigger is over-broad: readVersion (runner.go:131-145) treats an empty `database_version` table as unversioned; B needs a version ROW plus a missing fork column. And "MigrateForkSteps adds no knowledgebase column" is false: migrateVisionGeneration adds knowledgebase.vision_generation (vision_generation_migration.go:25-31, :127-128). Class C itself is right. | VERIFIED |
| 4 | Low-Med | RC-618 | "corrected in U14-C, `3bc93af1a`": wrong commit. 3bc93af1a touches only chunk/chunk.go; the user_delete.go:149-152 comment was rewritten by b69712df5. | VERIFIED |
| 5 | Low | RC-503 | Addendum says the callers only replace pre-merge loops and "nothing pages and deletes"; but SkillSourceDocGroups' result gates the write-permission check before DeleteSkills (dataset_artifact.go:658-670, :715-727) — a skipped row skips one source's write check. Same collect-then-act shape as the 12-06 C settlement, so C holds, but name it. `ChunkStore.list` reads up to offset+limit only in its unordered branch (:349-367; ordered branch :337-348 scrolls everything). | VERIFIED |
| 6 | Low | RC-68 | (a) The kept 12-01 sentence "free of upstream exposure ... enumeration starts from sync_document.go and CompleteSyncTask" is stale: the residual sits in upstream connector code (webdav.go swallow is in v1.1.0 :213). (b) "retries or fails (HandleTransientFailure, FailTask)": run failures go through HandleTransientFailure (task_worker.go:197), which sets FAIL itself; FailTask (:128) is the context-load path. (c) The table's "non-EOF NextBatch error fails the run" misses ErrSyncResumeInvalid (sync_runner.go:151-163 restarts and can complete). (d) "merge did not add a swallow": new mayday localeHasContent maps HTTP 400 to no content (mayday.go:693-694). (e) sitemap nested-child cite :264-273 should be :267-274. Re-scope and "B stays, P-SYNC" are correct. | VERIFIED |
| 7 | Low | RC-68 table | Spot checks (sitemap, zotero, mysql, postgresql, rest_api, xquik, discord, gmail, imap, github, mayday) confirm the swallows. Shape nits: discord's three 403 branches drop listings (shape b, table says a for two); gmail can also skip a whole user listing; mysql/postgresql time bounds only in time-window mode. | VERIFIED (reviewer: sitemap, zotero, mysql, postgresql, rest_api, xquik, discord, gmail, imap, github, mayday lines read) |
| 8 | Low | RC-494 | "closes within one sweep after its lease lapses" overstates: a sweep can fail its query or finalisation (fork_document.go:403-415) and leave the task to a later pass; sweeps run only in fork mode. Narrowing and C hold. | VERIFIED |
| 9 | Low | RC-501 | "fails only when no table answered" — the condition (chunk.go:1518) is zero rows AND zero hits AND an error, so a table answering empty plus a failed table also fails. "SearchByRegexp skips only a missing table": it records other errors and continues. Verdict yes and C hold. | VERIFIED |
| 10 | Low | RC-397 | "merge changed metadata_utils.go only in ParseAndConvert": the diff also adds a helper and rewrites the combinedValueDelim comment (hunk @@ -553 +580). Dedupe path unchanged; verdict holds. | VERIFIED |
| 11 | Low | RC-418 | Cites "PLAN.md:372"; the line is :375 in the patched PLAN. | VERIFIED |
| 12 | Low | u14r_facts.md | guardForkDocuments check cited :653-655 (actual :651-652; PLAN is right), EnginePurger :656 (actual :654), recoverStoppingTasks end :1789 (:1788). | VERIFIED |

## Verified clean
- Q1 cites: sync_runner.go :144-165, :184, :269-271, :363-389; webdav :212-215; slack :485-489; RC-494 nats.go:354,
  ingestion_service.go:333, :1773-1788, :1797-1811, fork_document.go:389-417, :322-324, ingestion_task_service.go:424;
  RC-129 layout.go:421, :488, pdf_parser.py:1189/:1203, v1.1.0 layout.go:447; RC-418 parser_ocr.go:449, :461,
  :489-493, :363, :368; RC-458 skill_indexer.go:923-937, :481, :925, :928-932 (upstream; base warned), :188,
  :200-201, :309-310; RC-499 writer.go:168-188, consumer.go:1180/:1462, stub.go:25-31; RC-501 chunk.go:925,
  :1167-1180, :1652-1665; RC-503 group.go:23-88, callers; RC-614 pdf_parser_common.go:477-497; RC-617
  runner.go:93-117, :131-145, fork_steps.go:19-31; RC-618 test :53-60, admin/service.go:328; PLAN F1 :214, :233, :651-652.
- Verdicts (Q2): RC-129/397/418/458/501/503 yes, RC-499 no — supported. No existing row should move class.
- RC-617 class C (Q3) right for the probed state.
- RC-68 (Q4) re-scope correct; B in P-SYNC consistent (compose.go-app.yml deploys no syncer).
- PLAN §8 F1 nil-engine sentence (Q5) accurate; DONE-line commit ids exist and are ancestors of 0e2a67c02.

## Verdict
REVISE — finding 1 is a new merge-introduced defect on the fork document delete/reparse path that contradicts
"U13a gains no gate"; it needs an RC entry and a gate decision before U14-R is recorded as done. Findings 2-4 are
fixes to the diff itself; 5-12 are wording/cite fixes.

## Addendum (reviewer agent, after advisor check)
- Provenance line: `Reviewer: codex gpt-6.2-sol (profile: default)`. Codex could not open CodeGraph (SQLITE_CANTOPEN);
  the reviewer agent ran the `codegraph` CLI in the wp17 worktree. Serena was not run.
- Finding 1 completed: documentKnowledgeCompileTypes returns the VisitChunkGroups error unchanged
  (knowledge_compile_status.go:96-98), no tolerant branch. Router ChunkStoreExists sends fork-profile datasets to
  bounded (fork_qdrant_router.go:208-214), which returns true when the tenant collection exists
  (qdrant/docengine.go:126-131), so the reparse half fires for any tenant with indexed fork documents. Not recorded
  before: no hit for VisitChunkGroups/a18c60ba1 in the PLAN, ledger, rebase prompt or register (RC-511 only names
  the call). Router unit tests (engine/fork_qdrant_router_test.go) never call Search with a two-key filter; no
  integration test found that deletes or reparses a fork-profile document through the real router. The class
  (A-candidate) is the lead's call.
- Codex sub-claims opened and confirmed: gmail.go:367-372 (listing-level skip), webdav.go:202-205 (missing modified
  time -> window end), zotero.go:268-272 (warns), :706-712 (io.EOF), ingestion_service.go:1261 settleToTerminal
  (live worker settles STOPPING), chunk.go:1731-1733.
- Finding 11 depends on finding 2: rejoining the table row shifts PLAN lines again; cite by anchor text or re-cite after.
- Not verified: the L-section cross-references (L23, L24, L30, L96, PLAN DZ) in the new text.
