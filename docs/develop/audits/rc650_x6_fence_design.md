# RC-650 X6 fence: the dirty worker against a fork document's run (lead, 2026-12-14; revision 2, session 14d)

Closes design §2.14 #11 (Neon r2 R2-3) and ledger 13v "X6 item 5" before the X6 brief. Scope: the order between the
wiki dirty worker (W) and everything that holds a fork document's run lease (L).

- Revision 2 folds Sol r1 (`rc650_x6_fence_review_sol_r1.md`): F1, F3, F4, F10 and F11 are changed in the design;
  F5-F9 are folded or named as residuals; F2 is handled by unit X-SW (RC-731/RC-733), which X6 is based on.
- Revision 1 citations were read at `430f89b305`. Revision 2 citations are taken from Sol r1 (reviewer-verified) and
  re-read by the lead at `67393f783d` where marked (L).

## Facts

- **W** (`knowledge_compile/wiki_dirty.go`):
  - `claimWikiDirty` (`:210-239`) takes one pending row, or one whose running lease expired, with `SKIP LOCKED`. It
    sets running, owner and a 10-minute claim lease. It takes no run lease and checks no task state.
  - `processWikiDirty` (`:241-280`): a nil compiler error deletes the row at (revision, owner). Any error puts the
    row back to pending with `run_after = now + 20s` and sets `error_msg`.
  - The compiler is `compileDirtyWikiDocument` (`task/knowledge_compiler_wiring.go:198-282`). It loads the document,
    then has three full-delete branches (moved or disabled `:219-221`, unbound `:230-232`, empty sources `:242-244`).
    Only the compiled path loads sources (`:238`, `loadActiveSourceChunks`: `doc_id`, `available_int=1`, empty
    `compile_kwd`). (L)
  - `replaceDirtyWikiProducts` (`:428-465`) writes only if the revision, `running` and the owner still match, under
    the dirty-row lock, and publishes `doc_completed ["wiki"]` after its transaction. The compiled path calls it with
    `fullReplace=false` (incremental reconciliation through `dirtyWikiPlannedSlugs`); the three branches call it
    with `true`.
- **Compile inputs besides the source rows**:
  - the document row (exists, `kb_id`, status);
  - the binding: compiler params, resolved template ids, LLM id;
  - the previous active MAP state, read once per compile under a key of (tenant, dataset, doc, template
    fingerprint, LLM fingerprint) (`component/knowledge_compiler/wiki/wiki_map_cache.go:40-60`). (L)
  - X5 writes that state under L with no compare-and-set (`task/fork_compile_run.go:180-196`). (L)
- **Revision**:
  - `markWikiDocumentDirty` creates the row, or raises its revision and re-pends it.
  - `BumpWikiDocumentDirtyRevision` (`:162-176`) raises the revision of an existing row only; no row, no change.
    (L)
  - Bump callers: re-parse clear (twice), PATCH reset, document delete, keep-file delete (`document_parse.go:499`,
    `:555`; `fork_document_update.go:415`, `:434`; `document_crud.go:641`, `:648`).
  - Mark callers: chunk switch (`chunk.go:1427`), chunk remove (`:1875`), `wiki_refresh.go:284`, restore.
  - **A fork run never bumps.**
