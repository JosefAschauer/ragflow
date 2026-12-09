# Review r1 of the U3 fix plan (sol, 2026-12-09)

Reviewer: codex gpt-6.2-sol (profile: default), Codex app binary 0.175.0, `-s read-only`, exit 0.
Lead-side verification: every finding below was re-read at file:line in `/home/jo/rf/ragflow_go-wp17` (T3 `3e38ece76`)
by the invoking reviewer agent; one Codex verdict was downgraded (Q3: WRONG -> GAP, reason given).
Both trees were unchanged after the run (`git status --short`).
Plan: `inputs/u3/u3_fix_plan.md` @ f29770737. No test, build or mutant was run.

## Impact checked

CodeGraph `callers`/`impact`/`node` was run in the worktree for all ten symbols, with `git grep` at T3 as the supplement for
method values and callbacks (no extra sites found; the stack-frame string match `fork_done_gate_test.go:239` confirmed).

| Symbol | Direct callers found |
|---|---|
| `MarkCompletedIfGeneration` | `completeOrSettle`; 7 unit gate calls; `runGate` (integration tag, `done <- ...` must change for two results) |
| `completeOrSettle` | `completeTask` |
| `settleToTerminal` | `completeOrSettle` (stamped and unstamped error paths) |
| `failVisionGenerationChanged` | `runTask` |
| `ensureSyncDocumentPostWrite` | `Upsert` (unchanged-content branch) |
| `newAFileFromDataset` | `InitDatasetDocs` (2 sites); DAO tests (4 sites) |
| `InitDatasetDocs` | service `initDatasetDocs`; `TestDatasetFolderWritersMergeDuplicates` |
| `mergeDuplicateFoldersTx` | `mergeDuplicateFolders`; `TestMergeDuplicateFoldersLocksTheRootFirstOnMySQL` |
| `MergeDuplicateFolders` | `InitDatasetDocs`; `initSkillsFolder`; 2 DAO unit tests, 1 DAO MySQL test |
| `initSkillsFolder` | `listFiles` (`file_folder.go:93`, owner only); `TestInitSkillsFolderMergesDuplicates`; `TestDedupAndFolderMoveSerialiseOnTheRootOnMySQL` |

§1 agrees on every direct edge; it lacks standalone rows for `settleToTerminal`, `InitDatasetDocs`, `initSkillsFolder` (no missed caller).

## Answers

### Q1 — F3 gate result
- UNIT: F3. VERDICT: OK.
- REASON: the status can be taken from the row already locked (`locked.Status`) and returned after the transaction; task
  FOR UPDATE -> knowledgebase FOR SHARE -> conditional update order is untouched. Permanent cases stay: generation
  mismatch (incl. missing kb row), CREATED/SCHEDULED; STOPPING still reaches `settleToTerminal` via the
  InvalidTaskTransitionError; a missing task row still retries. COMPLETED->Done, STOPPED->Cancel, FAILED->Fail is exactly
  `settleToTerminal`'s three terminal arms.
- EVIDENCE: `internal/service/ingestion_task_service.go:761-816`; `internal/ingestion/service/ingestion_service.go:1220-1281`.
- SCOPE: the gate's return, the shared mapping helper, the 7 unit callers and `runGate`. Note for the implementer: the
  helper must return an error (not "") for a nil-error unknown status, as `settleToTerminal`'s default does.

### Q2 — F5 / RC-592 callers of the folder merge
- UNIT: F5. VERDICT: GAP.
- REASON: both dataset callers select `type = 'folder'` after F5, and the locked guard covers the writes. Only
  `initSkillsFolder` still passes `existing[0]` as keeper regardless of type, and `FileDAO.Query` has no ORDER BY, so the
  keeper is arbitrary. With a file and two real skills folders, a file keeper makes the guard skip the whole merge on
  every listing (no data loss, but the real duplicate folders are never merged and the Info log repeats).
- EVIDENCE: `internal/service/file/file_folder.go:185-200`; `internal/dao/file.go:457-472` (no order);
  `internal/dao/file_object.go:325-345`.
- SCOPE: in `initSkillsFolder`, choose keeper and dups from the rows already fetched with `Type == FileTypeFolder`
  (no new query, no reorder); keep the `len(existing) > 0` return so lone-file behaviour is unchanged.

### Q3 — F5 / RC-594 ruling R1
- UNIT: F5 / R1. VERDICT: GAP (Codex said WRONG; downgraded, see below).
- REASON: correct parts: the destructive merge is pre-existing at HEAD (`72032afa8:internal/service/file/file_folder.go:214-243`,
  `72032afa8:internal/dao/file_object.go:303-337`, unscoped delete at :330), and the guard closes it; reaching it does
  need a file and a folder both named `skills` under the root, which once the folder exists only a race produces.
  Wrong parts of R1's text: (a) upload checks uniqueness **inside** the parent lock (`file_upload.go:151-156`); only the
  JSON create path checks outside it (`file_folder.go:476-497`). (b) A deterministic, non-race pre-existing defect
  sits beside it: a JSON create (`handler/file.go:305-323`, virtual type) or an upload of a root entry named `skills`
  before the owner's first root listing makes `initSkillsFolder` return at `len(existing) > 0` and never create the
  skills folder. The plan already declines to change that (R1 last sentence), which is fine for the batch, but it
  needs a register entry rather than silence. Leaving the Query unfiltered is right for the lone-file branch;
  for merge selection see Q2.
- EVIDENCE: as cited.
- SCOPE: R1/L49 wording (upload lock order); register the lone-file shadowing as a separate pre-existing entry;
  the Q2 keeper selection.

