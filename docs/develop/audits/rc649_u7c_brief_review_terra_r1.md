# RC-649 U7c implementer brief — review r1 (Terra)

- Reviewer: codex gpt-6.1-terra, reasoning high (profile: default; newest app binary 0.177.4), first pass (raw
  output: 3 Mediums + REWORK); then the codex-code-reviewer agent verified each against `git show 9fbe41cb2f:<path>`
  and added its own. Origin is tagged per finding: [Terra], [Terra, downgraded], [agent].
- Scope: commit 81fb577532 — `docs/develop/audits/rc649_u7c_implementer_brief.md`,
  `docs/develop/audits/scripted_steps_20261212/u7c_gate.sh`, `docs/develop/audits/scripted_steps_20261212/u7c_anchors.txt`;
  against design `rc649_u7_design_20261214.md` B3 (:301-352), B5, B7 (:427-488) and enumeration §3-4.
- Not run: no build, no test, no mutant, no gate subcommand, no MySQL probe. Anchors were not re-checked
  (lead: 57/57). The U7 worktree was not read directly; code read only at 9fbe41cb2f. Codex left the tree unchanged.

## Findings

### F1 — High (SUSPECTED) [agent] — Cell T4m (`di`), revert fallback on MySQL
- VERDICT: as specified, T4m likely cannot pass on a correct implementation.
- REASON: the restore tx runs `UPDATE document … WHERE id=? AND status=<new>` (row X lock) and then `EnqueueTx`'s
  `SELECT … FOR UPDATE` on the kc row, which waits on the holder. At the 2 s bound go-sql-driver/mysql v1.7.0 cancels by
  closing the socket (no `KILL QUERY`); the server thread stays in the InnoDB lock wait and keeps the document row lock
  until `innodb_lock_wait_timeout` (50 s on lab MySQL 8.4.5) or until the holder releases. The fallback's autocommit
  restore then waits on that same document row and fails at its own 2 s bound -> "both failed": status stays 0, no store
  restore, so the holder (released only "when the text double's restore write runs") is never released inside the test.
  Production is unaffected in outcome (30 s fallback bound outlasts the remaining ~20 s of a 50 s wait), only the
  2 s test timing breaks.
- EVIDENCE: brief :266 (holder released at the store restore); brief :159-164 (restore tx then fallback, both
  `statusRevertTimeout`); `go.mod:44` `github.com/go-sql-driver/mysql v1.7.0`; `kc/scheduler.go:417` (FOR UPDATE on
  tx after the document UPDATE); design :37 / u9_design.md:53 (8.4.5, lock wait 50 s).
- SCOPE: brief T4m row (and its Expected); optionally a 20-line probe before the cell. Fix options: release the
  holder when the fallback starts (a one-shot `Before("gorm:update")` on `document` armed after the restore tx
  failed) — the zombie then acquires, fails its reply and rolls back, the fallback proceeds; the mutant
  `di-u7c-shared-restore-ctx` is still killed (fallback on the expired ctx fails at once). This variant passes whether
  or not the server drops the abandoned tx's lock promptly, so it can be folded without a probe. Or probe first and
  record the observed lock retention.

### F2 — Low [Terra F2, downgraded from Medium] — Cell T7, notify count
- VERDICT: T7 cannot catch a missing (or doubled) `after()`.
- REASON: "at least one notify" passes an implementation that `continue`s out of a revert branch without running the
  toggle's `after()` (the revert's own notify still arrives, correctly ordered). The brief requires `after()` once on
  every exit (:150, :156). Effect is wake-up latency only (workers poll 2 s), hence Low.
- EVIDENCE: brief :263; `kc/scheduler.go:432-442,965-975` (every `after` calls `mq.PublishKnowledgeCompile`).
- SCOPE: T7 Expected: exactly 1 notify in (a), exactly 2 in (b); a mutant `du-u7c-toggle-after-skipped-on-revert`
  (gate MUT_CELLS + brief table) if the lead wants it pinned.

### F3 — Low [Terra F1, downgraded from Medium] — Cell T2(b), per-document commit not observed
- VERDICT: T2(b) and `du-u7c-batch-one-tx` catch one outer tx without savepoints, but not an outer tx with
  per-document savepoints whose store writes run after the batch commit; the binding "one short tx per document"
  (:49) is then unpinned.
- REASON: T2(b) observes only end state (doc-1 toggled, doc-2 unchanged), which the savepoint form also produces; T1's
  backlog-length-at-store-write also passes when store writes follow the batch commit.
- EVIDENCE: brief :254 (T2 assertions), :320 (mutant only without savepoints), :45-50 (binding).
- SCOPE: brief T2(b) row (+ optionally a savepoint mutant in the gate). Observation that works on shared-cache sqlite:
  `locktest.Record` in T2(b) and assert two transaction groups (`AssertSequences` with two `document,
  knowledge_compile_docs` sequences); the savepoint/outer-tx form yields one group. Do NOT read `document` from
  another connection inside doc-2's failing insert: doc-2's open tx holds the shared-cache table lock (brief :101-104),
  so that read errors even on a correct implementation.

