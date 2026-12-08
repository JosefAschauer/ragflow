# U3 layer 6: `cmd`, `server`, repo-level files (implementer rounds 1-3, lead rulings)

Brief, logs, mutants and gate scripts: `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l6/` (`brief.md`; lead
baseline, notes and gate re-runs in `lead/`). The implementer reports are condensed here by the lead.

**Outcome.** Every layer-6 item is staged, and every pin has a mutant that goes red with its own message.
- `./cmd/...` compiles and is green. The known `fork_abstain_test.go:41` FAIL is gone.
- Tree `bdfb96c07`; 15 files, +628/−213 against `974747904`.
- **Snapshot `refs/wp17/u3-l6r4` = `4b03a468e`** (parents `72032afa8`, `43ee1ef65` = `v1.1.0`). It supersedes
  `refs/wp17/u3-l6` = `4831542d0` (tree `f0db0968d`), taken before round 4 added the G1-c pin.
- Reviews: agy Neon r1 SHIP WITH FIXES (fixed in round 3) and r2 SHIP WITH FIXES (Low residuals, recorded below; the
  two-round cap was reached).

## Lead baseline (tree `974747904`)
- `integration`/`manual`/`e2e` compile of `./cmd/... ./internal/server/...`: only `cmd` FAILed (`HelpFlag *bool`).
- Unit `./internal/server/...`: all `ok`.
- `cmd` unit through a read-only probe overlay (`*args.HelpFlag`): exactly 4 FAILs:
  - `TestEnrichmentVerdictStepsAreWired`;
  - `TestReportArgsError`;
  - `TestMainWiresForkModeAroundInitDB`;
  - `TestMainInstallsKnowledgeCompilePublisherAfterQueue`.

## Items (round 1 tree `5f44466cd`; round 2, item 5 only: `600ab8b2b`; round 3, the Neon r1 fixes: `f0db0968d`; round 4, the G1-c pin: `bdfb96c07`)
1. **C2 test half** (`cmd/fork_abstain_test.go`):
   - `HelpFlag` is dereferenced.
   - `TestReportArgsError` takes the kingpin texts; `reportArgsError` is unchanged.
   - The three per-command help cells were already covered (`TestParseArgsForkAbstain:32-33`,
     `TestPrintHelpForkAbstain:80-81`, `repair_linked_files_test.go:30,66-76`), so each got its mutant only.
   - Mutants: `i1-help`, `i1-exp`, `i1-ab`, `i1-rlf`, `i1-route`.
2. **C4, P-M6c (cmd half), standalone:**
   - `checkForkMode` gains `ServerTypeStandalone`; it runs after the auto-migrate, like every mode.
   - `fork_mode_test.go` gains the Chatter and Standalone cells (renamed `TestCheckForkModeRunsInTheServingProcesses`).
   - The `main`-body pins are re-targeted to `runServer`:
     - `TestRunServerWiresForkModeAroundInitDB`: `initForkMode` → `dao.InitDB` → `NeedsMigration` → `Migrate` →
       `checkForkMode`, each in a top-level statement. `Migrate` is a direct statement of the top-level guard body
       (accepted deviation: that is its place by design). The `checkForkMode` statement has the exact
       `if err = …; err != nil { return … }` shape.
     - `TestRunServerMigratesOnEveryMigrateRun` (source-shape P-M6c):
       - the top-level guard has the `serverType == common.ServerTypeMigrate` `||` operand;
       - no earlier `--migrate` return;
       - `requireMigration` carries the Migrate operand.
     - `TestRunServerInstallsKnowledgeCompilePublisherAfterQueue`.
   - Mutants: `i2-swap`, `i2-or`, `i2-pub`, `i2-ret`, `i2-sa`, `i2-chat`, `f1-nest`, `f1-cond`, `f2-nest`, `f2-req`,
     `f2-ret`, `f3-nest`. Each `f*` mutant is green on the round-1 pin and red on the round-3 pin.
   - **G1-c standalone refusal** (round 4; the U2 layer 6 pin list owed it, and the lead's final advisor pass found it
     missing): `TestRunServerRefusesStandaloneUnderForkMode`. It requires a top-level
     `if serverType == common.ServerTypeStandalone && forkmode.Enabled() { return <non-nil> }` after `initForkMode()` and
     before `dao.InitDB`.
     - Mutants, each green on the round-3 pins and red on the new one:
       - `g1c-drop` (`:311`, no refusal);
       - `g1c-move` (`:314`, "statement 38; want it after initForkMode() (36) and before dao.InitDB (37)");
       - `g1c-cond` (`:311`).
     - Not Neon-reviewed (the cap was reached); it goes to the U3 diff review with the r2 gaps.
