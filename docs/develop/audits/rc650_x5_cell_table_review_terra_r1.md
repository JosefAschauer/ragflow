# RC-650 X5 cell table review, round 1 (2026-12-13)

Document: `docs/develop/audits/rc650_x5_cell_table.md` at `6139408cee`.
Reviewer: codex gpt-6.1-terra, reasoning high (profile: default, codex 0.177.4, `-s read-only`), model as named by the
lead's brief. Every finding below was re-checked by the reviewing agent against the code; F-1 was found by the
reviewing agent (Codex missed it). Raw Codex log: scratchpad only (not retained).

## Impact checked

CodeGraph initialized; Serena not activated (`.serena/project.yml` md5 unchanged, 26876eb1...).

| Symbol | Command | Callers / writers / readers |
|---|---|---|
| `loadDocumentCompiledState` | `codegraph callers` (agent + Codex), `codegraph impact` (Codex) | `PipelineExecutor.processOutput` `pipeline_executor.go:483` <- `Execute` |
| `reconcileDocumentCompiledProducts` | same | `processOutput` `:504` <- `Execute`; deletes stale ids, appends tombstones |
| `overlayTemplateConfig` | same | `KnowledgeCompilerComponent.Invoke` `component.go:177`, test `component_test.go:1402` |
| `runForkDocument` | same | `defaultRunDocumentTask` `ingestion_service.go:1531` -> `runTask` |
| `clearPendingCompileEvent` | same | `runTask` `:1062`, `:1109`, `:1120`; `failVisionGenerationChanged` `:1139`; `settleMessage` `:1337` |
| `resetDocumentTasks` / `deletePreparedDocumentTask` | `codegraph callers` (agent) | `clearParseResults` `document_parse.go:497`, `resetForkDocument` `fork_document_update.go:495`; `cleanupDocumentTask` `:93` (all clear paths) |
| `CreateAndEnqueue` | `codegraph callers` | tests only in production code; wrapper of `createAndEnqueueWithKBCache` |
| `createAndEnqueueWithKBCache` | `codegraph callers` | `CreateAndEnqueue`, `CreateForDocuments` (<- `IngestDocuments` <- `StartParseDocuments`) |
| `leaseForkRun` | `codegraph callers` + Read | handler `ingestion_service.go:667` (task delivery), `finalizeStoppingTask` `:1804` |
| `IngestionTaskService.Remove` / `RemoveMany` | `codegraph callers` + grep | `RemoveMany` <- `DocumentService.RemoveIngestionTasks` <- `router.go:455` DELETE `/datasets/ingestion/tasks`, admin CLI |
| `loadForkSourceChunks`, `compileDirtyWikiDocument`, `replaceLockedDirtyWikiProducts`, `PublishCompleted`, `markFailed` | `codegraph callers` (Codex) | loader: tests only at HEAD; dirty path via `init`; `PublishCompleted` from dirty replace and `publishPendingCompileEvent` |

NOT READ: a full scheduler/restore audit beyond the enqueue callers above; X3/X6 design pages.

## Findings

### F-1 (Q1) High — DEFECT, VERIFIED
- UNIT: Facts "Every start of a COMPLETED document passes the clear"; K4 (its rejection of an attempt-scoped discard); residual (c) "Today none exists".
- REASON: a user can delete a COMPLETED task row; the document keeps its published output but has no task, and every start gate keys on the task row, so a start without the clear is admitted and the next discard's step-4 snapshot holds published compile rows.
- EVIDENCE: `router.go:455` -> `document_ingest.go:78-80` -> `ingestion_task_service.go:396` `Remove` -> `dao/ingestion_task.go:140-160` (COMPLETED is deletable; side effect only `MarkVisualGraphDue`). Then: ingest route skips only `task != nil && task.Status == COMPLETED` (`document_ingest.go:193`); `StartParseDocuments` clears only under `RerunWithDelete` (`document_parse.go:178-182`); `createAndEnqueueWithKBCache` with no row creates a new task (`ingestion_task_service.go:1135`). The parse route (`CreateForDocuments`) is the same with an absent row.
- PRIOR: Neon r2 already named this path (`rc650_design_review_neon_r2.md:59`, "after `DELETE /ingestion/tasks`"); the 13w Facts bullet drops it.
- NOT READ: whether X3's admission (not merged) would refuse such a start; the X7 page's clear list for task removal.
- SCOPE: Facts bullet, K4 ruling and residual (c). A fix chooses one of: X7 clears compile rows when a COMPLETED task row is removed; the start gate keys on the document's run state; or the discard is attempt-scoped after all (K4's rejection rests on this premise).

