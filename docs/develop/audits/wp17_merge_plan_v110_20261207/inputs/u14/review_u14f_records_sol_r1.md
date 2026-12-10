# U14-F records review, sol r1 (2026-12-10)

Scope: register RC-619 (incl. FIXED block), RC-620, the "WP17 U14-F (2026-12-10)" sentence; PLAN U13 row
("RC-617 preflight", "RC-619 smoke") and U14-F row DONE text. Code: wp17 `3dcf0785a`, BASE `72032afa8`.
Reviewer: codex gpt-6.2-sol (profile: default), EXIT 0, run read-only in the wp17 worktree; plus the
codex-code-reviewer agent's own verification pass. Source of each finding is marked [codex], [agent] or [both].
Every finding below was re-checked at the cited file:line by the agent.

## Impact checked (codegraph CLI in /home/jo/rf/ragflow_go-wp17)
- documentKnowledgeCompileTypes: callers deleteDocumentFull (document_crud.go:402), RemoveDocumentKeepFile (:454),
  clearParseResults (document_parse.go:510), publishKnowledgeCompileStatusChange (knowledge_compile_status.go:38), 2 tests.
- publishKnowledgeCompileStatusChange: updateDocumentStatusOnly (document_parse.go:1106), BatchUpdateDocumentStatus
  (document_dataset_update.go:177).
- RemoveDocumentKeepFile: file-manager deleteSingleFileRecords (file_delete.go:181, via DocRemover interface file.go:36),
  convertFiles (file2document.go:242).
- clearParseResults: StartParseDocuments (document_parse.go:181, only when opts.RerunWithDelete) and
  clearDocumentParseResults (:396; production caller document_ingest.go:303, delete-only path when req.Delete).
  RerunWithDelete sources: document_ingest.go:216 (`req.Delete`, json "delete", default false), sync_document.go:293,
  chunk.go:997.

## Findings (written incrementally)

### F1 (Medium) [both] - U13 RC-619 smoke (a) can pass without running the fixed read
- UNIT: PLAN U13 row, "RC-619 smoke" (a). VERDICT: REVISE.
- REASON: the re-parse clear (and with it the compile-type read at document_parse.go:510) runs only when
  `opts.RerunWithDelete` (document_parse.go:180-183). On the HTTP route that flag is `req.Delete`
  (document_ingest.go:216; `IngestDocumentRequest.Delete` json `delete`, document.go:250, default false). A
  re-parse sent without `delete` on a COMPLETED document is skipped and still returns success
  (document_ingest.go:195-203, :212-214); it never reaches `ChunkStoreExists` or the read: a false pass. [codex]
  adds: the dataset `/documents/parse` route calls `IngestDocuments` (handler/document.go:1576), not this clear
  (SUSPECTED: IngestDocuments body not read by the agent); and the step must confirm a new run starts.
- EVIDENCE: wp17 3dcf0785a document_parse.go:180-183, :500-512; document_ingest.go:216, :301-305.
- SCOPE: PLAN U13 row text only: "(a) re-parse one parsed document with the delete option
  (`POST /api/v1/documents/ingest` `run` 1, `delete` true) on a completed document with no active task, which must
  succeed and start a new run".
  VERIFIED.

### F2 (Medium per codex, Low per agent) [both] - U13 RC-619 smoke (b) needs the toggle itself to succeed
- UNIT: PLAN U13 row, "RC-619 smoke" (b). VERDICT: REVISE.
- REASON: the log string is real (`common.Warn("document mutation: failed to resolve knowledge compile variants",
  zap.String("document_id", ...))`, knowledge_compile_status.go:40-41, Warn level; the doc id is a zap field, not
  in the message). A same-status request returns before the publisher [codex]. And the publish is the last step: `updateDocumentChunkAvailability` and
  `SetVisionDocAvailability` on the bounded engine run first and return early on error (document_parse.go:1090-1099;
  batch path document_dataset_update.go:163-172 `continue`). A failed toggle also shows no such warning: a false pass.
- EVIDENCE: wp17 knowledge_compile_status.go:37-43; document_parse.go:1085-1107; document_dataset_update.go:160-177.
- SCOPE: PLAN U13 row text: "(b) toggle one document's status, which must succeed, and the API log must not show
  ... with that `document_id`". VERIFIED.

