# P-XLANG U3 deploy (U3-N network, U3-D data), 2026-12-02

The lab only. Plan: `../../ENUMERATION.md`, "U3 amendment: operator answers 2026-12-02" (sol plan reviews r1 REVISE
and r2 APPROVE WITH CHANGES, both applied; review cap reached). Operator answers 2026-12-02: Q1 "yes" (copy the
keys), Q2 "make my LiteLLM gateway reachable", R1 "Copy the LiteLLM key".

## Source

- Commit `9d7213196`:
  - `docker/compose.go-egress.yml`: four forwarders and their networks;
  - `docker/compose.go-app.yml`: the api's four networks and `extra_hosts`;
  - `l14_probes.sh`: the extended probe set and the `--before` mode;
  - `go_lab_rebase_prompt.md`: the L14 P-XLANG U3 amendment;
  - `queries/xl_u3d_export.py` and `xl_u3d_import.py`.
- The lab conf, outside git: `fork_sidecar.answer.endpoints` gains four entries (`conf.diff`).
  - Backup: `/home/jo/rf/config_go/service_conf.go-lab.yaml.bak-20261202T081456Z-pre-u3`.
  - Written in place, so the inode is kept.
- Reviews before go-live:
  - astra, one narrow pass on the compose and allow-list diff: APPROVE, no findings (`review_astra.md`);
  - sol on the probe-script diff: APPROVE WITH CHANGES. F1 to F4 were applied and `--before` was re-run
    (`review_probes_sol.md`).

## U3-N (08:14 to 08:23Z)

| forwarder | internal | uplink (Docker-assigned) | target |
|---|---|---|---|
| answer-xai-egress | 172.31.250.26 | 172.27.0.2 (172.27.0.0/16) | api.x.ai:443 |
| answer-hf-egress | 172.31.250.34 | 192.168.0.2 (192.168.0.0/20; no overlap with the LAN 192.168.178.0/24) | router.huggingface.co:443 |
| answer-dashscope-egress | 172.31.250.42 | 172.28.0.2 (172.28.0.0/16) | dashscope-intl.aliyuncs.com:443 |
| answer-litellm-egress | 172.31.250.50 | 172.29.0.2 (172.29.0.0/16) | 192.168.178.70:4000 |

- **Preflight:**
  - `ingestion_task` holds no active status (COMPLETED 166, FAILED 14, STOPPED 4).
  - No `task` row has `0 <= progress < 1` apart from the idle `visual_graph_due` markers.
  - The 31 `artifact_enrichment` rows are failed runs (progress -1, last updated 2026-11-18).
- **Steps:**
  1. `up -d` on the four forwarder services only.
  2. Conf backup, then the conf written in place.
  3. `up -d --force-recreate --no-deps api admin` (08:15:01Z). The ingestor was not touched.
- **Probes before the change** (`l14_before.txt`): `--before` PASS.
  - api: 428 block targets, unexpected 0. The four U3 expect targets were probed as blocked.
  - ingestor: 22 block targets, unexpected 0.
  - Gating checks: 4/4 failed, as required.
- **Probes after the change** (`l14_after.txt`): PASS.
  - api: the four U3 expect targets are reachable; 580 block targets, unexpected 0.
  - ingestor: 34 block targets, unexpected 0.
  - Gating checks:
    - TLS 1.3 handshake with a verified certificate for `api.x.ai`, `router.huggingface.co` and
      `dashscope-intl.aliyuncs.com`;
    - LiteLLM `GET /health/liveliness` returns 200.
  - sshd is reachable at the new /29 gateways (`.25`, `.33`, `.41`, `.49`). This is the declared, non-gating
    operator exception, as at `.9` and `.17`.
- **TLS check controls** (api, through the OpenRouter forwarder):
  - SNI `openrouter.ai`: OK.
  - SNI `www.google.com` and `router.huggingface.co`: handshake failure.
  - A name under a domain the CDN holds (`*.example.com` on Cloudflare) passes. That is not a check defect.
- **Readiness check:**
  - The api log shows `fork worker ready ... "worker": "canonical-answer"` at 08:15:34Z, 33 s after the recreate. The
    plan's `canonical-answer: ready` text is the worker's stderr form; the Go log line is the one that is recorded.
  - P4 and P5 stub turns, stream and non-stream (`../../e2e/run_u3/`): all 200. Each has the same request shape as
    `run1`:
    - P4: 4 requests, 1 translate request, 2 requests carrying the joined translation;
    - P5: 6 requests; the question is kept.
- **Conf md5** (`7f549998`) is equal on the host and in api, admin and ingestor. The ingestor keeps the same inode and
  does not read the answer entries.
- **Retrieval smoke** (`smoke_retrieval.txt`): Psychology, music and TCM, each http 200 with 30 chunks.
- **Log scan from 08:15Z** (`logs_*.txt`): 0 hits in api, admin and ingestor for
  `byte drift|traceback|panic|stack overflow` or a tab-separated `error` level.

## U3-D (08:24 to 08:26Z)

- **Backup:** `/home/jo/rf/ragflow-go-lab/backups/u3d-tenant_model-tables-20261202T082438Z.sql` (mode 600, both
  tables, `--single-transaction`).
- **Export:** a read-only prod SELECT in `ragflow_test` (`queries/xl_u3d_export.py`).
  - It returned 6 instances and 31 models, all under provider `290ba289`.
  - The output went to a mode-600 scratchpad file that was never printed.
- **Import:** `queries/xl_u3d_import.py`, one transaction, inside the api (`u3d_import.txt`).
  - 6 of 6 instances and 31 of 31 models inserted, with ids and timestamps kept.
  - The checksum of every other row of both tables is equal before and after.
  - COMMITTED.
  - The three LiteLLM instances now hold `http://litellm-gateway:4000/v1`.
  - Key lengths: 84 (x.ai), 37 (HF), 35 (DashScope), 7 (each LiteLLM instance).
  - The JSON file was deleted from the scratchpad and from the container's `/tmp`.
- **Go read** (`go_models_read.txt`): `GET /api/v1/models` with the tenant's API token returns code 0 and lists the six
  instances and their models. No `api_key` field is in the payload, and no model was called.
- **Lead slip, no effect:** before the import, two staging commands misfired:
  - in the first, Python could not open its script;
  - the second ran the import with an empty stdin and failed at `json.load`, before any DB connection.
  - Both tables were checked at 6/6 rows right afterwards.

## Not done here

- No completion was run against any paid host; that needs a separate operator OK. No lab dialog was changed: the
  chats still use `lab-chat-stub` and the OpenRouter model.
- Production `vllm:8000` (History, astro) is not reachable from the lab. It stays a P-DEPLOY gap.

## Rollback (per destination)

Remove all of these together, then do one api and admin recreate:
- the forwarder;
- the api's network entry and its `extra_hosts` line;
- the `answer.endpoints` entry.

Then:
1. Report every dialog, KB and canvas that refers to the destination's models.
2. Delete its `tenant_model` rows by the copied instance ids (`../../queries/xl_q8.out`), then the instance rows.
3. Re-run `l14_probes.sh`.

The probe script expects all four forwarders. A single-destination rollback needs that destination taken out of it
(sol probes review, remaining risk).
