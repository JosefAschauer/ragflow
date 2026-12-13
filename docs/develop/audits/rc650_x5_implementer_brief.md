# RC-650 X5 implementer brief (lead, 2026-12-13, session 13y): post-run compile of a bound fork document

X5 builds `rc650_x5_cell_table.md` (binding; it supersedes the X5 page of `rc650_fix_design_20261213.md`) **as
corrected below**. Where this brief and the table differ, the brief wins. Class: RC-650 is A. The work runs under the
scripted-steps workflow: run the fixed command list in order. Each gate command prints `ok` lines or one
`STOP step=<name>: <reason>` with a log path. Go back to reasoning only after a STOP, and then open only the log it
names.

**Review status (read this).** The table went through two review rounds (Terra r1, Neon r2), and both rejected it.
Round 2's seven findings are folded and lead-verified, and the round cap is reached. The mechanism the fold added
(slot K10, fence C4, record K4, stale delete K11, one F1 discard) has had **no** reviewer. Questions Q-X5-1..5 (end of
the table) are binding on the X5 diff review (complex tier). If your code shows one of their premises false, report it
under "Brief challenges".

**Challenge the brief.** Earlier review findings came from wrong or weak facts in the lead's brief. If a hard fact
below does not match the code, or a prescribed assertion would still let a plausible wrong implementation pass, say so
under "Brief challenges". Fix it if the fix stays inside SCOPE; otherwise stop and report it. An empty section is a
valid answer.

## Hard facts (verified by the lead this session at `3c53e14a40`)

- **Worktree** `/home/jo/rf/ragflow_go-rc650x5`, branch `rc650/x5`, at spike `3c53e14a40`, CodeGraph index built. The
  lead ran `wt_setup.sh` with `rc650x5_anchors.txt`: clean, codegraph synced, anchors 52/52. `internal/` is unchanged
  since `3041499684`, so every line number in the table holds.
- **Repository rules** (`.claude/CLAUDE.md`, `AGENTS.md` digest): never raw `go test`/`go build`; the gate calls
  `wp17run.sh`, which calls `build.sh` under the shared `build-wp17/.unit.lock`. CodeGraph first for symbols and callers
  (`codegraph callers|impact` in the worktree). Do not activate Serena. Never stage `.codegraph/` or `.serena/`. Never
  push or merge. No `t.Parallel()` in a pin that swaps a package global. LLM steps run on fakes, never a live model.
- **Gate** `$S/x5_gate.sh` (subcommands `go`, `unit [tk|sv|kc|en]`, `qdrant`, `mutants`). Evidence:
  `/home/jo/rf/ragflow-go-lab/build-wp17/rc650x5-evidence/`, mutant patches in `.../mutants/`.
  - `go` enforces the file allowlist (SCOPE below) and gofmt. `unit` runs **whole packages** (`tk` ingestion/task,
    `sv` ingestion/service, `kc` component/knowledge_compiler, `en` engine) and requires each listed pin's PASS line.
    `qdrant` runs the whole `ingestion/task` package with tag `integration` on qdrant-go (private address, never
    `localhost:6333`). A SKIP of an X5 pin fails.
  - Pin names are anchored: every pin is a test function `TestRC650X5<id>_<Words>`, cells as `t.Run` subtests. Ids:
    unit `tk` P51 P54 P513 P514, `sv` P55 P59 P511, `kc` P512, `en` the existing `TestRC650X1P2_SiteInventory`;
    qdrant P52 P53.
  - Lead dry run on base (`CHECK_NAMES=0`): see "Base dry run" at the end (filled in by the lead before the brief was
    handed over).
- **The claim is released before the handler's defers run.** `claimTask` (`ingestion_service.go:1500`) is released
  by `defer e.releaseTask(task.ID)` inside `executeTaskWithHeartbeat` (`:964`), which returns before the delivery
  handler's own defers (`releaseRun`, `:677`). A fork document's run lease (`leaseForkRun` → `forkrun.HoldRunLease`
  per document, `fork_document.go:332-344`) is held until `releaseRun`. The `releaseTask` defer is at `:970`. Once that lease is **lost**, a second delivery
  of the same task in the same process can take the lease, claim, and create its slot before the first delivery's
  defers run. See correction L1.
- **One goroutine.** `runTask` → `runDocumentTask` (`defaultRunDocumentTask` `:1518`) → `runForkDocument` (`:1531`)
  runs synchronously on the `settleMessage` body's goroutine, and so does the panic recover. The record is therefore
  read and written on one goroutine; only the slot map needs the mutex.
