# U3 merged-diff review, unit S3 (ingestion, agent, agentic_rag, engine, parser, utility) — sol r1

Reviewer: codex gpt-6.2-sol (profile: default; Codex app binary 0.175.0, `-s read-only`, exit 0, 440,580 tokens)
plus a separate lead pass; every Codex finding re-checked at T3.
Scope: `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/review/s3_ingest_agent_engine.diff` (63 paths), T3 `3e38ece76`,
worktree `/home/jo/rf/ragflow_go-wp17`. Seam `internal/forkquery`, `internal/forksettings` skipped (lead-checked).

## Impact checked

Tool: CodeGraph CLI (`codegraph callers`) on the main checkout `/home/jo/rf/ragflow_go` (pre-merge). Every symbol
was re-read at T3 in the worktree. Symbols that upstream added are not in the index; for those I used `git grep` at
T3 (a gap, recorded). The lead pass truncated several caller lists to their first lines. The callers below are the
ones actually read, not full enumerations. Codex ran its own CodeGraph pass over the same symbol set and the changed
test helpers (Codex report, "Impact checked").

- `Ingestor.handleAndExecute`: CodeGraph reports 34 callers; the lead saw only a few test callers in the truncated
  list. Codex traced `workerLoop -> handleAndExecute`. T3 `ingestion_service.go:590-781`: the fork lease is taken
  before `TransitionTaskToRunning` for every status; the RUNNING branch derives the attempt from `leaseCtx`
  (`:741`); `default` now returns (`:760`).
- `Ingestor.leaseForkRun`: callers are `handleAndExecute` plus two tests, and at T3 also `finalizeStoppingTask`.
  T3 `fork_document.go:330-345`.
- STOPPING finalizers (`git grep` at T3): `finalizeStoppingTask` is reached from the startup pass
  (`ingestion_service.go:333 -> :1774`) and the fork sweep (`fork_document.go:413`). The STOPPING case of
  `TransitionTaskToRunning` (`service/ingestion_task_service.go:421-426`) is reached only from `handleAndExecute`,
  after the lease. `markStopped` (`:1018`) runs inside `runTask`. The dataset-delete timeout writes STOPPED directly
  (`service/dataset/crud.go:1332-1334`; see C2).
- `completeTask` / `completeOrSettle` / `settleToTerminal`: callers are `runTask` plus two tests. T3 `:1201-1281`.
- `runForkDocument`: its caller is `defaultRunDocumentTask`. `apply` returns an error (C17). The error branch of
  `runTask` clears the compile event, the enrichment and the vision stamp (`:1064-1067`).
- `mergeDocMetadata` (caller `docStateUpdater.apply`), `applyBuiltInMetadata`, `utility.UpdateMetadataTo`: the
  non-test callers at T3 are `forkrun/metadata.go:155,162,204`, `doc_state.go:334,393` and
  `task/indexdoc/process.go:209`. The same callers exist at HEAD; the tag has no caller of its own.
- `docStateUpdater.removeDroppedChunks` (upstream-new; caller `apply`): the lab fork-profile refusal is at
  `doc_state.go:138-148`.
- `engine.UpdateMetadata` (21 definitions): the non-test callers at T3 are
  `service/document/document_metadata.go:76,639` (full-map writers), `fork_qdrant_router.go:300` and
  `qdrant/docengine.go:984`. ES, Infinity, SereneDB and Qdrant all replace the stored map, which matches those callers.
- `InitDocEngine` / `newDocEngine`: the qdrant case is re-seated in `backends_default.go` (`//go:build !desktop`).
  Upstream designed the desktop build as Infinity-only.
- `GrepAdapter.fetchScoped` (`ListDocumentChunkIndex`, `FetchChunksByID`, `ListByDocIDs`), `structureNodeLoader`
  (caller `readStructureDocCore`), `IndexNamesFor`: the per-dataset tenant comes from `WithDatasetTenants`
  (`agentic_rag/agent.go:695`) or, failing that, a DB lookup.
- `NewAgenticSearchTool` (9 callers): the weight is now the keyword share. Hybrid 0.7, vector 0.0 and bm25 1.0 equal
  the lab's `1 - vectorWeight` in all three modes. `searchFork` still maps the weight to `VectorWeight = 1 - k`
  (`retrieval_nlp.go:424-433`).
