# RC-650 fix design review, Terra r1 (2026-12-13)

Reviewer: codex gpt-6.1-terra, reasoning effort high (profile: default), read-only sandbox. Codex printed the report and
the codex-code-reviewer agent saved it here, then checked every cited file:line itself.

Design under review: `docs/develop/audits/rc650_fix_design_20261213.md` (HEAD d1503fff8c). Scope: the brief's questions
(a)-(f) only.

## Findings

### F1: A compile failure fails a parse that prod lets succeed, and the purge sweep then removes the indexed output

- UNIT: X5
- QUESTION: d
- SEVERITY: MAJOR
- VERDICT: VERIFIED. Failing the parse on `COMPILE-FAILED` is not safe as the design states it.
- REASON: X5 returns every error from steps 1-8 out of `runForkDocument` (design :386-387). The ingestor's run-error
  branch marks the task FAILED (`ingestion_service.go:1092-1098`). FAILED is terminal: redelivery acks it and does not
  run it again (`ingestion_service.go:698-702`), so a transient compile error, such as an LLM timeout, gets no automatic
  retry. A FAILED fork document that has ledger rows is a candidate for the fork purge sweep
  (`fork_document.go:424-437`, status IN FAILED/STOPPED), which deletes the source output the sidecar run just indexed.
  So a model that does not resolve, or any compile error, costs the document its parse. In prod this cannot happen. On a
  model-resolution failure prod logs and returns (`ragflow_p1 chunk_post_processor.py:1144-1150`). More broadly, prod
  runs the compile only after the task has gone terminal, with the progress capped, and `gather_settled(...,
  cancel_on_error=False)` (`chunk_post_processor.py:1282-1293`; the RC-259 comment at :1286-1288 says the frames above
  "let the task go terminal"). Design §2.14 item 6 already leaves the purge consequence unread. This finding settles it
  against the design.
- EVIDENCE: design :386-387; `internal/ingestion/service/ingestion_service.go:1060-1098`, `:698-702`;
  `internal/ingestion/service/fork_document.go:424-437`; `/home/jo/rf/ragflow_p1/rag/svr/task_executor_refactor/chunk_post_processor.py:1144-1150`,
  `:1282-1293`.
- SCOPE: X5's failure-state paragraph and its pins (P5.6 and a new cell: compile error after a successful index → task
  status, source rows, no event). The choice is the lead's. One option: follow prod (log, discard this attempt's compiled
  rows, stage no variants, and let the parse settle DONE). The other: keep the failure and state explicitly that the purge
  removes the parse.

### F2: The run-error discard is placed on paths whose context is already cancelled or expired

- UNIT: X5
- QUESTION: b
- SEVERITY: MAJOR
- VERDICT: VERIFIED.
- REASON: The design puts `DiscardForkCompile(ctx, ...)` at the run-error branch (`ingestion_service.go:1060-1061`).
  That branch also handles the `context.Canceled` (user stop → STOPPED, `:1068-1081`) and `context.DeadlineExceeded`
  (timeout → FAILED, `:1082-1091`) cases. Those are exactly the cases where the run context is dead. Its Qdrant snapshot
  read and deletes would fail at once, and every such discard would end as `DISCARD-FAILED`. That leaves the rows, and with
  them the status-toggle exposure that the design itself names (:373-377). The existing terminal writes detach for this
  reason (`markStopped`/`markFailed` use `context.WithoutCancel` plus a timeout, `:1003-1008`, `:1023-1027`). The same
  branch's shutdown case (`:1069-1071`, return false, redelivery) is a redelivery path like the lost lease. The design
  excludes only the lost lease (:380). It must say whether shutdown also skips the discard and relies on the redelivered
  run's reconcile.
- EVIDENCE: design :367, :377-382; `internal/ingestion/service/ingestion_service.go:1060-1091`, `:1000-1033`.
- SCOPE: X5's discard paragraph: a detached, bounded context for `DiscardForkCompile`, and the shutdown case named. P5.9
  gains the user-cancel-during-compile and timeout cells. P5.10 is unchanged.

### F3: The panic settlement is a fifth place that clears the staged event, and the remover list omits it

- UNIT: X5
- QUESTION: b
- SEVERITY: MAJOR
- VERDICT: VERIFIED.
- REASON: `settleMessage`'s recover block calls `clearPendingCompileEvent` (`ingestion_service.go:1336`) and marks the
  task FAILED (`:1340`). FAILED is terminal on redelivery (`:698-702`), so no later run reconciles the rows. A panic after
  X5's insert (step 6), for example in `docState.apply` or in steps 7-8, leaves the compiled rows in the compile store with
  no event. That is the same exposure the four named discard sites exist to close. The design's table (:365-371) lists
  four clear sites plus the lost lease. The fifth caller (`grep clearPendingCompileEvent(`: lines 1061, 1108, 1119, 1138,
  1336) is missing.