- **Compiler fakes.** `knowledge_compiler/common` exports `SetDepsResolver` (`deps.go:276`), `SetGroupResolver`
  (`:310`) and `SetTemplateResolver` (`:356`). Production installs them in the `task` package's `init()`
  (`knowledge_compiler_wiring.go:91-94`), not in `InitKnowledgeCompilerDeps` (Terra r1 F3). In `task` tests, restore
  with `newKnowledgeCompilerDepsResolver()` (and its siblings), as `knowledge_compiler_wiki_reconcile_test.go:213` does;
  restoring to nil, as `installMockDeps` does, leaves later tests without a resolver. The component's own tests use `installMockDeps` and
  `installVariantTemplateResolver` (`component_test.go:198`, `:1261`) with `mockChat` and `mockEmbedder{dim: 8}`.
  Those helpers are package-private: copy their shape into your test files and restore the resolvers in
  `t.Cleanup`.
- **The MAP store size** comes from `wikiMapVectorSizeResolver` (`knowledge_compiler_wiring.go:732-742`), which builds
  a real `ModelFactory` embedder from `kcWiringDeps.DB`. The test runner has no model. See correction L2.
- **Service fixtures.** `TestLostRunLeaseCancelsTheRunningAttempt` (`service/fork_run_lease_context_test.go:169`) uses
  `synctest`, `forkmodetest.On`, `testutil.SetupTestDB` + `ReplaceDBForTest`, `SeedTestData`, a `ForkDatasetProfile`
  row, `useRunLocks(t, func(string, string) (forkrun.Lock, error) { return fakeForkLock{acquire: true, renew: false}, nil })`
  (renew false = the lease lapses), `newUnitIngestor`, an `ingestor.runDocumentTask` override and
  `ingestor.handleAndExecute(nil, handle)`. These drive the real handler, slot, lease and settle path. Fork-runner
  fakes for `runForkDocument`: `service/fork_document_test.go`.
- **Qdrant fixtures.** `x1bSetup` (`task/rc650_x1b_qdrant_integration_test.go:48`) gives the router on qdrant-go over
  sqlite, with `env.dataset`, `env.fork`, `env.plantC` (compile collection) and `env.plantS` (fork store). It skips
  without `U7IT_QDRANT_URL`/`U7IT_RUN`; the gate sets both. `InitKnowledgeCompilerDeps(env.db, env.router)` then your
  resolver overrides, as `TestRC650X1BB4` does (`:248-270`). `x1bSetup` does not migrate `CompilationTemplateGroup` or
  `CompilationTemplate`: P52/P53 migrate them. A bound binding needs X2's seed shape: `seedValidGroups`
  (`forkprofile/compile_binding_test.go:74`), used by `TestRC650X2P1_ReadCells` (`:83`).

## Lead corrections to the table (13y)

- **L1 (K10, Q-X5-1) Slot delete by identity.** One helper owns the slot:
  `func (e *Ingestor) openForkCompileSlot(taskID string, leaseCtx context.Context) (closeSlot func())`. It creates the
  slot and **replaces** any existing entry (with the lease lost, a newer delivery owns the task). The returned close
  removes the map entry **only when it is still this slot** (pointer compare under the mutex). The handler calls
  `closeSlot := e.openForkCompileSlot(task.ID, leaseCtx)` right after `claimTask` succeeds, then `defer closeSlot()`. Without this, the older delivery's defer deletes the
  newer one's slot. C3 then finds no slot and skips the compile (DONE with no variants), or C4 finds none and leaks
  `NewIDs`. Pinned in P59 on the helper directly (the window between `releaseTask` and the handler's defer has no hook):
  cell "slot identity" (open A, open B for the same task, close A → B survives; close B → gone) and cell "create
  replaces" (open A, open B → the lookup returns B and C3 fills B's record). Mutants `sv-slot-unconditional-delete`
  and `sv-slot-create-keeps-old` (Terra r1 F2).
- **L1b (C3) No silent skip.** In `runForkDocument`, a missing slot logs `COMPILE-NO-SLOT` (warning, task and
  document) and skips C2. Every fork delivery creates a slot, so a missing one is never normal.
- **L2 (C2 steps 3 and 8) Size seam.** A package variable in `fork_compile_run.go`:
  `var forkCompileVectorSize = wikiMapVectorSizeResolver` (same signature). C2 uses it for **every** size: step 3 and
  the MAP store it builds with `knowledge_compile.NewWikiMapVersionStoreWithVectorSizeResolver` (step 8; the store's
  `ensureInfinityChunkStore`, `wiki_map_store.go:118`, may call the resolver on Qdrant). C2 never calls
  `putWikiActiveStates`, which hard-wires the real resolver. Pins swap the variable. An error is F1.
  This also leaves the table's open item §2.14 #8 (does the real resolver resolve for a lab fork dataset's `embd_id`?)
  as a deploy-time check with X3, not an X5 pin.
