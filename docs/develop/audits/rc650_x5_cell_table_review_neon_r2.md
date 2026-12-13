<!-- Record of Neon round 2. Reviewer: agy gemini-4-neon-high, headless, default mode + read-only allowlist, 17:15:37-17:21:10Z 2026-12-13 (333 s), exit 0, 39 tool calls, 0 denials, tree unchanged. One search_web query ("Go standard library context WithCancelCause Cause cancel nil behavior"): within the scoped rule. -->
<!-- Lead check (13x): R2-1 (C2 signature, C3 staging), R2-2 (pipeline_executor.go:941-989 deletes oldIDs \ newIDs at step 7), R2-3 (ingestion_service.go:1139-1144), R2-4 (vg_lease.go:149-189; settleMessage runs inside executeTaskWithHeartbeat before releaseRun; only the RUNNING branch reaches runTask and derives runCtx from leaseCtx :740), R2-5 (qdrant/chunkstore.go:385-413 partial flush; MAP id = state.Key, wiki_map_store.go:84), R2-6, R2-7: all VALID. Neon's R2-4 scope ("fall back to ctx" when no handle) not adopted: a missing slot means no delete; and the fence is leaseCtx.Err(), not LeaseLost (shutdown cancels without errLeaseLost, Neon's own caveat). Folded in rc650_x5_cell_table.md (13x). -->

# RC-650 X5 Cell Table Review — Round 2 (Final, R1 Fold Scope)

