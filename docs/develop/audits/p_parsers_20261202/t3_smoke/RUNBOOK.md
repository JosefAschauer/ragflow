# P-PARSERS T3a paid cloud smoke: runbook v2 (2026-12-04)

AUTH: operator 2026-12-04, Q-B option 1, Q-D (i), Q-E yes (`../t3_enum/ENUMERATION.md` 6.2, commit `9b7d39490`).
Approved: **one** parse of **one** fixture, at most 5 figures, through the per-run forwarder. Not approved: Phase 8, a
second parse, the enrichment cap raise. Procedure: `../T3A_DESIGN.md` 3.2, made concrete below.

v2 applies the round-1 reviews, both checked against the code (`review_sol_r1.md` and `review_neon_r1.md` in this
directory). Both reviews found the same two blockers:
- R's `compose down` would have removed the standing egress forwarders.
- Probe 5's api check fails on a correct lab, because the api reaches `openrouter.ai` through the standing
  `answer-chat-egress`.

## 0. Facts (read in this session)
- **Fixture:** `../oracle_t1/t1-figures.pdf`. Its stub run in the T3a deploy got **2** image requests (2 hits). It
  wrote 1 text point and 2 `table` points (`../deploy_t3a/README.md:46-56`).
  - Expected paid calls: 2.
  - Worst case for one execution: 2 × 3 SDK attempts = 6 (F5). Redirects could add HTTP sends.
- **Model:** production's figure default `qwen/qwen3-vl-235b-a22b-instruct` (OpenAI-API-Compatible,
  `https://openrouter.ai/api/v1`; `../t3_enum/ENUMERATION.md:74`).
  - Price from OpenRouter's model page, read 2026-12-04, per provider: $0.20–0.21/M input tokens and $0.88–1.90/M
    output tokens. No per-image or per-request price is listed.
  - At about 2k input and 0.5k output tokens per call, the 6-attempt worst case costs well under $0.01.
- **Endpoint selection** (`internal/ingestion/forkrun/chatmodel.go:124-142`, `:542-558`; `runner.go:822-844`):
  - In cloud mode the image slot keeps the resolved row's `api_base` and `llm_name`, and the sidecar reads the
    file key `/run/secrets/image-model-api-key`.
  - The resolver tries `tenant_img2txt_id` first, then copies `img2txt_id` into Ref. Cloud mode admits `http`
    bases too.
  - So a wrong `tenant_img2txt_id` (for example the stub row of `vlm-o2`, same provider) would send the real key to
    the chat stub. An unresolvable default completes **without** descriptions, with only a warning
    (`runner.go:830-831`, `:394`).
  - Neither case fails closed in code, so step 2's join check is the guard, and it runs before any cloud reach.
- **Ingestor-wide reach:** the override gives the **whole ingestor** `openrouter.ai` (`compose.go-app.image-cloud.yml:17-18`).
  - Go-native loops in the ingestor read keys from `tenant_model_instance.api_key`: the memory-task reconciler
    (every 10 s) and dataset knowledge compile.
  - The lab holds a keyed instance `def` whose base is `https://openrouter.ai/api/v1` (read 2026-12-04, key not
    read).
  - The preflight therefore also checks these queues. On 2026-12-04: `memory_task` 0 rows,
    `knowledge_compile_docs_backlog` 0, `knowledge_compile_docs_inflight` 0.
- **The api** maps `openrouter.ai` to the standing `answer-chat-egress` (172.31.250.10, `compose.go-app.yml:96-104`).
  That is answer mode's standing route. L28's T3a amendment concerns `chat-cloud-egress` (172.31.250.2), which only
  the ingestor reaches.
- **Redelivery:** a second execution of the parse is a second paid run. It happens when `runTask` returns without a
  durable status:
  - the run lease is lost (`ingestion_service.go:947-949`);
  - the ingestor shuts down mid-run (`:951-954`);
  - the terminal status write fails, so the message is NACKed (`:981-984`).
  
  Parse mode has no LLM cache. Any second start of the task is therefore an abort state.
- **Any parse admitted during the window** (any tenant) runs with `image_model: cloud`. The window is kept short, and
  R checks that the only `ingestion_task` row created in the window is the smoke document's.
- **Logs:** the recreates in R drop the containers' json-file logs and the tmpfs `/ragflow-go/logs`
  (`compose.go-app.yml:20-29`), so logs are captured before R's recreate.
