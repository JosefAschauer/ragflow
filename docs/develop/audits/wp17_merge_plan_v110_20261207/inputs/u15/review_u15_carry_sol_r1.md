# Review 7e750daf80 (U15 6b carry) - incremental notes
## Own checks (in progress, codex sol pending)
- Q1: x-app anchor (compose.go-app.yml:10-44) has no environment/env_file key; ingestor environment (157-158) adds, not replaces. api volumes 111-124 = anchor 31-44 entry-for-entry, + 4 extras + new bind 138.
- Q3a: RAGFLOW_ADMIN_HOST -> admin.host via root viper AutomaticEnv (internal/server/config/admin_config.go:36-45) -> AdminClient.InitHTTPClient (internal/service/admin_client.go:61-70) used by startAdminHeartbeat (internal/server/bootstrap/admin_heartbeat.go:47-75). Lab conf admin.host 0.0.0.0 (service_conf.go-lab.yaml:16-18). No sidecar reader.
- Q3b: templates read via utility.GetProjectBaseDirectory()=os.Getwd (internal/utility/convert.go:50-56), compilation_template_service.go:143,301; Dockerfile.go-lab-app:16 WORKDIR /ragflow-go, no working_dir in compose. Callers: API routes only (router.go:674-675).
- Q2: L14 (rebase_prompt:537) is egress forwarder topology; no network change here. L17-L22 do not enumerate api mounts/ingestor env. L108 D7 (4992-5000) describes heartbeat call sites, no host. No amendment required.

## Codex gpt-6.2-sol (profile default, binary 0.175.0, EXIT=0): no defects, verdict SHIP. Raw: /tmp/claude-1000/s/542059661415/scratchpad/codex_u15.out
## Cross-check: admin listens on ":%d" (internal/admin/server.go:74-79), so "listens on all interfaces" holds whatever admin.host says. U13 log shows ingestor admin_host ragflow-api (inputs/u13/rc625_rc579/res/logscan_window.txt:18).
## Tree after: git status unchanged; .serena/project.yml md5 OK.
## Verdict: APPROVE (no findings). Runtime gate pending: F7/F22 re-run after U15 recreate (plan §2.5/§4).
