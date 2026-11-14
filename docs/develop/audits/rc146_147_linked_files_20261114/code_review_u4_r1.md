# RC-146/147 U4+U5 code review r1 (c4e2c7a39..50af3808b, worktree /home/jo/rf/ragflow_go-rc146)

Reviewer: codex gpt-6.1-sol (profile: default), TIER regular; every finding re-verified in-model against the code.
Codex raw output: /tmp/claude-1000/-home-jo-rf-ragflow-go/d17595e5-cd67-4759-9ae0-88f880357782/scratchpad/codex_rc146_r1.out
Tree after Codex: unchanged (git status: only untracked .codegraph/ .serena/). No tests or mutations run by the reviewer.

## Impact checked (codegraph callers, worktree index)
- RepairLinkedFiles <- runRepairLinkedFiles (cmd/repair_linked_files.go:23) and the test helper run(); no other entry point.
- planLinkedFileRepair <- RepairLinkedFiles:163 and TestRepairLinkedFilesStaleWrites. Dry run and apply share it.
- decideRepairOwners <- planLinkedFileRepair:190; folderDataset <- decideRepairOwners:382.
- classifyRepairPair <- planLinkedFileRepair:232 and TestClassifyRepairPair.
- applyRepairEntry <- applyLinkedFileRepair:262; copyThenMove <- applyRepairEntry:472,474; moveToOwnFileRow <- applyRepairEntry:470 and copyThenMove:542.
- DatasetDocumentFile <- moveToOwnFileRow:563 and Importer.planFiles:812 only. addFileFromKB (document_upload.go:312) keeps its own literal.
- ensureKBFolder (reused) <- 4 upload paths, 2 sync paths, and repair:555.
- LocationNamedInKB (U0) <- repairPairFacts:417, copyThenMove:519, datasetFileOwner (file2document.go:376), and the U3 sites. "" is never named (document.go:646).
- runRepairLinkedFiles <- main (cmd/ragflow_server.go:683). It runs after dao.InitDB(migrate=false) and checkDatabaseVersion, before the doc engine, Kvrocks and MQ start.
- parseArgsFrom (24 callers: parseArgs and tests), GetServerType (main:538 and tests), ResolveServerName (main and tests): the new cases add to them and change nothing existing.
- Importer.planFiles <- Importer.plan:675 only. Exporter.exportTables <- Exporter.run:310 and a test.
- The File2Document file_id writers (file2document.go:269, document_upload.go:330, dao/file.go:686, importer.go:815) all write a real id. Sync writes the Document before addFileFromKB (sync_document.go:160-170), so the owner rule holds for Go writers.

## Findings

F1 | UNIT U4 tests | VERDICT Medium, pin gap (VERIFIED by reading fixtures) | REASON: the guards that answer question (a) at apply time have no pin and no mutation log:
  - the unmapped-file re-check `mappings != 0` (linked_file_repair.go:460-465). Only this guard keeps a still-mapped File when that File's planned move failed or went stale; moveToOwnFileRow fails on, for example, a kbDAO.GetByID or ensureKBFolder error at :550-557. If it is dropped, the File row is deleted under a live mapping.
  - the missing-document re-check `docs != 0` (:449-454).
  - the mapping predicate `file_id = ? / IS NULL` (:585-590).
  - the scope gate `len(scope)==0` on missing-document entries (:203). TestRepairLinkedFilesScope has no missing-document mapping, so dropping the gate survives.
  TestRepairLinkedFilesStaleWrites has two subtests only, rows changed and destination appeared (test.go:415-452). No mutation exists for any of these guards (mut/u4_* list). | EVIDENCE: linked_file_repair.go:449-465, :585-591, :203; linked_file_repair_test.go:414-453, 529-542 | SCOPE: tests only. Add:
  (i) a stale fixture where a pair's move fails (dataset row removed, or doc location changed) on a File with no owner, so the File is planned unmapped-file; assert the File row survives and the entry's result is stale.
  (ii) a document inserted after the plan for a missing-document entry; assert stale.
  (iii) a scoped run with a missing-document mapping; assert it is not planned.
  Mutation-test each one.

