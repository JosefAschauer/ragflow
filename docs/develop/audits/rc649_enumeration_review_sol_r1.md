# RC-649 enumeration review, sol r1 (2026-12-11)

Reviewer: codex gpt-6.2-sol (profile: default), Codex app binary 0.177.1, `-s read-only`. Findings were
checked against the code by the `codex-code-reviewer` agent. Severity was adjusted where noted.
Document under review: `docs/develop/audits/rc649_enumeration_20261211.md` (HEAD `ea88312ed7`).
The §2.3 ordering interleaving was taken as lead-verified and not re-litigated.

## Impact checked

- CodeGraph was initialized (`.codegraph/` present). Codex ran `rtk codegraph impact <symbol>` for
  processClaim, processBatch, errClaimSuperseded, mysqlScheduler, FakeScheduler, recordingClaimer, Publisher,
  Claimer, Provision, DefaultClaimer, Publish, publishEntry, Claim, TryClaim, claimRow, findClaimableID,
  reclaimOne, appendQueueEntries, requeueInflight, Ack, removeEntries, SetError, UpdateProgress, WithDatasetLock,
  TouchClaim, the three queue entities, the DatasetState* constants, GetDatasetCompilationStatus,
  countCompilationStatusEntries, List/CountKnowledgeCompileEntries, claimWikiDirty,
  migrateKnowledgeCompileQueues, Publish{Completed,Deleted,Enabled,Disabled}, clearParseResults,
  deleteDocEngineData, deleteDocumentGeneratedChunks, deleteSourceChunks, loadSourceChunkIDs,
  CleanupUserExternal, replaceDirtyWikiProducts, publishKnowledgeCompileStatusChange,
  updateDocumentChunkAvailability, loadAvailabilityToggleChunkIDs, updateDocumentStatusOnly,
  BatchUpdateDocumentStatus, Writer, withWriteLock, DeleteDocLevelForDocs, StripMergedSources,
  DeleteStructureForDocs, removeNavLocked, LoadDocProductsByDocs, commitWikiContributions, CancelInflight,
  RebuildDataset, WithDatasetRewriteLock, Begin/Touch/EndRestoreLease, MigrateForkSteps, ForkStepsReady.
  It also ran `codegraph callers` (with `--limit 100`) for the same set and `codegraph callees` for
  processClaim, PublishDeleted and processBatch.
- The reviewer agent ran `codegraph callers` itself on PublishCompleted (2: knowledge_compiler_wiring.go:452,
  ingestion_service.go:1675), PublishDeleted (document_crud.go:655, user_delete.go:301, plus 2 tests; the re-parse
  call at document_parse.go:529 is a qualified call the tool lists under clearParseResults), PublishEnabled/
  PublishDisabled (only knowledge_compile_status.go:49/51), publishKnowledgeCompileStatusChange
  (document_parse.go:1106, document_dataset_update.go:177), DeleteDocLevelForDocs (consumer.go:753 plus the
  test double), requeueInflight (3: reclaimOne, CancelInflight, BeginRestoreLease) and publishEntry (Publish,
  publish, plus the fake). It also grepped the queue table and entity literals to find their readers
  (finding 7).
- Codex left the tree unchanged: `git status --short` was the same before and after, and the md5 of
  `.serena/project.yml` did not change.

## Findings

### F1. a0: re-parse does not delete the document's available compiled products
- UNIT: a0 (§2.6 item 3, §3.1 a0, X14)
- VERDICT: BLOCKER
- REASON: a0 is justified by the claim that "each publisher deletes the document's rows itself" before it
  publishes. That holds for document delete, which uses the unfiltered `{doc_id}` delete. It does not hold
  for re-parse. `deleteDocumentGeneratedChunks` deletes only `available_int: 0`. `deleteSourceChunks` loads ids
  through `loadSourceChunkIDs`, which skips every row that has a `compile_kwd` and every navigation row.
  An availability toggle sets a document's final non-wiki compiled products (tree, structure, mindmap) to
  `available_int = 1` (`updateDocumentChunkAvailability` / `loadAvailabilityToggleChunkIDs`). Re-parsing an
  enabled document therefore leaves those rows in the store. Today the consumer's `DeleteDocLevelForDocs`
  removes them. a0 as written would leave stale per-document products that retrieval can return.
