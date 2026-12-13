# RC-650 X5 implementer brief + x5_gate.sh review, Terra r1 (2026-12-13)

Reviewer: codex gpt-6.1-terra, reasoning high (profile: default; codex 0.177.4, read-only sandbox, exit 0), findings
verified and re-graded in-model. Codex's own CodeGraph calls failed inside its sandbox (`SQLITE_CANTOPEN` on the
worktree index); the impact check below was run by the wrapper agent outside the sandbox.

Scope: `docs/develop/audits/rc650_x5_implementer_brief.md` and `docs/develop/audits/scripted_steps_20261212/x5_gate.sh`
at main `3925b753f5`; code read in `/home/jo/rf/ragflow_go-rc650x5` (`3c53e14a40`). The cell table design and
Q-X5-1..5 were not re-reviewed. No gate, build or test was run.

## Impact checked (codegraph CLI in /home/jo/rf/ragflow_go-rc650x5)

- Codex's 48 codegraph queries (node/callers/callees/impact) all failed with `SQLITE_CANTOPEN` inside its read-only
  sandbox, so Codex's findings rest on source reads only. The queries below were run by the wrapper agent.

- `codegraph callers executeTaskWithHeartbeat`: `handleAndExecute` (:777) and `executeTask` (:959).
- `codegraph callers executeTask --file internal/ingestion/service/ingestion_service.go`: 9 call sites, all in
  `execute_task_test.go`, `execute_task_ack_test.go`, `real_consumer_pipeline_test.go`, `ingestor_lifecycle_test.go`
  (no production path runs a fork task outside `handleAndExecute`, so "every fork delivery creates a slot" holds).
- `codegraph callers runForkDocument`: `defaultRunDocumentTask` (:1531) only.
- `codegraph callers claimTask`: `handleAndExecute` plus tests (`execute_task_ack_test.go`, `fork_document_test.go:283`,
  `fork_admission_test.go:74`).
- `codegraph callers runTask --file .../ingestion_service.go`: one production site, :997 (the `settleMessage` body
  in `executeTaskWithHeartbeat`); the rest are `run_task_test.go` and other tests.
- `codegraph callers HoldRunLease`: `leaseForkRun`, `handleForkEnrichment`, `HoldGuard` (purge), sweep, tests.
- `codegraph callers loadDocumentCompiledState` → `processOutput` (:483); `reconcileDocumentCompiledProducts` →
  `processOutput` (:504); `overlayTemplateConfig` → `Invoke` + `TestOverlayTemplateConfigPlanPrecedence`;
  `putWikiActiveStates` → `replaceLockedDirtyWikiProducts` (:639), `processOutput`; `markCompiledProductsHidden`
  (:825) → tests and the executor.
- Literals by grep/Read: `SetDepsResolver`/`SetGroupResolver`/`SetTemplateResolver` (deps.go:276/310/356),
  `knowledge_compiler_wiring.go:85-95`, `component_test.go:198/1261`, `fork_run_lease_context_test.go:169-197`,
  `rc650_x1b_qdrant_integration_test.go:36-75, 248-270`, `forkrun/lease.go:60`, `knowledge_compile/event.go:84-120`,
  `engine/compile_sites_test.go:1-60`.

## Findings

### F1 `tk-step7-deletes` maps to P514, whose brief row cannot see the mutant

