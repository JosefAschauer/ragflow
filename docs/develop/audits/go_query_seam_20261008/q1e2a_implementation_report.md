# Gate Q1 slice Q1-e2a: implementation report (2026-10-12)

Branch `spike/go-qdrant-rc1`, HEAD `4e5919108` (Q1-e1). Working tree only, nothing committed. Plan:
`q1e2_plan_v2.md`, amended by `q1e2_plan_v2_1.md` and by `q1e2_plan_v2_2.md`. The addendum's final leave list L1–L10
is the authoritative one. Reviews: `review_q1e2_plan*.md`. Driver contract: `q1e1_implementation_report.md`, section
"Q1-e2 driver contract (revised in fix round 3, amended in fix round 4)". Evidence: `q1e2a/`.

## Outcome

- **Built, tested and mutation-checked:** the code, the tests and the mutation check are done.
  - 89 tests pass on the host (3.10) and in the lab runtime (3.13). 42 of them are new: 22 driver tests and 20 window
    tests. (After fix round 1: 114 on the host, 27 driver and 40 window tests; see the last section.)
  - The mutation check killed all 37 new mutants. (After fix round 1: 62/62.)
- **Real run stopped by a production precondition, as the hard rules require.** `enter` refused at its first step
  (`preconditions`) for two reasons, both measured. `leave` then ran L8, L9 and L10, the lab is in its default
  state, and `state.json` is absent. **P1 was not run.** Neither was any later enter step (ingestor stop, dump,
  conf/DB change, profile, api recreate, L14 `up` probes, smoke).
  1. **Production is not idle under the v2.2 M2 predicate.** It counts 11 `task` rows with `0 <= progress < 1`. All
     11 are dataset-level `graph_raptor_x` rows: 9 `graphrag` and 2 `visual_graph`, last updated between 2026-07-20
     and 2026-08-01 (listed below). M2 removed the age cut on purpose. These stale rows therefore fail the check
     every time, whatever the operator's statement that production is idle.
  2. **The pre-P1 check fails on `needs_key`.** Production `tenant_llm` 98 stores a 1-character `api_key` that is not
     JSON. Under `storedKey` (`internal/forkquery/route/models.go`) that is a stored credential, so `needs_key` is
     true. The lab instance has an empty `api_key` (plan v2.1 N5 and the Q1-e amendment), so its `needs_key` is
     false. The plan predicted false on both sides. The other four fields are equal with the planned rows.

  Both are operator decisions. Neither was worked around.
- **Shared-runtime use after the idle check read 11.** After `q1e_prod_ro.sh idle` returned 11, I ran 6 query
  retrievals through `model-egress` on production's `jina-hf-runtime`, each with its query encodes:
  - 3 in rehearsal item 3, to show that D holds under API use, which L6 depends on;
  - 3 in the real `leave` L9 lab smoke, which the addendum table runs always.
  No reranker call was made and nothing went through the q1e forwarders.
- **Not run by me:** the `codex-code-reviewer` diff review. That is the next step in the slice order.

## Files

| file | change |
|---|---|
| `docker/compose.go-egress.yml` | new service `q1e-lab-proxy` (profile `q1e`, plan v2.2 B1). New top-level external network `qdrant-go-private` → `ragflow-go-lab_qdrant-go-private`. Lifecycle comment covers the window script, the proxy and the probe script |
| `docker/compose.go-app.q1e.yml` | header comment: the probes come from the window probe script |
| `vision_sidecar/harness/q1e_lab_window.sh` | new. Entry point (`enter [--run id]`, `leave`, `status`) |
| `vision_sidecar/harness/q1e_lab_window.py` | new. The journaled window: state, journal, enter steps, L1–L10, status |
| `vision_sidecar/harness/q1e_prod_ro.sh` | new. Read-only production MySQL helper (from the SV helper), with the `idle` check (v2.2 M2) |
| `vision_sidecar/harness/q1e_driver.py` | new. `cases`, `p1`, `smoke`, `lab-smoke` |
| `vision_sidecar/harness/q1e_l14_window_probes.sh` | new. L14 probes `up` and `down` for the window (from `q1e1/l14_probes.sh`) |
| `vision_sidecar/harness/q1e2_mutation_check.py` | new. Mutation checker for the two new test modules (sibling of `q1e_mutation_check.py`) |
| `vision_sidecar/test_q1e_driver.py` | new. 22 tests (27 after fix round 1) |
| `vision_sidecar/test_q1e_window.py` | new. 20 tests (fake mode, crash safety; 40 after fix round 1, incl. real-Ops and stub-docker script tests) |
| `vision_sidecar/README.md` | adds both modules to the suite command; host run and mutation command |
| `docs/develop/go_lab_rebase_prompt.md` | L14 "Q1-e2 amendment" |
| `docs/develop/audits/go_query_seam_20261008/q1e2a/` | evidence: test and mutation logs, cases, real-ops rehearsals, the real enter/leave |

## Design and deviations from the plan

1. **The window script is Python with a shell entry point.** The plan names `q1e_lab_window.sh enter|leave|status`.
   The `.sh` is an `exec python3 -B q1e_lab_window.py`, because fsynced JSON state and the journal need more than
   bash offers.
   - Every external effect goes through one `Ops` object. Every docker or mysql call is `timeout N …`, with a
     subprocess timeout as a backstop.
   - The fake-mode tests swap in a fake `Ops`. The conf file stays a real file in a temp directory.