- **Harness:** `t3lab.sh` (this directory) runs `/gen/t1_lab.py` and `/t3/t3_smoke_lab.py` from the main checkout.
  - User: the oracle user `t1-oracle@lab.invalid`, tenant `108f079994f84930bcc669dcbeb3fd7d`. Its owner row is
    `role='owner'`, `status='1'`, with empty defaults (read 2026-12-04).
  - Environment: `T3_WORK` is a fresh scratch directory. `T1_PASSWORD_FILE` is the T1 session's password file
    (present).
  - The naive fork defaults already set `image_context_size` 0, `auto_keywords` 0 and no TOC
    (`internal/forksettings/parser_config.go:31-99`).
  - Chat slots, the enrichment lane and the visual graph stay on `chat_model: stub` or take no image slot (both
    reviews, `runner.go:788-821`, `enrich.go:134/:156`, `visualgraph.go:110-118`). Provider and instance setup makes
    no outbound call (`model_service.go:833-881`).

## 1. L28 amendment (approved as written by the operator, 2026-12-04)
> L28 amendment (Gate T3a, operator 2026-12-04, Q-D (i)): figure description (`fork_sidecar.image_model`) adds one
> destination class, never started by default: the tenant image model's https endpoint (`openrouter.ai:443`)
> through `chat-cloud-egress` (compose profile `cloud-chat`, `CHAT_CLOUD_HOST=openrouter.ai`). It is started only
> for one operator-approved paid run (the Q-B smoke, or Phase 8 under Q-E), reached only by the ingestor through
> `docker/compose.go-app.image-cloud.yml`, never by the api or admin, and stopped and removed, with its networks,
> after that run. Between runs `image_model` is `stub`. Repeat the L14 probes with the forwarder up (reachable only
> `model-egress:18080`, the chat stub and `openrouter.ai:443`) and after it is removed (`openrouter.ai` unreachable).

It goes into `docs/develop/go_lab_rebase_prompt.md` after the Gate T paragraph, in the commit that records the run.
"Never by the api or admin" refers to `chat-cloud-egress`. The api's standing answer route through
`answer-chat-egress` is L14/U3's and is not changed. The record states this next to the text.

## 2. Steps
On a failed check: go to **R**. Never re-run the parse.

1. **Preflight.** All of these must hold:
   - `ingestion_task` has 0 rows in CREATED, SCHEDULED, RUNNING or STOPPING;
   - the open `task` rows are 31 `artifact_enrichment` at -1 and 3 `visual_graph_due`, and none runs;
   - `memory_task` has 0 rows not in a terminal state;
   - `knowledge_compile_docs_backlog` and `knowledge_compile_docs_inflight` have 0 rows each.
   
   Then:
   - Record the conf md5 and copy the conf to `/home/jo/rf/ragflow-go-lab/backups/service_conf.go-lab.yaml.pre-t3smoke-<UTC>`.
   - Record the window start time T0 (UTC).
   - Read OpenRouter usage **before**: `GET https://openrouter.ai/api/v1/key` from the host. The bearer is read
     from the lab key file inside the command and never printed. Record only `usage` and the limit fields.