F2 | UNIT U4 apply | VERDICT Low (VERIFIED in code; reachability depends on legacy data) | REASON: the snapshot's dangling query takes both NULL and '' file_id. The LEFT JOIN at :316-317 matches neither to a File row. deref maps both to "", but apply matches only `file_id IS NULL` (:586-587). A '' row is planned (for example adopted-unverified), and its apply affects 0 rows and reports stale on every run. No Go writer writes '' (impact list above), so only Python-fork legacy rows could carry it. It fails closed, but the pair is never repaired. | EVIDENCE: linked_file_repair.go:199, :316-317, :586-587 | SCOPE: moveToOwnFileRow mapping predicate `(file_id IS NULL OR file_id = '')`, or carry the raw pointer in the entry; plus a NULL and a '' fixture. No current fixture reaches the IS NULL branch (tests use "gone-file").

F3 | UNIT U4 report | VERDICT Low (VERIFIED) | REASON: the report is written only after the whole apply (RepairLinkedFiles:167-171, then writeRepairReport). Two problems follow:
  - A crash or kill mid-apply loses the record of what was applied: reparse-required documents, and new_key leaks from stale or failed copies. On rerun, the applied pairs show as sound and are no longer listed as needing a reparse.
  - e.NewFile is set before the transaction (:564), so a stale or failed entry reports a new_file_id that does not exist.
  | EVIDENCE: linked_file_repair.go:167-171, :540-542, :564; cmd/repair_linked_files.go:23-33 | SCOPE: stream each entry's line as it is applied (or log it), and set NewFile only after commit. Alternatively, operator procedure: keep the dry-run output, since colliding and copied pairs = reparse list.

F4 | UNIT U4 / R9 | VERDICT Low, accept with a runbook step (VERIFIED) | REASON: nothing checks that the app is stopped. In copyThenMove, ObjectExists then Copy (:529-536) is not atomic. With the API running, an upload's key probe can choose K, because upload does not reject named keys (R10), and the repair's Copy can then overwrite that upload's object. So "never overwrites" holds only with the app stopped, as R9 requires. For a lab-only one-shot that the operator runs after a reviewed dry run, the help text (cmd/ragflow_server.go "Run --apply only with the API, ingestor and syncer stopped") plus a runbook step is sufficient. A code check is not required, but it is cheap: refuse --apply while any task row is RUNNING. | EVIDENCE: linked_file_repair.go:529-536; cmd/ragflow_server.go:443-444 | SCOPE: runbook (stop api/ingestor/syncer, count RUNNING task rows) or an optional preflight refusal.

F5 | UNIT U5 / export | VERDICT Medium, open risk (VERIFIED in code; prod shape not verified) | REASON: the export references the source object as (doc.kb_id, doc.location) (export.go:1002, SourceRef selection.go:154-155) and aborts when it is missing (export.go:1031-1038). For a legacy link in the copied or source-lost shape, there is no object at (B,K): the RC-146 shape, where the bytes are at (owner kb, K). The export of such a selection therefore fails. U5's re-shape only runs when (B,K) already holds an object (adopted shape). P30's fixture (foreignFileExport, with the object placed at (fixtureKB, fixtureDocLoc), import_linked_file_test.go:140-142) is that shape only. This fails closed, so it is not a correctness defect. But U5 does not cover the production TCM Test case unless prod has objects at (TCM Test, K). | EVIDENCE: export.go:1001-1004, :1031-1038; selection.go:154-155 | SCOPE: before relying on U5, run a read-only prod probe that stats (TCM Test kb, location) for the 12 linked docs. If they are absent, the path is: U4 apply in prod first (prod fork change), or an exporter fallback to the owner's (kb, location) for a foreign knowledgebase File. That fallback is a design change.

F6 | UNIT U5 | VERDICT Low (SUSPECTED; depends on prod data) | REASON: export refs dedupe by (bucket,key) silently (addRef export.go:987-993). If a selected linked document names a key that another selected document of the same dataset also names (colliding shape), both import with their own File rows at K. Every U4 pair is then sound, and U4 classifies only non-owner pairs, so the colliding state (wrong bytes for the linked doc) is never reported in the lab. | EVIDENCE: export.go:987-993; importer.go:806-816; linked_file_repair.go:216-219 | SCOPE: the exporter refuses or reports two selected documents of one dataset naming one location, naming both (the same pattern as the shared-File refusal at export.go:703-706).

F7 | UNIT U4 / deviation 8 | VERDICT Low, accept (VERIFIED) | REASON: a File with a nil create_time has no owner (:368-370). Its true owner pair is then classified as a non-owner (adopted-unverified, which moves it to a new own row), and a legacy link on it becomes source-lost instead of copied. Nothing is lost: the own row is equivalent, and the File is deleted only when no mapping remains. But R3's "owner File row unchanged" does not hold for such rows. BeforeCreate (entity/base.go:72) always sets create_time, so only external legacy rows can be affected. | EVIDENCE: linked_file_repair.go:368-370, :221-226 | SCOPE: none required; optionally report a nil-create_time File as owner-undecided (report-only), which keeps R3.