### F3 (Low) [agent] - RC-620 re-parse cite is unlabeled and wrong at lab HEAD
- UNIT: register RC-620 "Where", second bullet. VERDICT: REVISE.
- REASON: the header says pre-existing "at lab HEAD and at BASE"; the first bullet labels wp17 vs BASE, the second
  (`document_parse.go:484` purge, `:510` read) does not. Those are wp17 lines; at lab HEAD :484 is the read and the
  purge is :459. The re-parse clear also runs only with the delete option (see F1).
- EVIDENCE: wp17 document_parse.go:484, :510; lab HEAD (main checkout) document_parse.go:459, :484.
- SCOPE: register RC-620 text: "(wp17 `document_parse.go:484` purge, `:510` read; lab HEAD `:459`, `:484`), on a
  re-parse with delete". VERIFIED.

### F4 (Medium per codex, Low per agent) [both] - RC-620 trigger is narrower than the code
- UNIT: register RC-620 title, Effect and Lab trigger. VERDICT: REVISE (wording; class C unchanged).
- REASON: the entry names engine reads/deletes as the post-purge failure. Other fallible steps also run after the
  purge and before the row delete and fail the request the same way: `cleanupDocumentTask` (document_crud.go:391,
  DB), `deleteDocRecordWithCounters` (:409); on re-parse `resetDocumentTasks`, `clearDocumentAndKBCountersForRerun`
  and `ChunkStoreExists` (document_parse.go:490, :493, :503). The trigger "an engine error between the purge and the row
  delete" undercounts; a future fix scoped to "reorder the engine reads" would leave the DB steps. `ChunkStoreExists`
  is itself an engine read. Persistent (not only transient) engine failures also qualify: scroll payload/cursor
  validation and delete verification (docengine.go, [codex]). "RC-619 made this certain on every fork document"
  holds only once the delete reached the read (guard, purge, task cleanup can stop it first) [codex].
  Keep-file (`RemoveDocumentKeepFile`) also purges (:466) before fallible steps (task cleanup :472,
  `deleteDocEngineData` :481; BASE :362, :377); RC-620's Where omits it [agent].
- EVIDENCE: wp17 document_crud.go:385-412; document_parse.go:484-512.
- SCOPE: register RC-620 text: "any error after the purge (engine reads or deletes, task cleanup, counter or row
  writes)". VERIFIED.

### F5 (Low) [codex] - RC-619 attributed to the wrong upstream commit
- UNIT: register RC-619 title "merge-introduced by upstream `a18c60ba1`". VERDICT: REVISE.
- REASON: `15b2c78885` ("Use aggregation instead of page by page list (#23132)") already has the
  `VisitChunkGroups` call in `documentKnowledgeCompileTypes` and the `kb_id` injection in group.go; `a18c60ba1` is
  not its ancestor and only extended grouping. Both are outside BASE, so "merge-introduced" stands.
- EVIDENCE: `15b2c78885:internal/service/document/knowledge_compile_status.go:66`, `15b2c78885:internal/engine/group.go:42-43`;
  `git merge-base --is-ancestor a18c60ba1 15b2c78885` false; 15b2c78885 not in 72032afa8.
- SCOPE: register RC-619 title. VERIFIED.

### F6 (Low) [both] - U14-F "Pins: six, red first" and the mutant cite overstate the records
- UNIT: PLAN U14-F DONE; register RC-619 FIXED "Seven mutants were killed (`u14f_design.md`; M7 ...)". VERDICT: REVISE.
- REASON: u14f_red_pins.md records four red pins (router, delete, keep-file, clear); the two `Search` pins are not in
  either red run, and the refusal pin would pass on the old gate [codex]. u14f_design.md lists M1-M6 only
  (:63-69); M7 ("the clear skipping the read") is recorded only in the 3dcf0785a commit message [agent].
- EVIDENCE: inputs/u14/u14f_red_pins.md:6-36; u14f_design.md:62-69; `git log -1 3dcf0785a`.
- SCOPE: PLAN U14-F text ("six pins; four red first"); register mutant cite (add the commit). VERIFIED.

