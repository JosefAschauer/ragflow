# T3a compose review, astra r1

Reviewer: codex gpt-6-astra (profile: default), Codex 0.174.0, read-only sandbox, serena disabled; exit 0, tree untouched.
Scope: git diff bdc179666..01082ffaa -- docker/compose.go-app.yml docker/compose.go-app.image-cloud.yml docker/compose.go-egress.yml

## Impact checked
- CodeGraph initialized and current (Codex and invoker).
- forkrun.RequireChatKey (internal/ingestion/forkrun/runner.go:882): callers runner.go:859 requireChatKey (ingestion run checks / enrich prepare) and abstain NewCommands (internal/forkeval/abstain/wire.go:144) <- runForkAbstain (cmd/fork_abstain.go:50), a standalone server mode (cmd/ragflow_server.go:704) documented to run in the ingestor (docs/develop/audits/readiness_20261107/wp9_u11_design.md:30). No --api/--admin path.
- RequireImageKey: ingestion Runner.run only.
- Sidecar chat_model_key (vision_sidecar/canonical_index.py:644; stub mode returns the placeholder without opening the file): callers in canonical_abstain.py, canonical_enrich.py, canonical_index.py resolve (parse/index, enrichment, abstain). No query/answer caller.
- API-side sidecar readers: query workers read embedding/rerank keys (canonical_query.py:370 read_model_keys), answer workers read the DB password (canonical_answer.py:96). Note: canonical_bootstrap.py:208-209 allows the chat key path in every mode, so the "no API reader" conclusion rests on the call paths above, not on QUERY_READS/ANSWER_READS.
- Origin of the removed API mount: a5a878a0b (W1 standing answer egress); the answer path takes its chat key from the DB, so the mount had no reader.
- Gap: Codex's docker socket access was denied (network inspect not run); invoker confirmed `docker network ls` shows no ragflow-go-lab_cloud-chat today.

## Findings
None (no defect in the scoped diff).

UNIT: network merge / inheritance -- VERDICT: PASS. REASON: override adds exactly cloud-chat (once) and openrouter.ai=172.31.250.2 to the ingestor; api unchanged; admin is network_mode service:api, so it does not inherit; no service shares the ingestor namespace. EVIDENCE: `docker compose config --no-env-resolution --format json`, both variants (invoker and Codex). SCOPE: none.
UNIT: cloud egress topology -- VERDICT: PASS (config only). REASON: external name ragflow-go-lab_cloud-chat matches compose.go-egress.yml:18-20 (internal: true, 172.31.250.0/29); only chat-cloud-egress (:144-174) is on it and on the uplink; EGRESS_TARGET falls back to a .invalid host when CHAT_CLOUD_HOST is unset (fails closed); design 3.2 line 173 sets CHAT_CLOUD_HOST=openrouter.ai. Runtime blocking (gateway, host ports, prod IPs) is the L14 probe's job, not shown here. SCOPE: none.
UNIT: standing image-key mount -- VERDICT: PASS. REASON: read_only true, create_host_path false: a missing host file fails container creation, so every ingestor recreate (stub mode included) needs the `cp -p` first; the design's deploy order does that (T3A_DESIGN.md:96, 138). Operational precondition, not a defect. EVIDENCE: compose.go-app.yml:175. SCOPE: none.
UNIT: removed API chat-key mount -- VERDICT: PASS. REASON: no api/admin call path reaches either chat-key reader. EVIDENCE: Impact checked above. SCOPE: none.

## Verdict
APPROVE
