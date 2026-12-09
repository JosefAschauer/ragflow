# U11 diff review r1 (G1-d `--port`), commit 9543db933

- Reviewer: codex gpt-6.2-sol (profile: default), via codex-code-reviewer agent
- Binary: `~/.codex/packages/app-server-daemon/releases/0.175.0-x86_64-unknown-linux-musl/bin/codex` (codex-cli 0.175.0), `exec -s read-only`, stdin /dev/null, timeout 2700
- Exit status: 0 (56,181 tokens)
- Trees unchanged: `git status --short` in /home/jo/rf/ragflow_go-wp17 shows only the pre-existing `?? .codegraph/`, `?? .serena/`; md5 `.serena/project.yml` before d6814b433ff906ebda80e2aa1a5791a7, after d6814b433ff906ebda80e2aa1a5791a7
- Scope: `git show 9543db933` (parent a6ad1c9b9): cmd/ragflow_server.go, cmd/ragflow_server_port_test.go, docs/develop/go_lab_rebase_prompt.md

## Impact checked

CodeGraph initialized in the worktree (Codex ran the CLI):
- `runServer`: callers `main` and two integration-test paths (`cmd/ragflow_server_integration_test.go:53,78`); impact also reaches the migration startup test via its helper.
- `applyServerPort`: callers `runServer` (cmd/ragflow_server.go:485) and `TestApplyServerPort`.
- `bootstrap.ResolveServerName`: 10 callers, production ones through `applyServerPort` and `startStandaloneService` (the latter untouched).
- Port readers: API listener internal/server/api/server.go:303,309, admin internal/admin/server.go:74-75 read the config port the helper now sets; the name uses the same `GetAPIServerConfig().HTTPPort` / `GetAdminServerConfig().HTTPPort`.
Serena not needed (no callbacks or method values involved).

## Q1 equivalence (verified by me against `git show a6ad1c9b9:cmd/ragflow_server.go`)

Equivalent except for the fixed port: setter order (API, then admin) and setter errors still precede name resolution; standalone returns `serverName` unchanged before any `*arguments.Mode` dereference (nil Mode safe, pinned by the standalone subtest with `ServerArgs{}`); non-standalone assigns `arguments.Name = cfg.GetServerName(mode)` before resolution and writes the resolved name back only on success, as before. No finding.

## Findings

### F1
- UNIT: cmd/ragflow_server_port_test.go (pins)
- VERDICT: CHANGE
- REASON: No pin passes `--port` to standalone, so the mutant "standalone return moved above the setters" survives every case; the reported standalone mutant only bites when the return is moved below the `*arguments.Mode` dereference (nil-Mode panic).
- EVIDENCE: cmd/ragflow_server_port_test.go:79-95 (only "standalone without --port"); cmd/ragflow_server.go:409-420 (setters before the standalone return at :421-423).
- SCOPE: add one subtest "standalone with --port" asserting both API and admin port = N and name unchanged (pins the retained tag behaviour; does not change it).
- STATUS: Codex finding; I re-read the test cases and helper and confirm.

### F2
- UNIT: docs/develop/go_lab_rebase_prompt.md (cite updates)
- VERDICT: CHANGE
- REASON: Two shorthand cites into cmd/ragflow_server.go past :403 kept the parent's line numbers (+15 shift missed).
- EVIDENCE: :2630 "the standalone process's admin service (`:709`)": parent :709 was `serviceArgs.InitSuperUser = mode == "admin"`, now at cmd/ragflow_server.go:724 (:709 is now the readiness block). :4044 "standalone is refused under fork mode (`:529-531`)": refusal now at :544-546 (:529-531 is now the DB-close defer). All 10 full-path cites changed in the diff (:551-566, :544-546, :560-563, :748-759, :408, :573) verified correct; :172 and :73-101 are below :403 and unaffected.
- SCOPE: change `:709` -> `:724` at line 2630 and `:529-531` -> `:544-546` at line 4044.
- STATUS: Codex finding; I re-read both doc lines and the parent/new source lines and confirm.

### F3
- UNIT: cmd/ragflow_server_port_test.go (pins)
- VERDICT: NOTE
- REASON: The configured ports in `portTestConfig` (9380/9381) equal the product defaults (api_server_config.go:76), so a mutant that names from the default/literal port instead of the resolved config port passes the "without --port" cases.
- EVIDENCE: cmd/ragflow_server_port_test.go:27-30,65,69; internal/server/config/api_server_config.go:76.
- SCOPE: use non-default configured ports (e.g. 19480/19481) in `portTestConfig`.
- STATUS: Codex finding; confirmed by reading. Contrived mutant, hence NOTE.

### F4
- UNIT: docs/develop/go_lab_rebase_prompt.md:4903-4905 (G1-d bullet)
- VERDICT: NOTE
- REASON: The bullet states api/admin are named `<mode>_server_<port>` unconditionally; a configured `<mode>.name` wins (pinned by the "api with --port and configured name" case).
- EVIDENCE: internal/server/bootstrap/bootstrap.go:55-61; cmd/ragflow_server_port_test.go:75-77.
- SCOPE: add "unless `<mode>.name` is configured" to the bullet.
- STATUS: Codex finding; confirmed.

### Notes (no action in this unit)
- Configured-name precedence is pinned for api only, not admin; same code path (`ResolveServerName` case "api","admin"), low value.
- Standalone `--port N` sets both API and admin ports to N: retained tag behaviour, recorded separately per brief; not a finding.
- Pre-existing stale cite outside the diff: docs/develop/go_lab_infrastructure_2026-10-02.md:9 cites `cmd/ragflow_server.go:490-529` (dated doc; not touched by this commit).

## Q2 mutant table (source inspection)
| Mutant | Fails a pin? |
|---|---|
| setters given 0 | yes: api/admin "with --port" cases get "invalid port 0" |
| name port 0 | yes: unnamed api/admin cases |
| API setter for every mode | yes: admin/ingestor "with --port" API-port assertion |
| standalone return moved below Mode deref | yes (nil-Mode panic) |
| standalone return moved above setters | NO (F1) |
| name from default/literal port | NO (F3) |

## Verdict
APPROVE WITH CHANGES (F1, F2; F3/F4 optional). No runtime defect in the code change.