3. **Enrichment verdicts:** `git rm cmd/enrichment_verdicts.go cmd/enrichment_verdicts_test.go`. There was no
   production caller; the migration and readiness live in `internal/migration/fork_steps.go`.
4. **C5 readiness pins (Q-C5):** `TestPendingLabStepNeedsMigration` (`internal/migration/fork_steps_test.go:55`,
   untagged, SQLite).
   - Cells, each through `NeedsMigration` on a versioned DB, pending → `Migrate` → ready:
     - a legacy enrichment verdict;
     - `knowledgebase` without `vision_generation`;
     - `fork_dataset_profile` without `settings_generation`.
   - The backfill marker stays with `TestSecondMigrateAppliesAPendingLabStep`.
   - Mutants `i4-verdict`, `i4-vision`, `i4-backfill`, each red only on its own cell.
5. **Heartbeat starter (C46/D7):**
   - New untagged `internal/server/bootstrap/admin_heartbeat.go` `StartAdminHeartbeat`. Its body is HEAD's
     `StartHeartbeat` with three changes:
     - a local `AdminClient`;
     - the closure's own `err`;
     - Warn + nil on a failed local-address lookup (round 2 ruling: HEAD's `common.Fatal` would kill the
       standalone/desktop process on a host without a non-loopback IPv4; the desktop build is new at the tag).
   - The four sites call it: `api/server.go:381`, `ingestor/server.go:209`, `syncer/server.go:133`,
     `chatter/server.go:54`.
   - `bootstrap/stub.go` and the tag's `TestStartHeartbeatDoesNotReportInCommunityEdition` are untouched and green.
   - Pins:
     - `TestStartAdminHeartbeatReportsEachServer` (unit, injectable lookup): one report per server type, and no
       local address → nil;
     - `TestServerRunsStartAdminHeartbeat` (source shape): the Init of a top-level `if`, a `common.ServerType*`
       argument, no `StartHeartbeat`.
   - Mutants: `hb-noip`, `hb-body`, `hb-api`, `hb-ing`, `hb-sync`, `hb-chat`, `hb-type`, `f4-nest`, `f4-pkg`.
   - Doc comment (F5): the first report is synchronous; a healthy client sends every fourth tick
     (`admin_client.go:89-93`).
6. **C8:** `docker/compose.go-app.yml` drops `--init-superuser`, and its comment now says admin mode runs the
   bootstrap.
   - Flag sweep: HEAD's flags minus the tree's flags, over the tracked runtime paths and over `/home/jo/rf/config_go`
     (lead). No runtime hit is left.
   - Doc hits, left for the rest of U3: `go_lab_rebase_prompt.md:2480`, `:2511`, `:3821`. The ledger history line
     `go_migration_execution.md:2895` stays.

## Gate (lead re-run on `f0db0968d`, `lead/g1_notag.log`, `lead/g2_unit.log`; rc lines in `f1_notag.log`/`f2_unit.log`)
- No-tag compile-only of `l5/pkgs.txt` + `service`, `server`, `migration`, `cmd`: 165 `ok`, no FAIL, rc 0.
- Unit `-v`: `cmd`, `server` ×6, `migration`, `syncer` ×2 and `tools/buildguard` all `ok`, rc 0.
- Round 4, final tree `bdfb96c07`:
  - implementer `u3-work/l6/gate_r4/`: compile-only of `cmd`, `server` ×6 and `migration`, with no tag and with
    `integration`, `manual` and `e2e`; all `ok`. The only FAIL is `deepdoc/native`'s gitignored fixtures under
    `integration`/`manual`.
  - lead re-run of unit `-v` `./cmd/...` (`lead/g3_cmd_r4.log`): `ok`, all four `TestRunServer*` pins PASS, rc 0.
- Round 1 (tree `5f44466cd`) also compiled `syncer` under the three tags: all `ok`.
- Lead mutant-log reads: `hb-noip`, `i2-or`, `i4-vision`, `f1-nest` (old PASS, new red), `f4-nest` (only chatter
  red), `f2-ret`.