- EVIDENCE: internal/service/document/document_parse.go:514-522; internal/service/document/wiki_refresh.go:34-59
  (toggle writes available_int), :67-104 (toggle set includes non-wiki compiled kwd), :153-159 (source loader
  skips compile_kwd rows), :200-209 (generated delete filters available_int: 0).
- SCOPE: the a0 design and its evidence paragraph, §2.6 item 3, X14 and P2b. Either the re-parse cleanup
  deletes all of the document's compiled rows synchronously, at any availability, before a0 removes the
  consumer step, or a0 is narrowed. Add a pin with an available compiled row present at re-parse time.
- VERIFIED (code read. Whether compiled products are also written at available_int=1 on first write was
  not checked. The toggle path alone is enough to reach the bug.)

### F2. §2.1: wiki contribution commits are outside the stale-claim fence
- UNIT: §2.1 "What the fences cover"; answers question 2 ("any way for a stale event to apply after later events")
- VERDICT: MAJOR. Codex rated it BLOCKER. Downgraded because the gap exists today, independent of shape (a).
- REASON: §2.1 says `withWriteLock` fences a stale claim. Both calls to `commitWikiContributions` run without
  it, and that method writes the contribution store directly (Put/Delete). On a lost heartbeat,
  `processClaim` waits for `processBatch` to finish (`<-done`). So a worker whose `TouchClaim` failed keeps
  running into the unfenced commit after its lease has expired. Meanwhile a second worker claims the
  dataset, which under a1 means the same batch plus later events, and commits newer contributions. The old
  worker then overwrites or deletes them. Neither a1, a2 nor a3 closes this.
- EVIDENCE: internal/ingestion/knowledge_compile/consumer.go:793-795 and :1207-1209 (unfenced calls);
  internal/ingestion/knowledge_compile/wiki_contribution.go:442-460; consumer.go:240-252 (heartbeat failure on
  `e != nil || !alive`), :279-286 (waits on done).
- SCOPE: §2.1 wording and §6. Either fence both commit sites inside the unit, or register a separate RC
  (pre-existing) and make that gap binding on the design. Add a takeover interleaving pin (delay overlay
  between the last fenced write and the commit).
- VERIFIED that the calls are unfenced. The interleaving at runtime is SUSPECTED.

### F3. a1 keeps enqueue order, but status toggles can enqueue out of order
- UNIT: a1 / §2.6 closing claim ("the destructive inversions of §2.5 are closed")
- VERDICT: MAJOR
- REASON: `BatchUpdateDocumentStatus` and `updateDocumentStatusOnly` write the status and availability, and
  publish later, with no lock that covers both steps. Two opposite toggles can commit their state in one
  order and publish in the other. The consumer then applies a `doc_enabled` last for a document that is
  disabled. This is inversion row 4 of §2.5, and it needs no failed batch, so a1 cannot fix it. Today the
  document lists only the delete-side variant of this class (§2.4, third bullet).
- EVIDENCE: internal/service/document/document_dataset_update.go:125-177;
  internal/service/document/knowledge_compile_status.go:37-55; consumer.go:634-644 (last event wins);
  kc/reader.go:194-198 (load does not check document status).
- SCOPE: limit the §2.6 claim to "retry-induced inversions", and list the publish race in §6 next to X3, or
  have the consumer reconcile against the current document status. Either way, add it to the register.
- VERIFIED (code shape). The race at runtime is SUSPECTED.