Target: [rc650_x5_cell_table.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md) (diff [x5_fold_r1.diff](file:///tmp/claude-1000/s/861201347769/scratchpad/x5_fold_r1.diff)) against Round 1 [rc650_x5_cell_table_review_terra_r1.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table_review_terra_r1.md).

**Overall verdict (outcome first): `REJECT`** — the Round 1 fold overturned K4 and addressed F-4/F-5/F-6, but left two **BLOCKER** defects (C3 never stages the attempt record on success or error, and step 7's reconcile deletes non-overlapping snapshot IDs before `DONE`, falsifying K4/D10) plus five **MAJOR** gaps/contradictions (A4 `:1141-1144` record leak, missing `leaseCtx` plumbing past `:975-976` for C4/A5/F5, partial-insert/MAP record definition, F4→F1 double delete and F5 handling, and leftover table contradictions in D8/D1–D6/C7/P5.11).

---

## Question (1) Site Completeness Summary (K4/K10)

| Site (`ingestion_service.go`) | Branch / Condition | Table Action (C5 / K10) | Right? |
|---|---|---|---|
| `runTask` `:1041-1058` | Pre-run `<-ctx.Done()` (reaches no clear site) | none | **YES** (INFERRED: `runDocumentTask` not reached and `claimTask` `:727` serializes same-`task.ID` attempts — *provided* no prior attempt leaked a record) |
| A1a `:1062` / `:1065-1068` | `runDocumentTask` err, `LeaseLost` | drop | **YES** (redelivery; no delete) |
| A1b `:1062` / `:1069-1073` | `runDocumentTask` err, shutdown cancel | drop | **YES** (redelivery; no delete) |
| A1c `:1062` / `:1074-1081` | `runDocumentTask` err, user stop (`markStopped`) | discard | **YES** (terminal `STOPPED`; fenced via C4) |
| A1d `:1062` / `:1083-1091` | `runDocumentTask` err, `DeadlineExceeded` (`markFailed`) | discard | **YES** (terminal `FAILED`; fenced via C4) |
| A1e `:1062` / `:1093-1099` | `runDocumentTask` err, plain error (`markFailed`) | discard | **YES** (terminal `FAILED`; fenced via C4) |
| A2 `:1109` | `completeTask` err (non-`ErrVisionGenerationChanged`) | drop | **YES** (redelivery / reset; no delete) |
| DONE `:1118` | `completeTask` settled `TaskStatusDone` | drop | **YES** (published; no delete) |
| A3 `:1120` | `completeTask` settled non-`DONE` (`Cancel` / `Fail`) | discard | **YES** (already terminal; fenced via C4) |
| A4 `:1139` / `:1141-1144` | `failVisionGenerationChanged` early `LeaseLost` return | **none (OMITTED)** | **NO — LEAK** (Finding R2-3) |
| A4 `:1139` / `:1145-1152` | `failVisionGenerationChanged` (`markFailed`) | discard | **YES** (terminal `FAILED`; fenced via C4) |
| A5 `:1337` | `settleMessage` nested `recover()` (`markFailed`) | discard | **PARTIAL** (right for post-C2 panics; misses panics *inside* C2 after step 6/8 unless staged incrementally; Finding R2-5) |
| `handleAndExecute` `:591-758` | All early returns before `:777` | none | **YES** (INFERRED: before `executeTaskWithHeartbeat`/`runForkDocument`) |
| `executeTaskWithHeartbeat` `:964-999` | Calls `settleMessage` unconditionally | none | **YES** (INFERRED: no early return) |

---

## Findings

### R2-1 — C3 omits staging the attempt record; C2 signature and F2 omit returning it
- **UNIT**: C3, C2, F2 (vs K10, F4)
- **QUESTION**: Q1, Q3, Q4
- **SEVERITY**: BLOCKER
- **VERDICT**: DEFECT, VERIFIED
- **REASON**: The fold left C3 untouched: C3 calls C2, immediately returns any error from `runForkDocument`, and never calls `stagePendingForkCompile` on either the success path or the F2 error path. Simultaneously, C2's stated return signature `(variants, taskTypes []string, err error)` omits the attempt record (contradicting K10 and C2's own final sentence), and F2's Expected column omits returning the record (contradicting F4 and K10). INFERRED: a literal implementation of C3/C2/F2 discards nothing at A1c–A1e (on F2 errors from steps 6–8) and discards nothing at A1e (`docState.apply` error), A3, A4, or A5 (on post-C2 failures).
- **EVIDENCE**: [rc650_x5_cell_table.md:87](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md#L87) (K10), [rc650_x5_cell_table.md:107-108](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md#L107-L108) (C2, C3), [rc650_x5_cell_table.md:119-121](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md#L119-L121) (F2, F4); [x5_fold_r1.diff:78-81](file:///tmp/claude-1000/s/861201347769/scratchpad/x5_fold_r1.diff#L78-L81); [fork_document.go:295-302](file:///home/jo/rf/ragflow_go/internal/ingestion/service/fork_document.go#L295-L302).
- **SCOPE**: Update C2's signature to include the attempt record; update F2 to explicitly return the record with the error; update C3 to stage any non-empty record via `stagePendingForkCompile` **before** returning on F2 error as well as on success (and clear any stale entry on `runForkDocument` entry).

---

### R2-2 — Step 7 reconcile deletes non-overlapping snapshot IDs before DONE, contradicting K4 and D10
- **UNIT**: K4, C2 (step 7), D10, residual (c)
- **QUESTION**: Q1, Q4
- **SEVERITY**: BLOCKER
- **VERDICT**: DEFECT, VERIFIED
- **REASON**: K4 rules that the discard is attempt-scoped ("Never delete a snapshot id... Rows that existed before (published, or an earlier attempt's) stay, possibly overwritten in place by this attempt"), and D10 asserts that starting with a non-empty snapshot followed by **any** discard site leaves the snapshot rows intact. However, C2 step 7 runs `reconcileCompiledProducts` *inside `CompileForkDocument`*, before `docState.apply` and `completeTask` reach `DONE`. `reconcileDocumentCompiledProducts` computes `staleIDs = oldIDs \ newIDs` and immediately calls `DeleteChunks` on them. INFERRED: whenever a new attempt produces IDs that do not contain every snapshot ID and then fails or is discarded after step 7 (F1/F2 in step 8 MAP put, `docState.apply` failure, A1c/A1d/A1e, A3, A4, A5), step 7 has already deleted the non-overlapping published snapshot rows and discard then deletes `NewIDs`, leaving the document missing published rows with no `doc_deleted` event and causing D10 to fail at any post-step-7 site.
- **EVIDENCE**: [rc650_x5_cell_table.md:86](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md#L86) (K4), [rc650_x5_cell_table.md:107](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md#L107) (C2 step 7), [rc650_x5_cell_table.md:125](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md#L125) (D10), [rc650_x5_cell_table.md:154-156](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md#L154-L156) (residual (c)); [pipeline_executor.go:941-989](file:///home/jo/rf/ragflow_go/internal/ingestion/task/pipeline_executor.go#L941-L989).
- **SCOPE**: Resolve the contradiction between C2 step 7 and K4/D10 by either (a) deferring stale-ID reconciliation until the `DONE` publish path (after `completeTask` persists `COMPLETED`, under the still-held lease before `releaseRun`), or (b) explicitly narrowing K4/D10/residual (c) to state that post-step-7 failures lose stale snapshot IDs (and pinning D10 accordingly).

---

### R2-3 — A4's `LeaseLost` early return leaks the attempt record and allows cross-attempt reuse
- **UNIT**: C5 (A4), K10
- **QUESTION**: Q1
- **SEVERITY**: MAJOR
- **VERDICT**: DEFECT, VERIFIED
- **REASON**: `failVisionGenerationChanged` clears `pendingCompileEvents` and `pendingEnrichment` at `:1139-1140`, then returns `false` (for redelivery of the **same** `task.ID`) at `:1141-1144` when `forkrun.LeaseLost(ctx, err)` is true. C5 places the A4 discard *after* `:1141-1144`, and lists record drops only at A1a, A1b, A2, and DONE (`:1118`). INFERRED: when lease loss trips `:1141-1144`, the attempt record in `pendingForkCompile[task.ID]` is never taken or dropped — it leaks in memory, and if the broker redelivers the same `task.ID` to the same `Ingestor` and that later attempt fails before C2 stages a replacement record (e.g., `runner.Run` error, pre-run cancel, or dataset unbound), the later attempt's discard site takes the earlier attempt's record.
- **EVIDENCE**: [ingestion_service.go:1138-1152](file:///home/jo/rf/ragflow_go/internal/ingestion/service/ingestion_service.go#L1138-L1152), [fork_document.go:267](file:///home/jo/rf/ragflow_go/internal/ingestion/service/fork_document.go#L267) (`clearPendingVisionStamp` on entry); [rc650_x5_cell_table.md:87](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md#L87) (K10), [rc650_x5_cell_table.md:110](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md#L110) (C5).
- **SCOPE**: Add A4's `:1141-1144` `LeaseLost` branch to C5's record-drop list (or drop before `:1141`, mirroring `:1139-1140`), clear `pendingForkCompile[task.ID]` on `runForkDocument` entry (mirroring `:267`), and count the A4 drop in P5.11.

---

### R2-4 — Concrete lease handle (`leaseCtx`) is valid at all six sites, but C4/C5/C2 lack plumbing past `:975-976`
- **UNIT**: C4, C5 (A5), C2, F5
- **QUESTION**: Q2, Q4
- **SEVERITY**: MAJOR
- **VERDICT**: GAP / CONTRADICTION, VERIFIED
- **REASON**:
  1. **Concrete handle (Q2)**: `leaseForkRun` ([fork_document.go:332-344](file:///home/jo/rf/ragflow_go/internal/ingestion/service/fork_document.go#L332-L344)) calls `forkrun.HoldRunLease` → `hold` → `holdSplit` ([vg_lease.go:149-189](file:///home/jo/rf/ragflow_go/internal/ingestion/forkrun/vg_lease.go#L149-L189)), which creates `held, cancel := context.WithCancelCause(holdCtx)` (`:157`) and calls `cancel(errLeaseLost)` (`:176`) when renewal fails past `ttl - renewEvery`. That parent `leaseCtx` (`held`, returned at [ingestion_service.go:667](file:///home/jo/rf/ragflow_go/internal/ingestion/service/ingestion_service.go#L667)) is the concrete handle: cancelling the child `perTaskCtx` (`:975`) on user stop does not cancel `leaseCtx`, so `forkrun.LeaseLost(leaseCtx, nil)` still detects a subsequent lease loss (INFERRED). Note one caveat: if `e.ctx` is cancelled (ingestor shutdown), `held.Done()` closes with `context.Canceled`, stopping renewal (`vg_lease.go:170-171`) without setting `errLeaseLost`.
  2. **Validity relative to `defer releaseRun()` at `:677` (Q2)**: All six discard sites (A1c, A1d, A1e, A3, A4 inside `runTask`, and A5 inside `settleMessage`'s `defer recover()` at `:1307-1345`) execute **before** `settleMessage` returns to `executeTaskWithHeartbeat` (`:996`), which executes **before** `executeTaskWithHeartbeat` returns to `handleAndExecute` (`:777`), where `defer releaseRun()` (`:677`) runs last (INFERRED from Go LIFO defer order). Thus `leaseCtx` is live and unreleased at all six sites including A5, A3, and A4. Furthermore, normal `releaseRun()` (`vg_lease.go:182-187`) stops the renewal goroutine (`close(stop); <-done`), releases the lock, and calls `cancel(nil)`. Per Go standard library `context.WithCancelCause` semantics (EXTERNAL: https://pkg.go.dev/context), `cancel(nil)` sets the cause to `context.Canceled` (never `errLeaseLost`), so a normal release never reads as "lease lost".
  3. **Plumbing defect in table**: `executeTaskWithHeartbeat` overwrites `taskCtx.Ctx = perTaskCtx` at `:975-976` *before* calling `settleMessage`, `runTask`, and `runForkDocument`. Neither `runForkDocument` (C3), `CompileForkDocument` (C2, which needs it for F5), nor `settleMessage` (A5) receives `leaseCtx` — yet C4 says *"the record may carry it"* (impossible from `runForkDocument`'s `ctx` alone), C5's A5 still passes `taskCtx.Ctx` (= `perTaskCtx`, the masked child!), and C2's `ForkCompileInput` has no lease-handle field for F5.
- **EVIDENCE**: [fork_document.go:332-344](file:///home/jo/rf/ragflow_go/internal/ingestion/service/fork_document.go#L332-L344); [lease.go:43-69](file:///home/jo/rf/ragflow_go/internal/ingestion/forkrun/lease.go#L43-L69); [vg_lease.go:149-189](file:///home/jo/rf/ragflow_go/internal/ingestion/forkrun/vg_lease.go#L149-L189); [ingestion_service.go:667-677](file:///home/jo/rf/ragflow_go/internal/ingestion/service/ingestion_service.go#L667-L677), [ingestion_service.go:740-777](file:///home/jo/rf/ragflow_go/internal/ingestion/service/ingestion_service.go#L740-L777), [ingestion_service.go:975-998](file:///home/jo/rf/ragflow_go/internal/ingestion/service/ingestion_service.go#L975-L998), [ingestion_service.go:1307-1364](file:///home/jo/rf/ragflow_go/internal/ingestion/service/ingestion_service.go#L1307-L1364); [rc650_x5_cell_table.md:107-110](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md#L107-L110), [rc650_x5_cell_table.md:122](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md#L122).
- **SCOPE**: Name `leaseCtx` (the `held` context from `HoldRunLease`/`leaseForkRun`) directly in C4 and F5, and specify how it survives `:975-976` (e.g., attach `held` via `context.WithValue` in `HoldRunLease`/`leaseForkRun` with a `forkrun` accessor so every descendant — `perTaskCtx`, `taskCtx.Ctx` at A5, `runForkDocument`, and `CompileForkDocument` for F5 — can check `held` directly without changing `runTask` or `ForkCompileInput` signatures, falling back to `ctx` in direct unit tests). Update C5 A5 wording to match.

---

### R2-5 — `NewIDs` / `NewMAP` definitions are under-specified for partial writes and mid-C2 panics
- **UNIT**: K4, K10, C2 (steps 6 & 8), A5
- **QUESTION**: Q1
- **SEVERITY**: MAJOR
- **VERDICT**: GAP, VERIFIED
- **REASON**:
  1. **Partial insert (step 6)**: `qdrant.ChunkStore.InsertChunks` ([chunkstore.go:387-413](file:///home/jo/rf/ragflow_go/internal/engine/qdrant/chunkstore.go#L387-L413)) flushes points in multiple HTTP batches and returns `nil, err` on a mid-insert failure without reporting which batches persisted (and returns `[]string{}, nil` on success). Defining `NewIDs` as *"inserted ids not in the step-4 snapshot"* is insufficient if populated only after `InsertChunks` returns `nil`: a mid-insert failure under F2 (e.g. user stop after batch 1 flushed) would report empty `NewIDs` and leak batch 1's rows (INFERRED). `NewIDs` must be defined as the **attempted** compiled IDs not in the step-4 snapshot, populated *before* `InsertChunks` runs (deleting unwritten IDs is idempotent).
  2. **Partial MAP write & multi-template MAP (step 8)**: `putWikiActiveStates` ([knowledge_compiler_wiring.go:721-725](file:///home/jo/rf/ragflow_go/internal/ingestion/task/knowledge_compiler_wiring.go#L721-L725)) writes states in a loop; state 1 can persist before state 2 errors. `NewMAP` must likewise be set *before* the first `PutWikiMapActiveState` write when `len(states) > 0` and no prior MAP row existed. Also note an accepted coarseness: if template A already had a MAP row before step 5 and this attempt adds a new template B's MAP row, `NewMAP = false` leaves B's new MAP row behind on discard (a new key, not merely an in-place overwrite, since `clearWikiActiveStates` deletes all `source_doc_ids: [D]` rows rather than per-key).
  3. **Panic inside C2 after step 6/8**: Because K10 stages the record only after `CompileForkDocument` returns to `runForkDocument`, a panic *inside* C2 after `InsertChunks` or `putWikiActiveStates` unwinds straight to A5 (`:1337`) with no staged record, leaving the inserted rows behind (INFERRED).
- **EVIDENCE**: [chunkstore.go:332-414](file:///home/jo/rf/ragflow_go/internal/engine/qdrant/chunkstore.go#L332-L414); [knowledge_compiler_wiring.go:646-657](file:///home/jo/rf/ragflow_go/internal/ingestion/task/knowledge_compiler_wiring.go#L646-L657), [knowledge_compiler_wiring.go:707-727](file:///home/jo/rf/ragflow_go/internal/ingestion/task/knowledge_compiler_wiring.go#L707-L727); [rc650_x5_cell_table.md:86-87](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md#L86-L87), [rc650_x5_cell_table.md:107](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md#L107).
- **SCOPE**: Clarify in K4/K10/C2 that `NewIDs` is the attempted non-snapshot IDs (set before `InsertChunks`) and `NewMAP` is set before step 8's writes; either pass a staging callback / shared pointer into C2 so A5 covers panics during steps 6–8 or name panics inside steps 6–8 as a residual; note the multi-template `NewMAP` coarseness in residual (c).

---

### R2-6 — F4→F1 double-deletes `NewIDs`, F4/F1 lack consistent F5 fence & lost-lease return rule
- **UNIT**: F1, F4, F5, C2, P5.9
- **QUESTION**: Q3, Q4
- **SEVERITY**: MAJOR
- **VERDICT**: DEFECT, VERIFIED
- **REASON**:
  1. **Double delete**: Under F1's conditions on an `InsertChunks` error, F4 deletes `record.NewIDs` *"then F1"*, and F1 calls `DiscardForkCompile(record)` — which deletes the exact same `record.NewIDs` a second time (at step 6, `NewMAP` is still `false`, so F4's delete and F1's `DiscardForkCompile` are identical; INFERRED).
  2. **Unfenced / underspecified F4 & F5**: F4 states *"under F1's conditions only (live context, lease held)"* without naming F5's lease-handle fence before its own delete; C2 says *"The failure rule (cells F1-F4) applies to every step"* (omitting F5); and F1 retains the stale parenthetical *"(the run context is live, the lease held)"* without specifying what F1 returns when **F5** observes lease loss. If F5 skips the discard on lease loss and F1 still returns `nil` (instead of routing to F2 with the lease-lost cause), `runForkDocument` proceeds unnecessarily into `docState.apply` on a lost-lease context (INFERRED).
  3. **Missing F-3 pin**: P5.9 did not add the "lease lost during insert → no delete" cell requested by R1 F-3.
- **EVIDENCE**: [rc650_x5_cell_table.md:107](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md#L107) (C2), [rc650_x5_cell_table.md:118-122](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md#L118-L122) (F1–F5), [rc650_x5_cell_table.md:148](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md#L148) (P5.9); [rc650_x5_cell_table_review_terra_r1.md:50](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table_review_terra_r1.md#L50).
- **SCOPE**: Collapse F4's F1-path compensation into F1's single fenced `DiscardForkCompile` (with `NewIDs` populated before `InsertChunks`), update C2 to reference `F1-F5`, specify in F1/F5 that a tripped F5 fence routes to F2 (propagating lease loss, returning the record, not `nil`), and add the lease-lost-during-insert pin to P5.9.

---

### R2-7 — Internal table contradictions left by the R1 fold (D8, D1–D6, C7/C2, P5.11)
- **UNIT**: D8 vs K10/C4; D1–D6 vs K4/D10; C7 vs K4/C2; P5.11 vs C5/K10
- **QUESTION**: Q4
- **SEVERITY**: MAJOR
- **VERDICT**: DEFECT, VERIFIED
- **REASON**: Beyond the C2/C3/F2 and C4/C5 contradictions already captured in R2-1, R2-2, and R2-4, the fold left four additional direct contradictions inside the table:
  1. **D8 (`:126`) vs K10 (`:87`) / C4 (`:109`)**: D8 still says *"C4 returns after the profile read; no engine call"*, but K10/C4 removed the DB/profile read from C4 — C4 now returns immediately when no attempt record is staged.
  2. **D1–D6 (`:123`) vs K4 (`:86`) / D10 (`:125`)**: D1–D6 still asserts *"no compiled or MAP row of the document remains"*, which is only true when the pre-run snapshot and prior MAP state were empty, contradicting K4/D10's attempt-scoped discard.
  3. **C7 (`:112`) vs K4 (`:86`) / C2 (`:107`)**: K4 requires a pre-step-5 MAP existence read *"with `clearWikiActiveStates`' filter"*, which is a `Search` call on `Compile` (no existing helper in `ingestion/task` performs that filter; `GetWikiMapActiveState` filters by single `id` key). C2 omits this read from its numbered steps, and C7 dropped `Search` from C2's verb list (`CreateChunkStore`, `InsertChunks`, `DeleteChunks`), even though `compile_sites_test.go:24,35` scans all `Search` calls in `ingestion/task`.
  4. **P5.11 (`:143-147`) vs C5 (`:110`) / K10 (`:87`)**: P5.11's discard call counts (4 / 1 / 1) match C5, but its `runTask#1` (`:1062`) class is listed only as `discard` (omitting A1a/A1b redelivery drops), and its added sentence *"It also counts the record drops at the redelivery sites"* gives no expected per-function drop counts and omits the `DONE` publish drop (`:1118`) and A4's `LeaseLost` drop (`:1141-1144`).
- **EVIDENCE**: [rc650_x5_cell_table.md:86-87](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md#L86-L87), [rc650_x5_cell_table.md:107-112](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md#L107-L112), [rc650_x5_cell_table.md:123-126](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md#L123-L126), [rc650_x5_cell_table.md:143-147](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md#L143-L147); [compile_sites_test.go:23-36](file:///home/jo/rf/ragflow_go/internal/engine/compile_sites_test.go#L23-L36); [wiki_map_store.go:48-71](file:///home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/wiki_map_store.go#L48-L71).
- **SCOPE**: Update D8 to *"C4 finds no staged record and returns; no DB or engine call"*; qualify D1–D6 to *"no row inserted by this attempt (and no MAP row when `newMAP`) remains"*; add the pre-step-5 MAP `Search` to C2's steps and C7's `ingestion/task` verb list (`compile`); specify exact per-function drop counts in P5.11 covering A1a, A1b, A2, A4 `:1141-1144`, and `DONE` `:1118`.

---

## Round 1 Findings Resolution Table (F-1..F-8)

| R1 ID | Status | Notes |
|---|---|---|
| **F-1** | **PARTIAL** | Premise corrected (Facts) and attempt-scoped discard adopted (K4, K10, D10), but step 7 reconcile still deletes snapshot IDs before `DONE` (R2-2), C2 sig / C3 staging / F2 / A4 drop are incomplete (R2-1, R2-3), partial-write semantics need tightening (R2-5), and D1–D6 / D8 still reflect pre-fold behavior (R2-7). |
| **F-2** | **PARTIAL** | Lease-handle requirement, D7 stop-then-lease-lost cell, P5.9, and check-then-act residual added, but the concrete handle (`leaseCtx`) and its plumbing past `:975-976` into C4, C5 A5, and C2/F5 are not wired in the table (R2-4). |
| **F-3** | **PARTIAL** | F4 is ordered against F2 (no compensation delete under F2), but F4→F1 double-deletes `NewIDs`, F2/C3 do not propagate/stage the record, and the lease-lost-during-insert pin is missing (R2-1, R2-6). |
| **F-4** | **RESOLVED** | P5.11 now specifies per-function discard counts (`runTask` 4, `failVisionGenerationChanged` 1, `settleMessage` 1). (The newly added K10 drop-count sentence is tracked separately under R2-7.) |
| **F-5** | **RESOLVED** | Closed by lead ruling keeping merge order `X3 after X5 and X7` with residual (d) explicitly retained until X6 lands its fence (not reopened). |
| **F-6** | **RESOLVED** | C5 updated to note A3's status is already written; P5.9 adds the "discard, then status write fails → redelivered, recompiled" pin. |
| **F-7** | **PARTIAL** | F5 added, but C2 omits F5 from `F1-F4` and lacks a lease handle, and F1 does not specify routing to F2 if F5 trips (R2-4, R2-6). |
| **F-8** | **PARTIAL** | Pin-enforced vs lead-fixed classes, C4 row count, and C1/C2 site placement fixed, but K4's pre-step-5 MAP existence read re-introduces a `Search` site in `ingestion/task` that C7 removed (R2-7). |

---

**Impact checked**: `codegraph_explore` queries run against `/home/jo/rf/ragflow_go`: (1) `leaseForkRun LeaseLost settleMessage runTask clearPendingCompileEvent publishPendingCompileEvent stagePendingCompileEvent`; (2) `runForkDocument defaultRunDocumentTask finalizeStoppingTask forkPipelineResult`; (3) `reconcileDocumentCompiledProducts loadDocumentCompiledState clearWikiActiveStates putWikiActiveStates compensateFailedIndexWrite`; (4) `holdSplit HoldRunLease HoldLease errLeaseLost LeaseLost`; (5) `PutWikiMapActiveState NewWikiMapVersionStoreWithVectorSizeResolver CompileStore`; (6) `pendingEnrichment clearPendingEnrichment publishPendingEnrichment createEnrichmentRow`; (7) `InsertChunks internal/engine/qdrant/`; (8) `compileDirtyWikiDocument replaceLockedDirtyWikiProducts internal/ingestion/task/knowledge_compiler_wiring.go`; (9) `NewTaskContextForScheduling TaskContext executeTask`.

**Overall verdict: `REJECT`** (not binding until R2-1 through R2-7 are folded into [rc650_x5_cell_table.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_x5_cell_table.md)).

