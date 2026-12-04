# P-PARSERS T3a paid cloud smoke: runbook (2026-12-04)

AUTH: operator 2026-12-04, Q-B option 1, Q-D (i), Q-E yes (`../t3_enum/ENUMERATION.md` 6.2, commit `9b7d39490`).
Approved: **one** parse of **one** fixture, at most 5 figures, through the per-run forwarder. Not approved: Phase 8, a
second parse, the enrichment cap raise. Procedure: `../T3A_DESIGN.md` 3.2, made concrete below. The L28 amendment
text (section 1) is shown to the operator verbatim, and the run starts only after the operator says yes.

## 0. Facts (read in this session)
- Fixture: `../oracle_t1/t1-figures.pdf`. Its stub run in the T3a deploy got **2** image requests (2 hits) and wrote
  1 text point plus 2 `table` points (`../deploy_t3a/README.md:46-56`). Expected paid calls: 2. Worst case at the SDK
  level: 2 × 3 attempts = 6 (F5). Redirects could add HTTP sends.
- Model: production's figure default `qwen/qwen3-vl-235b-a22b-instruct` (OpenAI-API-Compatible,
  `https://openrouter.ai/api/v1`; `../t3_enum/ENUMERATION.md:74`). Price from OpenRouter's model page (read
  2026-12-04, per provider): $0.20–0.21/M input tokens, $0.88–1.90/M output tokens. The page lists no per-image
  or per-request price. At about 2k input and 0.5k output tokens per call, the 6-attempt worst case costs well under
  $0.01.
- Endpoint selection (`internal/ingestion/forkrun/chatmodel.go:542-558`, `runner.go:822-844`): in cloud mode the
  image slot keeps the tenant image row's `api_base` and `llm_name`. In stub mode the stub URL replaces the base and
  the name stays. The key comes only from `/run/secrets/image-model-api-key` (ingestor, `640 jo:jo`, 73 bytes,
  equal to `chat-model-api-key`). No model instance carries a key.
- Chat stays unpaid: conf `chat_model: stub` (lines 86-88). Every chat-shaped slot except figures follows it. The
  dataset sets `image_context_size` 0 and `auto_keywords` 0. TOC needs a TOC flag the fixture's dataset does not set.
- Redelivery: a parse that ends COMPLETED or FAILED is acked. The broker redelivers only after a worker or process
  stop without a durable outcome (`internal/ingestion/service/ingestion_service.go:46-54`). An ingestor
  restart during the run is therefore an abort state.