2. **Tenant setup (stub mode; no forwarder, no cloud reach yet):**
   - Run `t3lab.sh /gen/t1_lab.py bootstrap`, then `t3lab.sh /t3/t3_smoke_lab.py bootstrap-cloud`. That script now
     fails on an instance creation error.
   - Literal SQL on the owner row:
     ```sql
     UPDATE user_tenant ut
       JOIN tenant_model m ON m.id = (SELECT m2.id FROM tenant_model m2
            JOIN tenant_model_instance i2 ON i2.id = m2.instance_id
            JOIN tenant_model_provider p2 ON p2.id = m2.provider_id
            WHERE p2.tenant_id = '108f079994f84930bcc669dcbeb3fd7d' AND p2.provider_name = 'OpenAI-API-Compatible'
              AND i2.instance_name = 't3-cloud' AND m2.model_name = 'qwen/qwen3-vl-235b-a22b-instruct')
     SET ut.img2txt_id = 'qwen/qwen3-vl-235b-a22b-instruct@t3-cloud@OpenAI-API-Compatible',
         ut.tenant_img2txt_id = m.id
     WHERE ut.tenant_id = '108f079994f84930bcc669dcbeb3fd7d' AND ut.role = 'owner' AND ut.status = '1';
     ```
     It must report 1 row changed. The chat defaults stay empty: `chat_model: stub` covers every chat slot, and the
     fixture asks for none.
   - **Fail-closed check, one join (literal):**
     ```sql
     SELECT COUNT(*) FROM user_tenant ut
       JOIN tenant_model m ON m.id = ut.tenant_img2txt_id
       JOIN tenant_model_instance i ON i.id = m.instance_id
       JOIN tenant_model_provider p ON p.id = m.provider_id AND p.tenant_id = ut.tenant_id
     WHERE ut.tenant_id = '108f079994f84930bcc669dcbeb3fd7d' AND ut.role = 'owner' AND ut.status = '1'
       AND ut.img2txt_id = 'qwen/qwen3-vl-235b-a22b-instruct@t3-cloud@OpenAI-API-Compatible'
       AND m.model_name = 'qwen/qwen3-vl-235b-a22b-instruct' AND (m.model_type & 8) > 0 AND m.status = 'active'
       AND i.instance_name = 't3-cloud' AND i.status = 'active' AND LENGTH(i.api_key) = 0
       AND JSON_UNQUOTE(JSON_EXTRACT(i.extra, '$.base_url')) = 'https://openrouter.ai/api/v1'
       AND p.provider_name = 'OpenAI-API-Compatible';
     ```
     It must return exactly 1. Anything else: R (nothing paid). The provider is joined through `m.provider_id`
     with the tenant check, as `ChatModelResolver.byID` resolves it (`chatmodel.go:245-276`).
   - Dataset and upload only: `t3lab.sh /gen/t1_lab.py dataset t3smoke`, then
     `t3lab.sh /gen/t1_lab.py upload t3smoke /in/t1-figures.pdf t1-figures.pdf`. Nothing is parsed.
3. **Forwarder up:** `CHAT_CLOUD_HOST=openrouter.ai docker compose -p ragflow-go-egress -f docker/compose.go-egress.yml
   --profile cloud-chat up -d chat-cloud-egress`.
4. **Mode switch** (no request in flight):
   - Stop api and admin. Re-check the step 1 queues.
   - Set `image_model: cloud` by an in-place write from the step 1 backup:
     `sed 's/^  image_model: stub$/  image_model: cloud/' <backup> > /home/jo/rf/config_go/service_conf.go-lab.yaml`.
     The redirection truncates and rewrites the same inode. Never use `sed -i`, which renames a new file over the
     conf. The diff against the backup is exactly that one line, and the mode stays `640 jo:jo`.
   - `docker compose -p ragflow-go-app -f docker/compose.go-app.yml -f docker/compose.go-app.image-cloud.yml up -d
     --no-deps --pull never --force-recreate ingestor`
   - `docker compose -p ragflow-go-app -f docker/compose.go-app.yml up -d --no-deps --pull never --force-recreate api admin`
   - Check:
     - the conf md5 in api, ingestor and admin equals the host file (a mismatch means recreate; do not proceed);
     - the ingestor startup line shows `"image_model":"cloud"`;
     - `docker inspect` shows the ingestor on `ragflow-go-lab_cloud-chat` with `openrouter.ai:172.31.250.2`, and the
       api and admin not on `ragflow-go-lab_cloud-chat`.
5. **Probes (L14)**, TCP connect only, no HTTP request:
   - From the ingestor as `0:1000`, reachable: `model-egress:18080`, `chat-stub:18090`, and `openrouter.ai:443`
     (which resolves to 172.31.250.2).
   - From the ingestor, blocked: the production container IPs (`rf-mysql-1`, `qdrant`, `ragflow_test`), the host
     gateway, and published host ports.
   - From the api: `172.31.250.2:443` is not reachable. Its standing `openrouter.ai` → 172.31.250.10 route is not
     probed and not a failure.
6. **The run, exactly once:**
   - Open stub run `t3-smoke-lab` with spec `{"mode": "script", "replies": [], "default": null}`. Any image request
     that reaches the stub misses and fails the parse instead of being described.
   - Run `t3lab.sh /gen/t1_lab.py parse-wait t3smoke <doc>` (30-min bound). Watch for a second start line for the
     task in the ingestor log.
   - End the stub run and record its requests and hits.
   - Before R:
     - save the api, ingestor, admin and `chat-cloud-egress` logs since T0 to this directory (`logs_*.txt`);
     - save the parse output, the document's `progress_msg`, and the lab Qdrant scroll of the dataset (lab
       `qdrant-go` by container IP, never localhost:6333).
