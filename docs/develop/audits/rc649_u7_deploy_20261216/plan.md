# RC-649 U7: merge, deploy and lab acceptance plan (lead, 2026-12-16)

Branch `rc649/u7` at `3890c2615b` (worktree `/home/jo/rf/ragflow_go-u7`, units U7a → U7e1 → U7b → U7c → U7d → U7e2,
all reviewed). Trunk `spike/go-qdrant-rc1` at `675d802316`. Sources of the checklist: design B8
(`rc649_u7_design_20261214.md:495-505`), RC-767's trigger (register `:13552`), U7e1's older-orphans item
(`rc649_u7e1_implementer_brief.md:92-95`), T6 (`rc649_u7c_implementer_brief.md:131-133`).

## Hard facts (checked 2026-12-16, read-only)

- Trunk is 35 commits ahead of the U7 base `6d086f9bc5`, all under `docs/`; `git merge-tree` of trunk and
  `rc649/u7` is clean. `rc649/u7` changes no file outside `internal/` and `docs/` (no `AGENTS.md`).
- Containers running `ragflow_server`: `ragflow-go-app-{api,ingestor,admin}-1` only. No syncer container is up.
  `ragflow-go-web-web-1` runs nginx; `chat-stub` runs the stub. All three app containers bind
  `ragflow-go-lab/build/bin/ragflow_server`.
- Lab DB: 11 `knowledge_compile_docs` rows (7 of them have no `knowledgebase` row: deleted datasets, idle, empty
  queues); backlog 0, inflight 0 for every row; orphan queue rows (no kc row and no kb row): backlog 0, inflight 0.
  `ingestion_task`: 0 active. `task`: 31 open `artifact_enrichment` + 3 `visual_graph_due` (the by-design idle rows).
  `last_queue_position` is absent (U7a adds it). `@@innodb_lock_wait_timeout` = 50.
- `golab` has no `PROCESS` and no `performance_schema` grant; root (`$MYSQL_ROOT_PASSWORD_FILE` in the mysql
  container) is used for the lock sampler and the dump, as the earlier windows did.
- Schema change: yes (`last_queue_position`, added and raised by `migrateQueueCounter`,
  `dao/knowledge_compile_queue_counter_migration.go`). Server modes refuse to start while the column is missing or
  behind (`requireQueueCounter`). So the deploy needs `--migrate` with the app stopped.
- Fixtures: W `119e1c20…` (upstream kind, wiki, stub), S `c6bad93d…` (graph group), fork smoke `887ed732…` (fork,
  wiki group `e0eb5af1…`, doc `ad5027e3…`, 4 chunks at `chunk_token_num` 24, 8 compile rows). Every model call of
  these goes to the chat stub (script mode, no default). `music` `fb3d6b9e…` (19 docs) is the only real compiled
  dataset; its models are real.
- T6 (`TestRC653S8_StatusEventsReconcileOnQdrant`, `kc/rc653_u5_qdrant_integration_test.go:105`) skips unless
  `U7IT_QDRANT_URL` and `U7IT_RUN` are set (`rc644_qdrant_integration_test.go:52-54`).

- B8's prerequisite, RC-644's fix on the lab, holds: register `:297` records its acceptance PASS.

## Units

Each unit stops at its first failure, records it in `rc649_u7_deploy_20261216/` and goes no further.