- Harness: `../oracle_t1/scripts/{t1lab.sh,labcase.sh,stubctl.sh}` (the oracle user `t1-oracle@lab.invalid`, tenant
  `108f0799…`; password file in the T1 session's scratchpad, present). `t1lab.sh` mounts the generator directory:
  it is run with the main checkout's `oracle_t1` mounted at `/gen` and `t3_smoke` at `/t3`.

## 1. L28 amendment (approved as written by the operator, 2026-12-04)
> L28 amendment (Gate T3a, operator 2026-12-04, Q-D (i)): figure description (`fork_sidecar.image_model`) adds one
> destination class, never started by default: the tenant image model's https endpoint (`openrouter.ai:443`)
> through `chat-cloud-egress` (compose profile `cloud-chat`, `CHAT_CLOUD_HOST=openrouter.ai`). It is started only
> for one operator-approved paid run (the Q-B smoke, or Phase 8 under Q-E), reached only by the ingestor through
> `docker/compose.go-app.image-cloud.yml`, never by the api or admin, and stopped and removed, with its networks,
> after that run. Between runs `image_model` is `stub`. Repeat the L14 probes with the forwarder up (reachable only
> `model-egress:18080`, the chat stub and `openrouter.ai:443`) and after it is removed (`openrouter.ai` unreachable).

It goes into `docs/develop/go_lab_rebase_prompt.md` after the Gate T paragraph, in the commit that records the run.

## 2. Steps
Each step has a pass check. On a failed check, go to **R** (reversal), and do not re-run any parse.

1. **Preflight.** `ingestion_task` with status CREATED, SCHEDULED, RUNNING or STOPPING: 0. The open `task` rows are
   counted (expected: 31 `artifact_enrichment` at -1 and 3 `visual_graph_due`), and none runs. Record the conf md5.
   Record the OpenRouter usage for the key **before** the run (see 4).
2. **Tenant setup (stub mode, no cloud reach):** `t1lab.sh bootstrap` (embedding plus the stub instances vlm-o1 and
   vlm-o2), then `t3_smoke_lab.py bootstrap-cloud`. By SQL on `user_tenant` (tenant `108f0799…`):
   - `llm_id` = `t1-vlm@vlm-o1@OpenRouter` with its `tenant_llm_id` (stub-backed chat);
   - `img2txt_id` = `qwen/qwen3-vl-235b-a22b-instruct@t3-cloud@OpenAI-API-Compatible`;
   - `tenant_img2txt_id` = that `tenant_model` row's id.
   
   Check: SELECT the four columns, and SELECT the `t3-cloud` instance's base_url
   (`https://openrouter.ai/api/v1`). Then create the dataset with `labcase.sh`'s first half (`t1lab.sh dataset
   t3smoke`; profile `image_context_size` 0) and **upload only**. Nothing is parsed yet.
3. **Forwarder up:** `CHAT_CLOUD_HOST=openrouter.ai docker compose -p ragflow-go-egress -f docker/compose.go-egress.yml
   --profile cloud-chat up -d chat-cloud-egress`.
4. **Mode switch** (no request in flight):
   - Stop api and admin. Re-check that no queued or RUNNING task exists.
   - Back up the conf, then set `image_model: cloud`.
   - Recreate the ingestor with both files:
     `docker compose -p ragflow-go-app -f docker/compose.go-app.yml -f docker/compose.go-app.image-cloud.yml up -d --no-deps --pull never --force-recreate ingestor`.
   - Start api and admin from the base file (`up -d --no-deps --pull never --force-recreate api admin`).
   - Check: the conf md5 inside api, ingestor and admin equals the host file (a mismatch means the single-file
     inode trap: recreate, do not proceed). The ingestor startup line shows `image_model":"cloud"`.
5. **Probes (L14) from the ingestor**, as `0:1000`: `model-egress:18080` reachable, `chat-stub:18090` reachable,
   `openrouter.ai:443` reachable (TCP connect only, through 172.31.250.2, no HTTP request). Blocked: production
   IPs (`rf-mysql-1`, `qdrant`, `ragflow_test` addresses), the host gateway, and published host ports. From the
   api: `openrouter.ai:443` not reachable.
6. **The run, exactly once:**
   - Open stub run `t3-smoke-lab` with default reply `DESC-STUB`. Any image request that reaches the stub is a
     failure signal.
   - `t1lab.sh parse-wait t3smoke <doc>`, bounded at 30 min.
   - End the stub run and record requests and hits.
   - On FAILED: capture `progress_msg` and the ingestor log lines for the document (the error body), then go to R.
7. **Pass criteria:**
   - (a) the parse is COMPLETED;
   - (b) the stub run saw 0 image requests;
   - (c) the ingestor log shows the image slot with mode cloud (closes M7);
   - (d) the lab Qdrant scroll of the dataset shows 1 text point and 2 `table` points, both table points with a
     description before the caption that is neither `DESC-DEFAULT` nor `DESC-STUB`;
   - (e) the OpenRouter usage delta is at most 6 requests and within the price estimate.

**R. Reversal** (always, whatever the outcome):
- Stop api and admin, and confirm nothing is queued or running.
- Restore the conf (`image_model: stub`; the diff against the pre-window backup is empty).
- Recreate the ingestor from `compose.go-app.yml` alone, and start api and admin.
- Check the conf md5 in all three containers.
- `docker compose -p ragflow-go-egress -f docker/compose.go-egress.yml --profile cloud-chat down` for
  `chat-cloud-egress`. Remove the networks `ragflow-go-lab_cloud-chat` and `ragflow-go-lab_cloud-chat-uplink`
  (check they are absent).
- Repeat probe 5: `openrouter.ai` is unreachable from the ingestor.

**After R:**
- Retrieval smoke (`../deploy_t3a/smoke_retrieval.py`: Psychology, music, TCM).
- Scan the api, ingestor and admin logs of the window for `byte drift|traceback|panic`.
- `t1lab.sh delete-datasets`, `t3_smoke_lab.py teardown-cloud`, `t1lab.sh teardown`. Reset the tenant defaults to
  `''`/NULL. Open `task` rows unchanged.
- The oracle user stays (its deletion is still the operator's call).

## 3. Abort states
- The ingestor restarts during the run (possible redelivery, so a second paid parse): stop the ingestor at once, then R.
- Any pass check of steps 2 to 5 fails: go to R before any parse.
- The parse exceeds 30 min: stop the parse through the API, then R.

## 4. Cost reading
The OpenRouter activity page for the key needs the operator's login, so the operator reads it before step 6 and
after R. Operator decision (2026-12-04): the lead reads OpenRouter's free `GET /api/v1/key` from the host with the
lab key file as the bearer, before step 6 and after R. The key is passed by file, never printed, and only `usage` and
the request metadata are recorded.