### Q4 — F6 / RC-593 skip on moved or NULL hash
- UNIT: F6 / R5. VERDICT: GAP (Codex said WRONG; the stale-write fence is right, one R5 cell lacks a ruling).
- REASON: equal (control) and row-gone cells are right; a committed different hash or a transient NULL correctly
  blocks the older attempt's name, file row and metadata. A same-process update holds the parse lock across
  clear, publish, enqueue and commit (`document_parse.go:151-210`), so a skip cannot see its transient NULL. The
  unruled cell: an update with auto_parse that clears (`clearParseResults`, task superseded), sets NULL
  (`BeforePurge`, `sync_document.go:295`), then fails in `Publish` leaves old source + NULL hash + no live task.
  Today the waiting equal-content skip finds no task and enqueues the still-current old source
  (`sync_document.go:456-467`); after F6 it returns Skipped and nothing parses until a later sync re-yields the
  document (the item retry in `sync_runner.go:391-405` only retries the failed attempt while it is retryable).
  Recovery is delayed, not lost, if the connector re-yields; whether that is acceptable is a ruling the plan has to
  make. A committed different hash from a publisher with `AutoParse=false` likewise gives no enqueue (same connector
  setting normally, so low reach).
- EVIDENCE: `internal/service/document/document_parse.go:151-210`; `internal/service/document/sync_document.go:93-101,264-305,435-467`;
  `internal/syncer/sync_runner.go:391-405,466-475`.
- SCOPE: R5 gets an "old-null, no task" cell with an explicit ruling (accept delay and record in L32, or keep the
  task==nil auto-parse on NULL); any production variant within no new lock / query / reorder, else back to the operator.

### Q5 — R3 dropped failover reset
- UNIT: F1 / R3. VERDICT: OK.
- REASON: `inThink = true` only on a `<think>` delta, which is appended to `fullAnswer` first (`:1483` before `:1486`);
  the failover's `canRetry` requires `fullAnswer == "" && thinkState.fullText == ""` (`:1567`). The plain path never
  touches `inThink`. No retry can start with `inThink` true.
- EVIDENCE: `internal/service/chat_pipeline.go:1474-1500,1553-1567`; `internal/dao/model_group_failover_invoke.go:87-94,150-158` (Codex).
- SCOPE: none.

### Q6 — R6 and the L36 open item
- UNIT: D / R6. VERDICT: GAP.
- REASON: the tag's two scenarios are `TestSyncDocumentSerializesMetadataAcrossRevisions` and
  `TestSyncDocumentConcurrentPublicationCannotAcknowledgeAnotherRevision` (`43ee1ef65:internal/service/document/sync_document_test.go:302-322,351-426`).
  Metadata across revisions there is publish-vs-publish; in the lab the publish writes metadata inside the parse lock
  (`sync_document.go:283`, publish under the lock at :301 or inside `StartParseDocuments`), which is pre-F6. F6 settles
  only the skip-vs-publish variant. Same-hash, metadata-only changes are not fenced by F6 (an older attempt with the
  same bytes can still write older metadata). Revision acks: the lab's staged-key fence (`commitSyncDocument`,
  `:324-334`) returns Skipped where the tag's test expects an error ("changed before"); F6 does not touch that.
- EVIDENCE: as cited.
- SCOPE: L36 text: close only "skip-path stale writes across revisions" (once pinned); name the publish-path metadata
  protection with its pin; keep same-hash metadata ordering and the ack outcome difference (Skipped vs error) open.

### Q7 — Pins and mutants
- UNIT: F6 / R2. VERDICT: GAP. After F6, the old stale-row mutant (file row from the attempt's `existing`) survives
  both cases of `TestSyncUpsertSkipWritesTheFileRowFromTheCurrentRow`: case 1 returns before the write; in case 2 the
  re-read and `existing` are the same revision (the change starts in the file-link query and waits on the lock).
  R2 says "record which pin kills it"; the answer is none. EVIDENCE: `sync_document_test.go:1104-1150`.
  SCOPE: add a killing pin (equal hash at re-read with a changed location, H->H2->H) or drop the mutant with a stated reason.
- UNIT: F6 pins. VERDICT: GAP. The interleaved fixture has no doc engine, so `writeSyncMetadata` is a no-op
  (`sync_document.go:424-427`) and "metadata stays the change's" is vacuous; the seeded document has a COMPLETED
  ingestion task (`sync_document_test.go:227`), so auto-parse suppression is never observed. The NULL cell's "nothing
  written" is vacuous unless the skip carries a different name; the plausible mutant `ContentHash != nil && *ContentHash != contentHash`
  (NULL treated as equal) needs its own kill. SCOPE: observing metadata engine with distinct payloads; a no-task cell
  observing the enqueue; distinct `SemanticIdentifier` in the NULL cell; add the nil-as-equal mutant.
- UNIT: F2/F3 pins. VERDICT: GAP (Low). The KV snapshot stores `FAILED`/`STOPPED`/`COMPLETED`
  (`ingestprogress/progress.go:38-40`, mapped in `progress_kv.go:51-62`), not FAIL/CANCEL/DONE; assert the run-log
  status and the snapshot label separately. SCOPE: pin assertions only.
- Others (F1, F4, F5 selects and guard halves, RC-594 whole-guard mutant): not vacuous as specified. For F5's
  container-select pin, the assertion must be the dataset folders' `parent_id` (with the guard present, dropping the
  predicate otherwise only shows as the wrong container).

## Other findings
None.

## Verdict
REVISE — scoped: F5 keeper selection in `initSkillsFolder` and R1 wording; an R5 ruling for the old-null/no-task cell;
F6 and R2 pins; F2/F3 snapshot labels; R6/L36 text. F1, F3 design, F4 and R3 are accepted as written.
