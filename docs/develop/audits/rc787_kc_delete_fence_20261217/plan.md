# RC-787 / RC-777 / RC-792: delete fence for knowledge compile (plan r1, 2026-12-17)

r1 applies Sol review r1 (SHIP WITH FIXES, F1-F8, `review_r1.md` in this directory): §1 gains the dirty
MAP-cache writer (F1); §2 gains lease renewal (F3, closes F4), a KB-row guard on kc-row creation (F2, also R1),
a by-key revoke (F5), immediate token registration and fork-guard release (F6), the S5 busy outcome (F8); F7
corrects §2.3.

Status: plan, not implemented. Review route: `codex-code-reviewer`, standard tier (gpt-6.2-sol). The 17e handover
asked for TIER complex on this plan; the operator rule of 2026-11-05/11-20 (CLAUDE.md "Reviewer strength") reserves
the strong reviewer for one narrow pass on a code diff and never for prose, so the plan goes to the standard
reviewer and the U2/U3 diff gets the one Astra pass (state machine, concurrency). Two rounds at most.

## 0. Hard facts (read this session, lead-read)

- Compile scheduling truth is MySQL: `knowledge_compile_docs` (the kc row: state, claim owner/token/expiry,
  attempts), `_backlog`, `_inflight` (`internal/ingestion/knowledge_compile/scheduler.go`).
- Every worker write to engine/storage on the batch path runs inside `Consumer.withWriteLock`
  (`consumer.go:443`): `WithDatasetLock` (`scheduler.go:473`) holds the kc row `FOR UPDATE` and the worker
  compares its token inside. That includes `WriteMerged` and its wiki page commits (`consumer.go:1358` →
  `writer.go:509` → `RecordPageEdit`, the only bucket-recreating compile write). Full table:
  `writer_enumeration.md` (explorer, r2) — section 1 below summarizes it.
- `withWriteLock` on a missing kc row: `FirstOrCreate` inserts an empty row, the token compare fails, fn returns
  `errClaimSuperseded`, the transaction rolls back and the insert with it (`scheduler.go:478-488`).
- `CancelInflight` (`scheduler.go:779`) folds inflight back and leaves the row `pending` with no lease, so another
  worker re-claims within `pollInterval` (2 s). `RebuildDataset` avoids that only by `rebuildPause`, which is
  in-process. `CancelInflight` also returns early on a non-live lease and leaves `claim_token` set
  (`:794-798`), so a worker whose heartbeat lapsed keeps passing `withWriteLock`.
- `BeginRestoreLease` (`restore_lease.go:91`) already does what the delete needs: under the kc row lock it folds
  inflight unconditionally, stamps a new owner/token and a live expiry (creating the row if missing), maps
  1205/1213/duplicate to `ErrRestoreLeaseBusy`. A live lease blocks `claimRow` (`:509-512`) and
  `findClaimableID` (`:955`). It has **no production caller in this tree**; the restore that uses it, and
  `RebuildDataset` / `WithDatasetRewriteLock`, live in the downstream enterprise repository. Its exported names are
  therefore an external contract and keep their signatures.
- The wiki-dirty worker (`wiki_dirty.go:181`, started by `Provision`) is a second compile writer on its own table
  `wiki_document_dirty` (PK `document_id`, index on `dataset_id`). It skips a dataset only under a live
  `restore:` lease (`:216-222`). Its write is fenced by the dirty row (same revision, `running`, same owner;
  `internal/ingestion/task/knowledge_compiler_wiring.go:453-473`), and it ends in `PublishCompleted`
  (`:484`), which creates the kc row if missing (`publishEntry` `FirstOrCreate`, `scheduler.go:379-381`).
- The dataset delete (`internal/service/dataset/crud.go:580`) names none of `knowledge_compile_docs`, `_backlog`,
  `_inflight`, `wiki_document_dirty`, `file_commit`, `file_commit_item`. The user delete
  (`internal/service/user_delete.go`) deletes all of them in its row transaction (`:1081-1086`, `:1186-1192`,
  `:1231-1234`, `:1398-1418`), kc rows last.
- Lock order rule (RC-649 U7e1, design A4): the kc row is the last lock of every transaction that takes it with
  other rows (`user_delete.go:1398-1405`).