- UNIT: gate MUT_CELLS / brief mutant table / brief P514 row
- VERDICT: MAJOR (VERIFIED)
- REASON: the gate requires every listed cell to fail. The mutant adds a delete to C2's step 7 (`fork_compile_run.go`,
  commit B). P514 as the brief's row defines it (commit A) tests only `staleCompiledIDs` and the pipeline reconcile; it
  never calls C2, so it passes under the mutant and the run ends PARTIAL. The table's P5.14 has a second half, "the
  fork path issues no delete before DONE" (cell table P5.14), which the brief's P514 row drops while the mapping still
  needs it. Step 11 lets the implementer strengthen P514 in commit B (same file as P54), so the gate is not
  unsatisfiable, but as briefed it costs a STOP cycle. P54's "no `DeleteChunks` call on either handle" cell already
  kills the mutant (inference from the brief's P54 row; the pin is not written yet).
- EVIDENCE: brief:128 (P514 cells), brief:126 (P54 "no DeleteChunks call"), brief:175, gate:53
  (`[tk-step7-deletes]="X5P54 X5P514"`), gate:174-177 (PARTIAL → bad=1).
- SCOPE: either map `tk-step7-deletes` to `X5P54` only (brief row and gate:53), or restore the table's "fork path
  issues no delete before DONE" cell to the brief's P514 row (written in commit B).

### F2 "create replaces" (L1) has no pin cell and no mutant

- UNIT: brief L1 / P59 slot-identity cell / mutant table (wrapper-added finding, not Codex's)
- VERDICT: MAJOR (VERIFIED against the code; the gap is in the pin spec)
- REASON: L1 needs both halves: create replaces an existing entry, and the defer deletes only its own pointer. P59's
  "slot identity" cell and `sv-slot-unconditional-delete` pin only the delete half. A plausible wrong implementation,
  create-if-absent (`sync.Map.LoadOrStore`, or `if _, ok := m[id]; !ok`), passes every listed cell: in the window
  L1 describes, delivery 2's create keeps delivery 1's slot, delivery 1's identity delete then removes it, and
  delivery 2 runs with no slot (C3 `COMPILE-NO-SLOT`, DONE with no variants; C4 has no record). The window is real:
  `releaseTask` is the first-registered defer in `executeTaskWithHeartbeat` (:970) and runs before that function
  returns to `handleAndExecute`, whose deferred slot delete and `releaseRun` (:677) run after; a second delivery whose
  lease was granted after the loss can pass `claimTask` (:1500-1507) in between.
- EVIDENCE: ingestion_service.go:677, :727, :777, :964-970, :1500-1515; brief:70-74, :131, :183.
- SCOPE: brief P59 cell list (add "an existing slot under the task id → the new delivery's create replaces it and its
  record is the one C3/C4/K11 use"), brief mutant table and gate MUT_CELLS (add e.g. `sv-slot-create-keeps-old` →
  `X5P59`).

### F3 Hard fact: `InitKnowledgeCompilerDeps` does not install the resolvers

- UNIT: brief "Compiler fakes" hard fact (brief:49-54, also :65-66)
- VERDICT: MINOR (VERIFIED)
- REASON: lines 92-94 are in the package `init()`, not in `InitKnowledgeCompilerDeps` (:85-89, which only sets
  `kcWiringDeps.DB/SourceEngine/Engine`). Copying `installMockDeps`' shape as told restores the resolver to `nil`
  (component_test.go:203), which in the `task` package leaves later tests of the whole-package run with no deps
  resolver; calling `InitKnowledgeCompilerDeps` does not reinstall it. The task-package precedent restores with
  `kc.SetDepsResolver(newKnowledgeCompilerDepsResolver())` (knowledge_compiler_wiki_reconcile_test.go:213). A wrong
  restore would surface as a loud whole-package FAIL, so it costs a cycle rather than hiding a defect.
- EVIDENCE: knowledge_compiler_wiring.go:85-95; component_test.go:198-204, :1261-1271;
  knowledge_compiler_wiki_reconcile_test.go:209-213.
- SCOPE: brief hard-fact wording: "installed by the package `init()` (:91-94)"; in `task` tests restore with
  `newKnowledgeCompilerDepsResolver()` / `newKnowledgeCompilerTemplateResolver()` / `newKnowledgeCompilerGroupResolver()`,
  never `nil`.

### F4 Step 4 cannot yield the `ok` line the report asks for

- UNIT: brief step 4 / Report
- VERDICT: MINOR (VERIFIED)
- REASON: with `CHECK_NAMES=1`, `unit tk` at commit A STOPs on missing X5P51/X5P54/X5P513 (gate:45, :74, :144). The
  step's guard allows that STOP, but the Report asks for "the gate's `ok` lines of steps 4". P514's PASS shows only as
  its absence from `missing=` in the STOP line or in the log. Same for step 5: the STOP line does not carry the build
  error; it is in the named log.
- EVIDENCE: brief:149, :150, :209; gate:45, :74-77, :144.
- SCOPE: brief steps 4-5 and Report wording (for tk at step 4, report the STOP line with `missing=X5P51 X5P54 X5P513`
  and `fail=0`; for step 5, the build-error line from the log).

### F5 Scope check exempts `docs/`

- UNIT: gate `go` step (gate:120) vs brief Scope "Nothing else" (brief:198-203)
- VERDICT: MINOR (VERIFIED; Codex graded MAJOR, downgraded)
- REASON: `':!docs'` is excluded from both tracked and untracked enumerations (x9_gate.sh:124 precedent), so the gate
  does not enforce "nothing else" for `docs/`. Step 9's tracked-clean guard still catches an unstaged tracked docs
  edit; only an untracked docs file escapes. No code path is affected.
- EVIDENCE: gate:120; brief:31, :198-203; x9_gate.sh:124.
- SCOPE: brief Scope sentence (state the docs exemption) or the gate's pathspec.

### F6 Mutant restore runs `git clean -fq -- internal`

- UNIT: gate `mutants` (gate:158, :171)
- VERDICT: MINOR (VERIFIED; Codex graded MAJOR, downgraded)
- REASON: the pre-check ignores untracked files and the restore deletes untracked, non-ignored files under
  `internal/`. In this flow the `go` step (step 7) already STOPs on any untracked non-allowlisted file under
  `internal/` before commit B, so a victim file is unlikely; x9_gate.sh:182 has the same line.
- EVIDENCE: gate:158, :171; x9_gate.sh:182.
- SCOPE: gate preflight (also refuse untracked files under `internal/`), optional.

### F7 `tk-lease-swallowed` survives a P54 lease-lost cell built on a cancelled ctx

- UNIT: brief P54 "F2 by ... a lease-lost cause" cell / mutant `tk-lease-swallowed` (wrapper-added)
- VERDICT: MINOR (VERIFIED)
- REASON: the F2 rule is `ctx.Err() != nil || forkrun.LeaseLost(ctx, err)`. If the cell passes a ctx cancelled with
  the lease-lost cause, `ctx.Err()` is already non-nil and removing the `LeaseLost` clause changes nothing: the mutant
  survives. It dies only with a live ctx and a step error wrapping the lost-lease cause. `errLeaseLost` is unexported
  (lease.go:22), but a `task` test can obtain it: `forkrun.HoldLease` (lease.go:53, exported) with a fake `Lock` whose
  renew fails yields a ctx whose `context.Cause` wraps it; a fake step returns that cause while C2 runs on a live ctx.
  The mutant run would show SURVIVED and step 11 allows strengthening inside SCOPE, so this costs a cycle, not
  correctness.
- EVIDENCE: forkrun/lease.go:22, :53, :60-61; brief:101-104 (F2 rule), :126, :174.
- SCOPE: brief P54 cell wording: "lease-lost cause: live ctx, the step error wraps `context.Cause` of a lapsed
  `forkrun.HoldLease` ctx".

### F8 "Every pin is RED by build failure" does not hold for P512

- UNIT: brief:136 / P512
- VERDICT: MINOR (VERIFIED)
- REASON: `overlayTemplateConfig` (component.go:361) and `common.Param.Plan` (types.go:71) exist on base, so a P512 test
  compiles there and is RED by a FAIL line (the `mode: topic` cell), not by a build failure. Step 5 checks RED only for
  the tk commit-B pins; P512's RED is never observed.
- EVIDENCE: component.go:361-385; knowledge_compiler/common/types.go:67-71; brief:136-137, :149-150.
- SCOPE: brief:136 wording (P512 RED by FAIL of the topic cell on base, optional to record).

## Verified clean

- Claim release order: `releaseTask` deferred at :970 inside `executeTaskWithHeartbeat` (:964), which returns before
  `handleAndExecute`'s `defer releaseRun()` (:677). `leaseForkRun` → `forkrun.HoldRunLease` at fork_document.go:332-343.
  L1's window exists (see F2); "create replaces + delete by pointer identity" is sound: the claim keeps two deliveries
  out of the run at once, so a replace can only hit a slot whose delivery is past `releaseTask`.
- One goroutine: `settleMessage` calls `body(taskCtx.Ctx)` directly; the body calls `runTask` (:997) →
  `defaultRunDocumentTask` (:1518) → `runForkDocument` (call at :1531, definition fork_document.go:266), whose body
  (:266-325) starts no goroutine (`runner.Run` is called inline). The recover (:1307-1344) is on the same goroutine.
  The `go` statements in the two files (`consumeLoop`, `memoryTaskReconcileLoop`, `compileLoop`, `workerLoop`,
  `pollCancel` :979 and its `checkOnce` :1429, the shutdown waiter :1740, the purge sweep fork_document.go:370) do not
  run the task body. `runTask`'s own body (:1040-1125) was read only around the DONE branch (:1100-1125).
- Resolver setter lines (deps.go:276/310/356), `installMockDeps`/`installVariantTemplateResolver` lines,
  `wikiMapVectorSizeResolver` (:732-742, returns `func(context.Context) (int, error)`, L2 var has the same signature).
- Fixtures: `TestLostRunLeaseCancelsTheRunningAttempt` :169 with synctest, `fakeForkLock{acquire: true, renew: false}`
  (:181), `runDocumentTask` override (:184), `handleAndExecute(nil, handle)` (:197); `x1bSetup` :48 (skips without
  both env vars; `env.dataset`/`env.fork`/`plantC`/`plantS` are methods); `TestRC650X1BB4` :248-270. Note: `x1bSetup`
  migrates only `Knowledgebase` and `ForkDatasetProfile` (:65); the bound check reads `CompilationTemplateGroup` and
  `CompilationTemplate` (internal/forkprofile/compile_binding.go:103, :109), so P52/P53 must migrate those tables
  themselves.
- `TestRC650X1P2_SiteInventory` exists at internal/engine/compile_sites_test.go:290 (the gate's X1P2 name matches).
- `sv-fence-leaselost`: `LeaseLost` tests `context.Cause == errLeaseLost` (lease.go:60-61), so a root cancel (cause
  `Canceled`) slips through the mutant's fence; the shutdown cell kills it.
- `en-compile-on-source`: the inventory keys sites `path::func::form::n` with `CompileStore` a tracked helper
  (compile_sites_test.go:38), so dropping the `CompileStore` call leaves a TSV row without a site; X1P2 kills it.
- `sv-k11-after-publish`: a publish observer is installable with `knowledge_compile.SetScheduler` (event.go:98;
  precedent run_task_test.go:21); the D11 cell must stage non-empty variants or `publishPendingCompileEvent` returns
  before publishing (:1678).
- Gate tables: ALLOW equals the brief's Scope list (10 files); UNIT_PINS/QD_PINS equal the pin table ids; MUT_CELLS
  has the same 30 ids and cells as the brief's mutant table; `cells_re` selects top-level tests so subtests run.

## Tests touched

None (documents only).

## Verdict

ACCEPT-WITH-EDITS. Fix before hand-over: F1 (a listed mutant cell the briefed pin cannot fail; one-token gate edit or
one restored cell) and F2 (a plausible wrong slot create passes every cell). F3-F8 are wording or hygiene. Codex's
REJECT rested on F1 as BLOCKER plus F5/F6 as MAJOR; after verification F1 is MAJOR (step 11 allows strengthening the
pin) and F5/F6 are MINOR. F2, F7 and F8 were added by the wrapper agent.