2. **State and journal.**
   - `state.json` (0600, atomic: temp file, fsync, rename, directory fsync) is written before the first change. It
     holds the run id, the conf sha256/mode/uid/gid/inode, the container states and image ids, the app image id, and
     one ordered log. Each `{step, started, done}` entry is fsynced before the step acts.
   - `leave` writes its L-steps to the same log. Skipped steps are logged with `skipped: <reason>`; done or skipped
     steps are not re-run.
   - `journal.json` holds every before-row and planned insert id. It is written and fsynced before the first DB
     write; the fake asserts this ordering.
   - At L10, `state.json` and `journal.json` are archived under `q1e-window/runs/<run>/` and `state.json` is
     removed. They are kept rather than deleted, for the record.
3. **Leave follows the addendum table exactly.**
   - The `started` markers select steps; the order is always L1…L10.
   - L6 runs only when `d_before` is done; otherwise it is skipped and recorded. A failed L6 is recorded and does not
     stop L7 (NEW-1). A failure in any other step stops `leave` with the state kept.
   - L2 checks the backup's sha256 before truncating the target. A partial `conf_backup` (started, not done) is
     deleted and the conf is left untouched. A complete backup whose `conf_change` never started is kept.
   - L4 and L5 inspect first; a resource already gone counts as done.
4. **The pre-P1 check also runs as an `enter` precondition, on the planned values.** These are reads only, before
   anything changes. It runs again in `db_change`, on the rows as written (plan v2 step 6). Production's `needs_key`
   is computed in SQL with `storedKey`'s rules (`ROW98_SQL`); the key value is never read. The lab side is a Python
   mirror of `route/models.go`: `providerInstance`, `buildConfig` and `storedKey`, plus the catalog fallback. The
   Go resolver's own output is not observed before P1 (see Not verified).
5. **Other preconditions** (all checked, all failures reported together):
   - api and admin running; jina-egress running;
   - no q1e container or network exists;
   - lab `ingestion_task` statuses: any of CREATED, SCHEDULED, RUNNING or STOPPING refuses, and any value outside
     the seven known statuses refuses;
   - production idle (`q1e_prod_ro.sh idle`);
   - row 98 belongs to the dataset tenant and has type rerank;
   - none of the run's stores (`L`, `M`, `SMOKEL`, `SMOKEM` `.<run>`) exists.
   Quiescence is checked again after the ingestor stop.
6. **D (lab-wide digest).**
   - Every lab table (57): `COUNT(*)` and `BIT_XOR(CRC32(JSON_ARRAY(<all columns>)))`, the V4 first form only.
   - The exact point count of every lab Qdrant collection.
   - A **MinIO object-listing digest** of the lab bucket (v2.1 "What D does not cover", second option): the
     `xl.meta` count, total size, and the sha256 of the sorted (path, size) list, read on the host from
     `/home/jo/rf/ragflow-go-lab/minio/ragflow-go`.
   - The Qdrant counts and the lab API both go through helper containers in the api's network namespace
     (`--network container:ragflow-go-app-api-1`), so the only new container on `qdrant-go-private` is the plan's
     stand-in probe.
7. **Driver control transport.**
   - The driver runs `docker exec -i <container> /usr/bin/python3 -B -c CLIENT <port> <method> <path>`. It does not
     use `q1e_*.py ctl`, which prints only the body: the driver needs the HTTP status to tell 200, 409 and 500 apart.
   - The control timeout is `CONTROL_TIMEOUT` (310 s). The wrapping `timeout` adds 20 s.
   - The unit tests run the same `CLIENT` through a local interpreter.