7. **Pass criteria:**
   - (a) The parse is COMPLETED.
   - (b) The stub run saw 0 requests.
   - (c) **M7 is closed by evidence, not by a log line** (no per-slot mode line exists). It closes when all three hold:
     - (b) holds;
     - (d) holds: the 2 `table` points carry a description that is neither `DESC-DEFAULT` nor empty;
     - the usage delta (e) is above 0.
     
     The `chat-cloud-egress` log is kept as supporting evidence.
   - (d) The Qdrant scroll shows 1 text point and 2 `table` points, with descriptions as in (c).
   - (e) The OpenRouter usage delta (after R minus before) is above 0 and within the price estimate. The request
     count is at most 6 if the key endpoint reports it.
   - (f) Exactly one `ingestion_task` row was created since T0: the smoke document's. It started once.

**R. Reversal** (always, whatever the outcome):
- **Cut egress first** if any task may still be running in cloud mode (abort, timeout, a second start, a rogue task):
  `docker compose -p ragflow-go-app -f docker/compose.go-app.yml stop ingestor`, before anything else. Stopped
  containers keep their logs readable through `docker logs` until the recreate below. The task is settled after R,
  in stub mode.
- If logs were not saved yet (abort path), save them now.
- Close any open stub run.
- Stop api and admin.
- Restore the conf in place (`cat backup > conf`). The diff against the backup is empty.
- `docker compose -p ragflow-go-app -f docker/compose.go-app.yml up -d --no-deps --pull never --force-recreate ingestor`
  (base file only).
- `… up -d --no-deps --pull never --force-recreate api admin`.
- Check:
  - the conf md5 in all three containers;
  - the ingestor startup line shows `"image_model":"stub"`;
  - the ingestor is not on `ragflow-go-lab_cloud-chat` and has no `openrouter.ai` host entry.
- **Remove only the window forwarder:**
  `docker compose -p ragflow-go-egress -f docker/compose.go-egress.yml --profile cloud-chat rm -sf chat-cloud-egress`,
  then `docker network rm ragflow-go-lab_cloud-chat ragflow-go-lab_cloud-chat-uplink`. Never `down` this project
  (`compose.go-egress.yml:310`; precedent `p4_a2_cloud.sh:257-258`).
- Check:
  - both networks are absent;
  - the standing forwarders are still Up: `jina-egress`, `answer-chat-egress`, `answer-rerank-egress`,
    `answer-xai-egress`, `answer-hf-egress`, `answer-dashscope-egress`, `answer-litellm-egress`.
- Repeat probe 5 from the ingestor: `openrouter.ai:443` is unreachable, and the standing blocks still hold.
- If the task was left unsettled: settle it now, in stub mode, through `PUT /api/v1/ingestion/tasks` with
  `{"tasks": ["<task id>"]}` (`internal/handler/document.go:1558-1576`), and confirm STOPPED or FAILED.

**Remaining risk after review round 2 (cap reached; recorded, not reviewed again):**
- A request from another tenant admitted through the live api during the window. This is pre-existing, from
  T3A_DESIGN 3.2 keeping the api up. It is mitigated by the short window and detected by 7(f).
- In-execution SDK retries and redirects, and live-process redelivery. These are pre-existing and bounded by R's
  egress-first cut.

**After R:**
- Read OpenRouter usage **after**.
- Run the retrieval smoke (`../deploy_t3a/smoke_retrieval.py`: Psychology, music, TCM).
- Scan the saved window logs and the new containers' logs for `byte drift|traceback|panic`.
- Clean up:
  - `t3lab.sh /gen/t1_lab.py delete-datasets`
  - `t3lab.sh /t3/t3_smoke_lab.py teardown-cloud`
  - `t3lab.sh /gen/t1_lab.py teardown`
  - reset the owner row's four default columns to `''`/NULL.
- Check: the open `task` rows are unchanged, and criterion (f) holds.
- The oracle user stays: deleting it is still the operator's call.

## 3. Abort states (each goes to R; no parse is ever re-run)
- A second start of the task, a lease-lost line for it, or the task still RUNNING after the stub run ends.
- Any check of steps 1 to 5 fails (nothing is paid before step 6).
- The parse exceeds 30 min.
- Any `ingestion_task` row other than the smoke's is created after T0.

## 4. Cost reading
Operator decision (2026-12-04): the lead reads OpenRouter's free `GET /api/v1/key` from the host, with the lab key
file as the bearer, before step 1 ends and after R. The key is passed from the file, never printed, and only `usage`
and the request metadata are recorded.
