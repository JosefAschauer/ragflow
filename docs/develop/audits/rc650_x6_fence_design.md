# RC-650 X6 fence: the dirty worker against a fork document's run (lead, 2026-12-14; revision 3, session 14e)

Closes design §2.14 #11 (Neon r2 R2-3) and ledger 13v "X6 item 5" before the X6 brief. Scope: the order between the
wiki dirty worker (W) and everything that holds a fork document's run lease (L).

- Revision 2 folds Sol r1 (`rc650_x6_fence_review_sol_r1.md`): F1, F3, F4, F10 and F11 are changed in the design;
  F5-F9 are folded or named as residuals; F2 is handled by unit X-SW (RC-731/RC-733), which X6 is based on.
- Revision 3 folds Neon r2 (`rc650_x6_fence_review_neon_r2.md`, DO NOT SHIP), every finding lead-verified at
  `fe38778bad`. R2-1: step 6 (the X5 bump) is **replaced** by a compare on the MAP state the compile read (step 3.2);
  X5's code is no longer touched. R2-2: the lease is seamed, P6.7e is inverted. R2-3: the loader is
  `loadForkSourceChunks`. R2-4: pins P6.7d, P6.10, P6.14-P6.18. R2-5: step 7. R2-6: embedding model in S, step 3.1
  order, residuals R8-R10. R2-7: citations.
- **Binding on the X6 brief (round cap reached):** step 3.2 is new in revision 3 and had no page review. It is the
  narrow question of X6's diff review (strong reviewer, concurrency): does the base compare close (a) for the MAP
  state, including X5's partial puts, and do P6.11a-c bite.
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
    `compile_kwd`). (L) For a fork document X6 replaces that call with `loadForkSourceChunks` (`task/fork_compile.go:52-82`;
    main design `rc650_fix_design_20261213.md:498`). It reads `doc_id` pages, keeps rows whose `available_int` is
    missing or true and whose `compile_kwd` and `artifact_group_kind` are empty (`:204-248`, client side), restarts
    when `Total` drifts, and sorts by `(chunk_order_int, page_num_int, top_int)`. (L, 14e)
  - `replaceDirtyWikiProducts` (`:428-465`) writes only if the revision, `running` and the owner still match, under
    the dirty-row lock, and publishes `doc_completed ["wiki"]` after its transaction. The compiled path calls it with
    `fullReplace=false` (incremental reconciliation through `dirtyWikiPlannedSlugs`); the three branches call it
    with `true`.
- **Compile inputs besides the source rows**:
  - the document row (exists, `kb_id`, status);
  - the binding: compiler params, resolved template ids, LLM id;
  - the previous active MAP state, read once per compile under a key of (tenant, dataset, doc, template
    fingerprint, LLM fingerprint) (`component/knowledge_compiler/wiki/wiki_map_cache.go:40-60`). (L)
  - X5 writes that state under L with no compare-and-set (`task/fork_compile_run.go:180-196`). (L) A failed put
    after an earlier put of the same run returns through `fail` (a `CompileErr`, settled DONE); a state that existed
    before is overwritten and not in `rec.NewIDs`, so it stays (Neon R2-1). (L, 14e)
  - the dataset's embedding model (`knowledge_compiler_wiring.go:233-237`);
  - the template config and the existing wiki pages (read inside the compile; residuals R8, R9).
- **Revision**:
  - `markWikiDocumentDirty` creates the row, or raises its revision and re-pends it.
  - `BumpWikiDocumentDirtyRevision` (`:169-179`) raises the revision of an existing row only; no row, no change.
    It writes through the global `dao.DB`. (L, 14e)
  - Bump callers: re-parse clear (twice), PATCH reset, document delete, keep-file delete (`document_parse.go:499`,
    `:555`; `fork_document_update.go:415`, `:434`; `document_crud.go:641`, `:648`).
  - Mark callers: chunk switch (`chunk.go:1427`), chunk remove (`:1875`), `wiki_refresh.go:284`, restore.
  - **A fork run never bumps.**
