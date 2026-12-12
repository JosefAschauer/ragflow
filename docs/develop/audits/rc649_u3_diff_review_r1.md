# RC-649 U3 diff review, round 1 (2026-12-12)

Reviewer: codex gpt-6.2-sol (profile: default; Codex 0.177.3, read-only sandbox, worktree tree unchanged afterwards).
Findings verified by the codex-code-reviewer agent against the code at `227dfcfb12`; no tests run.
Scope: `/home/jo/rf/ragflow_go-rc649`, `6bef17d1a0..227dfcfb12` (U3a `128000d5b3`, U3b `227dfcfb12`).
Brief: `docs/develop/audits/rc649_u3_review_brief.md`. Raw Codex output: `/tmp/claude-1000/s/400645853657/scratchpad/codex_u3.out`.

## Impact checked

CodeGraph index present in the worktree (not uninitialized). Codex used `codegraph callers/impact/explore/node`,
with literal search for interface dispatch and function values (Gin method value `RetryCompilation`,
`requireClaimAttempts` in the `ForkStepsReady` slice, `claimReleaser` / `failedRetrier` type assertions).

| Symbol | Callers / writers / readers found |
|---|---|
| `Claim`, `TryClaim`, `findClaimableID`, `claimRow`, `terminalClaimMessage` | Notify path calls `Claim`; poll/sweep call `TryClaim` -> `findClaimableID` (now `state <> failed`); both reach `claimRow` (cap check, terminal save, `ClaimAttempts++`). Fake mirrors. (`ClaimDue` named in the prompt does not exist.) |
| `Ack`, `processClaim`, `classifyExit`, `releaseClaim`/`ReleaseClaim`, `recordClaimFailure`, `SetError` | `processClaim` is the only production `Ack` caller (token from the claim); `classifyExit` evaluated after the select and after a failed Ack; rebuild pause and shutdown call `releaseClaim` (once per exit); batch error and failed Ack call `recordClaimFailure` -> token-scoped `SetError`. |
| `publishEntry`, `rearmsFailed` | SQL and fake `Publish`. Completed: ingestion, dirty-wiki wiring, `RebuildDataset`. Deleted: `publishDocumentCleanup` (re-parse, delete, `RemoveDocumentKeepFile`); user-cleanup call dropped by `PublishDeleted`. Enabled/disabled: `publishKnowledgeCompileStatusChange`. |
| `RetryCompilation` -> `RetryDatasetCompilation` -> `knowledge_compile.RetryFailed` | POST route only; publisher installed in every server mode by `InitializePublisher` (`cmd/ragflow_server.go:616`). |
| `CancelInflight`, `BeginRestoreLease`, `EndRestoreLease`, `TouchRestoreLease`, `WithDatasetLock`, `UpdateProgress` | `CancelInflight` from the rewrite-lock helper and `RebuildDataset`; restore-lease entry points have test callers only at the tip; all whole-row saves are under `FOR UPDATE`. |
| `migrateClaimAttempts`, `requireClaimAttempts`, `MigrateForkSteps`, `ForkStepsReady` | `migration.Migrate` under the migrate lock; server start through `NeedsMigration`. |
| Readers of `state` / `claim_attempts` outside the scheduler | `compilation_status.go:60` (state; attempts not exposed), `wiki_dirty.go:210` (restore owner/expiry only), queue migration and `user_delete.go` (no state/counter writes). |

## Named questions

**Q1 lock / retry.** Every U3 write is under the dataset row lock (claim cap, terminal transition, `Ack` reset,
`publishEntry` re-arm, `RetryFailed`, `CancelInflight`, `EndRestoreLease`, `ReleaseClaim`) or token-scoped
(`SetError("ack failed: ...")`, `TouchClaim`). `ReleaseClaim` is row-locked and token-checked; the only callers
(rebuild pause, shutdown) call it once per claim, so no reachable path refunds or charges an unowned claim.
Exit rows match the implementer's table: shutdown/rebuild pause refund; batch error / failed Ack keep the charge
with token-scoped `SetError`; lost heartbeat / superseded keep the charge and write nothing; Ack resets.
The cap transition clears the compile token; a failed row can carry only a restore token (`BeginRestoreLease`,
intended, T20). No reachable path leaves `failed` outside the four triggers (the empty-token Ack case below is
unreachable).

**Q2 retry gate.** Equal to `applyParserConfigRoute`: valid-dataset load, `CheckResource(OperationUpdate)`,
`NormalizeHidden` for not-found and denied (`compilation_status.go:115-135`,
`document_apply_parser_config.go:229`). Non-failed row or no row -> success, `rearmed:false`, no write. No other
mechanism added (only the locked failed->pending update plus a post-commit notify).

**Q3 writers.** Writer set equals W1-W14 of design §2.3 (W5 `reclaimOne` removed by U2), checked against the
`KnowledgeCompileDataset` sites in `scheduler.go` and `restore_lease.go`; `claim_attempts` is written only by
W1/W2/W3/W12/W13/W14 and carried through by the locked whole-row saves plus U1 publishers entering through W1. No whole-row
`Save` outside test coverage, but T3 alone does not cover them all: T3 covers progress, cancel and restore begin
(and the column-update restore end); publish preservation is T13, claim/Ack T1, terminal T5, retry T14, release
W13. If the brief's "every whole-row Save covered by T3" is meant literally, that is a test-placement gap, not a
code defect.

