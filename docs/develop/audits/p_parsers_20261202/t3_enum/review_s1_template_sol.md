# S1 template review (in progress; own verification while codex sol runs)
- generatePrivate (main.go:282) values = hex (main.go:324): no YAML/quote hazard in the 5 single-quoted placeholders.
- No literal `{{` besides the 5 placeholders; template parse fine (test passes).
- Added keys all have readers: fork_sidecar_config.go:45-85,404-493; ingestor_config.go:45,129.
- Comment checks: answer defaults match fork_sidecar_config.go:347-352; probe constants match coverage_api.py:57-61, evaluation_api.py:47;
  log default warn log_config.go:57; extra_hosts/eval-store/answer secret/symbol_maps mounts in compose.go-app.yml:103-135,171.
- Candidate: answer comment (tmpl:134-139) lists only openrouter/reranker/Jina/stub; endpoints include P-XLANG U3 hosts (x.ai, hf, dashscope, litellm). Incomplete not false.
- Candidate: fresh-deploy prerequisites (golab_answer MySQL user, answer-db-password, rerank key, symbol_maps, eval-store) not produced by golabinfra; compose already requires the files (create_host_path false) -> pre-existing.

## Codex gpt-6.2-sol (default profile) result, verified
- F1 answer provisioning (golab_answer login + answer-db-password not produced by golabinfra): VERIFIED; compose.go-app.yml:129 already requires the file (pre-existing); new increment = login. Downgraded High->Medium.
- F2 eval_store: CheckStore fails API start (server.go:209-213, storeroot.go:36-45); compose binds dir with create_host_path:false (compose.go-app.yml:135,171), so missing dir already blocks compose. Downgraded High->Medium (pre-existing provisioning gap).
- F3 endpoint lists tie to egress topology: template matches compose.go-app.yml:96-109 extra_hosts (lockstep required per compose comment :89-91). Downgraded Medium->Low (informational).
- F4 log comment: chat_fork_stream.go:66-72 logs non-final turns at Warn; comment "warn drops the per-turn line" is only true for final turns. Low, VERIFIED.
- Own: answer comment tmpl:134-139 omits P-XLANG U3 hosts (incomplete, not false); unbalanced ")" at tmpl:139. Cosmetic.
