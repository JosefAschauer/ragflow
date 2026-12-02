Reviewer: codex gpt-6-astra (profile: default)

## Impact checked
- CodeGraph initialized (Codex and local check).
- startForkAnswer: its only non-test caller is startServer (internal/server/api/server.go:251). startServer's only caller is api.Run, and api.Run's only caller is the ServerTypeAPI branch (cmd/ragflow_server.go:777). Admin and ingestor never start answer workers.
- forkAnswerPoolConfig (internal/server/api/fork_answer.go:61-66): the allow list is gateway + answer.Endpoints. 9 entries against MAX_ALLOW 16 (vision_sidecar/canonical_query.py:31,154). The Go limit is 15 (fork_sidecar_config.go:227,949). Every new host passes the lowercase host:port check in configEndpoints (fork_sidecar_config.go:947-970).
- Worker start: allow_endpoint calls getaddrinfo for each host before ready, with no catch (canonical_bootstrap.py:104-112; canonical_answer.py:1040-1041).
- golabegress (tools/golabegress/main.go:26,68): the target is fixed from the environment at start, and DNS is resolved per accepted connection. Client bytes cannot steer the destination (no CONNECT, Host or SNI routing).
- Plan U3-N table (ENUMERATION.md:275 ff.): names, IPs, /29s, listen ports and targets match the diff 1:1.

## Findings
None. Codex reported no verified defects. My Step-4 checks found none either.

UNIT (a) api/admin/ingestor routes — VERDICT PASS — REASON: all four new networks are `internal: true`, so the api gets no default route. Each /29 holds only the api and one fixed-target forwarder. Admin shares the api namespace and /etc/hosts (network_mode service:api). Ingestor networks are unchanged ([lab, model-egress, chat-stub]). — EVIDENCE: docker/compose.go-egress.yml new networks blocks; docker/compose.go-app.yml:91-108,150,179 — SCOPE: none
UNIT (b) forwarder isolation — VERDICT PASS (config level) — REASON: each forwarder joins only its own internal /29 and its own uplink bridge. None joins production, lab, model-egress or another forwarder's network. It dials only EGRESS_TARGET. — EVIDENCE: compose.go-egress.yml new services; main.go:68 — SCOPE: none. Residual, not a defect: the uplinks are ordinary NAT bridges (same pattern as the existing answer-chat-uplink). Host-firewall isolation at the network level is proven only by the planned post-change probe run.
UNIT (c) mapping/allow-list step — VERDICT PASS — REASON: the conf diff adds exactly the four mapped host:port pairs, and only api mode consumes them. The start frame is built once per api start, and worker restarts reuse it. Under the planned single api(+admin) recreate with conf + compose together, they cannot diverge. Ingestor config load accepts the new entries (syntax valid) and never resolves them. — EVIDENCE: conf.diff; fork_answer.go:28-66; cmd/ragflow_server.go:775-789 — SCOPE: none. Operational caveat already in the plan: the in-file comment covers rollback-in-pairs. Admin must be recreated after the api (shared namespace).
UNIT (d) anchor merge — VERDICT PASS — REASON: YAML `<<` is a shallow merge. Explicit `environment`, `networks` and (LiteLLM) `sysctls: {}` replace the anchor's maps wholesale, so there is no leaked x.ai target, network or sysctl. Inherited fields (image digest, restart, read_only, user, cap_drop, no-new-privileges, limits, logging, read-only /egress bind) are the intended hardening. The invoker's `docker compose config` render agrees. — EVIDENCE: compose.go-egress.yml answer-xai-egress anchor and the three `<<:` services — SCOPE: none

## Verified clean
Plan table vs diff; allow-list limits and host syntax on both sides; reach of answer workers (api only); forwarder target fixity; anchor semantics.

## Tests touched
None (compose/conf only). Runtime gate = planned probe default mode after the change.

## Note
During the review `git status` additionally showed docs/develop/go_lab_rebase_prompt.md modified and two new files under docs/develop/audits/p_xlang_20261201/queries/. Codex ran with `-s read-only`, so these are presumably the invoker's concurrent edits. They were outside this review's scope.

## Verdict
APPROVE