- **L** (`forkrun/lease.go`): Kvrocks lock `forkrun_<doc_id>`, TTL 5 min, renewed every minute.
  - `HoldRunLease` returns `ErrLeaseUnavailable` when L is still held after a 1 s wait (`AcquireWithin`,
    `redis.go:1111-1135`).
  - A lost L cancels the holder's context only after renewals have failed for about 4 minutes (`vg_lease.go:149-185`).
    The lease context derives from the caller's context (`hold` → `holdSplit(ctx, ctx, …)`), and TTL and renewal are
    constants (`lease.go:27-30`, `:67-69`). (L, 14e)
  - Holders:
    - the run (`leaseForkRun`, `service/fork_document.go:457-469`, held through X5's compile and settle);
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
| Chunk remove (`chunk.go:1834-1875`) | **no** | mark **after** the delete; **skipped** when the stats or version step errors (RC-735; under `!ee` the version step is a stub that cannot error, `stub.go:36`) |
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
- **C (chosen).** W takes L only around its write and re-verifies an input snapshot under L, including the MAP state
  its compile read (step 3.2). Revision 2 had X5 bump after its MAP puts instead; Neon R2-1 showed that a failed put
  or bump leaves an overwritten state unfenced, and that the bump's DB handle is not X5's (`in.DB`).

## Design C

Applies to **fork-profile** documents only (the profile read X6 already does; a read error is an error and the row
re-pends). Non-fork documents are unchanged and take no L.

1. **Pre-check (cost, not correctness).** Before the compile, try L (`HoldRunLease`, owner
   `wikidirty:<claim owner>`) and release it at once. If held, return `errDirtyRunLeaseHeld`; no LLM call is spent.
2. **Snapshot.** A document that is not found at the first read returns nil at once, as today (no S, no L). Otherwise
   read the inputs into a snapshot S **before any branch decision**:
   - the document row (exists, `kb_id`, status);
   - the compiler params' resolved template ids and LLM id;
   - the dataset's embedding model id (R2-6);
   - the source selection (`loadForkSourceChunks`, the loader X6 uses for a fork document, loaded on every branch,
     including the three full-delete branches).

   Its digest is sha256 over a canonical encoding: the doc fields, the sorted template ids, the LLM id, the embedding
   model id, and the ordered `(id, content_with_weight)` list, exactly as passed to the compiler. The branch decision
   and the compile then use the values in S, not new reads.
3. **Write window.** Take L with the same owner, through a package seam (`holdDirtyRunLease`, default
   `forkrun.HoldRunLease`; R2-2); if held, return `errDirtyRunLeaseHeld`. Under L, with L's context and a window
   deadline derived from it (`wikiDirtyWriteWindow`, 2 minutes, below L's TTL):
   1. re-read the document first. Not found returns nil (the row is deleted, nothing is published). Moved goes to the
      full-delete branch under this same L. Only then re-read the rest of S with the same readers and the window
      context; a digest mismatch returns `errDirtyInputsChanged` (F5, R2-6 order).
   2. **MAP base compare (compiled path only; replaces revision 2's step 6).** The compile reports, for each active
      state it returns, the sha256 of the payload it read under that key in `runVersionedMap` (`wiki_map_cache.go:
      50-60`; an absent state hashes as empty). W re-reads each key with the same active-state store and the window
      context. Any difference returns `errDirtyInputsChanged`. Full-delete branches have no compile and remove the
      document's active state by design; their decision is re-verified by step 3.1.
   3. run the existing `replaceDirtyWikiProducts` (revision, state and owner check; write; publish);
   4. release L (deferred, also on error and panic).
4. Both sentinels reach `processWikiDirty` as errors. The row goes back to pending with `run_after + 20s` (existing
   path, no new state). The next claim builds a new S from current inputs.
5. **Errors inside the window** (deadline, a cancelled context, an engine error) return an error, and the row
   re-pends. A compiled-path write that failed midway may leave rows that the next attempt's incremental
   reconciliation does not remove. The X6 implementer reads `dirtyWikiPlannedSlugs` and reports whether it does; if
   not, that is a named residual (R5), not a design change. A lost L is noticed only after about 4 minutes of failed
   renewals, so within a 2-minute window it is not observed. The deadline bounds the window; L's TTL bounds a dead W.
6. **Why the MAP compare is enough (replaces the X5 bump).** X5 reads and puts the MAP state under L; W compares and
   writes under L. So either every X5 put precedes W's window, and W sees a changed payload unless the put wrote the
   bytes W's compile read; or X5 runs after W's write and reads W's state. A partial put (put 1 lands, put 2 fails)
   and a run that ends in `fail` are covered the same way: the compare reads what is stored, whatever the run's
   outcome. X5's code is unchanged. A run that rewrites identical payloads over identical sources lets W write output
   computed from the same inputs (R10).
7. **RC-735 (rides X6).** Chunk remove marks whenever its engine delete removed rows, even when the stats or version
   step then errors. The happy path keeps its mark with `historyVersion`. Each of the two error returns after the
   delete marks first with source version 0 and then returns its error (R2-5). A 0 version falls back to the
   dataset's current version in `recordWikiStagingVersions` (`knowledge_compiler_wiring.go:1414-1419`).

## Interleavings (one pin per row)

| # | Order | Outcome | Pin |
|---|---|---|---|
| I1 | no holder; W claims, compiles, writes | rows rebuilt, row deleted, `doc_completed ["wiki"]` | P6.1 (design; through a real switch after X-SW) |
| I2 | a run holds L at W's pre-check | `errDirtyRunLeaseHeld`, no compile call, row pending `+20s` | P6.5 |
| I3 | W compiled; a run holds L at W's write | same sentinel, nothing written, no publish | P6.6 |
| I4 | W built S; a run (or purge) changed sources and released L; W writes | `errDirtyInputsChanged`, nothing written, no publish | P6.7 |
| I5 | W built S from partial sources mid-run; the run ends; W writes | refused by the digest (I4), and by the MAP compare when the run put a state | P6.7 (partial set) |
| I6 | W holds L in its window; a run delivery arrives | the delivery finds L held, renews and is redelivered; W's write and publish finish first | P6.8 |
| I7 | W holds L; a re-parse, delete or reset request arrives | "busy … retry" for up to the window (accepted, named) | statement |
| I8 | a chunk switch or remove changes sources after W's re-check, before W's commit | W writes from the pre-change sources; the late mark raises the revision, so W's row delete does not match, the row stays pending and is recompiled | P6.14 |
| I9 | the window deadline passes | error, row re-pends, no publish | P6.9 |
| I10 | non-fork document | no L taken (lock factory never called); behaviour as base | P6.3 (extended) |
| I11a | unbound fork document with chunks, inputs stable | the full-delete runs under L; the digest matches; the row is deleted (no livelock) | P6.10a |
| I11b | disabled fork document, inputs stable | same as I11a, through the disabled branch | P6.10b |
| I11c | unbound document whose binding gains a wiki template before the window | the digest differs (template ids); re-pend; the next claim compiles | P6.10c |
| I12 | X5 writes the MAP state (fully or partly) after W's compile read it, before W's window | the MAP compare differs: `errDirtyInputsChanged`, nothing written | P6.11a/b/c |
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
- **R7:** a future no-L writer of the selection, binding or MAP state breaks the premise of I4 and I12. (An L holder
  is fenced by the digest and the MAP compare, whatever it bumps.)
- **R8 (Neon R2-6):** a template config edited in place (`CompilationTemplateDAO.UpdateFields`) is not in S. Such an
  edit marks nothing dirty, so without a race the old pages also stay; the race adds no new state.
- **R9 (Neon R2-6):** existing wiki pages read during PLAN (`kcWikiPageStore`), written by the merge consumer without
  L. As for non-fork documents today.
- **R10:** a run that rewrites byte-identical MAP payloads over an identical selection passes W's compare; W then
  writes output computed from the same inputs as the run's.

## Pins added to the X6 page

Unit tier, with `forkrun.RunLocks` replaced by an in-memory lock that has held and acquire-hook controls. A lost L
cannot be produced in unit time (constant TTL, R2-2), so lease-context cells go through the `holdDirtyRunLease` seam,
which returns a lease context the test cancels. The **engine below the loader** is seamed, not the loader (Sol F10 f),
so the digest is taken over the real selection.

| Pin | Cell | Kills |
|---|---|---|
| P6.5 | L held at the pre-check | pre-check removed (compile calls counted) |
| P6.6 | L held at the window | L not taken in the window |
| P6.7 | sources changed before the window | digest not compared |
| P6.7b | sources changed by the lock's **acquire hook** (after L is taken) | re-load before taking L (F10 a) |
| P6.7c | same ids, changed `content_with_weight` | ids-only digest (F10 b) |
| P6.7d | same ids and content, two rows' `chunk_order_int` swapped (the loader's sort order changes) | unordered digest (F10 c) |
| P6.7e | lease ctx cancelled during the re-load, parent ctx live | re-load or window on the parent ctx (F10 d, R2-2) |
| P6.7f | the compile seam asserts L is free while it runs | variant B (F10 e) |
| P6.8 | contention injected inside a blocked publisher | L released before the publish |
| P6.9 | deadline passed inside the write; and lease ctx cancelled at the write, parent live | no window deadline / lease ctx not used for the write |
| P6.10a/b/c | I11a, I11b, I11c; the write seam asserts L is held on each full-delete branch | full-delete branch bypasses the window or L; branch digest without sources; binding missing from the digest |
| P6.11a | the compile seam puts a new payload under the key it read, after reading it | MAP compare removed |
| P6.11b | the lock's acquire hook puts a new payload under the key | compare reads on a stale handle or before L |
| P6.11c | `wiki` package: the reported base hash equals sha256 of the payload read; an absent state reports the empty hash | base taken after the compile, or not over the read payload |
| P6.12 | document deleted under L, empty selection | doc row not re-read under L |
| P6.13 | remove: the delete lands, then stats errors → mark with 0, error returned; happy path → mark with `historyVersion` | mark skipped (RC-735); mark moved before the version step (R2-5) |
| P6.14 | I8: a mark lands between `replaceDirtyWikiProducts` and `processWikiDirty`'s delete (SQLite, real dirty table) | row stays pending at R+1 (late mark lost) |
| P6.15 | LLM id changes between S and the window | LLM id missing from the digest |
| P6.16 | the document moves (`kb_id`) between S and the window | moved not re-checked under L, or full-delete outside L |
| P6.17 | the status flips enabled → disabled between S and the window | status missing from the digest |
| P6.18 | the dataset's embedding model changes between S and the window | embedding model missing from the digest |
| P6.3 | non-fork document | L taken for a non-fork document |
