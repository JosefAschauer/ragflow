Reviewer: codex gpt-6.1-sol (profile: default)

Scope: PLAN q1e2_plan_v2.md + q1e2_plan_v2_1.md (docs/develop/audits/go_query_seam_20261008/, untracked), third round after review_q1e2_plan_v2.md. Codex ran read-only (exit 0, verdict REWORK, raw output codex_q1e2_plan_v2_1.out in this directory); `git status --short` unchanged afterwards. Every Codex finding re-checked against the code; in-model additions marked (in-model). Lines: v2:N / v2.1:N.

## Disposition of N1-N13
| # | Status | Reason |
|---|---|---|
| N1 | Partial | Numbered leave order (v2.1:86-91) detaches api before network rm, but v2.1:31 also mandates "undo in reverse order" of enter's steps, which contradicts it (B2). |
| N2 | Resolved | Explicit four-service rm (v2.1:89-90) + jina-egress asserted (v2.1:95). |
| N3 | Resolved | ActiveTaskStatuses x4 + unknown refuses, before and after ingestor stop (v2.1:23-24; constants.go:32-43). |
| N4 | Resolved | embedding/visual/rerank set in smoke, P1, P2/P4 (v2.1:62, 122-123); /pooling exchange required (v2.1:129). Observability of the smoke check still wrong (M1). |
| N5 | Resolved | Exact `___VLLM` name and ref, tenant 18ae692a, five fields compared (v2.1:44-48). Wording: lab tenant_model has `model_name`, not `llm_name`; max_tokens/needs_key are served-frame fields (M7). |
| N6 | Partial | api, q1e-model, stand-in lists fixed; the q1e-lab-proxy list blocks a reachable peer (B3). |
| N7 | Partial | Service block location/network/user/hardening specified; command line invalid and code/probe mounts missing (B1). |
| N8 | Partial | Production-wide, no JOIN, dataset-level rows included (correct). 1 h age cut and NULL update_time can hide a live task (M2). |
| N9 | Partial | Before-rows and pre-chosen ids fsynced before writes (v2.1:35-37). Backup/mutate boundary and leave's own progress are not journaled (B2, B4). |
| N10 | Resolved | api/admin running is an enter precondition (v2.1:22). |
| N11 | Resolved | In-place write, mode/owner/sha asserted (v2.1:40-41). |
| N12 | Resolved on recorded evidence | No api_key, REST client (v2.1:8-12); production not re-read here. |
| N13 | Resolved | P3 helper uses `--network container:ragflow-go-app-api-1` (v2.1:82-83). |

## Disposition of the 9 partial prior findings
| # | Status | Reason |
|---|---|---|
| 2 | Resolved | Real class names incl. visual. |
| 3 | Resolved | Stand-in expects q1e-lab-proxy:6333, blocks q1e-model and forwarders (v2.1:80-81). |
| 6 | Resolved | Status set fixed (N3). |
| 7 | Partial | Journal order fixed; backup boundary and leave retry idempotency open (B2, B4). |
| 9 | Partial | Service list and normal order fixed; reverse-order sentence contradicts (B2). |
| 10 (visual) | Resolved | Visual recorded and required. |
| 11 | Resolved | Suffix, max_tokens, needs_key compared. |
| 12 (key) | Resolved | Measured absent. |
| 15 | Partial | Predicate production-wide; liveness gap (M2). |
| 17 | Partial | Service block exists in text; command and probe list defective (B1, B3). |