8. **Driver rules as implemented.**
   - **Rule 1:** `failures`, `late_failures` and `inflight_at_close` are checked for every server on every `end(k)`.
   - **Rule 2:** E_k vs B_{k+1} on `counts` and `late`, per server. After the last case: a settle wait of `SETTLE_S`
     = 16 s (≥ `DRAIN_S` + production's 10 s client timeout), then `GET /_q1e/counts` vs E_last.
   - **Rule 4:** one sequential `end(k)` per server.
     - **409 (`end_busy`):** the run aborts after one `GET /_q1e/state`; the call is never retried.
     - **500 (`control_error`):** the run aborts with no retry and the window left open (M5, stricter than the
       contract). This is recorded here as the plan asks.
     - **Control timeout:** the run aborts; `end(k)` is never re-sent.
   - **Rule 6:** after the settle wait, `GET /_q1e/state`'s late lists are read. Any late entry fails the run.
   - **Rule 7:** `slow` and `timeout_candidates` are copied per case. The P1/P2 flags belong to Q1-e2b.
   - A case also fails unless the API answers HTTP 200, code 0, with at least one chunk.
9. **P1 store acceptance** (v2.1):
   - `L.<run>/<k>` must hold `POST …/points/query`.
   - `M.<run>/<k>` must hold `embed /embed` (embedding) and `embed /pooling` (visual).
   - It must hold a rerank exchange on rerank-on cases and none on rerank-off cases.
   - Any non-2xx store entry or end(k) occurrence in any server's window fails P1, exactly like the smoke
     (main-session ruling on review finding 4, fix round 1; this item first recorded them only, because v2/v2.1 do
     not name them). Both lists are kept per case (`non2xx`, `occurrence_non2xx`).
10. **Smoke** (M1 with NEW-2/NEW-3): q1e-lab-proxy → `SMOKEL.<run>`, q1e-model → `SMOKEM.<run>`, case `smoke`, one
    Psychology retrieval with a fixed question (`SMOKE_QUESTION`).
    - Every occurrence in both windows must be 2xx (a canned 200 counts).
    - At least one `/embed`, one `/pooling` and one `points/query` are required.
    - Rules 1/2/6 apply as in P1.
    - The L9 lab smoke asks one fixed question per dataset (`LAB_SMOKE_QUESTIONS`) and requires code 0 with chunks.
11. **The gold set is not in MySQL.** The plan said "read-only SELECT", but production's `gold_set_service.py` reads
    managed files `$GOLD_SET_DIR/<dataset>.json` and the captured citation feedback `$EVAL_CITATION_FEEDBACK_PATH`.
    Both were read with read-only `docker exec ragflow_test printenv|cat`. No Psychology question exists, so the
    heading rule applies (Measured, below).
12. **"L3 runs when only `conf_change` started"** (without `api_recreate`) is pinned since fix round 1 by the
    recreate call itself (`test_l3_runs_when_only_conf_change_started`, mutant W25).

## Measured open items

| item | value | evidence |
|---|---|---|
| Lab statuses "not finished" | `common.ActiveTaskStatuses` = CREATED, SCHEDULED, RUNNING, STOPPING (`internal/common/constants.go:32-43`). Known terminal: COMPLETED, FAILED, STOPPED. Lab today: COMPLETED 112, FAILED 8, STOPPED 2 | `realops/read_ops.json` |
| Reranker row shapes (lab resolver) | `tenant_model_provider` (`id`, `provider_name` `VLLM`, `tenant_id` `18ae692a…`, timestamps). Reused if the tenant has one (NEW-5); today it has none. `tenant_model_instance` (`instance_name` `q1e-reranker`, `api_key` `''`, `status` `active`, `extra` `{"base_url":"http://q1e-model:18102"}`). `tenant_model` (`model_name` `jinaai/jina-reranker-m0___VLLM`, `model_type` 16, `status` `active`, `extra` `{"max_tokens":3096,"runtime_model_name":"jinaai/jina-reranker-m0"}`). The `default` instance's `extra.base_url` becomes `http://q1e-model:18101`. Ref: `jinaai/jina-reranker-m0___VLLM@q1e-reranker@VLLM`. `max_tokens` and `runtime_model_name` sit in `extra` because row 98 sets both; without them two more fields differ | `realops/db_write_rehearsal_rolled_back.json` (exact SQL) |
| Pre-P1 check | Row 98 fork config: VLLM, `jinaai/jina-reranker-m0___VLLM`, runtime `jinaai/jina-reranker-m0`, `max_tokens` 3096, `needs_key` **true** (1-char non-JSON key, `keyed=1` in SQL). Lab served config: equal except `needs_key` **false**. **Fails** | `realops/read_ops.json`, `r20261012t114727/window/preconditions.json` |
| Gold-set source | `GOLD_SET_DIR=/ragflow_data/evaluation/gold_sets` (empty; no managed file for Psychology). `EVAL_CITATION_FEEDBACK_PATH=/ragflow_data/evaluation/eval_citation_feedback.jsonl`: 132 entries (music 117, TCM 14, 1 without a dataset id), **0 for Psychology** | `cases.json` provenance |
| The two Psychology questions | Heading rule: documents in ascending `doc_id` order; in each, text points in ascending (`page_num_int[0]`, `top_int[0]`, point id) order; the first markdown heading line (`#`–`######`) with at least two words. The first two documents that have one: (1) **"Das Unbewusste und die psychoanalytische Praxis"** (doc `591a391c…`, point `89deb783…`, page 1); (2) **"Erich Fromm Gesamtausgabe"** (doc `597b0f58…`, point `f0175b51…`, page 1). Both are the page-1 title headings of two books; the operator may weigh that when accepting the rule. 16,119 points read from lab `qdrant-go` (the imported production points) | `cases.json` |
| Dialog | The only production dialog on Psychology alone: `eae1f4a2b2af11f181271de208d4ec14` "psychology" (`similarity_threshold` 0.2, `vector_similarity_weight` 0.3, `top_n` 20, `top_k` 1024, `rerank_candidates_count` 64, `rerank_id` empty, `meta_data_filter` `{}`) | `cases.json` |
| Overrides (labelled in `cases.json`) | `page` 1; `page_size` 10 (dialog `top_n` 20); `highlight` false; `top_k` verbatim with the v2.1 N5 label; `rerank_id` injected on rerank-on cases (lab provider-instance ref, production `"98"`); `meta_data_filter` absent | `cases.json` |
| Cases | `psy-q1-r0`, `psy-q1-r1`, `psy-q2-r0`, `psy-q2-r1`. The lab and production payloads are byte-equal except `rerank_id` (asserted in `build_cases`) | `cases.json` |
| Store paths | Root `/home/jo/rf/ragflow_go/.runtime/q1e/stores` (2775 jo:jo, empty). The run would write `L.<run>/<k>.json`, `M.<run>/<k>.json`, `SMOKEL.<run>/smoke.json`, `SMOKEM.<run>/smoke.json`. **None was written** (P1 and the smoke did not run) | `ls` |
| q1e-lab-proxy | Control port 18299. Flags exactly as v2.2 B1: `serve --listen 0.0.0.0:6333 --upstream http://qdrant-go:6333 --control 18299 --stores /stores`, every class `off`, upstream `http://qdrant-go:6333` (live rehearsal) | `realops/profile_rehearsal.log` |
| Production idle (M2) | `active` 11, `null_update_time` 0, `null_progress` 0, total 5,961, session read-only 1. The rows: `graph_raptor_x` graphrag ×9 (progress 0–0.53, update_time 2026-07-20 07:20 to 2026-07-21 08:03) and visual_graph ×2 (2026-07-29 07:30 progress 0; 2026-08-01 18:09 progress 0.39) | `realops/prod_idle.jsonl`, `r20261012t114727/window/preconditions.json` |
| Psychology vision | `fork_dataset_profile.vision_settings`: `vision_retrieval_id jinaai/jina-embeddings-v4@default@HuggingFace`, SPLADE `naver/splade-v3-distilbert`, no quantization, so `/pooling` is expected | lab SELECT |
| MinIO (route storage) | Covered by D's object-listing digest rather than by citing call sites | `realops/digest_*.json` |
| Production env names (the vendored retrieval path) | Not measured. This item belongs to Q1-e2b (harness) | — |

## Tests

```
$ cd vision_sidecar && python3 -B -m unittest test_q1e_driver test_q1e_window test_q1e_servers   (host, Python 3.10.12)
Ran 89 tests in 83.787s
OK
```
`q1e2a/tests_host.log`. Lab runtime, with the README docker command and the two modules added:
`Ran 89 tests in 105.276s / OK (skipped=1)`. The skip is Q1-e1's gateway.go test, which is not mounted in that
container (`q1e2a/tests_lab_runtime.log`).

New tests:
- **Driver** (`test_q1e_driver.py`, 22 tests): a clean run writes the stores and turns every class off; a failure
  inside a window fails the case; an API answer without chunks, with a non-zero code or with a helper error fails the
  case; store acceptance (missing `/pooling`, missing `points/query`, missing rerank, missing store); the smoke's
  all-2xx rule and its `/pooling` and `points/query` rules; a straggler after the last end fails at the settle read;
  a counter delta between E_k and B_{k+1} fails the run; a late list at the settle read fails the run; late failures,
  inflight or failures in the end answer fail the case; `end_busy` is never retried; a control timeout fails the run
  and `end` is never re-sent; `control_error` aborts with no retry; a refused `begin` aborts; the transport parses
  the status and recognises a timeout; the timeout constants; the gold-set derivation, the heading rule, the four
  cases, `entered_run`.
- **Window** (`test_q1e_window.py`, 20 tests, fake mode): full enter then leave, in the final order; a second enter
  refuses and touches nothing; leave with no window; **leave after an early refusal only skips and removes state**;
  **leave after a refusal once the ingestor stopped restarts it** (NEW-1); a failed dump restarts the ingestor;
  leave after a failure at `db_change`, `profile_start`, `api_recreate`, `probes_up` and `smoke` restores; a crash
  in the middle of the conf write is restored from the backup; a partial conf backup is deleted and the conf left
  untouched; the conf restore checks the backup before truncating; each of the four active statuses refuses; an
  unknown status (`CANCELLED`) refuses; a reranker that differs from row 98 refuses; an existing VLLM provider is
  reused and never inserted or deleted; a D mismatch keeps the state but still starts the ingestor; leave resumes
  after a failed step without repeating done steps; jina-egress is checked at L8; the conf replacements; `storedKey`;
  the served config vs row 98.

  The fake models Docker's "network has active endpoints" refusal, so a wrong leave order fails the full test.

## Mutation evidence (`q1e2a/mutation.log`)

`python3 -B vision_sidecar/harness/q1e2_mutation_check.py`: baseline (30 pinning tests) green, then **37/37 KILLED**,
live tree unchanged.
- **D1–D20 (driver):** rule-1 failures, late failures and inflight ignored; no E_k/B_{k+1} boundary; no settle
  comparison; late lists ignored; `end` retried after `end_busy`, after a control timeout and after `control_error`;
  a timeout not recognised; no-chunk and non-zero-code answers accepted; the smoke's existential-only 2xx check; the
  smoke and store acceptance not requiring `/pooling`; no rerank check; settle shortened; the production payload
  given the lab ref; one-word headings admitted; classes not turned off.
- **W1–W17 (window):** L7 tied to D_before; an L6 failure stopping L7; networks removed before the api recreate; an
  unknown status accepted; STOPPING not active; the conf restored without a backup check; a partial backup
  restored; state removed after an L6 failure; a second enter not refused; no journal; the provider inserted twice;
  `needs_key` not compared; the conf written to a new inode; no re-check after the stop; the idle result ignored; L1
  not deleting the inserts; `storedKey` treating a non-JSON key as no key.

In the first full run, two mutants survived; both were weak tests, now fixed:
- **D12:** the code-100 subcase had no chunks, so the no-chunk check caught it instead.
- **W5:** the test iterated the module's own `ACTIVE_STATUSES`; it now uses the literal list from `constants.go`.
A re-run of those two and then a full run killed every mutant. While debugging W5, I applied a `sed` to the live
`q1e_lab_window.py` and restored it. Its `ACTIVE_STATUSES` line was checked afterwards, and the checker's
"live tree unchanged: True" in the final full run confirms the tree.

## Real-ops rehearsals before the real run (lab in scope; production read-only)

0. **`window_conf` and one real dump** (`realops/conf_and_dump_check.log`):
   - `window_conf` applied read-only to the real lab conf (not written) makes exactly the two intended line changes,
     and the conf sha256 is unchanged.
   - `Ops().dump()` wrote a complete lab dump `/mnt/backup/ragflow-go-lab/db-backups/ragflow_go-q1e2a-dumpcheck-20261012T1155.sql`
     (20.8 MB, mode 0600, 1.0 s; `Dump completed` checked) through the same root `mysqldump` path that `d_before`
     uses.

1. **`q1e_driver.py cases`:** production gold-set paths and files (read-only `docker exec`), the dialog through
   `q1e_prod_ro.sh`, and lab `qdrant-go` points through a helper in the api's namespace. Output: `q1e2a/cases.json`.
2. **Read-only `Ops` against the real lab and production:** D in 1.7 s (57 tables, 14 Qdrant collections, MinIO
   70,642 objects); the statuses; the default instance; the VLLM provider (none); row 98's fork config; the planned
   served config and its diff (`needs_key`). Evidence: `realops/read_ops.json`, `realops/digest_1.json`.
3. **D stability under API use:** `q1e_driver.py lab-smoke` (music 30 chunks/4.0 s, Psychology 30/5.4 s, TCM
   30/14.3 s, all code 0) between two digests → equal. This shows that the API token helper works and that
   retrievals write nothing D covers. Evidence: `realops/lab_smoke.json`, `realops/digest_2_after_lab_smoke.json`.
   Note: this smoke used production's shared jina runtime (3 query encodes) while the M2 check reads 11 stale rows.
   It is the routine lab smoke that `leave` L9 also runs.
4. **The window's DB writes and undo in a rolled-back transaction**, built with the window's own SQL builders: the
   update, three inserts, the read-back (served config from the written rows: VLLM, `…___VLLM`, runtime
   `jinaai/jina-reranker-m0`, 3096, `needs_key` false), the L1 undo (deletes and restored extra; before-row equal; 0
   left), then `ROLLBACK`. The digest afterwards equals `digest_1`. Evidence:
   `realops/db_write_rehearsal_rolled_back.json`, `realops/digest_3_after_rehearsal.json`.
5. **Profile lifecycle without the api or any conf/DB change:**
   - `Ops.profile_up` (0.5 s); both servers answer control with every class off and the expected upstreams.
   - The driver's docker-exec control transport works on both servers (`counts`, `state`, `mode`).
   - The probe from `q1e-lab-proxy` with the B3 lists exits 0.
   - Teardown: `Ops`-based L4 and L5 removed all four services and both networks; jina-egress kept running; the api
     stayed on its default networks.
   - `q1e_l14_window_probes.sh down` with the recorded former addresses exits 0.
   - Evidence: `realops/profile_rehearsal.log`, `control_transport_docker_exec.log`, `proxy_probe_rehearsal.log`,
     `profile_teardown.log`, `probes_down_after_rehearsal.log`, and the default-topology baseline `realops/probes_down_baseline.log`.

## The real run (`q1e2a/real_enter.log`, `real_leave.log`, `real_state_*.json`, `r20261012t114727/window/`)

- `enter` (run `r20261012t114727`): `state.json` was written (0600, directory 0700), then `preconditions` failed with
  both reasons: production busy (`active` 11) and pre-P1 `needs_key` lab false vs production true. Nothing else
  started; the ingestor was not stopped. Exit 1.
- `leave`: L1–L7 skipped with their reasons (L6 "no D_before").
  - **L8:** the topology assertion passed: no q1e network or container; jina-egress running; the api on
    `ragflow-go-lab_model-egress` + `ragflow-go-lab_qdrant-go-private`; admin in the api's namespace; the ingestor
    running. The `down` probes from the real api and the real ingestor exited 0.
  - **L9:** the lab smoke passed on all three datasets.
  - **L10:** state archived in `q1e-window/runs/r20261012t114727/`, `state.json` removed. Exit 0.
- This is the real-system walk of "leave after an early `enter` refusal" (v2.1 acceptance and NEW-1, refusal before
  the ingestor stop).

### Acceptance (Q1-e2a)

| item | result |
|---|---|
| Driver unit tests vs a stub, mutation-checked (failure fails the case, counter delta fails the run, `end_busy` not retried, control timeout fails the run) | PASS (22 tests; D1–D20 killed) |
| Crash-safety tests (second enter refuses; leave after each failed step restores; early refusal; leave order; jina-egress; four active statuses; unknown status; NEW-1) | PASS in fake mode (20 tests; W1–W17 killed). Real walk: early refusal only |
| Every case code 0 with chunks | NOT RUN (enter refused) |
| `L.<run>/<k>` points/query; `M.<run>/<k>` /embed, /pooling, rerank on rerank-on cases | NOT RUN |
| `failures == []`, no counter deltas | NOT RUN |
| L14 `up` probes exit 0 | NOT RUN (the window never opened). The `q1e-lab-proxy` part was rehearsed by hand |
| L14 `down` probes exit 0 | PASS (real leave L8; also after the profile rehearsal) |
| `D_after == D_before` | NOT APPLICABLE in the real run (no D_before; L6 skipped). The lab digest after the run equals the one taken before (`realops/digest_4_final.json` = `digest_1.json`) |
| Conf sha/mode/owner restored | Conf never changed: sha256 `fb1828b7…094c`, 0640 jo:jo, inode 44046078, equal to `state.json`'s original |
| jina-egress running | PASS |
| Post-leave smoke OK | PASS (L9) |

## Final lab state

`state.json` is absent (archived under `/home/jo/rf/ragflow-go-lab/q1e-window/runs/r20261012t114727/`). The ingestor,
api and admin are running on their default topology; jina-egress is running. No q1e container or network exists.
The lab conf and DB are unchanged (digest equal). The store root is empty. No lab DB dump was taken for the window,
because `d_before` never started.

## Decisions needed before P1 (not taken here)

1. **M2 vs the 11 stale `graph_raptor_x` rows.** Options include an operator ruling that names these rows as
   abandoned (for example, a recorded exclusion by id), or a production-side cleanup. The cleanup is outside this
   slice and outside the lab's read-only access to production. As written, the predicate cannot pass.
2. **`needs_key`.** Row 98's 1-character key makes production's reranker "keyed". The lab instance has no key. With
   a key, the lab worker would refuse the request by name (`rerank_model_key`, `canonical_query.py:319`) without a
   rerank key mount. Options: rule that this placeholder key equals no key for this comparison (the vLLM server
   ignores it, and the rerank body is the same), or mount a rerank key in the lab. Either way, the plan's "needs_key
   (false)" premise is refuted.

## Not verified

- No live window step after `preconditions`: the ingestor stop, the dump, the conf change, `db_change` (only
  rehearsed in a rolled-back transaction), the api recreate with the override, the L14 `up` probes (only the proxy
  part by hand), the window smoke and P1.
- The Go resolver's served rerank config was not observed. The window computes it with a Python mirror of
  `route/models.go`. The first P1 rerank exchange in `M` would show the runtime model name the worker sends.
- `q1e_driver.py p1` and `smoke` ran only against loopback stubs, not the containers.
- Production environment-variable names for the harness (Q1-e2b).

## Tree

```
 M docker/compose.go-app.q1e.yml
 M docker/compose.go-egress.yml
 M docs/develop/go_lab_rebase_prompt.md
 M vision_sidecar/README.md
?? docs/develop/audits/go_query_seam_20261008/q1e2a/
?? docs/develop/audits/go_query_seam_20261008/q1e2a_implementation_report.md
?? vision_sidecar/harness/q1e2_mutation_check.py
?? vision_sidecar/harness/q1e_driver.py
?? vision_sidecar/harness/q1e_l14_window_probes.sh
?? vision_sidecar/harness/q1e_lab_window.py
?? vision_sidecar/harness/q1e_lab_window.sh
?? vision_sidecar/harness/q1e_prod_ro.sh
?? vision_sidecar/test_q1e_driver.py
?? vision_sidecar/test_q1e_window.py
```
(plus the untracked plan/review files present at session start). No secret is in the repo or the evidence: the
token and passwords travel on stdin only. The only `api_key` in the evidence is the lab `default` instance's empty
value.

## Operator rulings and the real run (main session, 2026-10-12)

**Rulings (operator, 2026-10-12), applied by the main session:**
1. **Production idle.** The 11 stale dataset-level tasks (9 graphrag, 2 visual_graph; last updated 2026-07-20 ..
   2026-08-01, abandoned part-way) are recorded as known stale in `q1e_prod_ro.sh`. Each is matched on
   `(id, update_time)`, so one that resumes counts as active again. Any other unfinished task makes production busy.
   The idle JSON gains `stale_known`.
2. **Reranker `needs_key`.** It is dropped from the pre-P1 equality check (`RERANK_FIELDS`) and recorded as a
   deviation in `pre_p1_check.json` (`deviation_needs_key`). Production row 98 stores a placeholder key, so the fork's
   `needs_key` is true; the lab instance has none, so the lab's is false. Store keys never include headers.
   - The refusal test now uses a differing `llm_factory`, because the lab's `max_tokens` is copied from row 98.
   - Mutant W12 now drops `llm_factory`.

**Tests after the rulings** (host 3.10): `test_q1e_driver` + `test_q1e_window` ran 42 tests, OK; with
`test_q1e_servers`, 89 OK. Mutation check `q1e2a/mutation_rulings.log`: baseline green (30 pinning tests), 37/37
killed, live tree unchanged.

**Real run `r20261012t121834`** (evidence `q1e2a/real_enter2.log`, `real_p1.log`, `real_leave2.log`, `p1/`,
`real_run_r20261012t121834/{state.json,journal.json}`):
- **Production idle** at `enter`: `active 0`, `stale_known 11`, `null_update_time 0`, session read-only 1.
- **`enter`:** all ten steps done. The ingestor was stopped with lab tasks COMPLETED 112, FAILED 8, STOPPED 2 (none
  active). The dump went to `/mnt/backup/ragflow-go-lab/db-backups/ragflow_go-pre-q1e-r20261012t121834.sql`. The
  reranker rows were provider `181d9388…`, instance `c70422a8…` and model `49705dce…`. L14 probes `up` and the smoke
  passed: every occurrence was 2xx, with `/embed`, `/pooling` and `points/query` present.
- **P1:** all 4 cases answered HTTP 200, code 0, 10 chunks each (3.4-6.8 s). `failures == []`, no store problems, no
  non-2xx occurrences, no run failures. Stores, checked by the main session per case:
  - `L.<run>/<k>`: 13 exchanges, all 200 (3 `points/query`, 1 `points/scroll`, 6 `exists`, 3 collection-info GETs);
  - `M.<run>/<k>`: `/embed` and `/pooling` on every case, plus `/score` (rerank) on both rerank-on cases, all 200.
- **`leave`:**
  - L1–L10 all done.
  - L1 deleted the three reranker rows and restored the `default` instance.
  - L2 restored conf sha256 `fb1828b7…` (0640 jo:jo, same inode 44046078).
  - L4/L5 removed the four q1e containers and both networks.
  - L6 found `D_after == D_before`.
  - L7 restarted the ingestor.
  - L8 passed the topology check and the `down` probes; the api is back on `model-egress` and `qdrant-go-private`.
  - L9 passed the lab smoke on all three datasets.
  - L10 archived the state.
- **Final lab state:** no `state.json`; api, admin, ingestor and jina-egress running; no q1e container or network.

## Fix round 1 (review `review_q1e2a.md`, 15 findings; 2026-10-12)

All 15 findings fixed. Ruling on #4 (main session): P1 fails on any non-2xx occurrence in any server's window, like the
smoke; item 9 above is updated. No window run, no lab container started, no production change. Production was only
read: `mysql --help` in `rf-mysql-1` and the guarded idle/SELECT runs below.

| id | change | test | mutant |
|---|---|---|---|
| 1 | `q1e_prod_ro.sh` `check()` also refuses any backslash (client commands `\!`, `\.`, …) and `INTO OUTFILE`/`INTO DUMPFILE`; the client runs with `--skip-system-command` (rf-mysql-1 client 8.4.5 has it: `q1e2a/fix1_mysql_client.log`) | `ProdRoGuardTests` (stub `docker` on PATH): 8 non-read statements exit 2 with no docker call; `ROW98_SQL` and the `cases` dialog statement pass and reach mysql with `--skip-system-command`, the READ ONLY init command and no password on the argv | P1, P2, P3 |
| 2 | `Ops.dump`: `DUMP_SH` passes the root password through `MYSQL_PWD`, never the mysqldump argv | `RealOpsTests.test_the_dump_password_never_reaches_an_argv` | W26 |
| 3 | `Ops.inspect` / `Ops.network_exists` are tri-state: only rc 1 with docker's "No such container/network/object" or "network … not found" is absence; a timeout or any other error raises `StepFailed`, so L4/L5/L8 fail instead of passing | `RealOpsTests.test_inspect_is_tri_state`, `test_network_exists_is_tri_state` | W18, W19 |
| 4 | `p1_acceptance` (new, used by `cmd_p1`) fails P1 on a non-2xx store entry or a non-2xx end(k) occurrence; `occurrence_non2xx`/`read_answers` are shared with the smoke (one path) | `test_p1_fails_on_a_non_2xx_upstream_answer` (real servers, upstream 503: phase ok, P1 not); `P1AcceptanceTests` (each source alone fails) | D21, D22 (D13 retargeted to the shared check) |
| 5 | probes script: empty `PROD_IPS` or `GATEWAYS` → `result=FAIL (discovery)`, exit 1 before any probe; `up` requires `MY KV MI NA CS` too, `down` requires `JE CS` | `ProbesScriptTests.test_an_empty_discovery_fails_before_any_probe`, `test_every_lab_address_used_by_a_probe_is_required`; `test_the_stub_lab_passes_and_the_standin_is_removed` | S1, S2, S3 |
| 6 | probes script: one `STANDIN` name, `trap … docker rm -f "$STANDIN"` on EXIT plus `trap 'exit 143' TERM` / `'exit 130' INT`; `Ops.probes` budget `PROBES_TIMEOUT` = 4×900 + 30×60 s (above the inner budgets); L8 asserts no `q1e-l14-standin-*` container (`Ops.standins`: `docker ps -a --filter name=^q1e-l14-standin-`, names re-checked by prefix, a docker error raises) before and after the down probes | `test_a_killed_run_still_removes_the_standin` (script killed by `timeout -s TERM 2` during the stand-in: the trap removes it); `test_a_leftover_standin_fails_l8_before_the_probes`, `test_a_standin_left_by_the_down_probes_fails_l8`, `RealOpsTests.test_standins_lists_only_prefixed_names_and_fails_on_a_docker_error` | S4, W20, W21, W31 |
| 7 | a retried L6 (L7 already done) first clears `done` on L7–L9 (so L7 restarts the ingestor whatever follows), then stops the ingestor again and re-checks quiescence before the digest | `test_a_retried_l6_stops_the_ingestor_again_and_restarts_it` (the fake now perturbs D when it is read with the ingestor running); `test_a_retried_l6_that_fails_quiescence_still_restarts_the_ingestor` | W22, W30 |
| 8 | `SET SESSION group_concat_max_len` moved into the column-list query's session (removed from the digest batch, which has no GROUP_CONCAT) | `RealOpsTests.test_the_column_list_query_runs_with_the_raised_group_concat_limit` | W27 |
| 9 | `minio_digest` walks with `onerror` raising `StepFailed`; a missing root fails the same way (os.walk reports its scandir error) | `RealOpsTests.test_minio_digest_fails_on_a_missing_root_or_an_unreadable_directory` (unreadable subtree part skipped under uid 0; ran as uid 1000 here) | W28 |
| 10 | idle `active`: `update_time IS NULL OR (id, update_time) NOT IN (STALE)`; a NULL update_time never matches a listed task, so the row counts as active | `ProdRoGuardTests.test_idle_counts_a_null_update_time_as_active` (statement text); real engine: `q1e2a/fix1_prod_idle.log` | P4 |
| 11 | precondition: the run's conf backup path must not exist (an earlier run's backup is never overwritten or deleted by leave) | `test_an_existing_backup_of_the_run_refuses_enter_and_is_kept` | W23 |
| 12 | `entered_run` returns None once any `L<n>` step is in the log | `test_entered_run_refuses_a_window_a_leave_has_touched` | D23 |
| 13 | L10 fsyncs the archived `state.json`, the archive dir and its parent before removing `state.json` | `test_l10_makes_the_archive_durable_before_removing_state` | W29 |
| 14 | `go_lab_rebase_prompt.md` L14 Q1-e2 amendment: `needs_key` dropped from the compared fields, the deviation stated | doc | — |
| 15 | `RealServers` binds every listener to port 0 and reads the ports back (`free_port` removed) | the whole `test_q1e_driver` suite | — |
| r12 | report item 12: L3 when only `conf_change` started | `test_l3_runs_when_only_conf_change_started` | W25 |
| jw | journal fsynced before the first DB write (the fake already asserted it; now a mutant moves it) | `test_full_enter_then_leave_restores_everything_in_the_final_order` | W24 |

