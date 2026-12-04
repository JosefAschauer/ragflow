# P-PARSERS T3a paid cloud smoke: run record (2026-12-04)

AUTH: operator 2026-12-04, Q-B option 1, Q-D (i), Q-E yes (`../t3_enum/ENUMERATION.md` 6.2). One parse of one
fixture, run once, by `RUNBOOK.md` (final `b2b360850`). Not re-run.

**Result: PASS on all criteria (a)-(f). M7 is closed. Cost: $0.00081053.**

## Window
- T0 `2026-12-04T20:03:33Z` (conf backup `/home/jo/rf/ragflow-go-lab/backups/service_conf.go-lab.yaml.pre-t3smoke-20261204T200333Z`, md5 `e94f2487`).
- Forwarder up 20:03:59Z. Cloud-mode ingestor started 20:04:30Z. Parse 20:07:35Z to 20:09:36Z. R recreate about
  20:11Z. Forwarder removed after that.

## Steps and checks
1. **Preflight** (20:03Z), all as the runbook requires:
   - `ingestion_task`: only COMPLETED 194, FAILED 16, STOPPED 4.
   - Open `task` rows: 31 `artifact_enrichment` at -1 and 3 `visual_graph_due` at 0. None runs.
   - `memory_task`: 0 rows. Knowledge-compile backlog and inflight: 0 each.
   - The oracle owner row has empty defaults and the tenant has 0 providers.
   - Usage before: `usage_before.json`.
2. **Tenant setup:**
   - `t1_lab.py bootstrap`: the user was already registered (code 103, expected) and the instances were created.
   - `t3_smoke_lab.py bootstrap-cloud`: instance `t3-cloud`, model row `f383543c…`.
   - The literal UPDATE changed 1 row. The literal fail-closed join returned **1**.
   - Dataset `587e2549…`, document `7b69e2bb…`. No `ingestion_task` row was created by the upload.
3. **Forwarder:** `chat-cloud-egress` on `ragflow-go-lab_cloud-chat` at 172.31.250.2. Its log: `forwarding [::]:443 -> openrouter.ai:443`.
4. **Mode switch:**
   - api and admin were stopped and the queues re-checked: 0 active.
   - The conf was written in place: same inode `44048713`, `640 jo:jo`. The diff is the one `image_model` line.
     md5 `46552a23`.
   - Checks:
     - api, ingestor and admin show md5 `46552a23` at `/ragflow-go/lab-conf/service_conf.yaml` (the bind of the
       host conf), with 0 restarts;
     - the ingestor startup line shows `"image_model":"cloud"`;
     - the ingestor is on `ragflow-go-lab_cloud-chat` with `[openrouter.ai:172.31.250.2]`;
     - the api is not on that network (its `openrouter.ai` → 172.31.250.10 is the standing answer route);
     - admin has no networks of its own: it shares the api's namespace (`network_mode: service:api`, L30).
5. **Probes (`probe_up.txt`):**
   - Run from the ingestor as `0:1000` with `/sidecar/harness/egress_probe.py`; the target list is the
     `p4_a2_cloud.sh` `probe()` list.
   - Reachable: `model-egress:18080`, `chat-stub:18090`, `mysql-go:3306` and `openrouter.ai:443`
     (`getent`: 172.31.250.2).
   - Every production IP × port, gateway × port and named production target is blocked. Unexpected: 0.
   - From the api: `172.31.250.2:443` is blocked.
6. **Run:**
   - Stub run `t3-smoke-lab` (script mode, no replies, no default).
   - `parse-wait` (`parse_output.txt`): **COMPLETED in 120.2 s, 3 chunks, 291 tokens, empty `progress_msg`.**
   - The ingestor log shows one `Received` and one `Starting task 15dc36d6…` line, then `Task … completed`
     (20:09:35.836Z). It has no lease-lost line: the 3 "lease" matches are all in the startup config line.
   - Stub run end: **requests 0, hits 0, misses 0**.
   - Saved before R: `logs_{api,ingestor,admin,chat-cloud-egress}.txt` (`--since` T0; the app logs start at the
     step 4 recreate, 20:04:31Z, and the forwarder log at 20:03:59Z), `db_after_run.txt` and
     `t3smoke.points.txt` (lab `qdrant-go` at 172.20.0.2).