### F-2 (Q3) Medium — DEFECT, VERIFIED
- UNIT: C4 fence; D7.
- REASON: `LeaseLost(ctx, nil)` reads `context.Cause(ctx)`; runTask's ctx is the per-task child `context.WithCancel(taskCtx.Ctx)` (`ingestion_service.go:975-976`). After a user stop (A1c) or a pre-start cancel, the child's cause is fixed to `context.Canceled`; a later lease loss on the parent lease ctx is not visible through the child, so C4 passes its fence and deletes after ownership may be lost. The check is also check-then-act: a loss during the 5 s detached delete is not fenced.
- EVIDENCE: `ingestion_service.go:975-976`, `:996`; `forkrun/lease.go:60-61`; table `:104`.
- Wiring read: `runCtx = WithAttempt(leaseCtx, …)` (`:736`) -> `taskCtx.Ctx` (`:754-776`) -> `perTaskCtx` child (`:975-976`) -> `runTask`'s ctx and `settleMessage`'s `taskCtx.Ctx`. A lease loss with no prior user cancel propagates `errLeaseLost` as the child's cause, so the fence works in that order only.
- NEW: the design page's fence (`rc650_fix_design_20261213.md:393-397`) assumes the cause is visible; masking is not discussed. Today the same masking at A1a only costs a status write; X5 turns it into a delete.
- SCOPE: C4 must test the lease ctx itself (the parent `leaseCtx` from `:667`, or a held-lease handle), not the cancelled child; D7 gains a cell "user stop, then lease lost, then discard -> no delete".

### F-3 (Q4/Q6) Medium — DEFECT (contradiction VERIFIED; overlap harm SUSPECTED)
- UNIT: F2 vs F4; C2 step 6.
- REASON: F2 says a propagated (cancelled or lease-lost) failure does no discard inside C2; F4 orders an unconditional detached delete of the attempt's ids on any `InsertChunks` error, before the failure rule. An insert that fails because the lease was lost issues an unfenced delete; if compiled ids are deterministic per document, a replacement delivery's rows with the same ids are deleted (id determinism NOT READ).
- EVIDENCE: table `:102` (step 6), `:113-116`.
- SCOPE: F4 states its order relative to F2 (compensate only when the lease is held, else propagate); a pin "lease lost during insert -> no delete".

### F-4 (Q6) Medium — DEFECT, VERIFIED
- UNIT: Pins P5.11.
- REASON: "a discard function must also contain a `discardForkCompileDetached(` call" is a per-function presence check; `runTask` needs four calls (A1c, A1d, A1e, A3) but one call anywhere satisfies it, so removing e.g. the A1d call passes. The claim "a removed call fails the pin" is false for `runTask`.
- EVIDENCE: table `:136-138`; `ingestion_service.go:1061-1120` (A1 sub-branches and A3 in one function).
- SCOPE: P5.11 counts calls per function (runTask = 4, failVisionGenerationChanged = 1, settleMessage = 1) or keys per branch; D1-D6 behavioural pins each get a per-site mutant.

### F-5 (Q1) Low — GAP, named residual (design #11, Neon r2 item 2); reach SUSPECTED
- UNIT: K4 merge order "X3 merges after X5 and X7"; residual (d).
- REASON: residual (d) leaves the dirty-worker fence to X6, but the merge order lets X3 enable fork compiles without X6. If the dirty worker can compile a fork document once X3 admits it, it writes and publishes rows (`knowledge_compiler_wiring.go:428`, `:543`) that a later discard snapshot deletes without a `doc_deleted`.
- EVIDENCE: table `:82`, `:146`; `knowledge_compiler_wiring.go:428`, `:543`.
- SCOPE: K4's merge-order sentence either adds X6 before X3 or cites the guard that keeps the dirty worker off fork documents until X6.

### F-6 (Q3) Low — GAP, VERIFIED
- UNIT: C5 (A3); D-cells.
- REASON: C5 says every call is "before its terminal status write"; at A3 the terminal status was already persisted or observed by `completeTask`. Elsewhere (A1c-A1e, A4, A5) a failed status write after the discard returns false and the message is redelivered; the redelivered run recompiles (steps 4/7), which is safe but unpinned.
- EVIDENCE: `ingestion_service.go:1102-1120`, `:1203-1243`; table `:105`.
- SCOPE: C5 wording for A3; one pin "discard, status write fails, redelivery recompiles and publishes".

