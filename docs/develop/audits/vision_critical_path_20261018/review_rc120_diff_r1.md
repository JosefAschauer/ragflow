# Review: RC-120 diff, round 1 (0e992ce42..5d0d6e57e)

Reviewer: codex gpt-6.1-sol (profile: default). The in-model review agreed on every point; findings 2-4 were added by the in-model pass.
Scope: `git diff 0e992ce42 5d0d6e57e` in /home/jo/rf/ragflow_go-rc120 (commits 7f7d56aaf, 0f3e3c0d7, 5d0d6e57e). Codex ran read-only, exited 0, and left the tree clean.

## Impact checked (CodeGraph CLI, worktree index)
- `DocumentPlan.Execute` (document.go:376): 4 callers. `UpdateForkDocument` (fork_document_update.go:183), `runDocumentPatch` (golden_test.go:743), `runUpdateChunkMethod` (golden_test.go:727; `planChunkMethodUpdate` is golden-only, so it is not reordered and its fork order already resets first), and `TestExecuteCallsBeforeWritesAfterTheLastReset`.
- `DocumentEffects.BeforeWrites`: only Execute calls it. It has two implementers, `forkPatchEffects` and `docRecorder` (a no-op).
- `orderResetsFirst`: only `PlanDocumentPatch` (document.go:431) calls it, after `dropEnrichmentTriggerOnReset` and before `configAfterWrites`.
- `UpdateForkDocument`: one production caller, the handler at document.go:1656 (fork-mode branch), plus tests.
- `checkRename`: `UpdateForkDocument:168` and `updateDocumentNameOnly`. `applyDocumentRename`: `BeforeWrites:486` and `updateDocumentNameOnly`. `replaceDocumentMetadata`: `BeforeWrites:481`, the non-fork `UpdateDatasetDocument:441` and 2 tests.
- `resetForkDocument`: called only by `forkPatchEffects.Reset:392`. No other fork-mode mutator resets documents.
- Serena was not needed. The only method-value site is the `DocumentEffects` interface, and CodeGraph resolved it. Codex also confirmed it with Serena.

## Findings (UNIT / VERDICT / REASON / EVIDENCE / SCOPE)

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low (pre-existing) | internal/service/document/fork_document_update.go:197 | The `enabled` write (`updateDocumentStatusOnly`: document status plus engine availability) runs on the request ctx after Execute's reset, while the lease is still held. A lease lost after the reset does not stop it. | Run it on `effects.guard.Context(ctx)`, or record it as a follow-up to G4 | VERIFIED |
| 2 | Low | internal/service/document/fork_document_update.go:486, document_dataset_update.go:940 | After a reset, `BeforeWrites` passes the pre-reset `e.doc` snapshot (old ChunkNum) to `applyDocumentRename`. On ES/Infinity, where checkRename returns sqlOnly=false, it calls `UpdateChunks` on a purged document. The ES `ChunkNum==0` guard reads the stale count. The design lists "applyDocumentRename on zero chunks" as unverified, and `TestForkPatchRenameFollowsTheReset` runs without a doc engine, so this path has no pin. | Pin the post-purge rename on an engine fake that performs `UpdateChunks` with no matching chunks, or skip the chunk update after a reset | SUSPECTED (an ES update_by_query with no matches is expected to be a no-op) |
| 3 | Low (coverage) | internal/service/document/fork_reset_test.go:421-425 | The `admitted` subcase of the readmit pin checks no row content. Nothing asserts that this PATCH's write merges over the concurrent write after the reset. | Assert that the row holds `layout_recognize:Docling` and `ocr_override` | VERIFIED |
| 4 | Low (cleanup) | internal/service/document/fork_document_update.go:260,339 | `written` is always 0 when `recheckWritten` reads it, because every write now follows every reset. The `e.writes[e.written:]` slice is dead generality. | Optionally fold all `e.writes` and drop `written` | VERIFIED |