- EVIDENCE: `internal/ingestion/service/ingestion_service.go:1305-1343`; design :365-371, :380-381.
- SCOPE: X5's clear-site table and discard call sites. The panic site needs the discard under its own recover guard, with
  a detached context (see F2). Add a P5.9 cell: a panic after the compile insert leaves no compiled row.

## Per-question answers

- (a) X1 injections: no wrong-store site found beyond those the design already handles. `structureSourceOrder` stays
  on the source handle (design 2.0) and `loadActiveSourceChunks` on `SourceEngine`. No finding.
- (b) X5 placement: the compile runs before `stagePendingCompileEvent` (`fork_document.go:296-297`). The DONE gate runs
  later in `completeTask` (`ingestion_service.go:1101`). So the rows exist before the gate decides, and a discard is
  needed. The four named sites are right in place but incomplete: F2 (context on the cancel and timeout paths, and the
  shutdown case) and F3 (the missing panic site). A `docState.apply` error after the compile goes through the run-error
  branch and is covered once F2 is fixed.
- (c) X7 fence: the order keeps the RC-649 U1 contract. Bump 1 comes before cleanup (`document_parse.go:488`). The
  compiled passes follow. Bump 2 comes after the source delete (`:546`), then the final compiled delete (`:549`). For
  Reset the design's order (bump, variant read, `doc_deleted`, compiled and generated delete, `Purge`, bump, final
  delete) puts bump 2 after its source delete (the `Purge`), as required. `ROWS-REMAIN` and `FINAL-BUMP-FAILED` per store
  are covered by the planned pins, not run here. No finding.
- (d) `COMPILE-FAILED`: not safe as written. See F1.
- (e) R713/R714: the parts read confirm the trace. `commitWikiContributions` deletes a contribution with no pages
  (`wiki_contribution.go:622-628`). `InsertChunks` returns before the existence check on an empty batch
  (`chunkstore.go:373-375`). Only a non-empty batch without a vector reaches `ErrStoreMissing` (`:376-383`). The full
  per-branch consumer trace and the acceptance of the filter shapes were not checked independently. They stay as the
  design's INFERRED items with pins (P714.4). No finding.
- (f) X3: the plan and admit modes share the refusal. Deleting `canonical_plan.py:419-423` removes the only
  `structure_compile` refusal. `git grep structure_compile` outside docs and the vendor tree finds only that site,
  `CANONICAL.md:363` and the four named test cells. Go has no other reference. `test_fork_settings_golden.py` exists. The
  P2.2 shared golden of parser-config shapes to group ids is new, so no golden at HEAD changes because of it; the claim is
  correct as a new artifact. Whether every other run prerequisite is met for a bound document was not checked end to end.
  No finding.

## Impact checked

- CodeGraph was initialized and used (CLI explore/callers) for these symbols:
  - `runForkDocument` (caller `defaultRunDocumentTask`) and `stagePendingCompileEvent`.
  - `clearPendingCompileEvent`: Serena `find_referencing_symbols` added `settleMessage` as a caller, which gave F3.
  - `forkQdrantRouter`, `DocEngine`, `loadActiveSourceChunks` and `structureSourceOrder`.
  - `clearParseResults`, `deleteDocEngineData`, `bumpDocumentWikiDirty` and `deleteDocumentGeneratedChunks`.
  - `replaceLockedDirtyWikiProducts`, `commitWikiContributions` and `InsertChunks`.
  - `refuseCustomPipeline`, admission, `markFailed`, `leaseForkRun` and `settleMessage`.
- `CompileStore` and `DiscardForkCompile` are proposed and not yet in the index. Their call sites were checked against
  `runTask`, `failVisionGenerationChanged` and `settleMessage`.
- Codex reports that `handleAndExecute` acquires the fork run lease and releases it when it returns, so the lease would
  cover a post-run compile inside `runForkDocument`. That bears on design §2.14 item 9. It was not re-read by the
  verifying agent: SUSPECTED.
- The verifying agent re-read every cited line in this file, plus the prod lines `ragflow_p1 chunk_post_processor.py:1125-1150`
  and `:1255-1300` and `common/misc_utils.py:361-391`.

## Verdict

APPROVE WITH CHANGES. F1-F3 change X5's text and pins before the X5 brief is written. Questions (a), (c), (e) and (f)
have no finding. The remaining gaps are the INFERRED consumer branches of R713/R714 (pinned by P714.4) and end-to-end
admission of a bound document. Both are verification gaps, not defects found.

Reviewer: codex gpt-6.1-terra (profile: default)