- **L3 (C3) Compile seam.** In `fork_document.go`: `var forkCompileDocument = taskpkg.CompileForkDocument`. C3 calls
  it. The `sv` pins swap it with a fake that fills the record it is given and returns errors or panics. That replaces
  the table's "test panic hook in C2" (P5.9 D12): no test hook goes into production code. D12 becomes "the fake fills
  `NewIDs` and then panics"; A5 must delete exactly those ids.
- **L4 (C7) Handle site.** C3 must pass `engine.CompileStore(engine.Get())`, not `engine.Get()`, as `Compile`. The
  inventory pin catches a swap (the `CompileStore` site count changes), so mutant `en-compile-on-source` is killed by
  `X1P2`.
- **L5 Commit split.** Two commits, so the complex-tier diff review can read the new mechanism alone:
  - A = C1, C6, the C1 rows of C7, and pins P5.12 and P5.14;
  - B = C2-C5, the rest of C7, and every other pin.

## What to build

Exactly the table's C1-C7 with K1-K11, F1-F4, D1-D13, plus L1-L4. Re-read the table rows before each change. Shapes
(the table gives the details):

- **C1** `loadCompiledState(ctx, eng, tenantID, kbID, docID)` free; the method delegates. `staleCompiledIDs(oldIDs,
  chunks)` free; the reconcile calls it and still deletes and tombstones. Same progress messages.
- **C2** `fork_compile_run.go`: `ForkCompileInput`, `ForkCompileRecord{TenantID, KbID string; NewIDs, StaleIDs
  []string}`, `ForkCompileResult`, `CompileForkDocument(ctx, in, rec)`, `DeleteForkCompileIDs(ctx, eng, tenantID,
  kbID, ids)`, and `forkCompileVectorSize` (L2). Order inside step 6: hide and stamp, fill `rec.TenantID/KbID`, append
  the non-snapshot ids, **then** `InsertChunks`. Step 8: per state, get the key, append the key when absent, then
  put. Step 8b: set `StaleIDs` last. Step 7 issues no delete. Return the F2 error only when `ctx.Err() != nil` or
  `forkrun.LeaseLost(ctx, err)`; every other step error is `CompileErr` (F1), with the record as filled so far.
- **C3** in `runForkDocument` between `replayForkMetadata` and `forkPipelineResult`: the slot lookup (L1b), the call
  through `forkCompileDocument` (L3) with `Source: engine.Get()` and `Compile: engine.CompileStore(engine.Get())`. On
  an F2 error, return it. On a `CompileErr`, log `COMPILE-FAILED`, call `e.discardForkCompileDetached(ctx, task.ID)`
  once, and continue with no variants. Then set `result.CompiledVariants`/`CompiledTaskTypes`, and drop "there are no
  compile variants" from the `forkPipelineResult` comment.
- **C4** `discardForkCompileDetached`: the fence is `slot.leaseCtx.Err() != nil` (never `LeaseLost`). Detach with 5 s,
  call the package var `forkCompileDeleter`, reset the whole record, and log `DISCARD-FAILED` on error.
  `deleteForkCompileStale(taskID)` (K11) runs under the same fence, deletes `StaleIDs`, and logs
  `STALE-DELETE-FAILED`.
- **C5** call sites exactly as the table lists them: A1c, A1d, A1e, A3 else-branch, A4 after its `LeaseLost` return,
  A5 in the nested recover. K11 goes in the DONE branch **before** `publishPendingCompileEvent` (`:1118`). The slot is
  created in the RUNNING branch right after `claimTask` succeeds (`:727`), with `leaseCtx` and an empty record. Its
  deferred identity delete (L1) is registered there.
- **C6** `overlayTemplateConfig`: K8.
- **C7** TSV rows only as the inventory pin's failure lists them. Any other row change: stop.

## Pins