- `engineWriter.WriteMerged` / `loadWikiPageContent` / `recordWikiPageCommits`: the restored functions are
  byte-identical to HEAD (diffed). They are wired in `consumer.go` and `service.go` as at HEAD (ruled L108 D1).
- `retrievalTenantID` (HEAD caller `retrieval.go:231`) is replaced by upstream `canvasTenantID` (ruled
  res_G3.md:94). The non-test canvas-state seeders carry a tenant: `service/agent.go:2511` and
  `handler/agent_component.go:247` (`SeedIdentity`).

## Findings

Codex findings, re-checked at T3:

**C1** | S3 | Low (Codex: Medium) | MERGE-INTRODUCED | The DONE-gate refusal path `failVisionGenerationChanged`
writes FAILED and the terminal run log but never calls upstream's `markProgressTerminal`. The progress snapshot that
the RUNNING branch opened (`beginProgressAttempt`, status RUNNING) therefore stays non-terminal for its 24 h TTL
while the run row says FAIL. | EVIDENCE: T3 `internal/ingestion/service/ingestion_service.go:1137-1151` has no
`markProgressTerminal`, while every other terminal branch of `runTask` calls it (`:1082`, `:1092`, `:1100`, `:1119`).
The window opens for every RUNNING claim, fork tasks included (`:741-755`). `newSnapshot` sets `StatusRunning` and
only `MarkTerminal` freezes it (`internal/service/ingestprogress/progress.go:177-258`). The API returns
`Phase = snap.Status` beside `Status = run.OperationStatus` (`internal/service/dataset/progress.go:86-113`). HEAD
`72032afa8` `ingestion_service.go:1015` had no snapshot (an upstream feature), and the tag has no such path.
Scenario: a fork parse whose dataset's vision settings change mid-run ends FAILED, and the progress API reports
status FAIL with phase RUNNING until the key expires. The task state is correct, so the effect is display-only;
hence Low. | SCOPE: add `e.markProgressTerminal(ctx, task, string(entity.TaskStatusFail))` inside `if ok` of
`failVisionGenerationChanged`, plus a pin beside `fork_done_gate_test.go:279`. | VERIFIED (lead found it
independently)

**C2** | S3 | Low (Codex: Medium) | MERGE-INTRODUCED | On the stamped (fork) path, `completeOrSettle` maps the DONE
gate's nil to `TaskStatusDone`. The gate also returns nil, with no write, for a task that is already STOPPED or
FAILED. In that case `runTask` records the run log and the progress snapshot as DONE, and upstream's fix for
non-stamped runs ("the persisted status, not an unconditional DONE") never reaches fork runs. | EVIDENCE: T3
`internal/service/ingestion_task_service.go:776-778` returns nil for COMPLETED, STOPPED and FAILED (pinned by
`internal/service/ingestion_task_gate_test.go:180-193`). T3 `ingestion_service.go:1222-1224` returns
`TaskStatusDone` on nil, and `:1118-1119` passes it to the run log and the snapshot. The non-stamped path settles
terminal states through `settleToTerminal` (`:1239-1241`, `:1257-1281`). Tag `43ee1ef65` `ingestion_service.go:1008-1017`
introduced `settled`. Reach: a RUNNING fork task becomes STOPPED or FAILED outside its lease. One writer is the
dataset-delete timeout, which sets RUNNING/STOPPING tasks to STOPPED directly (`internal/service/dataset/crud.go:1332-1334`).
The run log was already DONE at HEAD (`72032afa8:...:997`); the new parts are the snapshot and the missed upstream fix.
The race is rare, hence Low. | SCOPE: in `completeOrSettle`'s stamped branch, return the persisted status for a
terminal row: have the gate report it, or call `settleToTerminal` after a nil from a non-RUNNING row. Keep the
gate's lock order and the permanent-error cases. | VERIFIED (code path); the reachability count is SUSPECTED