Rejected (verified, not defects):
- Codex #1 (owner-undecided precedes the R6 rows-only branch): §4 is "first matching state" with owner-undecided first. R6 replaces only the object checks for K=="". Taking rows-only on an undecided File would move every mapping, the true owner's included, and then delete the File. The current precedence (classifyRepairPair:131-134, pinned by test.go:552) is the conservative reading. At most this is a design note for the operator.
- Atomicity (d): the location update, the File create and the mapping repoint share one transaction (:565-592), and the stale re-check runs inside it. After a crash mid-pair, rows are either old or new, never mixed. A copy that completed before the transaction is left behind: for copied, the rerun classifies it adopted, so it self-heals; for colliding, an object at a fresh key leaks; ensureKBFolder folders persist (deviation 4). Nothing is lost.

## Answers to the priority questions
(a) No path found that removes or overwrites an object, deletes a File row or mapping a live document needs, or repoints a document to wrong bytes, with the app stopped:
  - Copies check the destination right before the copy.
  - The colliding fresh key rejects keys that exist or are named (:510-527).
  - File deletion re-checks mappings in-transaction and is restricted to knowledgebase non-folder rows (:458-468).
  - The location repoint is conditioned on the old location (:577-578).
  The guards that make this hold are partly unpinned (F1). With the app running, an overwrite is possible (F4).
(b) The states are exhaustive and in design order:
  - owner-undecided precedes rows-only (see rejected #1).
  - R2: a dangling mapping goes through the states with S absent (:221-226; the owner is nil when the File is missing).
  - R3: the owner pair is sound regardless of mapping count (:216, mutation u4_r3_single killed).
  - R4: missing-document then re-evaluation (:202-207, :243).
  - R6: K=="" is rows-only.
  The dry run plan equals the apply plan: same planner, and apply only fills Applied/Result/NewKey/NewFile. The P26 test compares the plans (test.go:324).
(c) Unchecked; acceptable for the lab one-shot with a runbook step (F4).
(d) Atomic per pair for rows; the copy precedes the transaction (see above).
(e) Importer: the own File row is written with the current create_time (BeforeCreate), in the dataset folder, with the foreign File pruned. U1 accepts it (P30). The open risk is real: the export cannot carry a linked document without an object at (B,K) and aborts (F5). The colliding shape is masked (F6).
(f) F1. Plus Codex's note: the virtual-key fixture would survive removing the `entry.Key != ""` guard at :227, because memory storage reports "" as absent (classification stays rows-only). Low.

## Deviations
1 scoped runs skip missing-document mappings and unmapped Files: ACCEPT. Neither names a dataset; a later full run cleans them up. Pin the gate (F1-iii).
2 Files unmapped by this run's own moves skip the age check: ACCEPT. §4 allows it ("or left unmapped by this run's own repoints"), and the in-transaction mapping re-check guards it (pin it, F1-i).
3 the own row goes under the dataset tenant's root: ACCEPT. The sync path does the same (sync_document.go:140 uses tenantID).
4 leak of new_key or folders on stale: ACCEPT as a leak, not a loss. Note F3: a crash drops the leak record.
5 a fact read error aborts the run: ACCEPT. It fails closed before any write.
6 --dataset as a comma list, error text: ACCEPT. Confined to repair mode; the test is updated.
7 a third copy of the row shape: ACCEPT, with a note. addFileFromKB could use DatasetDocumentFile (one-line convergence, per AGENTS.md "collapse duplicate paths"), but not in this lab-only diff.
8 nil create_time leads to owner_gone: ACCEPT (F7, optional owner-undecided).
9 U5 foreign uses U1's owner test: ACCEPT. Creation order survives renamed folders and matches U1/U4; R7 dropped the "parented outside" re-parent.

## Tests touched
internal/service/document/linked_file_repair_test.go (new), cmd/repair_linked_files_test.go (new), cmd/fork_abstain_test.go (error text), internal/forkquery/labdata/import_linked_file_test.go (new), fakes_test.go and testhelpers_test.go (fixture File create_time after the document's).

## Verdict
SHIP WITH FIXES. Required before the U4 apply: the F1 pins (i)-(iii), mutation-tested, and the F4 runbook step. Recommended: F2, F3 (streamed report or kept dry-run output). Before relying on U5 for TCM Test: the F5 read-only prod probe. F6 and F7 are optional.