### F4. W4 and W11 understate the restore-lease reach on a failed row
- UNIT: §3.1 writers table W4, W11; Q2
- VERDICT: MINOR. Codex rated it MAJOR. Q2 already records the tail-requeue inversion, so only the
  table error remains.
- REASON: W4 says `CancelInflight` cannot reach a failed row because a failed row has no live lease.
  `BeginRestoreLease` (W7) gives a failed row a live lease. A following `CancelInflight` (from
  `WithDatasetRewriteLock` / `restore_state.go:60`) then clears it and writes `pending`, which leaves `failed`
  through a path other than publish. `TouchRestoreLease` (W11) renews that lease. Both are enterprise-reach
  only (X13).
- EVIDENCE: internal/ingestion/knowledge_compile/scheduler.go:587-599;
  internal/ingestion/knowledge_compile/restore_lease.go:123-129, :152-154, :184-193.
- SCOPE: W4/W11 rows; the a3 guard statement "failed is left only by a publish"; Q2 should ask what restore
  and cancel do to `failed` and to `claim_attempts`.
- VERIFIED

### F5. Q3 is incomplete: refund loop on heartbeat errors, two exits missing, Ack failure leaves no error
- UNIT: a2/a3, Q1, Q3
- VERDICT: MAJOR
- REASON: (i) A lost heartbeat includes a `TouchClaim` *error* while the token is still valid. A token-checked
  "give the attempt back" can then refund the same failing batch on every cycle, so the cap never fires.
  (ii) Q3 covers three exits but omits the rebuild pause (`cons:225-230`) and the failed `Ack`
  (`cons:312-320`). (iii) A failed `Ack` writes only a FAIL log row and never calls `SetError`, so at the cap
  a3 keeps an older batch error or uses the generic cap message. (iv) Every publish re-arms a failed
  dataset, and that includes automatic publishers (pipeline end of *any* document in the dataset,
  `ingestion_service.go:1675`; wiki dirty refresh, `knowledge_compiler_wiring.go:452`). Ordinary dataset
  traffic therefore restarts N attempts on the same poison head with no user action. C-d and "How a FAILED
  dataset is retried" describe re-arm as user-driven only.
- EVIDENCE: consumer.go:225-230, :240-252, :279-286, :295-297, :312-320; scheduler.go:286-289 (publishEntry state
  write), :500-502.
- SCOPE: Q3 covers all six exits and states whether a hand-back depends on the error kind. Q1 (or a new
  Q7) asks whether automatic publishes may re-arm a failed dataset. a3 states how a failed Ack is recorded.
- VERIFIED

### F6. a3's "merged products stay at their last good state" is false
- UNIT: §3.1 "What FAILED leaves behind"
- VERDICT: MAJOR
- REASON: The retraction steps are separate engine writes. `StripMergedSources` (and, without a0,
  `DeleteDocLevelForDocs`) commits before `DeleteStructureForDocs` fails. This is the document's own §2.3
  step 2. A dataset that reaches `failed` therefore exposes partly retracted merged products, not the last
  good state. Every one of the N attempts repeats the partial write.
- EVIDENCE: consumer.go:751-785; enumeration §2.3 step 2 and §3.1 lines 339-342.
- SCOPE: correct the sentence, and add an operator question: is a partly applied batch acceptable while the
  dataset is `failed`, and what recovers it? Reflect the answer in the status contract and in P14/P21.
- VERIFIED

### F7. Inventory gaps: DAO queue readers, direct test caller, P21 contradicts a0
- UNIT: §3.1 readers table; §5 "Existing tests the unit touches"; P21
- VERDICT: MINOR. Codex rated it MAJOR. These are mechanical gaps.
- REASON: The queue tables are read through `dao.CountKnowledgeCompileEntries` and
  `dao.ListKnowledgeCompileEntries`, beneath the status service the readers table lists. Neither is named.
  `deps_failfast_test.go` calls `DeleteDocLevelForDocs` directly on the concrete writer. The test list does
  not name it, and it stops compiling once a0 removes the method. P21 expects `DeleteDocLevelForDocs` to be
  "called exactly N times", which a0 makes impossible.