### F-7 (Q4) Low — GAP, VERIFIED
- UNIT: F2 / runTask branch routing.
- REASON: with `errors.Join(ctx.Err(), err)`, all current cases route as intended (lease -> A1a via cause or err; shutdown -> A1b; user cancel -> A1c). `runTask` tests `context.Canceled` before `DeadlineExceeded`, so a deadline-cancelled run ctx joined with an inner Canceled would take the stop branch; no task-wide deadline exists today, so this is a contract note. No path found where an already-cancelled ctx reaches F1 and settles DONE; a cancel arriving after F2's check makes F1 swallow and then `completeTask` fails on the cancelled ctx (A2, redelivery), while F1's own discard runs without a lease check (F1 assumes "the lease held").
- EVIDENCE: `ingestion_service.go:1061-1099`, `:1203-1210`; table `:113-115`.
- SCOPE: F1 cell states the lease check for its own discard (same fence as C4).

### F-8 (Q5) Low — DEFECT, VERIFIED
- UNIT: C7.
- REASON: the pin records syntactic sites only and enforces a class only for `engine.CompileStore` (`view-injection`) and the reverse; it never asks for any other class. C4 "same as C3" is wrong in count: C3 has `engine.Get` x2 + `engine.CompileStore` x1, C4 has `engine.Get` x1 + `engine.CompileStore` x1. C2's `Search`/`DeleteChunks` rows exist only if C2 calls the verbs itself; if it calls the C1 free helpers, the sites live in the helpers (rows 86/87 re-keyed to the free functions, ROW-WITHOUT-SITE for the old keys).
- No key shift: keys are per function and form; existing rows in scope are `fork_document.go::newForkRunner::engine.Get::1` and `ingestion_service.go::Ingestor.newKnowledgeCompileConsumer::engine.CompileStore::1` (TSV rows 73, 74), in functions X5 does not touch.
- EVIDENCE: `engine/compile_sites_test.go:23-31`, `:40-43`, `:79-98`, `:316-330`; `engine/testdata/compile_sites.tsv` rows 86-87; table `:107`.
- SCOPE: C7 text: classes are the lead's ruling (not the pin's), C4 row count, C2 rows conditional on where the verb calls sit.

### Q3 per-site answer (VERIFIED for context; A3 reachability INFERRED)

| Site | Context passed | Lease-derived | Fence holds |
|---|---|---|---|
| A1c user cancel | runTask `ctx` (perTaskCtx) | yes | NO when the user cancel precedes the lease loss (F-2) |
| A1d timeout, A1e plain | runTask `ctx` | yes | yes unless a user cancel already cancelled the child (F-2) |
| A3 non-DONE settle | runTask `ctx` | yes | lease lost before `completeTask`: its DB writes run on the cancelled ctx and fail, so the run lands at A2/A4, not A3 (INFERRED from `:1203-1210`); lost after: the cause is visible, the fence catches it, minus the check-then-act window |
| A4 DONE-gate refusal | runTask `ctx`, after the existing `LeaseLost` return `:1141` | yes | as A1d |
| A5 panic | `taskCtx.Ctx` (= perTaskCtx after `:976`), never settleMessage's `ctx` (root) | yes | as A1d; nil `taskCtx` -> skip |

Status write failing after the discard (A1c-A1e, A4, A5): `runTask` returns false, the message is nacked, the task stays RUNNING, the redelivered run recompiles (steps 4/7). Safe, unpinned (F-6).

### Q2 (K2) — OK, VERIFIED
- X4's loader drops rows with a present `compile_kwd` (`fork_compile.go:238`); the compiler stamps every product with `CanonicalCompilationKind` (`component.go:449-452`) before `mergeChunks` (`:721`). The filter separates the sources from the products. Residual: a product whose kind maps to "" would be dropped silently (not observed; NOT READ for `CanonicalCompilationKind`'s empty case).

## Verdict

REJECT as binding in its current form (Codex's verdict too, on F-2, F-3, F-5). The table needs targeted edits, not a redesign: F-1 (a lead ruling on K4: X7 clears on removal of a COMPLETED task row, a document-state start gate, or an attempt-scoped discard), F-2 (C4 checks the lease ctx, not the per-task child), F-3 (F4 ordered against F2), F-4 (P5.11 per-branch). F-5 to F-8 are wording or pin additions.

## Other observations

- `docs/develop/audits/scripted_steps_20261212/rc650x5_anchors.txt` (untracked, mtime 17:07:04Z) appeared during the review window; Codex's own `git status` already listed it, and Codex ran `-s read-only`. Not written by this review; left untouched.