### F7 (Low) [codex] - RC-617 preflight probe should tolerate an absent table
- UNIT: PLAN U13 "RC-617 preflight". VERDICT: matches the register's decision rule; REVISE the probe wording.
- REASON: the register's 2026-12-09 probe found no `database_version` table, so a plain row SELECT errors. State a
  table-existence check (information_schema) first, columns via information_schema; absent or empty table =
  unversioned (runner.go:131-145).
- EVIDENCE: register RC-617 (:11302-11305); runner.go:131-145.
- SCOPE: PLAN U13 row text. VERIFIED (register text); runner cite per codex.

### F8 (Low, optional) [codex: Medium; agent disagrees on severity] - keep-file not in the smoke
- UNIT: PLAN U13 RC-619 smoke coverage. VERDICT: optional.
- REASON: keep-file is HTTP-reachable (`DELETE /api/v1/files` -> file_delete.go:181; link-to-datasets replace ->
  file2document.go:242). But the file service wraps the same `documentService` (server/api/server.go:91), and keep-file
  calls the same read with the same arguments (`kb.TenantID, kb.ID, docID`, document_crud.go:454) through the same
  router as step (c); its read precedes its purge, so a regression there refuses cleanly. Step (c) observes the
  fixed read; adding keep-file covers only the file-service entry. Agent view: not needed for the RC-619 claim.
- SCOPE: PLAN U13 row, if the lead wants caller-complete coverage.

## Not re-verified
- `writer.go:364-376`, `:1898-1900` gate cites (codex says they check out at BASE and tip; agent did not read).
- Test/build/help/LLD claims, mutant runs, "three Low findings applied or accepted".
- P4/P5 "the fork purge does not run": inferred from fixtures (`insertTestKB` with no fork profile); the guard body
  was not read. SUSPECTED.

## Verified clean
- RC-619 Where cites at 0e2a67c02: knowledge_compile_status.go:38 / :59 start; group.go:44 adds `kb_id`;
  fork_qdrant_router.go:257-270 Search, :208-214 ChunkStoreExists; docengine.go:367-369 refusal; BASE
  knowledge_compile_status.go:73 `{doc_id}` only. Effect cites: document_crud.go:385 purge, :391 task cleanup,
  :402-405 read; keep-file :439, :454 read before :466 purge; document_parse.go:510-512 after the purge (:484).
- FIXED block: `searchFilter` (docengine.go:353-377) accepts string or one-element list equal to the dataset and
  drops it; oracle cites qdrant_conn.py:1760, :1777 are the merged `kb_id` condition; six pin names exist
  (docengine_test.go:368, :408; fork_bounded_engine_test.go); rebase prompt L17 (:860) and L108 (:5104) name RC-619.
- RC-620 delete order: wp17 :385/:402/:406, BASE :297/:314 (and :318 delete), same at lab HEAD (:297/:314).
  Class C holds: pre-existing order; after the fix only a runtime error triggers it.
- PLAN U14-F row: P1 router pin, P4 = delete + keep-file, P5 = clear (u14f_design.md:55-60); P4/P5 inject
  `qdrant.DocEngine` directly on `insertTestKB` datasets with no fork profile (fork_bounded_engine_test.go:65-100), so
  the purge is a no-op there (SUSPECTED, see Not re-verified).
- Q2 keep-file: reachable (file_delete.go:181 via file.go:36; file2document.go:242), but it calls the same read with
  the same arguments through the same router, and its read runs before its purge; step (c) exercises the identical
  read. Not needed in the smoke.
- Q2 collection precondition: the bounded `ChunkStoreExists` checks the tenant collection only
  (docengine.go:126-131), so any parsed fork document in that tenant makes it true; the PLAN precondition suffices.
- Q3 RC-617 preflight: matches the register entry (version row + missing merged-model fork column = B, gating U13a;
  start with `knowledgebase.structure_published`). The register's nuance "an empty table reads as unversioned" is
  consistent with "a `database_version` row".
- "WP17 U14-F (2026-12-10)" sentence: consistent with the entries.

## Out of scope, noted
- The main checkout also has an uncommitted AGENTS.md hunk ("## Review instructions") not named in this brief; not
  reviewed.

## Verdict
REVISE (records only; no code defect). F1 is the one that matters for U13: as written, smoke (a) can pass without
exercising the fix.