## Impact checked (implementer, lead-verified where cited)
- `checkForkMode` ← `runServer:558`.
- `migrateEnrichmentVerdicts` and `checkEnrichmentVerdicts` had only their own test as caller.
- `StartHeartbeat` (before) ← the four `Run` sites and `runtime_test`. `StartAdminHeartbeat` (after) ← the four sites
  and its pin.
- The four `Run` functions ← `runServer:657-665`, `startStandaloneService:735-743`.
- All four sites handle nil.

## Lead rulings (2026-12-08)
- **Items 1-4 and 6: accepted.**
- **Item 5:**
  - Round 1 was returned: the Fatal, and an integration-tagged pin that the no-network tagged runner could not run.
  - Round 2: accepted.
- **Neon r1 F1-F5: accepted** and fixed in round 3. F4's helper/aliased-import case is out of scope.
- **Neon r2 (cap reached): recorded gaps, binding on the U3 diff review.** All are Low pin-robustness residuals
  against adversarial rewrites; each pin passes on the current tree's correct shape, so none is a regression.
  - `mentionsIdent` accepts any `err` identifier (a selector field, a literal key).
  - Statements inside the Migrate guard body before `Migrate` are unchecked.
  - The heartbeat statement's position relative to the shutdown wait is unchecked.
  - `topLevelCalls` counts a call on the right of a short-circuit `&&`/`||` in an `if` Cond.
  - The pre-guard `--migrate` return check misses a parenthesised or `||` condition and a non-first `return`.
- **Repo-level dropped-line rows** (`dropped_lines.py`, fixed copy, on the live tree): explained.
  - `AGENTS.md`: U2 layer 6 took the tag's text plus the lab clause.
  - `build.sh`, `docker/entrypoint.sh`: the tag's run path is one standalone process that migrates on start. The lab
    image's `ENTRYPOINT` is the binary (`docker/Dockerfile.go-lab-app:18`) and the lab deploy runs `--migrate` first.
  - `docker/launch_backend_service.sh`: C32.
- **Chatter retrieval adapter (3a finding): no change.**
  - The chatter process sends every turn to the API over REST (`channels/bootstrap.go:336`).
  - Chat-bound channels pass C37 (`chat_channel_context.go:86-94`).
  - Agent-bound channels run in the API on the wrapped fork adapter (F-1), the same path as a direct agent run, which
    the U3-end `f1-c` smoke covers.
  - C37 is chat-specific (W2d B4; HEAD guarded dialogs only).
- **`--port` never assigned** (`runServer:447-468`, from the tag): PLAN G1-d, unit U11. No RC.
- **3e review pre-existing items:**
  - (b) `forkquery/route/auth.go`: the mirrored route is a bare `@login_required` with the default `(JWT, API)` types
    (`vendor/api/apps/__init__.py:104`). The beta branch never runs; the comment's "every read" is overbroad (a
    comment nit, no entry).
  - (a) `chat_duplicate_ids_test.go`: register RC-565 (C, Low).
- **Lab `heartbeat_interval`:** not set in `service_conf.go-lab.yaml`, so the default of 3 s applies.

## For U14
- Kingpin reads a single-dash long flag (`-fork-abstain=ab`) as `-f` (`--config`). Nine HEAD flags are gone and are
  now unknown-flag errors: `--admin-host`, `--name`, `-p`, `--deepdoc`, `--deepdoc-inference-concurrency`,
  `--deepdoc-inference-cpu-cores`, `--ingestor-concurrent-workers`, `--ingestor-page-concurrency`,
  `--init-superuser`. The parser error texts changed; the `--fork-abstain` stderr/stdout routing did not.
- The standalone process runs `checkForkMode`: with fork mode off and fork profiles present, it refuses to start.
- The heartbeat reports from api, ingestor, syncer and chatter, including inside standalone (four reporters).
- In `ee`, the four sites no longer call `StartHeartbeat`. A failed local-address lookup now disables the reporter
  (Warn) instead of exiting.

## Carried to the U3 end
- The API smoke: the real admin lists api and ingestor after the deploy. Pin (a) uses a fake admin, so the
  sender-to-receiver wire is unexercised.
- The binary `--help` per mode and `ld.lld`, in the app image. Run each compose command as well: the parse runs
  before the help return.
- The Neon r2 gaps above, in the diff review.