- **L** (`forkrun/lease.go`): Kvrocks lock `forkrun_<doc_id>`, TTL 5 min, renewed every minute.
  - `HoldRunLease` returns `ErrLeaseUnavailable` when L is still held after a 1 s wait (`AcquireWithin`,
    `redis.go:1111-1135`).
  - A lost L cancels the holder's context only after renewals have failed for about 4 minutes (`vg_lease.go:149-185`).
  - Holders:
    - the run (`leaseForkRun`, `service/fork_document.go:456-468`, held through X5's compile and settle);
    - the purge (`:601`) and the purge sweep;
    - every request guard (`HoldGuard`, `purge.go:507-539`): re-parse, document and dataset delete, reset,
      connector rebuild, guarded file ops, user delete;
    - enrichment (`fork_enrichment.go:132`, `:300`) and `ResolveMarker`.
  - The large-source gate is a lab-wide lock taken inside the run lease, not a holder.
- **Writers of a fork document's selection, and their fence** (Sol r1 table, re-checked):

| Writer | L | Revision |
|---|---|---|
| Run (its prior-output purge and upserts), purge sweep | yes | none |
| Re-parse clear, reset, document delete, keep-file delete, guarded file ops | yes | bump |
| Dataset delete, connector rebuild | yes | none |
| User delete | yes | dirty rows deleted in SQL |
| Enrichment | yes | none (writes fields the loader does not select) |
| Chunk remove (`chunk.go:1834-1875`) | **no** | mark **after** the delete; **skipped** when the stats or version step errors (RC-735) |
| Chunk switch (`chunk.go:1404-1427`) | no | mark after the write (reachable on a fork dataset once X-SW lands) |
| Document status toggle (`wiki_refresh.go:42-71`) | **no** | **none** (deliberate, `document_dataset_update.go:173-176`) |
| Tenant `DELETE /chunk-store` (`tenant.go:244`) | **no** | **none** |

## Problem

W reads its inputs and writes compile rows without L. That fails in two ways:

- **(a)** W writes while a run (X5) writes the same document's compile rows or its MAP state.
- **(b)** W compiled from inputs that a lease holder changed before W's write. W's write then lands after that
  holder released L, with the revision unchanged, so the revision check passes. The result is stale wiki rows, and a
  `doc_completed` that merges them.

## Options considered

- **A. The run bumps at its source commit.** Fences (b) for runs only. It does not fence (a).
- **B. W holds L for its whole compile.** This holds L through minutes of LLM calls, so every request on the
  document answers "busy".
- **C (chosen).** W takes L only around its write and re-verifies an input snapshot under L. One addition from A:
  X5 bumps once, after it writes the MAP state (§ Design C, step 6).

## Design C

Applies to **fork-profile** documents only (the profile read X6 already does; a read error is an error and the row
re-pends). Non-fork documents are unchanged and take no L.

1. **Pre-check (cost, not correctness).** Before the compile, try L (`HoldRunLease`, owner
   `wikidirty:<claim owner>`) and release it at once. If held, return `errDirtyRunLeaseHeld`; no LLM call is spent.
2. **Snapshot.** Read the inputs into a snapshot S **before any branch decision**:
   - the document row (exists, `kb_id`, status);
   - the compiler params' resolved template ids and LLM id;
   - the source selection (`loadActiveSourceChunks`, loaded on every branch, including the three full-delete
     branches).

   Its digest is sha256 over a canonical encoding: the doc fields, the sorted template ids, the LLM id, and the
   ordered `(id, content_with_weight)` list, exactly as passed to the compiler. The branch decision and the compile
   then use the values in S, not new reads.
3. **Write window.** Take L with the same owner; if held, return `errDirtyRunLeaseHeld`. Under L, with L's context and
   a window deadline (`wikiDirtyWriteWindow`, 2 minutes, below L's TTL):
   1. re-read S with the same readers and the lease context. A digest mismatch returns `errDirtyInputsChanged`.
      A document that no longer exists, or has moved, falls to the existing moved/not-found handling (F5): not
      found returns nil (the row is deleted, nothing is published); moved goes to the full-delete branch under this
      same L.
   2. run the existing `replaceDirtyWikiProducts` (revision, state and owner check; write; publish);
   3. release L (deferred, also on error and panic).
4. Both sentinels reach `processWikiDirty` as errors. The row goes back to pending with `run_after + 20s` (existing
   path, no new state). The next claim builds a new S from current inputs.
5. **Errors inside the window** (deadline, a cancelled context, an engine error) return an error, and the row
   re-pends. A compiled-path write that failed midway may leave rows that the next attempt's incremental
   reconciliation does not remove. The X6 implementer reads `dirtyWikiPlannedSlugs` and reports whether it does; if
   not, that is a named residual (R5), not a design change. A lost L is noticed only after about 4 minutes of failed
   renewals, so within a 2-minute window it is not observed. The deadline bounds the window; L's TTL bounds a dead W.
6. **X5 bump.** After X5's MAP-state puts (`fork_compile_run.go:180-196`), still under L, X5 calls
   `BumpWikiDocumentDirtyRevision`. A bump error fails the attempt (the existing `fail` path).
   - A W that claimed before the bump has its write refused by the revision check.
   - A W that claims after the bump reads the new state: L is still held until the run ends, so its pre-check or its
     window waits for the release.
   - The bump sits after the puts, because a bump placed before them would let a W claim between the bump and the
     put, read the old state, and pass the revision check.
7. **RC-735 (rides X6).** Chunk remove marks whenever its engine delete removed rows, even when the stats or version
   step then errors. The mark moves before those error returns; the error is still returned.

## Interleavings (one pin per row)

| # | Order | Outcome | Pin |
|---|---|---|---|
| I1 | no holder; W claims, compiles, writes | rows rebuilt, row deleted, `doc_completed ["wiki"]` | P6.1 (design; through a real switch after X-SW) |
| I2 | a run holds L at W's pre-check | `errDirtyRunLeaseHeld`, no compile call, row pending `+20s` | P6.5 |
| I3 | W compiled; a run holds L at W's write | same sentinel, nothing written, no publish | P6.6 |
| I4 | W built S; a run (or purge) changed sources and released L; W writes | `errDirtyInputsChanged`, nothing written, no publish | P6.7 |
| I5 | W built S from partial sources mid-run; the run ends; W writes | refused by the digest (I4) and by the run's X5 bump | P6.7 (partial set) |
| I6 | W holds L in its window; a run delivery arrives | the delivery finds L held, renews and is redelivered; W's write and publish finish first | P6.8 |
| I7 | W holds L; a re-parse, delete or reset request arrives | "busy … retry" for up to the window (accepted, named) | statement |
| I8 | a chunk switch or remove changes sources after W's re-check, before W's commit | W writes from the pre-change sources; the late mark raises the revision, so W's row delete does not match, the row stays pending and is recompiled | P6.4 (late mark → re-pend) |
| I9 | the window deadline passes | error, row re-pends, no publish | P6.9 |
| I10 | non-fork document | no L taken (lock factory never called); behaviour as base | P6.3 (extended) |
| I11a | unbound fork document with chunks, inputs stable | the full-delete runs under L; the digest matches; the row is deleted (no livelock) | P6.10a |
| I11b | disabled fork document, inputs stable | same as I11a, through the disabled branch | P6.10b |
| I11c | unbound document whose binding gains a wiki template before the window | the digest differs (template ids); re-pend; the next claim compiles | P6.10c |
| I12 | X5 writes the MAP state while W's claim is in flight | X5's bump; W's write refused by the revision check | P6.11 |
| I13 | a dataset delete between S and the window, empty selection | the document is not found under L; nil, row deleted, no publish, no scheduling row | P6.12 |
| I14 | a status toggle lands after W's re-check | W writes with the old status. This equals a toggle just after a finished compile (existing behaviour; X6 does not change it) | statement |

## Residuals (named, accepted)

- **R1 (I7):** a guarded request answers "busy" during W's window, bounded by `wikiDirtyWriteWindow`.
- **R2 (Sol F6):** W1's claim expires after its product commit but before its publish, and W2 reclaims. The result is
  a duplicate compile and event; the rows stay correct.
- **R3 (Sol F7):** X5's discard and stale delete check `leaseCtx.Err()` and then delete with `WithoutCancel`. This
  class (no fencing token) predates X6 and applies to every L holder.
- **R4:** tenant `DELETE /chunk-store` takes no L and marks nothing. A W write after it lands on a store the tenant
  dropped.
- **R5:** possible leftovers of a failed incremental write (step 5), pending the implementer's read.
- **R6 (Sol F9):** W has no attempt cap. Under a steady run it stays pending until the runs stop. Each held document
  costs the single worker loop up to 1 s per `AcquireWithin`.
- **R7:** a future L holder or no-L writer that changes the selection, binding or MAP state with no bump breaks the
  premise of I4 and I12.

## Pins added to the X6 page

Unit tier, with `forkrun.RunLocks` replaced by an in-memory lock that has held, lost and acquire-hook controls. The
**engine below the loader** is seamed, not the loader (Sol F10 f), so the digest is taken over the real selection.

| Pin | Cell | Kills |
|---|---|---|
| P6.5 | L held at the pre-check | pre-check removed (compile calls counted) |
| P6.6 | L held at the window | L not taken in the window |
| P6.7 | sources changed before the window | digest not compared |
| P6.7b | sources changed by the lock's **acquire hook** (after L is taken) | re-load before taking L (F10 a) |
| P6.7c | same ids, changed `content_with_weight` | ids-only digest (F10 b) |
| P6.7d | same rows, swapped order | unordered digest (F10 c) |
| P6.7e | parent ctx cancelled during the re-load, lease ctx live | re-load on the parent ctx (F10 d) |
| P6.7f | the compile seam asserts L is free while it runs | variant B (F10 e) |
| P6.8 | contention injected inside a blocked publisher | L released before the publish |
| P6.9 | deadline passed inside the write | no window deadline / lease ctx not used for the write |
| P6.10a/b/c | I11a, I11b, I11c | full-delete branch bypasses the window; branch digest without sources; binding missing from the digest |
| P6.11 | X5 path: bump after the puts (order recorded) | bump missing; bump before the puts |
| P6.12 | document deleted under L, empty selection | doc row not re-read under L |
| P6.13 | remove: the delete lands, then stats errors | mark skipped (RC-735) |
| P6.3 | non-fork document | L taken for a non-fork document |
