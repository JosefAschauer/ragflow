# RC-650 X5 diff review r1

Reviewer: codex gpt-6-astra (profile: default); F4 added by the Claude reviewer on verification
Scope: /home/jo/rf/ragflow_go-rc650x5 3c53e14a40..a308b0a8f8 (A 343196d25f, B a308b0a8f8)

## Interim (superseded by Final below)

- Impact (codegraph CLI in the worktree, after `codegraph sync`; before the sync the 8 new symbols were "not found"):
  openForkCompileSlot <- handleAndExecute:740, P59; discardForkCompileDetached <- runTask:1084/1095/1105/1136,
  failVisionGenerationChanged:1162, settleMessage:1357, runForkDocument:312, P59; deleteForkCompileStale <- runTask:1132, P59;
  CompileForkDocument <- forkCompileDocument var (fork_document.go:345) <- runForkDocument:305; tests;
  forkCompileVectorSize <- CompileForkDocument:101; loadCompiledState <- CompileForkDocument:109, loadDocumentCompiledState:888;
  staleCompiledIDs <- CompileForkDocument:200, reconcileDocumentCompiledProducts:973; overlayTemplateConfig <- Invoke:177;
  runForkDocument <- defaultRunDocumentTask:1531; claimTask <- handleAndExecute:727; releaseTask <- executeTaskWithHeartbeat:970.
- Candidate F-A (verified, became F4): a panic after `completeTask` settled DONE (runTask 1125-1140) reaches settleMessage's
  recover, whose discard (1357) deletes the DONE attempt's NewIDs (the record is never reset on success).
- Q-X5-6 candidate: version-cache rows are content-addressed (wiki_map_cache.go:72-80 key = hash(tenant, kb, doc,
  chunk id, content hash, template fp, LLM fp)), insert-only (wiki_map_store.go:240-252), hidden (available_int 0),
  doc_id outside the snapshot. Harmless.

## Final (Codex gpt-6-astra, profile default, exit 0; every finding re-read by the lead-side reviewer)

Reviewer: codex gpt-6-astra (profile: default), plus one finding added by the Claude reviewer on verification (F4).
Codex side effect: an untracked `.serena/` (project.yml, cache, memories) appeared in the worktree at 18:18:11Z
during the run; nothing tracked changed (`git status --short`: `?? .codegraph/`, `?? .serena/`).

### Impact checked
CodeGraph CLI in the worktree (`codegraph sync` first: the 8 new symbols were "not found" on the stale index).
Callers: see the interim section; Codex's `node`/`callers` pass agrees (adds P512 for overlayTemplateConfig,
claim/reclaim tests for claimTask/releaseTask). No Serena (per brief). No grep fallback.

### Findings

F1 UNIT: B / P59 lease-fence wiring. VERDICT: MAJOR (pin gap, no production defect).
REASON: the brief's P59 D7 cell "renew false = lease lost" through handleAndExecute is absent; no X5 handler cell
uses a failing renewal (fixture always `renew: true`), the shutdown cell cancels the root (which also cancels
leaseCtx), and the lost-lease fence cell calls openForkCompileSlot directly. A mutant passing taskRootCtx instead
of leaseCtx into openForkCompileSlot (ingestion_service.go:740) survives the X5 pins.
EVIDENCE: fork_redelivery_test.go:233; service/rc650_x5_test.go:294-300, 434-440; implementer brief P59 row.
SCOPE: service/rc650_x5_test.go only (a handler cell with `renew: false` after the record fill, plus its mutant).

F2 UNIT: B / cleanup context and paging pins. VERDICT: MAJOR (pin gap).
REASON: both recording deleters drop the ctx argument and no pin exercises DeleteForkCompileIDs, so
`WithoutCancel(ctx)` -> `ctx` in discard/stale delete (fork_document.go:409, 431; user-stop discard runs on the
cancelled per-task ctx) and a one-page DeleteForkCompileIDs (fork_compile_run.go:222-231) both survive.
EVIDENCE: service/rc650_x5_test.go:93, 394; no reference to DeleteForkCompileIDs in any X5 test; x5_gate.sh mutant list.
SCOPE: service/rc650_x5_test.go (assert the deleter ctx is live with a deadline on the user-stop cell);
task/rc650_x5_test.go (DeleteForkCompileIDs over >1000 ids on a recording engine: pages, scope, error stop).

F3 UNIT: B / P53, P54 structure cells. VERDICT: MINOR.
REASON: the brief requires a structure template; both pins bind `tree`, so structure (canonical `graph`) output
handling, visibility and variant naming are not pinned.
EVIDENCE: task/rc650_x5_test.go:531, rc650_x5_qdrant_integration_test.go:196; brief P53/P54 rows.
SCOPE: those two tests (add a structure cell; keep tree if wanted).