- EVIDENCE: internal/dao/knowledge_compile_status.go:26-45; internal/service/dataset/compilation_status.go:101-110;
  internal/ingestion/knowledge_compile/deps_failfast_test.go:115-117; enumeration line 510.
- SCOPE: readers table, tests table, and P21. Count attempts by claim token, or at the surviving failing step
  (`StripMergedSources` / `DeleteStructureForDocs`), and assert that no claim follows the terminal transition.
- VERIFIED

### F8. §4: description of the production receipt cap
- UNIT: §4 table row "Is there a cap?", Q5
- VERDICT: MINOR
- REASON: `get_task` checks the stored `retry_count >= 3` *before* it increments. It admits three executions
  and abandons on the fourth receipt. That matches a3 ("attempt N+1 claims nothing"), but "at 3 the task is
  abandoned" reads as the third receipt. Production also never retries a returned exception (it is
  terminal at once), so N=3 for returned errors is a Go-side policy, not production parity.
- EVIDENCE: /home/jo/rf/ragflow_p1/api/db/services/task_service.py:398-409; /home/jo/rf/ragflow_p1/rag/svr/task_executor.py:3600-3608.
- SCOPE: §4 wording. Q5 should separate the crash-receipt cap (parity) from the returned-error retry
  budget (new policy).
- VERIFIED

## Verified clean

- processClaim exits: H1 and H2 together cover all six return paths that leave inflight rows behind (batch
  error, rebuild pause, shutdown, lost heartbeat, superseded, failed Ack). `claimAndProcess` and
  `tryClaimAndProcess` add none, because a claim with ok=true always carries entries (`claimRow` returns
  false on an empty backlog). A panic in `processBatch` is not recovered, so it ends the process and counts
  as a crash.
- Publisher inventory (§1.1): CodeGraph callers match exactly. The document lists every live publisher of
  each event type, and user delete never enqueues (nil variants dropped at event.go:128).
- Queue writers: appendQueueEntries (publish and claim), the backlog delete in claimRow, the inflight delete in
  Ack, requeueInflight (3 callers), migrateKnowledgeCompileQueues, and user delete of the scheduling row. No
  other writer was found.
- a1 with Ack-by-pair: once inflight always equals exactly one claimed batch, deleting by pair removes only
  rows of that batch. A same-pair duplicate in the backlog is not touched (the delete targets the inflight
  table only). The token check keeps a superseded worker from acking.
- a3 persistence: TryClaim and Claim commit their transaction when claimRow returns false without an error
  (scheduler.go:406-413, :641-667), so a terminal transition written inside claimRow persists. A poll that
  hits the transition returns nothing for that tick only.
- a2 during retries: publishEntry leaves `state` alone while it is `running`, and a failed claim leaves
  `running` with an expired lease. A "reset only when leaving failed" rule therefore does not reset during
  the N retries (consistent with P20).
- Q4 and Q6 are grounded in the cited code. Q4 should also say how an open status view notices a re-arm,
  because polling stops at `failed`.

## Missing operator questions (summary)

- From F1: does re-parse delete all compiled rows synchronously (needed for a0), or is a0 narrowed?
- From F5: may automatic publishes (pipeline end, wiki dirty refresh) re-arm a failed dataset?
- From F6: is a partly retracted product set acceptable while `failed`, and what recovers it?
- From F2/F3: fence the wiki contribution commits and reconcile the toggle publish race in this unit, or
  register them separately?

## Verdict

REVISE. One BLOCKER (F1: a0's redundancy evidence fails for re-parse) and four MAJOR findings (F2, F3, F5,
F6). The ordering diagnosis (§2.3) and the processClaim/publisher/queue-writer enumerations hold.
