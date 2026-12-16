# RC-649 U7 deploy plan review, round 1 (Codex gpt-6.1-terra, effort high)

Reviewer: codex gpt-6.1-terra (profile: default; model set by the invoker's brief, overriding the agent's tier map).
Artifact: `docs/develop/audits/rc649_u7_deploy_20261216/plan.md` (trunk 675d802316, U7 at 3890c2615b).
Codex left the tree untouched (git status unchanged; `.serena/project.yml` md5 26876eb1… unchanged; Serena not activated).
Every finding below was re-read against the code by the Claude wrapper; two Codex findings were downgraded, three
wrapper findings were added (W-marked).

## Impact checked

- `migrateQueueCounter` (codegraph callers, -u7): only `MigrateForkSteps` (`dao/fork_steps.go:30`) plus tests.
- `requireQueueCounter` (codegraph + read): reached via `ForkStepsReady` (`dao/fork_steps.go:48`) ←
  `migration.forkStepsReady` (`migration/fork_steps.go:45`) ← `NeedsMigration` (`migration/runner.go:68`) ←
  `cmd/ragflow_server.go:551-562`: non-migrate modes return "database migration required" and exit.
- `last_queue_position` writers: `appendLocked` (`kc/scheduler.go:274-295`, under the row lock), `migrateQueueCounter`
  (raise only). Readers: `requireQueueCounter`. INSERTs of a kc row (old or new binary) take DEFAULT 0.
- Backlog `queue_position` writers: `appendLocked` (counter+1…), `foldInflightToHead` (`scheduler.go:~313-328`,
  shifts inflight to below the head, so never above the counter), old binary (MAX+1). No sidecar Python writer
  (grep of `vision_sidecar` for the table/column: none).
- kc row lock: `WithDatasetLock` (`scheduler.go:473-488`, `FirstOrCreate` FOR UPDATE on PK `dataset_id`, first
  statement of the tx) ← `Consumer.withWriteLock` (`consumer.go:443`). PK is `dataset_id`
  (`entity/knowledge_compile_doc.go:41`), so `LOCK_DATA` is the dataset id as the plan assumes.
- `staleCompiledIDs` (`ingestion/task/pipeline_executor.go:~942`) ← `fork_compile_run.go:196`; consumer
  `deleteForkCompileStale` (`ingestion/service/fork_document.go:426`).
- Changed exported signatures (raw diff): `MarkCompleted`, `MarkCompletedIfGeneration` (+hook, +after),
  `PublishEnabled/Disabled` removed, `EnqueueTx`/`EnsureScheduled` added. Tag-gated caller outside the V2 tiers:
  `ingestion/task/pipeline_e2e_test.go:322` (`//go:build e2e`).

## Findings

### F1 (W) V5 step 6 — WRONG, Medium, VERIFIED
REASON: `compose run --rm --no-deps api --migrate` replaces the service command (`compose.go-app.yml:82`
`["--api","-f","/ragflow-go/lab-conf/service_conf.yaml"]`), so the run has no `-f`. `server.Init("")` then reads
`./conf/service_conf.yaml` (`internal/server/config.go:48-56`), whose mysql is `localhost:3306/rag_flow`
(`conf/service_conf.yaml:30-35`). The migrate fails (or reaches the wrong DB); the window stops in step 6.
EVIDENCE: every earlier lab migrate in the docs passes `--migrate -f /ragflow-go/lab-conf/service_conf.yaml`
(e.g. `grep -rn "run --rm.*--migrate" docs/develop/`, five hits, all with `-f`).
The image runs `/ragflow-go/bin/ragflow_server` as entrypoint with WorkingDir `/ragflow-go`
(`docker image inspect ragflow-go-lab-app:local`), and `/ragflow-go/conf` is the repo `conf` bind
(`compose.go-app.yml:33`), so `./conf/service_conf.yaml` resolves to that file.
SCOPE: plan step 6 text (and `v5_window.sh`).

### F2 V5 rollback — WRONG, Medium, VERIFIED (Codex High, downgraded)
REASON: rollback is "stop, restore by .new+mv, start" with no in-container sha check. The app binds a single file
(`compose.go-app.yml:31`); the lab rule is to recreate and verify the hash after a swap. The counter part of the
statement is correct (see "Verified clean"). Also no failure state covers steps 3-4 (app stopped, old binary,
orphan delete half done): the rollback names only steps 5-7.
EVIDENCE: plan.md:66-69; step 7 itself uses `--force-recreate` + sha check (plan.md:62-64).
SCOPE: rollback paragraph: `up -d --no-deps --force-recreate`, sha in each container, RestartCount/state; add the
steps 3-4 failure state (start the old binary unchanged).