F4 UNIT: B / record lifetime after DONE (added by the Claude reviewer; Codex did not raise it). VERDICT: MAJOR.
REASON: the record's NewIDs are never cleared after a successful compile, so a panic anywhere after completeTask
settled DONE (recordTerminalPipelineLog, markProgressTerminal, deleteForkCompileStale, publishPendingCompileEvent,
publishPendingEnrichment, ingestion_service.go:1127-1138) reaches settleMessage's recover, whose discard
(ingestion_service.go:1357) passes the fence (lease live) and deletes the DONE document's new compiled rows; markFailed
is a no-op on COMPLETED (ingestion_task_service.go:842), the compile event is cleared, and the stale rows may already
be gone, so a DONE document silently loses compile products its row still names.
EVIDENCE: fork_document.go:398-414 (reset only inside the discard), fork_compile_run.go:170,191 (NewIDs kept on
success), ingestion_service.go:1114-1138, 1352-1360. Not a named residual in the cell table (D12 covers a panic
inside C2 only).
SCOPE: fork_document.go / ingestion_service.go DONE branch: clear the slot record's NewIDs once DONE is settled
(e.g. at the top of the DONE branch, before deleteForkCompileStale), plus a P59 cell "panic after DONE -> no delete"
and its mutant.

### Questions
Q-X5-1 PASS: claimTask (1500-1509) serializes runTask; both duplicate branches (671, 731) return before the slot
create (740); every lookup runs inside settleMessage before releaseTask (970); L1 close is identity-checked (378-384).
Q-X5-2 PASS: fence = slot nil / empty ids / leaseCtx.Err(); leaseCtx ends only by root cancel or failed renewal
before the close (forkrun hold); user stop cancels perTaskCtx only. Missing slot -> no delete and no compile.
Q-X5-3 PASS under corrected K4: non-snapshot compiled ids recorded before InsertChunks (167-173), absent MAP keys
before each put (190-192); rewritten snapshot ids are excluded from both NewIDs and StaleIDs (staleCompiledIDs).
Q-X5-4 PASS, with F4: order DONE -> stale delete -> publish (1129-1133); StaleIDs set last (200); a delete failure
leaves stale rows only (named residual e).
Q-X5-5 PASS: one F1 discard (fork_document.go:312); record reset before the delete; fail() checks ctx.Err() and
LeaseLost before CompileErr (fork_compile_run.go:71-81). F4 is the exception to "no wrong delete".
Q-X5-6 PASS: cache keys hash tenant/kb/doc/chunk id/content hash/template fp/LLM fp (wiki_map_cache.go:72-80),
insert-only (wiki_map_store.go:240-252), hidden, doc_id `wiki_map_cache:<doc>` outside the snapshot and the
consumer's product reads; reuse by a later attempt is valid by construction.
Implementer notes: ctx on deleteForkCompileStale is harmless (WithoutCancel + 5 s); tree for structure = F3;
no build-error RED is a historical gap the mutants do not retroactively close.

### Verdict: ACCEPT-WITH-EDITS (F4 code fix + pin; F1-F3 pin additions)

### Verification addendum (after the advisor pass)
- Q-X5-3 premise checked: every compiled row of the fork compile is document-scoped. Ids: wiki
  `StableRowID(tenant, docID, wiki, page|section, ...)` (wiki/page.go:174,207); structure `StableRowID(content,
  cfg.DocID[, templateID])` (structure/compile.go:285-287,321); tree graph `StableRowID(payload, docID)`
  (tree/graph.go:249); raptor `StableRowID(tenant, docID, tree, ...)` (tree/raptor.go:313); mindmap
  (mindmap/mindmap.go:188,226). `doc_id` = the product's DocID = the input doc_id (component.go:454-459). The wiki
  merge is an in-memory store per Invoke (wiki/wiki.go:313-318). So "not in the snapshot" cannot name another
  document's or another generation's row; Q-X5-3/Q-X5-5 PASS stand.
- Re-read: holdSplit (forkrun/vg_lease.go:148-188: leaseCtx = WithCancelCause(parent), cancelled by errLeaseLost or by
  release), retrieval.go:866 (search defaults available_int=1), reader.go:193 (doc products by the real doc_id),
  reader.go:454 (cross-doc lookup requires wiki_page). Codex's line numbers are off by 1-6 in places; substance holds.
- F3: structure is constructible (structure/compile.go:313-320, VariantStructure; CanonicalCompilationKind maps it to
  graph, engine/types/compilation.go:12-13). F3 stays VERIFIED.
- Not executed: F1/F2 surviving mutants and the F4 trigger are static inferences (no gate, no go test). F4 has no
  identified concrete panic source after DONE; its mechanism is read, and it is a regression introduced by commit B
  (the discard at ingestion_service.go:1357 is new).
