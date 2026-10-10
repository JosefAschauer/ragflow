# Review: hardened default-superuser bootstrap (HEAD 23e7b724b)

Reviewer: codex gpt-6.1-sol (profile: default), every claim re-verified in-model; plus in-model findings.
Codex transcript: /tmp/ragflow-go-codex-review-adminboot-7640e619.out (exit 0, read-only sandbox).

Scope: `git show 23e7b724b` (internal/admin/bootstrap.go, bootstrap_test.go, service.go,
internal/server/config/environments.go, cmd/ragflow_server.go, L33 in go_lab_rebase_prompt.md).
Reference: ragflow_p1 admin/server/auth.py:41-111,163-301; admin_server.py:76-78;
services.py:451-466; common/file_utils.py:31-42; api/db/services/user_service.py:112-126.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | internal/admin/bootstrap.go:128 | `os.OpenFile(path, O_WRONLY\|O_CREATE\|O_TRUNC, 0o600)` follows a symlink at the target and keeps an existing file's mode (0600 applies only on create), yet the warning says "(mode 0600)". Whoever can write `<base>/logs` can plant a symlink to a readable file (password exfiltration) or to another file (truncation by the root-run admin), or pre-create a 0644 file that then holds the password. Inherited from the fork (`auth.py:189`, same flags). Precondition: a host user owning the `./ragflow-logs` bind mount (stock docker-compose.yml) or any in-container writer of `/ragflow/logs`; lab: tmpfs 0750 uid 0, not reachable. Hence Medium, not Codex's High. | Open with `O_NOFOLLOW` (and `O_CLOEXEC`), `f.Stat()` must be a regular file, `f.Chmod(0o600)` before writing (`O_NOFOLLOW` guards only the leaf; a temp file with `O_EXCL` in the same dir renamed over the target also survives a swapped path); pin a symlink target and a pre-existing 0644 file; record as a safe deviation in L33. | VERIFIED (Codex #1+#2, merged; severity downgraded) |
| 2 | Low | internal/admin/bootstrap.go:247-259 | The user row is created before the tenant; if `addTenantForAdmin` fails, the error returns before `writeBootstrapPasswordFile`, so a generated password is lost; the next start sees the superuser, backfills the tenant and starts with no message that the password is unrecoverable. Same order in the fork (save, add_tenant_for_admin, file write). | Wrap user + tenant + membership in one `dao.DB.Transaction` (then a failure leaves no superuser and the next start regenerates), or write the file first; note in L33. | VERIFIED (in-model; fork parity) |
| 3 | Low | docker/.env:261 (outside the diff) | The shipped `docker/.env` sets `ADMIN_DEFAULT_PASSWORD=admin` (identical in ragflow_p1 and upstream), and `docker/docker-compose.yml` runs `--init-superuser` with `env_file: .env`, so the stock Docker deployment still creates admin@ragflow.io / `admin`. The commit title and L33 ("never falls back to a literal password") do not mention it. | State in L33 that the stock .env supplies the literal and the hardening covers only the unset case, or blank it (a deviation from the fork: operator decision). | VERIFIED (in-model) |
| 4 | Low | internal/admin/bootstrap_test.go (gaps) | Unpinned: admin `ListEnvironments` (email raw with default, never a password: service.go:1255-1259 has no test); a DB error on the tenant lookup refusing the start (bootstrap.go:191-193, the declared strictness deviation); `crypto/rand` vs `math/rand` (`math/rand.Read` compiles and passes the shape/uniqueness test); the symlink/existing-mode cases of #1; `runAdmin` propagation (declared unpinned in L33). | Add focused pins for the first three (a gorm callback or closed DB for the tenant-lookup error; a ListEnvironments assertion). | VERIFIED |

Rejected / not carried: none of Codex's claims were rejected; its "High" severity for #1 is downgraded (precondition).

## Verified clean

- Parity: identity `os.getenv(name, default)` + Python `str.strip()` (pyvalue.Strip = TrimFunc(IsSpace)), empty and whitespace-only refuse with the fork's text and `%r` default; password precedence ADMIN_DEFAULT_PASSWORD then DEFAULT_SUPERUSER_PASSWORD, empty = unset, raw (whitespace kept); `token_urlsafe(18)` = 18 bytes `crypto/rand`, RawURLEncoding, 24 chars; path `RAG_PROJECT_BASE or RAG_DEPLOY_BASE or cwd` + `/logs/admin_bootstrap_password.txt`, empty env = unset (Python `or`); `<pw>\n`; MkdirAll 0777 (Python default); log texts for env/file/failed-file match; superuser query has no status filter (fork `UserService.query(is_superuser=True)` → `DataBaseModel.query` db_models.py:277-314 builds only the kwarg filters, verified); refuse only when none active; first row with exact email (active or not) → tenant by id (fork `CommonService.get_by_id` common_service.py:306-318: id only, no status, swallows exceptions, so the Go strictness deviation is accurately declared; no TenantService override), backfill with the row's nickname; mismatch refusal logs `[%r, ...]` sorted set. Declared deviations (flag-gated creation, strict tenant-lookup error, wording/no Python migration command, ASCII `'s`, Go default models) are accurate.
- Leaks: no password in any log/error (only env names and email); admin and API env listings expose only DEFAULT_SUPERUSER_EMAIL; ShowVariable/GetVariable read `system_settings` rows, not the process env; no `os.Environ` dump outside the whatsapp gateway (API, unrelated); admin spawns no child processes.
- Removed config: at HEAD~1 the only consumer of `DefaultSuperUser`/`GetEnvDefaultSuperUserEmail` was admin `ListEnvironments`; `GetEnvDefaultSuperUserNick` had no caller; no YAML key `default_super_user`; register/login/CLI unaffected (git grep HEAD~1 + codegraph callers).
- `newOwnerTenant` is semantically identical to the old CreateUser tenant literal (only `var x *string = nil` became `var x *string`): same fields, same values, still created inside CreateUser's transaction.
- runAdmin: identity errors always stop the admin; with `--init-superuser` query/create/tenant/state errors stop it (exit 1). Committed lab compose: admin without `--init-superuser`, no DEFAULT_SUPERUSER_* or ADMIN_DEFAULT_PASSWORD in the running admin's Config.Env (`docker inspect`; closes Codex's one unverified point), `restart: "no"`: no crash loop. Stock `entrypoint-go.sh` `run_with_restart` would restart every 1 s on a permanent refusal (mismatch / no active admin); fork parity in effect, acceptable.
- Working tree: an uncommitted change to `docker/compose.go-app.yml` appeared at 09:22:38 during the review (not by the reviewer; Codex ran with `-s read-only`): admin gains `--init-superuser` and `env_file: /home/jo/rf/config_go/secrets/admin-bootstrap.env` (0600, one key ADMIN_DEFAULT_PASSWORD, 24 chars, no edge whitespace). Lab DB `ragflow_go` (read-only SELECT): 0 superusers, no admin@ragflow.io row, so the first start would create the admin from the env password; no refusal path.

## Tests touched

`builder-test.sh ./internal/admin/... ./internal/server/... ./internal/service/ ./cmd/ -count=1`: all ok (admin 2.19s, server, server/config, service, cmd).

## Verdict

SHIP WITH FIXES (#1 before any deployment that runs `--init-superuser` without a password env; #2-#4 Low).