- Process reach: every mode installs the publisher in `runServer` before the mode dispatch
  (`cmd/ragflow_server.go:616`, `:672`); the ingestor replaces it (`Provision`). The lease below uses `dao.DB`
  directly, like the restore lease (whitelisted in `internal/ingestion/arch_test.go:71`), so it does not depend
  on `defaultClaimer`.
- `file_commit.folder_id` has a plain non-unique index (`entity/file_commit.go:24`). The only non-compile
  `RecordPageEdit` caller is the page-edit handler (`internal/handler/dataset_artifact.go:300`).
- Lab runs qdrant. Unit tier needs no services; MySQL lock behaviour needs the `integration` tier.

## 1. Writer enumeration (deliverable U0; review before the design)

From `writer_enumeration.md` (explorer r2, read-only; lead spot-checked `pool.go:94-128`):

| Writer on the batch path | Verdict | Effect after the delete revokes the token |
|---|---|---|
| Engine merged/structure/nav/graph/contribution writes, wiki page commits | FENCED (`withWriteLock`) | next fenced call returns `errClaimSuperseded`; the batch stops |
| `UpdateProgress`, `SetError`, `TouchClaim`, `Ack`, `ReleaseClaim` | TOKEN | no-op / mismatch |
| `FirstOrCreate` inside `WithDatasetLock` | rolled back with the refused fn | none (pin it) |
| Dataset compile log (`pipeline_operation_log` + `ingestion_task_log`, `dataset_log.go`) | UNFENCED | progress/terminal log rows keep being written until the batch stops; see residual R2 |
| Deferred version flush (`wiki_page_version_batch.go`) | UNFENCED, inert in this tree (recorders nil in `!ee`) | EE-only; residual R4 |
| Model and embedding calls | no persistent write | spend until the next fence |
| Queued engine jobs after a worker-context cancel (`pool.go:112-121` returns on `ctx` while jobs run on) | FENCED call, but can outlive the lock | only on shutdown during a write; pre-existing, residual R3 |

| Wiki-dirty compile: MAP cache writes during the compile, before the dirty-row fence (`knowledge_compiler_wiring.go:201-206`, `:899-907` → `wiki_map_store.go:118`, `:220`; may create the store) | UNFENCED (review F1) | on qdrant the post-commit compile-store drop removes it and `AdmitCreate` refuses a recreate once the KB row is gone (`crud.go:876-891`; user route `dropDatasetStoresAfterDelete`); other engines: residual R7 |

Conclusion: for the compile worker, revoking the token under the kc row lock is enough for every engine/storage
write. The wiki-dirty worker needs its own revoke (§2.1), and its MAP-cache writes before its fence are covered on
qdrant only by the post-commit drop. The delete need not wait for either worker. What remains unfenced is log rows
(R2), a shutdown-only path (R3) and non-qdrant MAP-cache rows (R7).

Recreators of the kc row after the delete commits:

| Recreator | Closed by |
|---|---|
| fenced worker's `WithDatasetLock` `FirstOrCreate` | rollback (above) |
| wiki-dirty worker's `PublishCompleted`, including one whose write committed before the revoke and publishes after the row commit (review F2) | U1 skip + revoke, U2 dirty-row delete, and the KB-row guard on kc-row creation (§2.1) |
| ingestion completion `PublishCompleted` / `EnsureScheduled` | the delete stops/refuses ingestion first; a late one (RC-773's window) is refused by the KB-row guard (§2.1); R1 shrinks to the engine rows of such a document |
| `BeginRestoreLease`, `RebuildDataset` | EE only; residual R4 |

## 2. Design

One mechanism for both routes: **the delete takes the dataset's compile lease before its first destructive step,
and the row transaction checks it and deletes the scheduling rows.**

### 2.1 Lease primitive (U1, `knowledge_compile/restore_lease.go`)

- An internal `beginDatasetLease(ctx, datasetID, ownerPrefix, ttl)` holds the body of `BeginRestoreLease`.
  `BeginRestoreLease` keeps its signature and calls it with `restore:`. New exported `BeginDeleteLease(ctx,
  datasetID) (token, error)` calls it with `DeleteLeaseOwnerPrefix = "delete:"` and `RestoreLeaseTTL` (30 min).
  `EndRestoreLease` already releases by token whatever the owner; it is reused for the delete
  (renamed to `EndDatasetLease` only if the reviewer finds the name misleading; the enterprise call sites then
  change in the downstream repo — default: keep the name, add a doc line).
- Takeover matrix, decided under the kc row lock:

  | live lease held by | restore asks | delete asks |
  |---|---|---|
  | none / expired | take | take |
  | compile worker | take (fold) | take (fold) |
  | `restore:` | take (unchanged behaviour) | **busy** |
  | `delete:` | **busy** (new) | **busy** |

  Busy is `ErrDatasetLeaseBusy`; `ErrRestoreLeaseBusy` becomes an alias of it so the enterprise caller's
  `errors.Is` keeps working.
- "Expired lease with a stale token" is taken over like none: the new token is what makes the lapsed worker's
  next `withWriteLock` fail (the gap `CancelInflight` leaves open).
- The wiki-dirty claim (`claimWikiDirty`) skips a dataset under a live `restore:` **or** `delete:` lease (one
  predicate, both prefixes).
- New `RevokeWikiDirtyClaims(ctx, datasetID)`: one transaction. A plain read of the dataset's `running`
  document ids through the `dataset_id` index, then `UPDATE ... SET state=pending, claim_owner='',
  claim_expires_at=NULL WHERE document_id IN ? AND state=running` by primary key (review F5: no locking range scan
  over the `state` index). 1205/1213 map to busy. The key locks wait for an in-progress dirty write (that write
  holds the dirty row from its no-op update to commit); afterwards that claim fails its owner check and neither
  writes nor publishes. A claim that commits between the read and the update is caught by the commit-time check
  below. Lossless if the delete later fails: the rows are pending again.
- **Lease renewal (review F3).** The lease is renewed with `TouchRestoreLease` (token-checked, any owner) by a
  keeper goroutine every `RestoreLeaseTTL/3` from the take until the row transaction returns. A false or failed
  touch cancels the delete's context, so the next external step stops, and the commit-time check refuses. A lapse
  then needs the delete's own process to stall past the TTL. The user route's pre-stage gets the same keeper per
  dataset (one goroutine for the set).
- **kc-row creation guard (review F2, closes R1 for the kc row).** `publishEntry` and `EnsureScheduled` create a
  missing kc row only for a dataset whose knowledgebase row exists: the transaction reads the knowledgebase row
  `FOR SHARE` first, then the kc row `FOR UPDATE` (knowledgebase before kc, matching A4 and the delete's own order;
  the delete's X lock on the knowledgebase row makes a racing publish wait and then find it gone). A missing
  knowledgebase row makes the publish a logged no-op. Cost: a publish now waits on writers of the knowledgebase row
  (counter updates); the reviewer is asked to weigh it against a create-path-only variant.

### 2.2 Dataset route (U2, `internal/service/dataset/crud.go` `deleteDataset`)

Order (new steps in bold):
1. stop ingestion (non-fork), read documents, `GuardForkDocuments` (refusals; nothing removed yet);
2. **`BeginDeleteLease(kb.ID)`** → busy maps to a retryable refusal (the existing dataset-busy error shape; reviewer
   to confirm which); **`RevokeWikiDirtyClaims(kb.ID)`**; on any later error before the commit,
   **`EndRestoreLease(token)`** on a detached bounded context (deferred, skipped after a successful commit);
3. purge, object removals, bucket removal, engine data, vision, compile store drop (unchanged);
4. row transaction (unchanged prefix), then, in lock order:
   - **`wiki_document_dirty` by `dataset_id`** (after the document rows, before the knowledgebase row — the
     position the user delete uses relative to its kc rows; reviewer to check against the dirty write's own
     locks);
   - **`file_commit_item` by the commit ids, then `file_commit` by id** — ids read by
     `folder_id = kb.ID` with a plain read (no locking read on the non-unique index, no gap lock);
   - **last: the kc row `FOR UPDATE` by primary key; refuse with `ErrDatasetChanged` when its `claim_token` is
     not this delete's token** (the keeper lost the lease, or an EE rebuild's `CancelInflight` cleared it), **or
     when the dirty-row delete above removed a row in state `running` with a live claim** (a dirty claim after a
     lapse leaves the kc token unchanged, review F3); then delete kc, backlog, inflight by `dataset_id`;
5. post-commit drops (unchanged). No lease release: the row is gone.

### 2.3 User route (U3, `internal/service/user_delete.go`)

- In `preStage`, after `refuseBlockedTasks`, the memory refusal and `guardForkDocuments`, before
  `preStageExternal`: for each deleted dataset in id order, `BeginDeleteLease` then `RevokeWikiDirtyClaims`. Each
  token is registered on `userDeletionData` **as soon as it is taken** (review F6), so a revoke that fails after a
  successful take releases that lease too. On any failure `preStage` releases every registered lease **and the
  fork guard itself**: `DeleteTx` returns before its `forkGuard.Release` defer when `preStage` fails
  (`user_delete.go:181-185`). Busy maps to the existing retryable refusal. `DeleteTx` releases all leases on any
  error before the commit.
- `deleteDatabaseRows`: before the existing kc deletes (still last), lock the kc rows of the leased datasets
  `FOR UPDATE` by primary key in sorted order and refuse when a token differs or a removed dirty row was `running`
  with a live claim. The keeper keeps the lease across `RetryLockConflicts` retries of the row transaction.
- `ownerCompileIDs` is every kc row of the owner tenant (`user_delete.go:1014`), not only rows of datasets already
  gone (review F7). Rows outside `data.datasetIDs` are not leased; the claim race this leaves is pre-existing and
  is a register candidate (R8), not this unit.

### 2.4 Alternatives dismissed

- CancelInflight + WithDatasetLock (the rebuild pairing): re-claim gap; the pause is in-process only.
- Holding the kc row lock through the whole delete: object-store and engine I/O inside a transaction others wait on,
  and it breaks A4.
- Refusing while a worker lease is live: deletes would fail for the length of a batch on a busy dataset, and the
  barrier is still needed for the claim after the check.
- Waiting for the worker to exit: unbounded (model calls), and §1 shows the fence makes it unnecessary.

## 3. State table and pins

kc row state when the delete starts × route. One pin per cell; MySQL cells in the `integration` tier
(`knowledge_compile` and `service` packages), the rest unit tier.

| # | kc state at lease time | expected | dataset route pin | user route pin |
|---|---|---|---|---|
| S1 | no row | lease creates the row; delete removes it; no row after commit | P-D1 | P-U1 |
| S2 | idle / completed, empty queues | taken; rows removed | P-D2 | P-U2 |
| S3 | pending, backlog, no lease | taken; no claim during the delete (TryClaim and Claim return not acquired); rows removed | P-D3 | P-U3 |
| S4 | live worker lease, worker between fences | lease taken; inflight folded; the worker's next `withWriteLock` returns `errClaimSuperseded`; no engine/page-commit write after the take | P-D4 | P-U4 |
| S5 | live worker lease, worker **inside** a fenced write | lease take blocks until the write's transaction ends (MySQL); past the lock-wait timeout it returns busy (1205) and nothing is removed (review F8) | P-D5, P-D5b | P-U5, P-U5b |
| S6 | expired worker lease, token still set | taken; the lapsed worker's next fence fails | P-D6 | P-U6 |
| S7 | failed | taken; state kept; rows removed | P-D7 | P-U7 |
| S8 | live `restore:` lease | delete refuses busy, nothing removed | P-D8 | P-U8 |
| S9 | live `delete:` lease (concurrent delete) | second delete refuses busy | P-D9 | P-U9 |
| S10 | lease lost before commit (token changed) | the keeper cancels the delete's context; the row transaction refuses `ErrDatasetChanged`; rows kept; repeatable | P-D10 | P-U10 |
| S10b | keeper touch fails mid-delete (lease lapsed) | context cancelled; no further external step; refuse | P-D10b | P-U10b |
| S10c | lapse followed by a wiki-dirty claim (kc token unchanged) | commit-time running-dirty check refuses | P-D10c | P-U10c |
| S11a | delete fails after the lease, row not failed | lease released; a worker can claim again | P-D11a | P-U11a (k of N released) |
| S11b | delete fails after the lease, row failed | lease released; row stays failed, not claimable | P-D11b | P-U11b |
| S11c | revoke fails after a successful take | that lease released too; fork guard released (user route) | P-D11c | P-U11c |

Wiki-dirty cells:

| # | dirty row state | expected | pin |
|---|---|---|---|
| W1 | pending, dataset under a `delete:` lease | `claimWikiDirty` skips it | P-W1 |
| W2 | running claim at revoke | revoke resets it; the in-flight write finds the owner changed: no engine write, no publish | P-W2 |
| W3 | dirty rows of a deleted dataset (dataset route) | deleted in the row transaction | P-W3 |
| W4 | dirty write committed before the revoke, publish after the row commit | publish finds no knowledgebase row: no kc row recreated (F2) | P-W4 |
| W5 | dirty compile resumes after revoke and the first store drop, writes MAP cache | no compile collection after the commit (qdrant; F1) | P-W5 |
| W6 | revoke racing a member delete of the same dirty row | 1213 → busy, no hang (F5) | P-W6 |

Guard and lock cells: kc-row creation refused without a knowledgebase row, for `publishEntry` (P-G1) and
`EnsureScheduled` (P-G2); publish racing the delete's knowledgebase delete waits and then skips (P-G3, MySQL);
`file_commit_item` delete with a fenced worker after a lease loss ends in refusal, not a 50 s wait (P-G4, F4).

Lease matrix cells (U1, unit + one MySQL): restore-over-delete busy (P-L1), restore-over-restore unchanged (P-L2),
`ErrRestoreLeaseBusy` alias `errors.Is` (P-L3), withWriteLock on a missing row leaves no row (P-L4).

RC-792 rows: `file_commit` / `file_commit_item` of the dataset removed (P-D12), with a page commit inserted
before the delete.

Every pin gets one mutant (remove the step it guards) that must turn it red.

## 4. Units

| Unit | Job | Input | Output | Depends on | Failure state |
|---|---|---|---|---|---|
| U0 | writer + recreator enumeration | this plan §1 | reviewed table | — | a reviewer finds an unfenced engine/storage write → design adds a fence there before U1 |
| U1 | lease primitive, keeper, dirty skip + revoke, kc-row creation guard | §2.1 | API + P-L*, P-W1, P-W2, P-W4, P-W6, P-G1-G3 | U0 reviewed | a pin cannot be made red by its mutant → stop, report |
| U2 | dataset route | U1 API, §2.2 | `crud.go` change + P-D*, P-W3 | U1 | integration pins red → back to U2 alone |
| U3 | user route | U1 API, §2.3 | `user_delete.go` change + P-U* | U1 (parallel with U2: disjoint files) | same |
| U4 | register + ledger | merged U1-U3 | RC-787/777/792 → DONE lab-side with evidence; residuals registered | U2, U3 | — |

Verification per unit: `bash build.sh --test ./internal/ingestion/knowledge_compile/...`,
`./internal/service/dataset/...`, `./internal/service/...`; then `--test-integration` for the MySQL pins;
`bash build.sh --go`, the binary's help for `--api` and `--admin`, and the `ld.lld` check. A lab deploy plus one
dataset delete on a throwaway dataset with a live compile claim is the runtime check; it is listed, not
authorized by this plan.

Implementer: Sonnet, in `/home/jo/rf/ragflow_go-rc787` (no `isolation: worktree`), `codegraph init` first.

## 5. Residuals (not fixed here; register candidates)

- R1: a document inserted after the delete's read (RC-773's window) can still write engine rows; its kc-row
  recreate is closed by the creation guard.