## BLOCKERS (change the plan text before implementation)
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| B1 | High | v2.1:55-56 vs vision_sidecar/harness/q1e_qdrant_proxy.py:108-116 | The planned command cannot start: no `serve` subcommand, `--control` is `type=int` (`127.0.0.1:<port>` is an argparse error), `--root` does not exist (it is `--stores`). The block also lists only the /stores mount; the code is not in the image, so q1e_qdrant_proxy.py and q1e_common.py (and egress_probe.py, needed for the "from q1e-lab-proxy" probe) must be bind-mounted as q1e-model does (compose.go-egress.yml:210-221). Failure: enter has already changed conf and DB when the profile starts; the proxy exits 2. | `entrypoint: ["/usr/bin/python3","-B","/q1e/q1e_qdrant_proxy.py","serve","--listen","0.0.0.0:6333","--upstream","http://qdrant-go:6333","--control","<int>","--stores","/stores"]`; ro bind mounts for q1e_qdrant_proxy.py, q1e_common.py, egress_probe.py; driver controls it via `docker exec ... ctl --control <int>` (control binds 127.0.0.1 inside the container, q1e_common.py docstring :46). | VERIFIED (Codex also ran argparse: fails at each flag) |
| B2 | High | v2.1:31 vs v2.1:86-91; v2:76-77 | Two binding orders: "undo, in reverse order, exactly the steps whose started is set" vs the numbered leave list. Literal reverse of enter (api recreate is enter's last mutating step) recreates api/admin first, while the conf still names q1e-lab-proxy and the endpoints, then restores conf in place without another recreate, so the lab api runs on the window conf pointing at a removed proxy. Second half: the step log has `{step, started, done}` (v2.1:28), but the plan does not say leave's own steps enter that log, and v2:86's "skipped once logged done" now competes with v2.1:31. If leave does not log its own steps, a re-run after a later failure (D mismatch, smoke) repeats `docker network rm` on absent networks and fails. | Numbered list is the only order; `started` markers only select which repairs apply. Leave logs its own done markers in the same log; network rm / rm -sf check existence first. | VERIFIED (order contradiction) / SUSPECTED (leave retry; plan text silent) |
| B3 | Medium | v2.1:77-78 vs docker/compose.go-app.yml:63-66, compose.go-app.q1e.yml:18-20 | q1e-lab-proxy's probe must "block the q1e networks' peers", but the api is a peer of both q1e and qdrant-go-private (alias ragflow-api), and admin shares its netns; api:9380/admin:9381 are reachable from the proxy on qdrant-go-private. The declared reachable list (qdrant-go, mysql-go, kvrocks, minio, nats) omits them. Probe exits non-zero; enter stops. | Expect ragflow-api:9380/9381 (qdrant-go-private IP) from the proxy; block q1e-model and forwarder names/IPs (q1e, q1e-egress, rf_ragflow-network addresses), production, gateways, internet. | VERIFIED |
| B4 | High | v2:67-68 with v2.1:28-31, :40, :87 | Backup copy and conf mutation are one step. If enter dies while copying `.bak-<run>-q1e`, the step is `started`, and leave restores the partial backup in place over the intact original; the sha check (v2:90) runs only after the overwrite, so the original is gone. | Separate steps: write backup, fsync, verify sha == state.json original, journal "backup ok"; only then mark "conf mutate started". Restore only if mutate started, and verify the backup sha before truncating the target. | VERIFIED |

## Settle by measurement and record (implementer; no plan rework needed, but state the rule)
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| M1 | Medium | v2.1:62-68, :105 vs q1e_common.py:79-81, :496-499, :561-585 | Counters are process-wide (`forwarded` aggregates classes/routes); pass mode stores nothing; an upstream HTTP 4xx/5xx is counted `forwarded`, not `upstream_error`. "≥1 embedding, ≥1 visual, ≥1 points/query, zero upstream errors" is not readable from counters. | Derive per-class/route counts and statuses from the per-call stderr records (`call`, `class`, `status`) or run the smoke in a window with a throwaway run-suffixed store; require 2xx statuses, plus counter deltas for refused/upstream_error/internal = 0. | VERIFIED |
| M2 | Medium | v2.1:111 vs internal/forkquery/labdata/export.go:377-380, :474-505 | The 1 h cut treats any nonterminal row older than 1 h as abandoned, and `update_time > X` silently drops NULL update_time rows (labdata refuses those). A live long step can pass; interactive traffic is unobservable (design q1e_plan_v2.md:129 already only requires "no RUNNING task"). | Also list all nonterminal rows regardless of age and NULL update_time; refuse unless each is shown abandoned, e.g. by a read-only read of the executor heartbeats' `current` field in production Redis (vendor task_executor.py heartbeat zadd). Record. Demoted from Codex's High blocker: the reviewed design (q1e_plan_v2.md:129-130) already accepts a DB idle predicate ("no RUNNING task"), and v2.1:118-119 records the interactive-traffic limit. Whether that recorded limit satisfies "concurrency 1" is an operator decision. | VERIFIED (predicate) / SUSPECTED (heartbeat key layout on production) |
| M3 | Low-Medium (in-model) | v2.1:92, :99 | The ingestor is restarted (step 6) before D_after (step 9); any start-up write by the ingestor fails D and strands state.json. | Take D_after before restarting the ingestor, or measure once that an ingestor start writes nothing and record it. | SUSPECTED |
| M4 | Low (in-model) | v2.1:73-74 vs l14_probes.sh:46-47 | api list omits `model-egress:18080` (expected; api is on model-egress, compose.go-app.yml:66). | Add the expect. Hard-coded lab IPs in l14_probes.sh (:54, :75-76) may move after stop/recreate; resolve by inspect. The up-phase ingestor probe must become the stand-in (ingestor stopped). | VERIFIED |
| M5 | Low | v2:114-115 vs q1e1_implementation_report.md:696-704 | "end is never re-sent" is stricter than contract rule 4, which retries end(k) after a 500 control_error. Fails visibly, not unsafe. | State: control_error aborts the run (or implement the retry); never re-send after a control timeout. | VERIFIED |
| M6 | Low (in-model) | v2.1:123 vs q1e_plan_v2_1.md:35-38 | P4 rerank mode not stated, though rerank is gated in P4 against M (Q1-e2b only). | P4: rerank `replay` from M on both sides. | VERIFIED |
| M7 | Low (in-model) | v2.1:44, :47 vs internal/entity/tenant_model.go:20-27, route/models.go:161-189, route.go:534 | Lab tenant_model has `model_name`/`extra`, no llm_name/max_tokens/needs_key; served max_tokens comes from `extra.max_tokens` or the catalog fallback (8192), needs_key from the instance key. | Set model_name, and extra.max_tokens if row 98's differs; compare the served frame fields. Journal the VLLM tenant_model_provider row too (unique tenant_id+provider_name). | VERIFIED |

## Verified clean
- No production write path in the combined plan (Codex and in-model): production reads only through q1e_prod_ro.sh/READ ONLY session; model traffic is inference through single-destination forwarders.
- task.update_time is BigIntegerField ms, progress FloatField (vendor db_models.py:241, :1458); no-JOIN predicate includes graph_raptor_x rows; progress -1 correctly excluded.
- Both q1e networks are compose-managed by ragflow-go-egress; jina-egress is not on them; after api recreate without the override and the four-service rm, network rm succeeds; a later compose up recreates them.
- A hostname upstream works: q1e-model runs the same qc.Core with `http://q1e-embed-egress:18080` / `http://q1e-rerank-egress:18080` today (compose.go-egress.yml:211-212).
- Journal restore vs D_before: D_before (v2 step 4) precedes the DB changes (step 6).
- In-place truncate+write keeps the inode, mode and owner of the read-only bind-mounted conf (compose.go-app.yml:29).

## Tests touched
None (plan review; no containers, no production access).

## Verdict
REWORK (targeted). Codex: REWORK. I agree after verification. B1-B4 are local corrections to the plan text: one command line plus mounts, one sentence on order plus leave done markers, one probe list, and one backup marker. They must still change before implementation, which is the same class of fix that round 2 graded REWORK. A v2.2 amendment carrying B1-B4 (and stating the M1, M2, M5 and M6 rules) needs only a narrow re-check of those items, not a full round. The operator decides whether the recorded interactive-traffic limit (M2) meets "concurrency 1". No production write path was found.