Notes:
- `enter()` inspects the four containers before `state.json` exists, and `status` inspects outside any step: under #3
  a docker error there is a traceback, not a step failure. Nothing has changed at that point.
- #6: the inner `timeout 900` probes run in their own process group, so a TERM from the caller reaches bash but not a
  running `docker start -a`; bash runs the trap once that probe returns (bounded by its 900 s). The raised caller
  budget makes that kill the exception, and L8's stand-in assertion catches what is left.
- The `cases` dialog statement in `ProdRoGuardTests` is a copy of the one in `cmd_cases`; a change there must be
  mirrored.
- `docker ps --filter name=^…` honours the anchor on this host (Docker 29.1.3): `name=^ragflow-go-app-api-1` lists
  the api, `name=^app-api-1` lists nothing (read-only `docker ps -a`).
- `test_a_killed_run_still_removes_the_standin` is timing-based: the 2 s kill must land inside the stub's 4 s
  stand-in run. It held in every run here (4.09 s under the mutation check).

**Verification (host python 3.10.12):**
- `cd vision_sidecar && python3 -B -m unittest test_q1e_servers test_q1e_driver test_q1e_window`
  (`q1e2a/fix1_unittest.log`): `Ran 114 tests in 91.661s` / `OK` (was 89; 5 new driver tests, 20 new window tests).