### F3 V5 step 4 — WRONG, Low, VERIFIED (Codex High, downgraded)
REASON: the dump (step 2) is taken while the app runs; orphan rows written between the dump and the stop (step 3)
are not in it, so "they are in the dump of step 2" does not hold. The orphan set was 0 at preflight, so the exposure is
small.
EVIDENCE: plan.md:53-58.
SCOPE: step 4: write the orphan rows (`SELECT *`) to the evidence dir before the DELETE, or dump after the stop.

### F4 (W) V5 step 7 — WRONG, Low, VERIFIED
REASON: "no `queue counter` refusal line" greps a literal the code never logs. The refusal is
"database migration required. Run ragflow_server --migrate before starting" (`cmd/ragflow_server.go:561`) plus
"Lab migrate step pending" with "last_queue_position is behind/has no last_queue_position" (`dao/fork_steps.go:53`,
`knowledge_compile_queue_counter_migration.go:17-24`). Services use `restart: "no"`, so a refusing container exits
and the 90 s "running" poll catches it; the grep is vacuous, not the only guard.
EVIDENCE: `cmd/ragflow_server.go:556-562`; `compose.go-app.yml:13` (`restart: "no"`); plan.md:62-64.
SCOPE: step 7 grep pattern.

### F5 (W) V2 — MISSING, Medium, VERIFIED (compile gap); RECOMMENDATION (mysql tier)
REASON: VERIFIED: the touched `internal/ingestion/task/pipeline_e2e_test.go` (`//go:build e2e`, new
`MarkCompleted(ctx, id, nil)` 3-value signature at :322) is compiled by no V2/V3 run (unit = no tag, mysql =
`integration`). RECOMMENDATION: `ingestion/task` is a touched package with `U7IT_*` integration tests
(`rc650_x5/x6/x1b_qdrant_integration_test.go`, `fork_compile_qdrant_integration_test.go`) that are not in the mysql list.
The x6 test installs a fake publisher (`rc650_x6_qdrant_integration_test.go:156-157`), so its reach into the
changed enqueue path is not shown. Running it is cheap coverage, not a proven gap.
EVIDENCE: `git diff --name-only 6d086f9bc5 rc649/u7 -- internal` (9 packages); `v2v3.sh:8-9`; build tags of the
touched test files.
SCOPE: V2 package lists (an e2e-tag compile of `ingestion/task`, e.g. `-run '^$'`; optionally `ingestion/task` in the
mysql tier).

### F6 V2 pre-existing rule — WRONG, Medium, VERIFIED
REASON: the rule is per package: "FAIL there too = pre-existing". A new failing test can hide behind an older one in
the same package. Compare by test name (and failure message) against the base run and the register; an unmatched
failing test at M is a regression.
EVIDENCE: plan.md:38.
SCOPE: V2 failure state text.

### F7 A-T (and A-D) — MISSING, Medium, VERIFIED (Codex atomicity part dropped)
REASON: B8 asks "products retract and re-merge" (`rc649_u7_design_20261214.md:502-503`). A-T checks only
before = after rows citing d3, which a build that never retracts also passes. Add the state after the disable
batch's ack (0 merged rows citing d3 only, d3's points hidden or gone). Codex also wanted proof of transactional
atomicity; B8 asks only that the rows "appear with the status commit / row delete", so the timing observation is
what B8 asks (dropped). For A-D, also record that the document row is gone when the backlog row is seen.
EVIDENCE: plan.md:76-83; design `rc649_u7_design_20261214.md:500-503`.
SCOPE: A-T/A-D claims.