## Pass criteria
- (a) COMPLETED.
- (b) The stub saw 0 requests.
- (c) **M7 closed.** (b), (d) and (e) all hold. `newForkRunner` therefore wired `ImageMode` cloud: the descriptions
  came from the cloud endpoint and not from the stub.
- (d) The scroll shows 1 text point and 2 `table` points. Both table points carry real VLM text, neither
  `DESC-DEFAULT` nor empty:
  - figure 1: "Visual Type: Bar chart … Four blue vertical bars of varying heights …";
  - figure 2: "The image is entirely black except for a white text caption at the bottom …" (see Finding).
- (e) Usage went from 91.700284921 to 91.701095451. **The delta is $0.00081053**, equal to `usage_daily`, which was 0
  before. Two calls is about $0.0004 per figure, well within the "well under $0.01" estimate. The key endpoint does
  not report a request count.
- (f) Exactly one `ingestion_task` row since T0: `15dc36d6…` for the smoke document, started once.

## R and after
- R:
  - The stub run was closed. api and admin were stopped. The conf was restored in place: the diff is empty, inode
    `44048713`, md5 `e94f2487`.
  - The ingestor was recreated from the base file, then api and admin.
  - Checks: md5 `e94f2487` in all three, 0 restarts, `"image_model":"stub"`, the ingestor has no cloud-chat network
    and no extra hosts.
- The forwarder was removed with `rm -sf`, then `docker network rm` of both networks. Both are absent.
- The 7 standing forwarders are still Up: jina, answer-chat, answer-rerank, answer-xai, answer-hf, answer-dashscope
  and answer-litellm.
- Probes after (`probe_down.txt`): `openrouter.ai:443` is blocked, the 3 lab services are reachable, and every
  production target is blocked. Unexpected: 0.
- Usage after (`usage_after.json`) was read at 20:12:29Z.
- Retrieval smoke (`smoke_retrieval.txt`): Psychology, music and TCM each returned http 200 with 30 chunks.
- Log scan with `rtk proxy grep`:
  - the window logs and the post-R api, ingestor and admin logs have 0 `byte drift|traceback|panic` hits and 0
    tab-separated `error` lines;
  - positive control: 66, 59 and 39 `info` lines in the window logs.
- Cleanup (`cleanup.txt`):
  - the dataset was deleted (1);
  - `t3-cloud` and the T1 instances and providers were dropped;
  - the owner row's four defaults were reset to `''`/NULL (1 row);
  - the tenant has 0 providers and 0 active datasets;
  - the open `task` rows are unchanged (31 + 3), with 0 active `ingestion_task` rows.
- The oracle user stays (the operator's call).

## Finding (not new: RC-389, lab still on the unfixed vendor)
- Figure 2's point has `position_int` `[[1, 104, 522, 1768, 2004], [2, 72, 379, 458, 469]]`, the same as the stub
  parse (`../deploy_t3a/t3apost.points.txt`).
- The real VLM describes its crop as black with only the caption. That is RC-389's wrong crop (prod's probe: "that
  crop holds no chart, mean grey 9.1"), now seen through the paid path.
- RC-389 is fixed in prod (`43ec98994`, live 2026-12-03). The lab re-vendor (trigger fired, waiting on RC-417) must
  land **before** any Phase 8 re-describe. Otherwise Phase 8 pays for descriptions of wrong crops on every multi-page
  figure document.

## Not verified
- The app logs from 20:03:33Z to 20:04:30Z (bootstrap and upload) left with the containers that step 4 recreated.
  No criterion rests on them: (f) is read from the database.
- The per-request count: the key endpoint does not give it, and the forwarder logs no connections. The usage delta
  over 2 figures matches 2 calls at the listed price, but retries cannot be excluded from it.
- Figure 1's description shows an empty `Title:` field. That is the model's output for an unlabelled chart and was
  not compared with production's text (the oracle compares shape, not text).
