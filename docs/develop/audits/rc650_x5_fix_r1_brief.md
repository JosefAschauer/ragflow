# RC-650 X5 fix round 1 (lead, 2026-12-13, session 13z): fold of the complex-tier diff review r1

Review: `rc650_x5_diff_review_r1.md` (Codex gpt-6-astra plus reviewing agent), ACCEPT-WITH-EDITS, no BLOCKER.
Q-X5-1..6 PASS. The lead verified F4 against the code; F1-F3 are missing pins and are accepted as the reviewer states them.
Everything in `rc650_x5_implementer_brief.md` (hard facts, rules, scope allowlist, gate, stop rule) still binds.

## Hard facts (lead-verified at `a308b0a8f8`)

- Worktree `/home/jo/rf/ragflow_go-rc650x5`, branch `rc650/x5`, HEAD `a308b0a8f8` (A `343196d25f`, B `a308b0a8f8`).
  The lead's own `x5_gate.sh mutants` re-run at HEAD: `ok step=mutants 30/30`.
- The gate now lists 34 mutants: the 30 above plus `sv-done-keeps-newids`, `sv-slot-root-ctx` and
  `sv-discard-no-detach` (P59), and `tk-delete-first-page` (P54). The lead edited `MUT_CELLS`; you never edit the gate.
- An untracked `.serena/` appeared in the worktree during the review (Codex's MCP start-up). Never stage it.
- F4 mechanism: after `completeTask` settles DONE (`ingestion_service.go:1114`), `slot.rec.NewIDs` is still filled.
  Only the discard resets it (`fork_document.go:405`). A panic in `recordTerminalPipelineLog`,
  `markProgressTerminal`, `deleteForkCompileStale` (through `forkCompileDeleter`), `publishPendingCompileEvent` or
  `publishPendingEnrichment` reaches the recover in `settleMessage` (`:1357`). Its discard passes the fence because the
  lease is still live, and it deletes the DONE document's compiled rows. `markFailed` does nothing on a COMPLETED task.

## Changes

1. **F4 (code, `ingestion_service.go` + `fork_document.go`).** Right after the `completeTask` error block, before
   `recordTerminalPipelineLog`: when `settled == entity.TaskStatusDone`, clear the slot record's `NewIDs` (a small
   `fork_document.go` helper, for example `keepForkCompileRows(taskID)`; keep `StaleIDs` for K11). The rows now belong to
   the DONE generation. Pin, P59 cell "panic after DONE: no delete of NewIDs". The cell installs a `forkCompileDeleter`
   that panics on the stale delete (a record with non-empty `NewIDs` and `StaleIDs`), records every later call, and
   asserts that no call carries a `NewIDs` id and that the task stays COMPLETED. No test hook in production code.
   Mutant `sv-done-keeps-newids`: remove the clear.
2. **F1 (pin).** P59 handler cell through `handleAndExecute` with `useRunLocks` returning `renew: false` (lease lost
   after the record is filled), then a discard site: no delete. Mutant `sv-slot-root-ctx`: `openForkCompileSlot`
   receives the task root context instead of `leaseCtx` (`ingestion_service.go:740`).
3. **F2 (pins).**
   - P59, user-stop cell: the recording deleter asserts that its ctx is not done and has a deadline. Mutant
     `sv-discard-no-detach`: `discardForkCompileDetached` uses `ctx` in place of `context.WithoutCancel(ctx)`.
   - P54, new cell: `DeleteForkCompileIDs` over 2001 ids on a recording engine. Assert pages of 1000/1000/1, each
     filter carrying `id` and `kb_id`, and index `ragflow_<tenant>`. An error on page 2 stops with no page 3. Mutant
     `tk-delete-first-page`: the loop deletes the first page only.
4. **F3 (pins).** Add a structure template cell to P54 and P53, alongside the existing `tree` cells (keep them).
   Structure is buildable in Go (`structure/compile.go:313-320`). Assert the canonical variant name, visible rows and no
   error for the missing state. If the structure fake really cannot be built from the `task` package, report it in the
   fixed shape and keep `tree`.

## Commands (stop rule as in the brief: at most three cycles per step)

1. Write the pins first. `bash $S/x5_gate.sh unit sv`: the F4 cell must FAIL on HEAD (RED). Copy its FAIL line.
2. Write the F4 code.
3. `bash $S/x5_gate.sh go`, then `bash $S/x5_gate.sh unit` (all four keys), then `bash $S/x5_gate.sh qdrant`.
4. Commit C, staged by name: "fix(ingestion): RC-650 X5c keep a DONE attempt's rows; review r1 pins". The body names
   F1-F4. Trailers: `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` and
   `Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3`. Do not amend A or B.
5. Write the four new mutant patches (edit, `git -C $WT diff > $EV/mutants/<id>.patch`, `git -C $WT checkout -- .`).
6. `bash $S/x5_gate.sh mutants`: it must print `34/34`.

## Report

Commit C id; the F4 RED line; the verbatim gate lines of steps 3 and 6; Brief challenges; failures in the fixed
shape (UNIT, VERDICT, REASON, EVIDENCE, SCOPE).