| Id | Tier, file | Cells |
|---|---|---|
| P51 | unit `task/rc650_x5_test.go` | not bound (no profile; fork mode off; bound with every template of the group invalid) → zero result, **no engine call** on either handle |
| P54 | unit `task/rc650_x5_test.go` | C2 on recording fakes (Source: `Search` only; Compile: `CreateChunkStore`, `Search` snapshot, `InsertChunks`, MAP get/put as the store calls them) + sqlite binding + mock resolvers. Cells: inserted rows all have a compile kwd (K2, no source row); params carry `compilation_template_id` and `llm_id`, and no `wiki_incremental`; a structure template returns no state and no error; F1 at each step (binding, source, size, store create, compiler, insert, MAP get, MAP put) → `CompileErr`, nil error; F2 by a cancelled ctx (plain, and with a cause) → error, no `CompileErr`; F3 inner deadline → F1; **partial insert** (the fake persists the first batch, then errors) → every attempted id is in `NewIDs`; a new MAP key is in `NewIDs`, an existing one is not; D13: F1 at the MAP put → `StaleIDs` empty; success → `StaleIDs` = snapshot ids not rewritten; **no `DeleteChunks` call on either handle** (the table's P5.14 second half: the fork path issues no delete before DONE) |
| P513 | unit `task/rc650_x5_test.go` | K3: `lang` = the dataset language; empty language → the component default |
| P514 | unit `task/rc650_x5_test.go` | K6: `staleCompiledIDs` = the reconcile's former stale set on cells (all kept, some stale, none old); the pipeline reconcile still deletes the same ids and appends tombstones |
| P512 | unit `knowledge_compiler/rc650_x5_test.go` | K8 cells as the table's P5.12 |
| P55 | unit `service/rc650_x5_test.go` | C3 through `forkCompileDocument` and a fork-runner fake: success → the staged event carries the variants and task types; `CompileErr` → `COMPILE-FAILED`, one discard of the record's `NewIDs` (recording `forkCompileDeleter`), DONE, nothing staged; F2 error → `runForkDocument` returns it; **no slot → no compile call, `COMPILE-NO-SLOT` logged** |
| P59 | unit `service/rc650_x5_test.go` | through `handleAndExecute` with `useRunLocks`: D1-D6 (each site deletes exactly `NewIDs`), D7 (fence: renew false = lease lost, root cancel = shutdown, and **user stop, then lease lost, then the discard**: no delete), D8 (not fork: no deleter call), D9 (deleter error: logged, status unchanged; on F1 still DONE), D10, D11 (DONE → stale delete of exactly `StaleIDs`, **before** the publish: a publish observer sees the delete already issued; fence → none), D12 (the fake fills `NewIDs` and panics → A5 deletes them), D13 (F1 after a write: one discard, no stale delete at DONE), record reset (a second site deletes nothing; K11 after a discard deletes nothing), **slot identity** and **create replaces** (L1, on `openForkCompileSlot` directly), "discard, then the status write fails" → redelivered and recompiled |
| P511 | unit `service/rc650_x5_test.go` | source scan of `ingestion_service.go` and `fork_document.go`: call counts per function as the table's P5.11 (`discardForkCompileDetached(`: `runTask` 4, `failVisionGenerationChanged` 1, `settleMessage` 1, `runForkDocument` 1; `deleteForkCompileStale(`: `runTask` 1); in `handleAndExecute`, exactly one `openForkCompileSlot(` call, positioned after `claimTask(` and before `executeTaskWithHeartbeat(`, and one `defer closeSlot()` |
| P52 | qdrant `task/rc650_x5_qdrant_integration_test.go` | bound wiki template on the router via `x1bSetup` and `env.fork`: compiled rows in the compile collection, wiki rows hidden (`available_int: 0`); **no source row and no nav row in the compile collection**; MAP rows exist for D; snapshot rows planted with `env.plantC` that this attempt does not rewrite are listed in `StaleIDs` and **still present** after C2 |
| P53 | qdrant same file | bound structure template: rows visible, the variant named, no error for the missing state, no nav row |

Every commit-B pin is RED on base because the code does not exist: confirm RED by the build error in the step-5 log
(the STOP line names the log; the error is in it). P512 compiles on base: its RED is a FAIL line, observed in step 4
before C6 is written (Terra r1 F8).

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`, `WT=/home/jo/rf/ragflow_go-rc650x5`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc650x5-evidence`.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh $WT spike/go-qdrant-rc1 $S/rc650x5_anchors.txt` | no `DONE` line |
| 2 | Impact, in `$WT`: `codegraph callers loadDocumentCompiledState`, `codegraph callers reconcileDocumentCompiledProducts`, `codegraph callers overlayTemplateConfig`, `codegraph callers runForkDocument`, `codegraph callers claimTask`, `codegraph callers putWikiActiveStates` | a fact above is wrong: report it in the fixed shape and stop |
| 3 | Read the table (`docs/develop/audits/rc650_x5_cell_table.md`, whole) and the anchored sites, one `Read` per region: `fork_document.go:260-345`, `ingestion_service.go:640-790`, `:955-1000`, `:1040-1150`, `:1300-1345`, `:1495-1520`, `:1640-1690`, `pipeline_executor.go:820-1175`, `knowledge_compiler_wiring.go:198-282`, `:640-760`, `component.go:105-310`, `:361-400`, `fork_compile.go`, `forkprofile/compile_binding.go`, `engine/qdrant/chunkstore.go:380-415`, `knowledge_compile/wiki_map_store.go:60-120`, `engine/compile_sites_test.go:20-40`, `:290-340` | none |
| 4 | Commit A (L5): write P512 first and run `bash $S/x5_gate.sh unit kc` (RED: a FAIL line of P512; copy it). Then C1, C6, the C1 TSV rows and P514. Run `bash $S/x5_gate.sh go`, `unit tk`, `unit kc`, `unit en`. `unit kc` and `unit en` must print `ok`. `unit tk` cannot print `ok` before commit B (its other pins are missing): it must STOP with `missing=` naming only X5P51 X5P54 X5P513 and a package verdict `ok`, and its log must show `--- PASS: TestRC650X5P514_` (Terra r1 F4). Commit A staged by name: "fix(ingestion): RC-650 X5a share the compiled-state helpers; wiki mode overlay (K8)" | a STOP other than missing X5 pins of commit B: fix (at most three cycles), then stop |
| 5 | Write the commit-B pin files. `bash $S/x5_gate.sh unit tk`: expect a STOP with a build error naming the missing symbols (RED). Copy the error line to the report | the STOP is something else: fix the fixture (at most three cycles), then stop |
| 6 | Write C2-C5 with L1-L4 and the C7 rows | none |
| 7 | `bash $S/x5_gate.sh go`, then `bash $S/x5_gate.sh unit` (all four keys) | any STOP: fix, rerun 7 |
| 8 | `bash $S/x5_gate.sh qdrant` | STOP: fix, rerun 8 |
| 9 | Commit B, staged by name (the allowlisted files): "fix(ingestion): RC-650 X5 compile a bound fork document after its run; attempt-scoped discard and stale delete at DONE". The body names the slot, the fence, the record and K11. Trailers on both commits: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and `Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3` | `git status --porcelain --untracked-files=no` not empty |
| 10 | Write the mutants below as patches: edit, `git -C $WT diff > $EV/mutants/<id>.patch`, `git -C $WT checkout -- .` | none |
| 11 | `bash $S/x5_gate.sh mutants` | SURVIVED or PARTIAL: strengthen the pin, amend commit B (or A for its pins), rerun 7-11. INVALID: fix the patch |
| 12 | Report | none |

**Stop rule.** At most three fix-and-rerun cycles on one step. After the third failure, stop and report that step in
the fixed shape: UNIT, VERDICT, REASON, EVIDENCE (log lines), SCOPE. Never edit the gate scripts. If a gate step itself
is wrong, as opposed to your change, report it and stop.

**Mutants** (id = file name; the prefix picks the package run; every listed cell must fail).

| id | Mutation | Must fail |
|---|---|---|
| `tk-no-source-filter` | keep every output row (no compile-kwd filter) | P54 |
| `tk-record-after-insert` | append `NewIDs` after `InsertChunks` returns | P54 (partial insert) |
| `tk-stale-early` | set `StaleIDs` before the MAP puts | P54 (D13) |
| `tk-map-key-unrecorded` | no per-key get; new MAP keys not recorded | P54 |
| `tk-wiki-incremental` | pass `wiki_incremental: true` | P54 |
| `tk-one-state-check` | fail when a template returns other than one state | P54 (structure cell) |
| `tk-f2-swallowed` | a cancelled ctx becomes `CompileErr` | P54 |
| `tk-step7-deletes` | call the reconcile's delete at step 7 | P54 |
| `tk-not-bound-engine` | the snapshot read runs before the bound check | P51 |
| `tk-lang-dropped` | no `lang` input | P513 |
| `tk-stale-set-changed` | `staleCompiledIDs` also drops the last new id from the stale set | P514 |
| `kc-mode-casefold` | compare `mode` case-insensitively | P512 |
| `kc-mode-over-plan` | `mode` applied even when `plan`/`no_plan` is set | P512 |
| `sv-no-fence` | C4 ignores the fence | P59 |
| `sv-fence-leaselost` | the fence uses `forkrun.LeaseLost(leaseCtx, nil)` instead of `Err()` | P59 (shutdown cell) |
| `sv-slot-unconditional-delete` | the deferred delete removes the entry whoever owns it | P59 (slot identity) |
| `sv-slot-create-keeps-old` | the create keeps an existing entry (`LoadOrStore` shape) | P59 (create replaces) |
| `sv-no-reset` | C4 leaves the record after the delete | P59 |
| `sv-a3-no-discard` | A3's call removed | P59, P511 |
| `sv-a5-no-discard` | A5's call removed | P59, P511 |
| `sv-k11-after-publish` | K11 moved after `publishPendingCompileEvent` | P59 |
| `sv-k11-no-fence` | K11 without the fence | P59 |
| `sv-slot-before-claim` | the slot create moved before `claimTask` | P511 |
| `sv-f1-no-discard` | C3 does not discard on `CompileErr` | P55, P511 |
| `sv-no-slot-compiles` | a missing slot compiles with a throwaway record | P55 |
| `sv-no-variants` | C3 does not set `CompiledVariants` | P55 |
| `en-tsv-row` | delete one X5 row from `compile_sites.tsv` | X1P2 |
| `en-compile-on-source` | C3 passes `engine.Get()` as `Compile` | X1P2 |
| `tq-no-hidden` | skip `markCompiledProductsHidden` | P52 |
| `tq-insert-on-source` | C2 inserts on `in.Source` | P52, P53 |

## Scope

The gate's allowlist: `ingestion/task/{pipeline_executor.go, fork_compile_run.go (new), rc650_x5_test.go,
rc650_x5_qdrant_integration_test.go}`, `ingestion/service/{fork_document.go, ingestion_service.go, rc650_x5_test.go}`,
`component/knowledge_compiler/{component.go, rc650_x5_test.go}`, `engine/testdata/compile_sites.tsv`. Nothing else.
A needed change anywhere else is a design change: stop and report it.

## Report

Fixed shape per failure (UNIT, VERDICT, REASON, EVIDENCE, SCOPE). Otherwise:
- both commit ids;
- the gate's lines of steps 4 (including the expected `unit tk` STOP), 7, 8 and 11, verbatim;
- the RED line of step 5;
- the mutant table;
- "Brief challenges";
- **two read-only answers** for the table's open items:
  - are compiled ids deterministic across attempts (read the component's id generation; cite the line)?
  - can any of the four variants emit a navigation row (`IsNavigationRow`)?
- one line per Q-X5-1..5 naming the code line your change relies on;
- the trial numbers you can see (tool calls, wall time, pins and cells, mutants, STOPs).

## Review record

Terra r1 (`rc650_x5_brief_review_terra_r1.md`): ACCEPT-WITH-EDITS, folded in 13y. F1 (`tk-step7-deletes` → P54 only),
F2 (create-replaces cell and mutant), F3, F4 and F8 are folded above. F7 is resolved by dropping `tk-lease-swallowed`:
a lost lease cancels the run context with its cause, so `ctx.Err() != nil` already routes it to F2. The `LeaseLost`
term stays in the F2 rule for an error-only report, but no `task`-package cell can isolate it. F5 (the scope check skips
`docs/`) and F6 (the mutant restore cleans `internal/`) are accepted as in x9: step 9's guard and the `go` step cover
them. Lead additions in the same fold: L1 names the helper, L2 covers the MAP store. No second brief round
(ACCEPT-WITH-EDITS).

## Base dry run (lead)

`CHECK_NAMES=0 x5_gate.sh go|unit|qdrant` on `3c53e14a40` (13y): `go` touched none; `unit-tk`, `unit-sv`,
`unit-kc`, `unit-en` whole package `ok`; `qdrant-tq` whole package `ok` under tag `integration`, with 2 SKIPs, both
pre-existing and outside X5 (`TestPipelineExecutor_Run_RealPDF_ProducesIndexedChunks`, `TestVisionSeamCapture`). The
`x1b`/`x4` qdrant pins ran and passed, so qdrant-go is reachable. No `QD_SKIP` entry is needed. With
`CHECK_NAMES=0` the "pins PASS" text in an `ok` line lists the expected pins without checking them; with the default
`CHECK_NAMES=1` each pin needs its PASS line.