- `python3 -B vision_sidecar/harness/q1e2_mutation_check.py` (`q1e2a/fix1_mutation.log`): baseline GREEN (52 pinning
  tests), 62/62 mutants KILLED (37 earlier + 25 new: D21–D23, W18–W31, P1–P4, S1–S4), `live tree unchanged: True`.
- `bash -n` on `q1e_prod_ro.sh`, `q1e_l14_window_probes.sh`, `q1e_lab_window.sh`: OK (`q1e2a/fix1_bash_n.log`).
- Read-only production idle re-run (`q1e2a/fix1_prod_idle.log`): `active 0`, `stale_known 11`, `null_update_time 0`,
  `total 5961`, `session_read_only 1`, exit 0. On the real engine, a constant row with a listed id and a NULL
  update_time gives `active_old 0`, `active_new 1`, `stale_known 0`. The run also confirms that the 8.4.5 client
  accepts `--skip-system-command`, and that a `\!` statement is refused before any docker call.
- Not run: the real window, P1, the codex re-review, or the suite in the lab runtime (3.13; it needs a container). So `DUMP_SH`, the tri-state `inspect`/`network_exists`,
  `standins()`, the probes trap under a real kill and the raised probes budget have run against stubs only. The
  main session's real enter/leave exercises them against docker and mysqldump.

