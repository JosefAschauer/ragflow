# W1 evidence: standing egress, keys and live model rows (2026-10-19)

Design: `w0_design_v2.md` §7 (found clean in both W0 review rounds). Operator: D2 (standing routes), D6 (W1 approved,
no paid public-LLM graph building without permission). Invariant: L14 Q2/Q3 amendment
(`docs/develop/go_lab_rebase_prompt.md`).

## What changed

| Item | Change |
|---|---|
| `docker/compose.go-egress.yml` | networks `ragflow-go-lab_answer-chat` (internal 172.31.250.8/29), `…_answer-chat-uplink` (bridge), `…_answer-rerank` (internal 172.31.250.16/29); services `answer-chat-egress` (`:443` → `openrouter.ai:443`, static .10) and `answer-rerank-egress` (`:8000` → `jina-reranker-m0:8000`, static .18, `rf_ragflow-network`); no profile, `restart: unless-stopped`, `jina-egress` hardening |
| `docker/compose.go-app.yml` | api joins both internal networks; `extra_hosts` `openrouter.ai:172.31.250.10`, `jina-reranker-m0:172.31.250.18`; secrets `/run/secrets/chat-model-api-key`, `/run/secrets/rerank-model-api-key` (the api's volume list is restated because YAML merge does not merge lists) |
| `/home/jo/rf/config_go/secrets/` (outside the repo) | `chat-model-api-key` (73 B) and `rerank-model-api-key` (1 B), mode 0640, written with `O_EXCL` from the authorized staged copy `tcm-model-credentials.json`; compared equal to the live production column in memory (no value printed or hashed) |
| `/home/jo/rf/config_go/service_conf.go-lab.yaml` (outside the repo) | `fork_sidecar.query.endpoints` += `jina-reranker-m0:8000`; backup `/home/jo/rf/ragflow-go-lab/backups/service_conf.go-lab.yaml.20261019_pre_w1` |
| Lab DB `ragflow_go` | backup `/home/jo/rf/ragflow-go-lab/backups/ragflow_go_20261018_pre_w1.sql.gz`; 7 rows copied from production in one transaction with ids kept (precedent: `go_query_seam_20261008/lab_test_data_import_plan_v2.md`, model rows keep id and name): providers `290ba289…` OpenAI-API-Compatible and `290efdad…` VLLM (tenant `18ae692a…`), instances `1f41ff0e…` `def` and `29103927…` `default` (production extras and stored keys), tenant models `2c389cc2…` qwen3-vl-235b (type 9, max_tokens 262144, is_tools false) and `2c38846c…` jina-reranker-m0 (type 272, max_tokens 3096), dialog `7e44d1a3…` TCM. Deviation from `tcm_model_staging.md` ("fresh lab IDs"): ids kept so the dialog's `tenant_llm_id` / `tenant_rerank_id` and the dataset's model refs equal production's |
| Containers | `answer-chat-egress`, `answer-rerank-egress` started; api and admin recreated (no ingestion task running: 112 COMPLETED / 8 FAILED / 2 STOPPED); ingestor untouched |

## Checks (all run 2026-10-19)

| Check | Result |
|---|---|
| L14 probes from the api, after review r1 (`w1/l14_probes.sh`, `w1/l14_probes_r1fix.txt`) | PASS: 337 blocked (every non-loopback host listener port at all 12 gateways), 0 unexpected; sshd declared reachable at the 4 on-link gateways (operator 2026-10-08) |
| L14 probes, first run | PASS: reachable `model-egress:18080`, `jina-reranker-m0:8000`, `openrouter.ai:443`; 205 blocked targets (15 production containers × service ports, 12 gateways × published ports, production names, forwarders' other ports, `openrouter.ai:80`, other internet hosts); 0 unexpected (`w1/l14_probes_up.txt`) |
| TLS and auth through the chat forwarder | `GET https://openrouter.ai/api/v1/models` 200; `GET /api/v1/key` with the mounted key 200 (certificate verified, SNI through the raw pipe) |
| Reranker through its forwarder | `GET http://jina-reranker-m0:8000/health` 200, `/v1/models` 200 |
| Retrieval smoke (fork route, token on stdin) | music code 0, 5 chunks, 6.7 s; Psychology 0, 5, 5.5 s; TCM 0, 5, 12.1 s |
| Reranked TCM retrieval (`rerank_id` = production's) | code 0, 5 chunks, 12.8 s, top similarities 1.0 / 0.84 / 0.83 (reranked; unreranked are about 0.01); production reranker log `POST /score 200` from 172.18.0.18 = `answer-rerank-egress` on `rf_ragflow-network` |
| A2 dialog parity | every non-timestamp column of dialog `7e44d1a3…` byte-identical between production and lab (`--raw` SELECT, equal digests) |
| A1 fault injection | rerank forwarder stopped: reranked retrieval answers **code 0 with the unreranked order** after 32.3 s (fork behaviour, `search.py:2134-2149`, `:2182-2187`: WARNING and fall back to RRF order); forwarder started: reranked again (1.0 / 0.84 / 0.83); probes re-run PASS (`w1/l14_probes_after_fault.txt`). A1's "named model error" does not hold for rerank: register RC-21 |
| Log scan since the recreate | api, ingestor, admin: 0 lines matching `byte drift|traceback|panic` |

## Findings for the operator

- The OpenRouter key is production's, now also in the lab DB (`tenant_model_instance.api_key`), so upstream Go paths
  on the api can call it too (KB-less chat, OpenAI route, related questions), and it has **no spend limit** (`/api/v1/key`: `limit` null; usage so far about
  81 USD). Recommendation (D2): set a limit on the key or issue a lab key.
- RC-21 (register): a failed rerank silently degrades to RRF order with code 0; in the lab the fork's WARNING is not
  visible at all because the query worker's fork logs go to `/dev/null` (QUERY.md).

## Not in W1

The answer-path https endpoint policy moved to W2d (W0 v2 §4.4); no chat model call has been made (W2a).

- `jina-egress` has no restart policy; the two new forwarders have `unless-stopped` (reported, not changed).