**C3** | S3 | Low | PRE-EXISTING | A task stopped just before a successful pipeline returns settles to STOPPED but
records the terminal message "Task completed.". | EVIDENCE: T3 `ingestion_service.go:1118` uses a fixed message
with `settled` (`:1268-1272` can yield CANCEL). The same text is at HEAD `72032afa8:...:997` and in the tag
`43ee1ef65:...:1016`. | SCOPE: terminal-message selection in `runTask`. This is not a merge defect and goes to the
production bug register as UPSTREAM-OWN/PRE-EXISTING. | VERIFIED

**C4** | S3 | Low (Codex: Medium) | PRE-EXISTING | The scoped deep read pages with `Offset` under a sort that has no
unique tiebreaker (`doc_id, page_num_int, chunk_order_int`). Past `MAX_RESULT_WINDOW`, the ES engine switches to
`search_after` on the last hit's sort tuple, so rows tied with that tuple can be skipped and the loop then fails
with a short-read error. | EVIDENCE: T3 `internal/agentic_rag/grep_service.go:190-214` and `helper.go:178`. ES
uses `search_after` past the window (`internal/engine/elasticsearch/chunk.go:1272-1281`) and advances on the last
hit's sort values (`:1658-1665`). HEAD paged the same way (`72032afa8:internal/agentic_rag/grep_service.go:296`).
The ruling for one metadata-filter path (ledger rows 2516-2519) is followed. Reach: only a document with more than
10,000 chunks that also has tied order tuples. | SCOPE: add a unique tiebreaker (`id`) to the deep-read sort, or
page with a unique cursor. The fix goes to the bug register, not this merge. | VERIFIED (code); the tie behaviour
is ES-documented semantics and was not exercised

Lead pass, no further findings. Checked and clean:

- `UpdateMetadataTo` keeps the lab's L7 semantics. No tag-only caller exists (above). `dedupeStrings` now uses
  `common.Deduplicate`, which is equivalent (order kept, `[]string{}` for nil input).
- `mergeDocMetadata`: the lab lock and L7 merge are kept, and upstream `managedKeys` removal is applied first. The
  upstream replace-semantics test drop is ruled (res_G2a.md:98).
- `removeDroppedChunks` fork refusal: all three cells are pinned (profile, no profile, unreadable profile).
- Engine `UpdateMetadata` replace semantics are consistent across engines and callers. The SereneDB encode error is
  now checked.
- `grep_service` regexp-pushdown drop and `toChunks` drop are ruled (res_G3.md:95-96). The replacement tests
  (`deep_read_fallback_test.go`) pin metadata-only reads.
- `searchFork` can now receive datasets from two tenants, because the HEAD rejection at `retrieval_nlp.go:206` is
  gone (ruled res_G3.md:95). The fork route forwards `DatasetIDs` and the user; tenant scoping is the route's job.
  This sits in the lead-checked seam and was not reviewed further.
- The enrichment digest input change is comment-only: of the six inputs, only `forkindex/enrichment.go:18`
  changed, so keeping rules version 5 is consistent with L108 E-d.
- `VectorColumnName(n)` equals the former `fmt.Sprintf("q_%d_vec", n)` (`common/vector_column.go:29-31`).
- html4excel follows D3b. `StartAdminHeartbeat` follows D7. The wiki page commits follow D1 and are byte-identical
  to HEAD.
- `fork_done_gate_test.go` `inTheGate` narrows the locking-read count to the gate's own query, so the gate
  assertions are not weakened. `TestLostForkLeaseLeavesTheTaskForRedelivery` is strengthened to four cells.
- Cosmetic, not a finding: `handleAndExecute` repeats the "Claim the task before applying document/log side
  effects" paragraph (`ingestion_service.go:720-733`).

## Tree check

Run after the review:

- `git -C /home/jo/rf/ragflow_go-wp17 diff --quiet` returned rc 0.
- `git -C /home/jo/rf/ragflow_go-wp17 write-tree` returned `3e38ece769197c678821e66a28105d976cd41188`.

## Verdict

**ACCEPT-WITH-FIXES**. There are two Low MERGE-INTRODUCED fixes (C1, C2), both local to
`internal/ingestion/service/ingestion_service.go`, and two Low PRE-EXISTING items for the bug register (C3, C4).
There are no Critical, High or Medium findings after re-check.