### Main-session verification after fix round 1 (2026-10-12)
- **Unit tests:** `cd vision_sidecar && python3 -B -m unittest test_q1e_servers test_q1e_driver test_q1e_window` ran
  114 tests, OK.
- **Mutation check** (`q1e2a/fix1_mutation_main_session.log`): baseline green (52 pinning tests), 62/62 killed, live
  tree unchanged.
- **Real run `r20261012t131053`** on the fixed code. It is the first run of `DUMP_SH`, the tri-state inspect,
  `standins()`, the probe traps and the new budget against real Docker and mysqldump.
  - Logs: `q1e2a/real_enter3.log`, `real_p1_fix1.log` (`p1_fix1/`), `real_leave3.log`, and
    `real_run_r20261012t131053/`.
  - `enter`: all ten steps done.
  - P1: `ok true`. All 4 cases answered code 0 with 10 chunks. `store_problems`, `non2xx` and `occurrence_non2xx`
    were empty, as were the case and run failures.
  - `leave`: L1–L10 done. L6 found D equal (`restopped_ingestor false`).
  - Afterwards:
    - no q1e or stand-in container, and no q1e network;
    - api, admin, ingestor and jina-egress running;
    - conf sha256 `fb1828b7…`, 0640 jo:jo, inode 44046078.

