Reviewer: codex gpt-6.1-sol (profile: default)

Scope: NARROW re-check of docs/develop/audits/go_query_seam_20261008/q1e2_plan_v2_2.md (B1-B4, M1/M3/M5/M6/M7, new blockers) against v2 + v2.1 and review_q1e2_plan_v2_1.md. Codex ran read-only (exit 0, verdict REWORK targeted B2; raw output codex_q1e2_plan_v2_2.out in this directory). `git status --short` unchanged afterwards. Every row re-checked in-model against the code; in-model additions marked.

## Disposition
| id | Status | Reason |
|---|---|---|
| B1 | Resolved | Entrypoint matches argparse: `serve`, `--listen`, `--upstream`, `--control` type=int, `--stores`, `--initial` default off (q1e_qdrant_proxy.py:107-116). Control binds 127.0.0.1 (q1e_common.py:685) and `ctl` dials 127.0.0.1 (:700), so `docker exec ... ctl --control 18299` works; data listener 0.0.0.0:6333 is separate. Image/user/hardening/three ro code mounts/rw /stores copy q1e-model (compose.go-egress.yml:195-225). Store ids `SMOKE.<run>` match STORE_ID (q1e_common.py:76-77). Implementer must add a top-level external network entry for ragflow-go-lab_qdrant-go-private to compose.go-egress.yml (not present today; networks at :8-37); qdrant-go-private is `internal: true` (compose.go-lab.yml:37-39), `qdrant-go` resolves (container_name, :5-7). |
| B2 | Partial | Single order + started-markers-select-steps + leave's own journal + existence checks are fixed (v2.2:24-40). But v2.2:36 makes topology/probes/D/smoke run always, and M3 (v2.2:84-85) puts D before leave 6. See NEW-1. |
| B3 | Resolved | api is on `lab` = qdrant-go-private with alias ragflow-api (compose.go-app.yml:44-46, :62-66); admin `network_mode: service:api` (:79); stack services on qdrant-go-private (compose.go-stack.yml:8-9). Expect/block lists now match. |
| B4 | Resolved | conf_backup (copy, fsync, sha == state.json original) precedes conf_change; restore verifies backup sha before truncation; partial backup is deleted and conf untouched (v2.2:53-61). |
| M1 | Partial (in-model; Codex: resolved) | Occurrence records carry endpoint/method/path/status (q1e_common.py:462-466) and `end` returns `failures` + `process` (:358-362), so the evidence exists. But "at least one 2xx" is too weak for the stated reason: an upstream 4xx/5xx is counted `forwarded` and returned, not a failure (:540-561, :509-516), so a non-2xx on another call (second /embed, rerank, scroll) still passes. See NEW-2. |
| M3 | Resolved as a rule | D_after before ingestor restart is correct; its interaction with B2 creates NEW-1. |
| M5 | Resolved | Contract rule 4 retries end(k) after control_error and forbids re-send after timeout (q1e1_implementation_report.md:696-708). Aborting is stricter and stated. |
| M6 | Resolved | Matches q1e_plan_v2_1.md:35-38 (rerank gated in P4 only; requests must equal M's). Driver must report a production-side replay `unknown` as a gate (d) mismatch, not only as a case failure (v2.1 Q1-e2b "unexercised vs failed"). |
| M7 | Resolved | Columns (tenant_model.go:20-27; model_type is an int bitmask, :24, matched via typeBits in models.go:204). max_tokens = truthy extra.max_tokens else catalog MaxTokens(provider, model_name) on the ref path (models.go:161-168, :371-377; 8192 default :33). needs_key = storedKey(instance.APIKey) (models.go:326, :85-88; route.go:534). Ref split right-anchored, so model lookup uses `jinaai/jina-reranker-m0___VLLM` (models.go:278-287, :335). Provider unique (tenant_id, provider_name) (tenant_model_provider.go:22-23). |

## New blockers
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| NEW-1 | High | q1e2_plan_v2_2.md:36, :84-85 vs q1e2_plan_v2.md:59-64, v2.1:31-32 | `leave` runs D unconditionally, and before leave 6, but D_before exists only after enter step 4. Failure: enter stops the ingestor (step 3) and fails in the dump/D_before step (or refuses at the idle check); leave reaches D with no D_before, stops, the ingestor stays stopped and state.json strands, so the next `enter` refuses. It also contradicts v2.1:31-32 ("leave after an early refusal only removes state.json") and the Q1-e2a acceptance case "leave after an early enter refusal" (v2.1:132). Same for the `down` probes' former proxy/model IPs (v2.1:97-98) when the profile never started. | Gate the D comparison on a completed D_before step (skip, and record, when absent); gate address-dependent `down` probe targets on recorded IPs; state that leave 6 always runs if the ingestor stop started, even when an earlier always-run step fails or is skipped. | VERIFIED (Codex and in-model) |

## Settle-by-rule (not blockers)
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| NEW-2 | Medium (in-model) | q1e2_plan_v2_2.md:68-71 | M1's 2xx check is existential; non-2xx upstream answers are not failures (q1e_common.py:538-566). | Require every occurrence in both smoke windows to have status 2xx (canned 200 included), plus the existential /embed, /pooling, points/query checks. | VERIFIED |
| NEW-3 | Low (in-model) | q1e2_plan_v2_2.md:64-65 | "q1e-model and q1e-lab-proxy record into SMOKE.<run> and SMOKEM.<run>" maps M(odel) to the proxy, the reverse of the L/M convention (v2 Stores). | Name the mapping explicitly (e.g. proxy -> SMOKE.<run>, model -> SMOKEM.<run>). | VERIFIED (wording) |
| NEW-4 | Low (in-model) | q1e2_plan_v2_2.md:36 vs :84-85 | "Leaves 7-10 (topology, probes, D, smoke)" uses v2.1 numbering (where 9 = D+smoke, 10 = remove state.json) while M3 renumbers. | Restate the final numbered list once in v2.3. | VERIFIED (wording) |
| NEW-5 | Low (in-model) | q1e2_plan_v2_2.md:103-104 | "The new tenant_model_provider row (VLLM)" assumes the dataset tenant has none; the unique index rejects a second. | Check first; if a VLLM provider exists, journal it as a before-row and reuse it. | SUSPECTED (lab rows not read) |

## Verified clean
- No v2.2 item adds a production write or production access path (v2.2 touches only lab compose, lab conf, lab DB rows, lab store root).
- 18299 is inside the proxy container's own netns; no conflict with q1e-model's 18199.
- egress_probe.py is needed for the probe, not imported by the proxy.
- Network creation is covered by the journaled profile-start step (leave 4/5 with existence checks).

## Tests touched
None (plan review; no containers, no production access).

## Verdict
REWORK (targeted): one rule in B2/M3 (NEW-1) must change before Q1-e2a, because a failed early enter would leave the lab ingestor stopped. Codex: REWORK (B2 only). B1, B3, B4, M3, M5, M6, M7 resolved; M1 needs the all-2xx rule (NEW-2). A re-check limited to NEW-1/NEW-2 text suffices.