**Q4 migration.** Idempotent: guarded by `HasTable`/`HasColumn`, duplicate-column error tolerated; readiness
reports the missing column as pending; existing rows read 0 and keep state/lease/queues, so they stay claimable
by the unchanged predicate. T23 checks two runs and the readback; it does not execute a claim.

## Findings

### F1
- UNIT: U3a (`terminalClaimMessage`, `claimRow` cap transition)
- VERDICT: High — fix before merge
- REASON: `terminalClaimMessage` prepends the 25-byte prefix to a stored diagnostic of up to 4000 bytes and cuts at
  byte 4000, which can split a multi-byte UTF-8 character; under MySQL's default strict mode the terminal `Save`
  fails (ERROR 1366), `claimRow` returns the error, the transaction rolls back (terminal state and fold), and the
  row keeps `claim_attempts >= 3`, an expired lease, and its old `updated_at`, so `findClaimableID`
  (`ORDER BY priority DESC, updated_at ASC LIMIT 1`) returns it on every poll — the row never goes `failed` and can
  starve the poll path for every other dataset.
- EVIDENCE: `internal/ingestion/knowledge_compile/scheduler.go:84-96` (byte slice `msg[:4000]`), `:452-462`
  (terminal Save, error returned), `:865-875` (single-row pick). Trigger: a batch error >= ~3975 bytes with a
  multi-byte character at the cut (e.g. a long provider error body in CJK). Lab MySQL probed read-only
  (golab user): `@@GLOBAL.sql_mode` includes `STRICT_TRANS_TABLES`, `error_msg` is `utf8mb4`; the Go DSN
  (`internal/dao/database.go:489-493`) sets only charset/parseTime/loc, no session `sql_mode`. VERIFIED (code and
  runtime mode; the rejection itself not executed).
- SCOPE: `terminalClaimMessage` (cut on a rune boundary, e.g. back off to `utf8.RuneStart`), plus a pin with a
  multi-byte character at the boundary; fake mirrors through the same helper. The identical byte cut in
  `SetError` (`scheduler.go:618-621`) is pre-existing (a failed `SetError` is only logged) — register, not U3.

## Killed or downgraded

- Codex F2 (Medium, `ReleaseClaim` keeps the token so a replayed release refunds twice / `TouchClaim` can extend the
  released lease): code is as described (`scheduler.go:781-803`), but no caller replays it: `releaseClaim` runs
  once per exit (`codegraph callers`: `releaseClaim` <- `processClaim` at `consumer.go:296` and `:373` only;
  `ReleaseClaim` otherwise only from W13). A late heartbeat touch after the shutdown release cannot land: the
  heartbeat goroutine's `TouchClaim` runs on the cancelled `ctx` (`close(stopHb)` does not join it). On the
  rebuild-pause path the heartbeat never started. Downgraded to Low hardening note (clear or rotate the token on
  release), not a U3 defect.
- Codex F3 (Medium, `done` and `hbFailed` both ready -> `done` arm chosen -> Ack resets a charge the lost-heartbeat
  row should keep): killed as a defect, recorded for the lead. Design §2.3 item 6 keys the lost-heartbeat row on
  `heartbeatLost` as set by the arm (`:279-286`), and its stated purpose is that no give-back loop forms (T17); a
  successful token-checked Ack is not a give-back. The batch succeeded and `Ack` is token-checked under the row lock; if the lease was
  really lost the Ack fails with `ErrClaimTokenMismatch` and is counted (exitAckFailed); if the token still owns
  the row, acking completed work is correct and charging it would push a healthy dataset toward `failed`.
- Rebuild-pause churn (own check: `ReleaseClaim` expires the lease at once, so the poll could cycle
  claim/release during a pause): dropped, `RebuildDataset` (the only `rebuildPause` setter, `consumer.go:484`) has
  no production callers (recorded in the brief).
- Codex F4 (Low, `Ack` with an empty token matches a terminal row's cleared token): killed as unreachable; the only
  production caller passes the non-empty token from the claim, and empty-token equality predates U3.
- T16c determinism (brief asked for judgment): shape (c) never false-fails correct code (both arms classify as
  shutdown), so it is not flaky. Its mutant-kill power is probabilistic: the 20 ms sleep cannot guarantee the
  heartbeat arm is taken, but the window between `touched` and the non-blocking `hbFailed` send is microseconds and
  200 runs make a miss on all runs implausible. Acceptable as is; a channel signalled after the `hbFailed` send
  would make it deterministic.
- Restore token on a failed row: intended (rewrite exclusion), claim still refused, restore end keeps `failed`.

## Verdict

SHIP WITH FIXES (F1). Codex's own verdict was DO NOT SHIP, driven by F1-F4; three of those are killed or
downgraded above.
