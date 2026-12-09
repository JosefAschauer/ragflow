# U14-T implementer report (saved by the lead from the implementer's hand-back, 2026-12-09)

The harness refused the implementer's own write of this file, so the lead saved it. The content is the implementer's.

## Result

- Commit `71a56c403` on `wp17/u14-tests` (worktree `/home/jo/rf/ragflow_go-u14t`), parent `b3435a7e5`. It changes
  test files only:
  - `cmd/fork_mode_wiring_test.go` (+/- 153);
  - `internal/forkquery/route/api_token_user_test.go` (new, 68);
  - `internal/forkquery/route/store_mysql_integration_test.go` (+17);
  - `internal/server/bootstrap/admin_heartbeat_test.go` (+130).
- Logs and mutants are in `T = /home/jo/rf/ragflow-go-lab/build-wp17/u14-work/tests/`:
  - `pre_<m>.log`: the old pins under the mutant (each green: the gap);
  - `mut_<m>.log`: the new pins under the mutant;
  - `mutants/` and `mut_<m>.diff`: the mutants;
  - `run_mutant.sh`: applies a mutant, runs, reverts and checks `git diff --quiet`.

## Impact checked

- `codegraph callers`:
  - `topLevelCalls` has three callers (the Wires pin, `TestRunServerRefusesStandaloneUnderForkMode`,
    `TestRunServerInstallsKnowledgeCompilePublisherAfterQueue`); all stay green.
  - `mentionsIdent` had one caller and is deleted.
  - `migrateGuard` and `callPositions` are unchanged.
- Before this commit, `APITokenUser` test references were the fake only (`auth_test.go:31`).
- `TestU4APIKeyWithoutUserIsUnauthenticated` (`internal/server/api/u4_retrieval_identity_lab_test.go:78`) does not
  pin the store. It reaches the store through HTTP, and `auth.go:72-79` maps a store error to "no user". Both store
  mutants leave it green (`T/mut_apipin_m7-strings.log`, `T/mut_apipin_m7-empty.log`), so the store-level SQLite
  twin is not a duplicate.

## Mutant × pin matrix

| Item | Mutant | Old pins | New pins | Red at |
|---|---|---|---|---|
| P1 | `return fmt.Errorf("fork mode check: %w", holder.err)` | green | red | `fork_mode_wiring_test.go:305` |
| P2 | n2-flip `if requireMigration` | red already at `b3435a7e5` | red | `:340` |
| P2 | n2-skip `if !needsMigration {return nil}` | red already | red | `:343` |
| P3 | n3-late (chatter below `<-ctx.Done()`) | green | red | `admin_heartbeat_test.go:276` |
| P3 | n3-defer (syncer `defer hb.Stop(); defer hb.Wait()`) | green | red | `:281` |
| P3 | n3-closure (ingestor `hb.Wait(); hb.Stop()`) | green | red | `:281` |
| P4 | `serverType == Ingestion && engine.InitMessageQueue() != nil` | green | red | `knowledge_compile_wiring_test.go:58` |
| P5 | `Migrate && !needsMigration { Info; return nil }` | green | red | `fork_mode_wiring_test.go:348` |
| P5 | `switch serverType { case Migrate: return nil }` | green | red | `:348` |
| P5 | p5-sibling (a later case resets `found`) | green | red after the amend | `:348` |
| P7 | `checkForkMode` below `server.StartServer` | green | red | `:275` (first bound, `InitDocEngine`) |
| 7 | `[]string` scan | n/a | red on SQLite and MySQL, NULL cell | `api_token_user_test.go:59` |
| 7 | `\|\| users[0].String == ""` dropped | n/a | red on SQLite and MySQL, NULL and `''` cells | `:59` |

Notes on the matrix:
- P5 had a false green in the first commit `648321082`: p5-sibling reset `found`. The fix was amended to
  `71a56c403`, and p5-sibling, p5-and and p5-switch were re-run red.
- P1, P7 and P2 mutant line numbers predate the amend and are 3 lower.

## Gates (implementer)

- Unit: `wp17run.sh test ./cmd/ ./internal/server/bootstrap/ ./internal/forkquery/route/` → EXIT 0
  (`T/gate_unit2.log`).
- MySQL: `wp17run.sh mysql -run 'TestAPITokenUser.*MySQL|TestGoldensMySQL' -v ./internal/forkquery/route/`, run at
  `648321082` (the route files are unchanged by the amend):
  - `--- PASS: TestGoldensMySQL`, and `--- PASS: TestAPITokenUserMySQL` (4 cells);
  - the only FAIL is the known E-f `internal/deepdoc/native`.

## Deviations (implementer; lead accepts 1-7)

1. The runner adds `--test` itself, so the run is `test ./cmd/ …`.
2. The fresh worktree lacked three gitignored docker mountpoints (`.cache/`, `internal/binding/cpp/cmake-build-release/`,
   `deps/cl100k_base.tiktoken`); they were created empty.
3. P1 requires `fmt.Errorf` with the plain `err` as a direct argument; a bare `return err` is red too.
4. P2 needed no code change.
5. P3 is also red when the `if` body calls `hb.*` at once rather than deferred.
6. P4 skips only right operands of `&&`/`||`, for every recorded statement.
7. P5 counts any mention of `common.ServerTypeMigrate`, including `!=`. A future pre-guard `!= Migrate && … return`
   would be a false red.

## Open risks (recorded)

- P5 misses a `default:` return in a switch with no Migrate mention.
- P3 fails loudly if the context variable is renamed from `ctx`.
- P7's `StartServer` bound has no separate mutant, because `InitDocEngine` comes first.
- P6 `g1c-nilerr` was not re-run here: it is pinned since U3 with `returnsNewError`.

## Review round 1 and the fix (`review_u14tests_sol_r1.md`: APPROVE WITH CHANGES)

- The review found two Low false greens; the lead accepted both.
  - **F1:** P5 missed an alias of the Migrate check.
  - **F2:** P3 never checked the starter `if` condition.
- **Fix:** `c2aabebc2` (on top of `71a56c403`, no amend), test files only.
  - **F1:** `migrateAliases` treats one level of alias of `common.ServerTypeMigrate` assigned before the guard as a
    mention. Today those aliases are `allowNewerDatabase` and `requireMigration`, and the current code stays green.
  - **F2:** the starter `if` must test `<handle> != nil` on the handle its Init assigns.
- **New mutants, all red:**
  - `f1-alias` and `f1-require`, at `fork_mode_wiring_test.go:395`;
  - `f2-nil-chatter` and `f2-nil-syncer`, at `admin_heartbeat_test.go:282`;
  - logs `mut_r1_*.log`.
- **Matrix:** every earlier mutant was re-run and is red, the production file restored after each (`r1_matrix.txt`).
  The MySQL m7 mutants re-ran red.
- **Gates:**
  - implementer: `r1_gate_unit.log`, EXIT 0;
  - lead re-run on `c2aabebc2`: `lead_gate_unit_r1.log`, EXIT 0, `ok` for cmd, bootstrap and route.
  - The MySQL gate was not re-run, because the route files are unchanged since `71a56c403`. The MySQL mutant runs
    exercised `TestAPITokenUserMySQL`.
- **Open risks (recorded):**
  - an alias of an alias is not followed;
  - a `default:` return in a switch with no Migrate mention is not caught;
  - the polarity false red now also covers `allowNewerDatabase`.
- **Merged:** `wp17/merge-v110` was fast-forwarded to `c2aabebc2` (lead, 2026-12-09).