| Unit | Job | Input | Output | Named failure state |
|---|---|---|---|---|
| V1 | Merge trunk into `rc649/u7` in `-u7` (merge commit, like RC-68's `1d00dde09d`); check `git diff 3890c2615b HEAD -- . ':!docs'` is empty | branch, trunk | merge commit M on `rc649/u7` | conflict or non-empty diff → stop, report |
| V2 | Tip run at M, serialised on the runner's `.unit.lock`: unit tier `-v` whole package for `internal/{admin,dao,dao/locktest,entity,ingestion/knowledge_compile,ingestion/service,ingestion/task,service,service/document}`; then the mysql tier (`wp17run.sh mysql`, the u7d gate's `it_run` env incl. `U7IT_*`) for `internal/{dao,ingestion/knowledge_compile,ingestion/service,service,service/document,admin}` | M | logs `v2/unit_<pkg>.log`, `v2/it_<pkg>.log`, a FAIL/SKIP table | a FAIL → re-run that package at `6d086f9bc5` on the same runner: FAIL there too = pre-existing (register check, not a merge blocker if the register already holds it); PASS there = regression → stop, no ff |
| V3 | T6 on the qdrant runner: kc package alone, own prefix, `-v -run '^TestRC653S8_StatusEventsReconcileOnQdrant$'` | M | `v3/t6.log` with `=== RUN` and `--- PASS` for the test and both subtests | any SKIP or missing subtest line = FAIL → stop |
| V4 | ff trunk to M in the main checkout (`merge --ff-only`; the operator's unstaged `AGENTS.md` is untouched); build with `wp17run.sh build --go` (main checkout) into `build-wp17/bin-rc649u7`, check the `build-wp17/bin` mtime is new, `readelf -p .comment` LLD 20, help exit for `--api --ingestor --admin --migrate` | V1-V3 green | binary + sha256 | build or help fail → stop; trunk stays at M (code already reviewed), no deploy |
| V5 | Window script `v5_window.sh` (pattern of `rc650x6-evidence/lead/window.sh`) | V4 binary | deployed binary, migrated DB | see "Window" |
| V6 | B8 acceptance + smoke + log scan | V5 | `v6/result.txt` | see "Acceptance" |
| V7 | RC-767 hold measurement | runs alongside V6 | `v7/holds.tsv`, verdict | see "RC-767" |
| V8 | Records: ledger, register (RC-649 U7 FIXED in lab only when A-T, A-D and A-F all PASS; the stale-repair pair is recorded as pin-only (not reachable by an API re-parse, R2-F1); RC-767 per V7), handover; worktree cleanup list | V5-V7 | commits | — |

V2 compares failures **per test name and first failure message** against the base run, not per package (r1 F6).
V2 also compiles the e2e tier of `internal/ingestion/task` (`-tags cgo,static,integration,e2e -run XXX_none`), since
`pipeline_e2e_test.go` was touched and no other run compiles it (r1 F5), and runs `ingestion/task` on the mysql
tier.

V2 and V3 can run in parallel (different runners, the lock serialises the builds). V4 needs both.

## Window (V5)

1. Preflight while running: 0 active `ingestion_task`; open `task` rows other than `visual_graph_due` and the 31 idle
   `artifact_enrichment` = 0 (as the X6 window counted: `progress>=0 and progress<1` excluding the due rows);
   main checkout at M; new binary sha matches V4.
2. Dump `ragflow_go.pre-rc649u7-<ts>.sql.gz` (`--single-transaction`), check `Dump completed`.
3. `docker compose -p ragflow-go-app -f docker/compose.go-app.yml stop api ingestor admin`.
4. In-window preflight (app stopped, so nothing appends): the orphan query again (backlog and inflight rows whose
   `dataset_id` has neither a kc row nor a kb row); backlog and inflight totals. Orphans > 0 → they are in the dump
   of step 2; delete them (one `DELETE … WHERE NOT EXISTS … AND NOT EXISTS …` per table), print the count, re-count
   0. Because the dump is taken while the app runs, the orphan rows are first saved by `SELECT … INTO` a TSV in the
   evidence dir (r1 F3). The 7 kc rows without a kb are recorded, not deleted (out of scope; the counter check reads them as 0 ≥ 0).
5. Back up the live binary to `backups/ragflow_server.pre-rc649u7-<ts>`; install by `cp … .new && mv -f`.
6. `compose run --rm --no-deps api --migrate -f /ragflow-go/lab-conf/service_conf.yaml` (the `-f` is required: `run` replaces the service command, and without it the binary reads the image's repo conf; r1 F1); exit 0 required. Then SQL: the column exists, and
   `COUNT(*) WHERE last_queue_position < (CASE WHEN MAX(b.queue_position) > 0 …)` = 0.
7. `up -d --no-deps --pull never --force-recreate api ingestor admin`; poll (bounded, 90 s) until all three are
   running (the services are `restart: "no"`, so a start-check refusal shows as an exited container); check the new
   sha in each container at `/ragflow-go/bin/ragflow_server` and `RestartCount` 0.

**Failure in steps 1-4:** nothing installed yet; `up -d --no-deps --pull never api ingestor admin` restarts the old
binary (after step 3), and the window is re-planned.

**Rollback (failure state of steps 5-7):** stop the three, restore the backed-up binary by `.new`+`mv`,
`up -d --no-deps --pull never --force-recreate api ingestor admin`, check the old sha, `RestartCount` 0 and `running`
in each container. The
old binary ignores the extra column (it neither reads nor drops it). A later roll-forward must run `--migrate`
again: the old binary appends backlog rows by `MAX` without raising the counter. The DB dump is only for a migrate
that damaged data, not for a rollback.

## Acceptance (V6), on the fixtures, no live LLM

Every model call goes to the chat stub (script mode, no default); each step reports stub hits and misses, and a
miss fails the step. A DB dump precedes the first write (step 2 of V5 is that dump).

- **A-T (toggle, W):** disable then enable W's d3 through the API. Claims: each status commit and its
  `doc_disabled` / `doc_enabled` backlog row land together (backlog row `created_at` within the toggle request;
  read via the claim line ids); both batches claimed and acked; W ends `completed`/0. Merged rows citing d3: N > 0
  before, **0 after the disable's ack** (the retraction, r1 F7), N again after the enable's ack (the re-merge).
- **A-D (delete, W):** upload a fresh throwaway document d6 to W (`kestrel_d4.txt` text), parse, wait for its
  `doc_completed` ack; then delete d6 through the API. Claims: `doc_deleted(d6)` is in the backlog when the delete
  returns (or already claimed, seen in the claim line), and the `document` row of d6 is gone at that moment; after the ack, 0 points with `doc_id=d6` in W's compile
  collection and 0 merged rows citing d6 only.
- **A-F (fork re-parse, 887ed732), rescoped (Neon r2 R2-F1, lead-verified):** an API re-parse runs with
  `RerunWithDelete` (`chunk.go:997`), so `clearParseResults` → `deleteCompiledProducts` removes the document's compiled
  rows **before** the compile (`document_parse.go:181-185`, `:538-597`); `loadCompiledState` then finds no old ids
  (`fork_compile_run.go:109`), `StaleIDs` is empty and the stale delete + `D, C` pair cannot run on this route. The
  wiki MAP cache (`wiki_map_cache:<docID>`, kept across the clear) would also bypass any stub variant. So A-F re-parses
  `ad5027e3` under the plain `stub_script_v2.json` (default removed) and claims only the completion side of B8:
  the `doc_deleted` publish of the clear, then the fork completion's `doc_completed` in the backlog/inflight while the
  `ingestion_task` row is COMPLETED (sampled together in one SELECT at 200 ms), claimed and acked; 8 compile rows after;
  stub 0 misses; no `COMPLETE-ENQUEUE-FAILED`/`STALE-*` line. **The stale-repair pair is not exercised on the lab**: its
  evidence is the U7b pins (P2, P6, P8a-e); the register entry and V8 say so.
- **Smoke:** `scripted_steps_20261212/rc736_smoke.sh` (retrieval 3 datasets, chunk list, images, graph).
- **Log scan** (api, ingestor, admin since the window): 0 `COMPLETE-ENQUEUE-FAILED`, `STATUS-ENQUEUE-FAILED`,
  `DELETE-ENQUEUE-FAILED`, `STALE-REPAIR-FAILED`, `REVERT-EVENT-FAILED`, `DELETE-RETRACT-PENDING`; 0
  `byte drift|traceback|panic`; error-level lines listed and accounted for.

## RC-767 hold measurement (V7)

Claim to prove: the consumer's `withWriteLock` hold of the kc row (`scheduler.go:473-488`, a FOR UPDATE that is the
transaction's first statement) stays well below the 50 s lock wait on a lab dataset.

- **Sampler** (root, read-only, 100 ms): `performance_schema.data_locks` (OBJECT_NAME `knowledge_compile_docs`,
  LOCK_TYPE RECORD, LOCK_MODE X…, GRANTED) joined to `information_schema.innodb_trx` on the transaction id; emits
  `now, trx_id, thread, trx_started, lock_data (dataset id)`. Hold of a transaction = last seen − `trx_started`
  (resolution 100 ms plus the query time; a hold under one period can be missed, which only lowers the maximum of
  short holds, not the long ones the claim is about). Claim, ack and publish transactions also lock the row; they are
  listed too, matched by time to the ingestor's batch log lines.
- **Controls:** (c0) 30 s idle, 0 rows; (c1) a root session holding W's kc row `FOR UPDATE` for `SLEEP(5)`: the
  sampler reports one transaction with a hold of 5.0 ± 0.3 s on W.
- **Runs:** every V6 batch (A-T, A-D, A-F) is sampled. Attribution (R2-F3, folded): a `withWriteLock` hold is a sampled
  transaction on that dataset's kc row with `trx_rows_modified` = 0 (its `FirstOrCreate` FOR UPDATE modifies nothing
  on an existing row; `UpdateProgress`, `TouchClaim`, `SetError`, claim and ack all update the row) whose
  [first seen, last seen] lies **within** an ingestor `claimed`→`acked` window of that dataset. A run whose batches
  show no such transaction records "withWriteLock < one tick (0.1 s), not sampled" and is inconclusive for
  attribution; any transaction with hi ≥ 25 s still fires the trigger whatever its attribution. Control c1b
  (07:22Z): a 3 s FOR UPDATE reported [2.92, 3.86], rows_modified 0, query visible.
- **Bounds:** `innodb_trx.trx_started` has 1 s resolution and includes any lock wait before the grant, so
  hi = last seen − `trx_started` is an upper bound (errs safe for the trigger); lo = last seen − first seen. Control
  c1 (done 2026-12-16 07:07Z): true 5.00 s, reported [4.95, 5.48]; c0: 100 ticks, 0 holders (r1 F10).
- **Verdict rule:** any hi ≥ 25 s (half the lock wait) → the trigger fires: register RC-767 is raised and a
  narrowing design is the next unit. All holds < 25 s → recorded as a **lower bound from stub fixtures** (1-5
  documents). The trigger stays armed: the entry asks for a real dataset, and `music`'s compile calls a real model,
  which needs the operator's OK (no live LLM testing). The operator question is asked, not assumed.

## Not in scope

- The 7 kc rows of deleted datasets (record only).
- RC-68's live checks (P-SYNC), RC-383, RC-411.
- The optional D3 mutant (U7d) stays a recorded gap.

## Review fold (Terra r1, `plan_review_terra_r1.md`, REWORK)

All ten findings folded: F1 (`-f`; the window script already had it), F2 (rollback recreate + sha, steps 1-4
failure state), F3 (orphan rows saved before a DELETE), F4 (no log grep; exited container), F5 (e2e compile +
`ingestion/task` mysql tier), F6 (per-test comparison), F7 (retraction check), F8 (stub variant, independent
expected stale set, V8 wording), F9 (attributed interval or inconclusive), F10 (bounds). Round 2 goes to Neon.

## Review fold (Neon r2, `plan_review_neon_r2.md`, DO NOT SHIP; round cap reached, lead-verified fold)

- R2-F1 BLOCKER, verified (`document_parse.go:181-185`, `fork_compile_run.go:109,196`): A-F rescoped; the pair is
  pin-only. Remaining risk (pre-existing design property, not a regression): the stale-repair pair runs only on
  routes that keep old compiled rows into the compile (a redelivery or resume), never observed live.
- R2-F2: already resolved before the fold. `v2/e2e_compile_ingestion_task.log`: `ok ragflow/internal/ingestion/task
  [no tests to run]` with tags integration,e2e; `v2/it_ingestion_task.log`: `ok … 10.656s`. `v2v3.sh` now lists it.
- R2-F3: attribution by `trx_rows_modified` = 0 inside the claim window; sampler prints rows_modified, query and
  first_seen.
- R2-F4: `SQLR` keeps stderr and stops on failure; every count is checked numeric; both DELETEs guarded; step 7
  checks state before the sha; the log grep is gone.
- R2-F5: rollback state check; A-D document-row check.
- V2 result at M (4f5afaead1): unit tier 9/9 packages ok (0 FAIL); mysql tier 7/7 target packages ok; every FAIL line
  is `internal/deepdoc/native` (43 per run, the runner's native suite with missing gitignored testdata, untouched by
  U7). V3: T6 PASS, both subtests, no SKIP.
- Trunk moved after M (docs-only register commits `7748a55190`, `a91f78311d`): V4 merges trunk into `rc649/u7` again
  (or `--no-ff` the branch into trunk) and checks the non-docs diff to `3890c2615b` is still empty before building.
