# RC-579 plan review r1 (final)
Reviewer: codex gpt-6.2-sol (profile: default), Codex binary 0.175.0, exit 0; raw output /tmp/claude-1000/s/283234815064/scratchpad/codex_rc579_r1.out. Own verification added (marked [own]).

Findings (all VERIFIED at file:line):
1 Medium §5 deploy step 6 "Start" does not recreate api -> new bind absent on the running api; use `up -d --force-recreate api ingestor admin` (u15/record.md:16) for rollout and rollback.
2 Medium §4.5 callers table incomplete/wrong: misses dao migrateFreshDatabase (model_type_layout_mysql_integration_test.go:43, used by :175,:194 and vision_generation_mysql_integration_test.go:123) and the direct closure at vision_generation_mysql_integration_test.go:121; misses cmd/ragflow_server_integration_test.go:44 runServer --migrate (cwd cmd -> no dir -> warn, no seed); lock test cwd is repo root (t.Chdir("../..") lock_mysql_integration_test.go:311), not internal/migration; TestMigrateResumesFromLastRecordedStep calls private migrate (runner_test.go:103-108), never S1. Plan's own stop rule would halt the implementer.
3 Medium §5 P1/P2 weak: seed-only-if-empty passes P1; filter-only-empty-id passes P2. P1: change a seeded row's content on a versioned DB, re-Migrate, expect restored. P2: add a reject fixture with non-empty id and non-object dsl, keep an accepted "dsl":{}.
4 Low [own+codex] §5 step 4 log text: zap ConsoleEncoder (internal/common/logger.go:222-238) prints `Seeded canvas templates\t{"pid": N, "count": 15}`, not `count=15`. Also require this log from the current run, since on a populated DB a missing dir leaves old rows and the SQL gate passes.
5 Low [own] §4.4 rows 3/4: seed (and parser_ids) errors return from dao.MigrateForkSteps before forkrun.MigrateLegacyEnrichmentVerdicts (internal/migration/fork_steps.go:21-33); if verdicts were pending, NeedsMigration stays true. True today only if verdicts are already converted; state the condition or seed after the verdict conversion.
6 Low §2: migrateModelData (RunMigrations, migration.go:110, from MigrateLegacy database.go:749) updates canvas_template.dsl (model_migration.go:1161,1334). Baseline only; templates carry llm_id "" so no effect; list it. DELETE also removes the existing '' row: name that case.
7 Low §3: "which the gallery lists" is half right: API returns the '' row, web normalizeAgentTemplates drops blank ids (web/src/utils/agent-template.ts:30-33). Correct plan and RC-636 wording.

Verified clean: readiness decision (no ForkStepsReady term); no server path keyed on canvas_template ids; filter correct/minimal, 15 count right; existing seed tests unaffected; no lab-reachable Python writer; SQL valid; compose run inherits api binds.
Verdict: APPROVE WITH CHANGES