### F4 — Low [Terra, Q4 note] — T4b2 fallback route contradicts the gate rules
- VERDICT: the brief's permitted fallback for T4b2 ends in a STOP the implementer cannot clear.
- REASON: the brief lets the implementer "move the cell to `di`" (:259), but `CELLS[du]` and the `du-` mutant key fix
  it in `du`, and the implementer may not edit the gate (:307); a `di` T4b2 shows up as a missing `du` cell.
- EVIDENCE: brief :259, :307; `u7c_gate.sh:46,68`.
- SCOPE: brief :259 — "stop and report; the lead moves T4b2 to `di` in the gate" (or pre-place both).

### F5 — Low [agent] — T3m seed under-specified
- VERDICT: T3m can be built with a seed that makes (i) fail on a correct implementation.
- REASON: T3m (:265) says "doc-1 at status 1" with no engine and no `chunk_num`. With `chunk_num > 0` and a nil engine
  the batch toggle takes the nil-engine revert, whose restore tx appends `doc_enabled` (step 4.5 drops the nil-engine
  early return): (i) reads `[doc_completed, doc_disabled, doc_enabled]` and the toggle reports an error.
- EVIDENCE: `internal/service/document/document_dataset_update.go:131-134` at 9fbe41cb2f (nil engine -> revert);
  brief :168-170.
- SCOPE: brief T3m row: seed `chunk_num` 0.

## Killed / not a defect
- Terra F3 (T3m does not run the consumer): the "processed reading the new status" outcome follows from the asserted
  order (the completion's `EnsureScheduled` waited until the toggle committed, so its event commits after status 0);
  the mutant is killed by the wait assertion. Not a defect that changes what gets built.

## Named questions
- Q1: Mutant-to-cell assignments hold statically for T1, T2(a/b) (simple one-tx form), T3 (base stub still runs the
  lookup + `publishEntry`), L1t (locktest records FOR clause on sqlite, `document` -> `knowledge_compile_docs`),
  T4a, T4b, T4b2, T4c, T4c2, T4d, T3m. Gaps: F3 (T2(b) savepoint form), F2 (T7 count). T4b2 injection looks feasible
  on shared-cache sqlite (the fallback's implicit BEGIN is deferred and holds no table lock when the callback's other
  connection writes; the callback must disarm itself or use `Exec` to avoid recursion). T4m: F1.
- Q2: Sweep confirmed at 9fbe41cb2f: publisher installers in `internal/service/document` are rc653 (S10 family),
  rc649Publisher (cleanup, x7, bump-lock, two qdrant integration files), N1b, publisher_init, F1c delete fence; only
  S10 family and x7 P78f/P710p/P711t reach a toggle; handler and fork-update tests install none. The three integration
  files using rc649Publisher call no toggle. x7 toggle assertions filter by prefix (`x7With`). No `EnqueueTx` caller
  exists outside the U7c sites at base, so the role addition adds no log line elsewhere. Indirect toggles checked:
  x7/cleanup `forkPatch` bodies (`forkResetBody`, `fork_reset_test.go:26`, and the ocr_override body) carry no
  status, so `UpdateForkDocument` (:210 status branch) is not reached; `wantEvents`/`p.events` assertions are on
  delete/clear tests only; the one `pub.err` test (`rc649_cleanup_test.go:628`) is a delete; P711t (read to its end,
  :809) asserts only message text and status.
- Q3: Deletions are caller-free after the brief's edits (git grep at 9fbe41cb2f: only the named sites, no test uses
  `statusRevertPublishTimeout`). Revert step list matches B3 (restore tx, fallback, both-failed exit with no event,
  RowsAffected==0 either form, nil-engine special case dropped, store restores on own bound, fallback event after).
  `knowledge_compile_status.go` will lose its `common`/`zap` uses (compiler will say).
  `internal/engine/testdata/compile_sites.tsv` keys rows by function::call::ordinal, not line; the
  `documentKnowledgeCompileTypes` row is unchanged and the deleted publishers had no engine call (brief :88 holds).
- Q4: ALLOW = brief Scope; CELLS/CITED/MUT_CELLS = brief tables; keys/tiers consistent. All 13 base CITED names exist
  exactly once at 9fbe41cb2f (`git grep "^func <name>("`), in the keyed packages (document; kcu names in
  `kc/rc653_u5_test.go:162,173,370`); the 14th, `TestRC653S10f_BothRestoresFailLeaveNoRevertEvent`, is the re-map's
  new name (brief :202). Only mismatch: F4.

## Impact checked
- `BatchUpdateDocumentStatus`, `updateDocumentStatusOnly`, `revertStatusToggle`, `publishKnowledgeCompileStatusChange`,
  `publishKnowledgeCompileStatusEvent`, `publishRevertedStatus`, `PublishEnabled/Disabled`: codegraph CLI in the u7
  worktree (Codex) + git grep at 9fbe41cb2f (agent). Callers as listed in brief :65-88; confirmed.
- `EnqueueTx` / `mysqlScheduler.EnqueueTx` / `appendLocked` / `notify` / `FakeScheduler.EnqueueTx`: read at base;
  no production caller of `kc.EnqueueTx` at base.
- Publisher installers: git grep `SetScheduler(|InitializePublisher(` over all `*_test.go`, crossed with toggle
  entry points. Serena was not used (gap for method values; the toggle methods are not passed as values in the grep).

## Verdict
REWORK (F1 must be resolved or probed before the implementer runs T4m; F2-F5 are one-line brief edits).