### F8 A-F — WRONG, High, VERIFIED (Q3: the chunk_token_num lever does not produce stale ids)
REASON: (a) Raising `chunk_token_num` changes the source chunks, but the compiled wiki row ids do not derive from
them. A page id is `StableRowID(tenant, doc, "wiki", "page", slug)` (`component/knowledge_compiler/wiki/page.go:174`);
a section id is `StableRowID(…, "section", slug, sec.Title, pageID)` (`page.go:207`). Slug and titles come from the
model's (stub's) reply. `staleCompiledIDs` compares the old compiled ids with the new compiled rows' ids
(`ingestion/task/pipeline_executor.go:~942`, called at `fork_compile_run.go:196`). With a script-mode stub that
returns the same pages, the new id set equals the old one and the stale set is empty. Lab precedent: in the X6
smoke the same document compiled over 4 chunks and over 3 chunks and wrote 8 rows both times
(`go_migration_execution.md:472-475`). If instead the stub rules key on the prompt text, which carries the chunk text,
the re-parse misses the stub and fails. Either way the lever does not exercise the `D, C` pair. To get stale ids, the
re-parse needs a stub script that returns fewer pages or sections, or different slugs or titles, for that document.
(b) Even with stale ids, "old ids not in the after set" cannot tell "no stale ids" from "stale delete silently did
nothing" (old ids remain → before \ after = ∅). Derive the expected stale set independently, for example from the
stub's new page set or the rows written by the re-parse.
(c) The "no stale id → pair not shown, recorded" failure state and V8's "RC-649 U7 FIXED in lab" can both hold. B8's
fork re-parse line would then count as accepted without being observed.
EVIDENCE: as cited; plan.md:84-93, plan.md:44.
SCOPE: A-F fixture lever (stub script variant), observables, failure state; V8 wording.

### F9 V7 verdict — MISSING, Medium, VERIFIED
REASON: "All holds < 25 s → lower bound" holds even when no consumer `withWriteLock` interval was attributed (empty
or unmatched samples). Require at least one consumer write-lock transaction identified per run (A-T, A-D, A-F),
else the run is "inconclusive".
The rest of the rule is honest against RC-767's trigger (register :13570-13574: "measure the consumer's
`withWriteLock` hold durations on a real lab dataset"): the plan records the stub result as a lower bound and keeps
the trigger armed pending the operator's OK for `music`.
EVIDENCE: plan.md:110-116; `production_bug_register.md:13570-13574`.
SCOPE: V7 verdict rule.

### F10 V7 hold estimate — WRONG, Low, VERIFIED (Codex Medium, downgraded)
REASON: `last seen − trx_started` includes the lock wait (the FOR UPDATE is the first statement, so InnoDB's
trx_started is its request time). It is an upper bound on the hold. That errs toward firing the trigger, and a 25 s
wait implies a ≥ 25 s holder the sampler would also see, so the verdict stays safe. Recording first-seen-GRANTED
separates wait from hold. The join (`ENGINE_TRANSACTION_ID` = `trx_id`) and `LOCK_DATA` = dataset id (PK
`dataset_id`) are validated by control c1, which has the same shape. That control is adequate.
SCOPE: V7 sampler output columns.

## Verified clean

- Rollback counter statement (Q1): the old binary does not know the column (INSERT takes DEFAULT 0, no read). After
  a rollback, `requireQueueCounter` refuses a roll-forward start only when the counter < current backlog MAX, and
  `--migrate` raises it (`knowledge_compile_queue_counter_migration.go:35-90`). Positions the old binary reuses below
  the counter are ordered before new ones. "Must run --migrate again" is safe: it is idempotent.
- No old-binary writer between step 6 and step 7: the app is stopped, no syncer, no sidecar Python writer of the backlog.
- V2 unit list covers all 9 touched packages. V3/V2-it pass `U7IT_*` (`v2v3.sh:47,63`), so qdrant tests in the listed
  packages do run.
- The diff touches no `internal/migration` file and adds no numbered step, so a rolled-back old binary cannot hit
  the "application database version is older" refusal (`migration/runner.go:61-63`).
- B8 prerequisite (RC-644's fix on the lab): the register records "RC-644 §4 acceptance (2026-12-11, PASS)"
  (`production_bug_register.md:297`). The plan does not state the prerequisite; add one line.
- Log markers in the scan match B8's list. The `last_queue_position ≥ MAX` check in step 6 matches B8.

## Verdict

REWORK. Blocking: F1 (the migrate as written reads the repo default conf and fails), F8 (the A-F lever produces no
stale ids on the stub fixture, and V8 would record FIXED anyway). Also fix F6, F7, F9 and F5's compile gap. F2-F4
and F10 are small text fixes.
