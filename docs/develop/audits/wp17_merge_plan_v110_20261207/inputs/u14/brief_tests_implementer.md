# Implementer brief: WP17 U14-T, binding pin gaps and the RV-2 MySQL cell (2026-12-09, lead)

Test-only unit. No production file changes. If a pin cannot be written without one, stop and report.

## Hard facts (verified by the lead this session)

- **Your worktree:** `/home/jo/rf/ragflow_go-u14t`, branch `wp17/u14-tests` at `b3435a7e5`, the tip of `wp17/merge-v110`. The CodeGraph index is initialised there.
  - Work and commit only in this worktree.
  - Never touch `/home/jo/rf/ragflow_go-wp17`: read-only verifier agents are reading it.
  - Never touch the main checkout `/home/jo/rf/ragflow_go`, except to write your report.
- **Runner:** `WT=/home/jo/rf/ragflow_go-u14t bash /home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh <mode> ...`
  - `test <go-lab-test.sh args>` runs the unit tier, for example `test --test ./cmd/`.
  - `mysql <go-lab-mysql-it.sh args>` runs the MySQL integration tier on the lab MySQL. It creates a throwaway database and user, and removes them afterwards.
  - Every run is under `flock build-wp17/.unit.lock`, so the runs serialise.
  - Never run raw `go test`/`go build` (AGENTS.md).
- **The MySQL tier command U4 used** (`build-wp17/u4-work/callers/impl_report.md:133`):
  `wp17run.sh mysql -run 'TestU4CollatedDatasetIDMySQL|TestDBStoreMySQLCollation|TestGoldensMySQL' -v ./internal/forkquery/route/`.
  - That log ends with `FAIL ragflow/internal/deepdoc/native`. This is the known environmental red E-f, not yours.
  - Check that your named tests show `--- PASS`.
- **Logs and mutants:** put them under `/home/jo/rf/ragflow-go-lab/build-wp17/u14-work/tests/`. Create it.
- **Code lookup:** use `codegraph` CLI from inside your worktree (`explore`/`node`/`callers`). Grep and Read are for literals.
- **Pins:** follow the mutation rule. Each new or strengthened pin must go red under its named mutant. Apply the mutant to the production file in your worktree, run the pin, see it red, then revert with `git checkout -- <file>` on that one file only. A mutant is never committed.
  - Before the commit, `git diff --stat` must list test files only.

## Items (each SCOPE is from `review_u3diff_s2_sol_r1.md:77-133`; read that file first)

File `cmd/fork_mode_wiring_test.go` (AST-shape pins over `runServer` in `cmd/ragflow_server.go`):

1. **P1:** `mentionsIdent` (`:58`) accepts any `err` identifier. Require the plain `err` ident as a direct argument of the returned `fmt.Errorf`.
   - Mutant: `return fmt.Errorf("fork mode check: %w", holder.err)`, with a local `holder := struct{ err error }{}`.
2. **P2 `n2-flip`:** the Migrate guard's `if !requireMigration` becomes `if requireMigration`. Require the guard's condition to be the negation `!requireMigration`.
   - `n2-skip` is already pinned; keep it red.
3. **P3:** `internal/server/bootstrap/admin_heartbeat_test.go`, over the four starter sites (api, ingestor, syncer, chatter). Require two things:
   - the heartbeat statement's index is below the shutdown wait's index;
   - the `if` body is `Stop` then `Wait` in run order.
   - Mutants:
     - `n3-late`: move the chatter site below `<-ctx.Done()`.
     - `n3-defer`: `defer hb.Stop(); defer hb.Wait()` at one site.
4. **P4:** `topLevelCalls` (`:72`) counts a call on the right of `&&`/`||` in an if-Cond. Record Cond calls only when they are not under a short-circuit operand.
   - Mutant: `if serverType == common.ServerTypeIngestion && engine.InitMessageQueue() != nil { return ... }`.
5. **P5:** reject any statement before the guard that can return while `serverType == Migrate`. This covers a `return` in an `if` or `switch` whose condition or case mentions `common.ServerTypeMigrate`, including `&&` conditions and a log before the return.
   - Mutants:
     - `if serverType == common.ServerTypeMigrate && !needsMigration { common.Info("up to date"); return nil }`;
     - `switch serverType { case common.ServerTypeMigrate: return nil }`.
6. **P7:** `checkForkMode` must come before `engine.InitDocEngine` or `server.StartServer`, whichever comes first in `runServer` (read it).
   - Mutant: move the `checkForkMode` block below `server.StartServer`.

Keep the existing false-red tolerance in mind (`review_u3diff_s2_sol_r1.md` P6 "False reds"). Do not make the pins stricter than the SCOPE asks.

File `internal/forkquery/route/store_mysql_integration_test.go` (`//go:build integration`):

7. **RV-2 MySQL cell:** `DBStore.APITokenUser` (`store.go:322`) on MySQL, with the same rows on both engines.
   - Cells:
     - an `api_token` row whose `user_id` is SQL NULL: not found, no error;
     - `user_id` `''`: not found, no error;
     - a real user id: found, that id;
     - an unknown token: not found, no error.
   - Write the NULL with a raw `UPDATE ... SET user_id = NULL`, if the entity's tag defaults it.
   - First check whether the column is nullable on MySQL after AutoMigrate (`SHOW COLUMNS`). If MySQL refuses NULL, the NULL cell asserts that refusal instead, and you report it.
   - Add an SQLite twin of the same table in the package's unit tests, unless one exists. Search first: `grep -rn "APITokenUser" internal --include=*_test.go` finds only the fake today.
   - Mutant: in `store.go` scan into `[]string` instead of `[]sql.NullString`. This must go red on MySQL in the NULL cell. Revert it afterwards.
   - Also: the empty-string check removed (`|| users[0].String == ""` dropped). The `''` cell must go red.

## Gates

- `test --test ./cmd/ ./internal/server/bootstrap/ ./internal/forkquery/route/`: green.
- `mysql -run 'TestAPITokenUser.*MySQL|TestGoldensMySQL' -v ./internal/forkquery/route/`: your cells PASS.
- A mutant × pin matrix: every item has at least one red mutant, and every mutant is reverted.
- One commit on `wp17/u14-tests`:
  - message `test(wp17 u14): pin gaps P1-P5, P7 and the RV-2 MySQL NULL cell`;
  - author: the repository's git user;
  - trailers:
    `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`
    `Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3`.

## Failure states

- A pin cannot be made red by its mutant without a production change: stop on that item, report it, and finish the others.
- The MySQL runner fails before your tests run (infrastructure): report the log tail. Do not retry more than once.
- A third failed fix-verify cycle on one item: stop and report it.

## Report

Write `/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u14/report_tests.md`:
- per item: the pin name, its file:line, the mutant, red/green with the log path;
- the gate logs;
- the commit SHA;
- `git diff --stat b3435a7e5..HEAD`.

Failures go in the shape UNIT, VERDICT, REASON, EVIDENCE, SCOPE.