- R7: wiki-dirty MAP-cache rows written before the dirty fence on a non-qdrant engine (no `AdmitCreate`
  equivalent, `engine/compile_store.go:19-27`). Lab runs qdrant.
- R8: the user delete deletes every kc row of the owner tenant (`user_delete.go:1014`) without leasing those
  outside `data.datasetIDs`; a claim on one of them is not fenced. Pre-existing, register candidate.
- R2: dataset compile-log rows are unfenced, and the dataset delete never removes `pipeline_operation_log` rows by
  `kb_id` (the user delete does, `user_delete.go:1240`): orphan log rows on every dataset delete with compile
  history. RC-792 twin.
- R3: `runCompilerJobs` returns on worker-context cancel while queued engine jobs run on after the lock is
  released (`pool.go:112-121`); a shutdown during a fenced write can land after a concurrent delete's drop.
  Pre-existing; affects the EE rebuild fence too.
- R4: EE-only paths (restore lease callers, `RebuildDataset`, version recorders) are not in this tree; the matrix
  in §2.1 changes restore-over-delete to busy, which the enterprise repo must accept.
- R5: the page-edit handler (`dataset_artifact.go:300`) can record a commit for a dataset being deleted; not on the
  compile path.
- R6: `user_delete.go:326` calls `PublishDeleted(..., nil, nil)`, which `event.go:132` drops: the user delete's
  document-deletion events are never enqueued. Check against the register.