Finding 1: UNIT G4 / route post-Execute writes. VERDICT: pass for G4's two named writers; this write is a residual. REASON: G4 binds only WriteParserConfig and BeforeWrites, and this order predates the diff. EVIDENCE: fork_document_update.go:186-199, document_parse.go:885-900. SCOPE: the `enabled` block in UpdateForkDocument only. Not a regression.

## Answers to the narrow questions
1. **Order: correct.** The stable partition keeps both the reset order and the write order (pins: `[reset, write, write(defaults)]` and the double-reset `[reset(pipeline=), reset(), write]`, which satisfies G3). Execute calls BeforeWrites exactly once: before the first step that is not a reset, or at the end when there is no step or every step is a reset. A Reset that errors or refuses returns before BeforeWrites, any config write or `enabled`. A Precheck refusal writes nothing. Shapes without a reset keep the old order (BeforeWrites, which writes meta and rename, then write, then trigger).
2. **G4: met for the named writers.** `WriteParserConfig` (:456) uses one ctx for both `UpdateDocumentConfig` and `MarkEnrichmentDue`, and `BeforeWrites` (:479) passes its ctx to `replaceDocumentMetadata` and `applyDocumentRename`. Both get that ctx from `e.guard.Context(e.ctx)`. The nil-guard fallback is safe: `Guard.Context` accepts a nil receiver and a nil `g.ctx` and returns the request ctx (purge.go:497-502), and `Reset` rejects a nil guard. Inside the effects nothing runs on e.ctx after the reset. Outside them only `enabled` does (finding 1), plus the final reads.
3. **The readmit pin change is legitimate.** `recheckWritten` refuses before the purge and before any write of this PATCH, so the row holds only the concurrent writer's config. That is the design's "nothing of this PATCH is written". The rest of the refused-case assertions (nothing purged, document and task untouched) are kept.
4. **Golden: clean.** Verified by script against both commits. 21 of 122 PATCH cases carry `deviation: RC-120`. In all 122 cases the inputs and the fork `output` are unchanged. Each of the 21 `lab_output`s differs from `output` only in call order (the call multiset and every non-call field are equal). Every case whose fork order writes before the last reset (21) carries the deviation, and no effective output (lab_output, else output) keeps a write before its last reset. Only `header.deviations` and the PATCH helper changed. The Go runner asserts `lab_output` (golden_test.go:229-230). `python3 -B vision_sidecar/test_fork_settings_golden.py` in the worktree: 26 tests OK (1 skipped). Codex's regeneration matched the committed JSON. The design's "28" was an estimate; the actual delta is 21.
5. **No bypass.** Fork mode routes the handler (document.go:1651) only to `UpdateForkDocument`, which writes only through `plan.Execute` (meta and rename moved into BeforeWrites; the old inline writes are gone). `checkRename` (:168) still runs before Execute, so it runs before the purge.

## Verified clean
- Each plan is reordered exactly once (document.go:431). `configAfterWrites` folds the writes in their unchanged relative order, so `plan.Config` is unchanged.
- `dropEnrichmentTriggerOnReset` still runs first, so a reset plan never carries a trigger.
- Doc comments named in F6 are rewritten (Step, DocumentPlan, Execute, PlanDocumentPatch, UpdateForkDocument, recheckWritten, Reset).
- The Python generator's reorder moves the write block to just after the last reset call and only when a reset follows the write. This matches the Go plan for the defaults shape.

## Tests touched
reset_order_test.go (P4, P5), fork_rc120_test.go (P1, P2, P3, G4 lost lease, rename after reset), fork_reset_test.go (the fence pin flipped, the readmit `refused` row assertion), golden_test.go (`docRecorder.BeforeWrites`), test_fork_settings_golden.py (`declared == {"RC-120"}`).

## Verdict
SHIP WITH FIXES. None of the findings is a regression or blocks the merge. Finding 1 (pre-existing) goes to a G4 follow-up or the register. Findings 2 and 3 are one-line pins worth adding. Finding 4 is optional.