## Fix round 2 (review `review_q1e2a_fix1.md`, codex gpt-6.1-sol, SHIP WITH FIXES; main session, 2026-10-12)
| id | change | test | mutant |
|---|---|---|---|
| A | `check()` refuses SQL comments (`/*`, `#`, `--`), so a comment can no longer split a keyword it checks | `test_non_read_statements_are_refused_before_any_docker_call` gains `into/**/outfile`, `into/*!*/outfile`, `for/**/update`, `into -- c⏎outfile` and `# c` | P5 |
| B | Each probe discovery command's exit status is checked (production inspect, `network ls`, gateway inspect). A failure ends with `result=FAIL (discovery)` before any probe runs | `test_a_partial_discovery_with_a_failed_inspect_fails` (the stub prints gateways, then exits 1) | S5 |
| C | L6 decides a retry from the live ingestor state and from L7's `started` marker, which survives the clearing, never from `done` alone. A running ingestor is stopped, and quiescence re-checked, before the digest | `test_an_l6_retry_after_l7_lost_its_done_flag_still_stops_the_ingestor` | W32 (W22 and W30 re-targeted) |

Verification (main session):
- `python3 -B -m unittest test_q1e_servers test_q1e_driver test_q1e_window`: 116 tests, OK.
- `bash -n` on both scripts.
- Mutation check (`q1e2a/fix2_mutation_main_session.log`): baseline green (54 pinning tests), 65/65 killed, live tree
  unchanged.
- Read-only idle check under the new guard: `active 0`, `stale_known 11`.
- Real `enter` → `leave` run `r20261012t133223` (`q1e2a/real_enter4.log`, `real_leave4.log`) on the live discovery
  and L6 paths: both exited 0. Afterwards there was no q1e or stand-in container and no q1e network, the four lab
  containers were running, and the conf sha256 was `fb1828b7…`.

Not pinned, recorded: the archived file's `os.fsync` and the `runs/` directory fsync in L10. The S4 kill test
depends on timing.

Fix round 2 was not re-reviewed: three small changes, each pinned by a test and a killed mutant. The Q1-e2b review covers this code again.
