# Review r1: forktest.sh --lab-services (lab/forktest-net, 9e51d4acf + 2f899b0c0)

Reviewer: codex gpt-6.1-sol (profile: default), findings verified and extended in-model.
Scope: `git -C /home/jo/rf/ragflow_go-forktest diff HEAD~2..HEAD` (forktest.sh, README, design §4.2, 4 run records). Script not run.

## Impact checked
- CodeGraph: does not index `vision_sidecar/harness/forktest.sh` ("No indexed file uniquely matches"); `lab_sql` hits were unrelated Python symbols. Shell impact traced by reading the script.
- Callers (literal-name search, only valid tool for a shell script): no executable caller. References are docs only: vision_sidecar/README.md, docs/develop/go_lab_rebase_prompt.md:73, go_migration_execution.md:659,667, vendor_per_file_commit_design.md:467,471,589,695, review_vendor_per_file_commit_code_r1.md:35.
- Changed symbols: `lab`, `network`, `lab_net`, `mysql_ctr`, `FT_DB`, `FT_DB_PASSWORD`, `RAGFLOW_SECRET_KEY`, `lab_sql()`, `cleanup()`, EXIT/INT/TERM traps, in-container `FT_LAB` branches (config, init_database_tables).
- Fork readers of the new environment: `common/settings.py:424-454` (DOC_ENGINE -> QdrantConnection), `rag/utils/qdrant_conn.py:97-128` (health = `get_collections()` only), `common/settings.py:266` (`init_secret_key` takes RAGFLOW_SECRET_KEY >= 32 chars; 64 hex given), `rag/utils/redis_conn.py:128` (empty `redis: {}` -> no host, no kvrocks connection), minio_conn (client constructed, no connect).
- Live read-only probes (in-model): network `ragflow-go-lab_qdrant-go-private` Internal=true, members = lab only (kvrocks, minio, nats, mysql, qdrant-go, app-api, app-ingestor); host bridge 172.20.0.1 carries production published ports (0.0.0.0:3306/6333/6379/9000/9380) but a TCP probe from ragflow-go-stack-mysql-go-1 to 172.20.0.1 on all five returned CLOSED (Docker 29.1.3); MySQL 8.4.5, `@@partial_revokes=0`; no leftover `forktest%` database or user; pid_max 4194304 (name max 31 chars).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Low | vision_sidecar/harness/forktest.sh:67 | `GRANT ALL ON \`forktest_<ts>_<pid>\`.*` is a wildcard grant: with partial_revokes=0 (verified) `_` matches any one char, so the user may also create/use e.g. `forktestX20261114120118Y3445563`. Cannot match `ragflow_go` (literal prefix `forktest`, fixed length). README:314 / design §4.2 "granted on that database only" overstates. | Escape `_` as `\_` in the GRANT identifier only (CREATE/DROP keep the literal name), or say "database-level pattern". | VERIFIED |
| F2 | Low | forktest.sh:57-64 | Trap armed before CREATE without ownership: if the name already exists, CREATE fails and cleanup drops the pre-existing `forktest_*` database and user. Needs same second + same pid (different pid namespace) — practically unreachable, and only ever a `forktest_*` object. | Set `created=1` after the CREATE pipeline succeeds; cleanup drops only when set (or use CREATE DATABASE then drop only on own success). | VERIFIED (control flow) |
| F3 | Low | forktest.sh:60-62 | Cleanup failure is not propagated: a green run whose DROP fails exits 0 and prints "dropped database and user ... (cleanup exit N)". README "An EXIT trap drops ... also on failure" then silently does not hold. | If rc=0 and the drop pipeline fails, exit non-zero and print "NOT dropped". | VERIFIED |
| F4 | Medium | forktest.sh:70,86 + README:309-312 | The mode hands every selected vendored test a live, unauthenticated, writable Qdrant (`qdrant-go`, no API key env) holding live lab collections during a running re-parse, plus network reach to live kvrocks, NATS, app-api, app-ingestor. "Read-only" is true only of the start-up health check; any test that calls `settings.docStoreConn.insert/delete/create_idx` without mocking writes to the lab doc engine. Several vendored tests reference such calls (e.g. test_vision_lifecycle_contracts.py is AST-only, but test_visual_graph.py, test_extractor_reliability.py, test_storage_artifact_gc.py, test_write_operation_interceptor.py were not checked for mocking). The 4 RC-135 files run so far do not; the gate is per file. | Either state in README/§4.2 that only files verified to mock doc-store writes may use --lab-services (and record that check per file), or point the run at a throwaway Qdrant (e.g. a per-run `qdrant` container on a per-run internal network). | VERIFIED (capability); harm SUSPECTED per file |
| F5 | Low | forktest.sh:73 (pre-existing pattern, newly consequential) | Signals: docker CLI proxies INT/TERM to container PID 1 (`/bin/sh`), which ignores them, so Ctrl-C / `timeout` waits for the run; if the docker CLI is SIGKILLed, the trap drops the database while the `--rm` container keeps running against it. No ragflow_go exposure. | Optional: `--init` on docker run, or document. | SUSPECTED (not run) |

## Verified clean
- Q1 ragflow_go: name validated `^forktest_[0-9_]+$`, length <= 32 (31 at pid_max); password is hex; no SQL injection path; DROP DATABASE/DROP USER use the literal name (no wildcard); grant pattern cannot match `ragflow_go`. Nothing reads/writes ragflow_go.
- Q2 cleanup: traps set before CREATE; `pipefail`+`set -e` catch CREATE/USER/GRANT failure (mysql --batch stops at the first error); `rc=$?` preserves docker run status and INT=130/TERM=143. Password never on argv (printf builtin on host and in dash; `docker run -e NAME` passes by name; root password read inside the MySQL container into MYSQL_PWD); awk redaction via ENVIRON (no argv); SHOW GRANTS has no secret; 4 retained records contain no 32-hex string and each ends "cleanup exit 0"; no leftover forktest DB/user on the server now.
- Q3 network: only the named internal network is attached; refusal check correct (missing network -> empty -> refused). Members are lab-only. Host gateway 172.20.0.1 exists but production ports were CLOSED from that network (probe above); production containers are not members.
- Q4 default mode: only diff inside the container is the `FT_LAB` branches; FT_LAB is not in the image env and not passed without the flag; network/mounts/config/pytest identical.
- Q5 Qdrant start-up: `get_collections()` only, read-only (but see F4 for the tests themselves). MinIO: client constructed with denied credentials, no connect. Redis: empty config -> no connection.
- Q6 docs: §4.2 test counts match the records; `chunk_api`/`manager` NameError explanation consistent. Inaccuracies limited to F1 (grant scope), F3 (cleanup unconditional), F4 ("read-only" scope).
- `bash -n` OK; shellcheck clean; `git status` of the worktree unchanged after Codex.

## Tests touched
None (harness and docs only). Records are evidence, not tests.

## Verdict
SHIP WITH FIXES. F1-F3 are small script/doc fixes; F4 needs at least the README/§4.2 per-file restriction before the mode is used on files beyond the four RC-135 ones. Remaining risk after fixes: a vendored test writing to the live lab Qdrant (F4) unless a throwaway Qdrant is used; all items are new in this diff (regressions of none, default mode unaffected).

## Round 2 (f50abc002)

Reviewer: codex gpt-6.1-sol (profile: default), findings verified and extended in-model (Codex had no docker socket; the live probes below are in-model, read-only).
Scope: `git -C /home/jo/rf/ragflow_go-forktest diff 2f899b0c0..f50abc002` (forktest.sh, README, design §4.2, 4 run records). Script not run.

### Impact checked
- CodeGraph does not index the shell script; resource ownership traced by reading forktest.sh:52-148.
- Fork config path (Codex via CodeGraph, confirmed by reading): forktest.sh:125,131 `RAGFLOW_CONFIG=/tmp/sc.yaml` -> common/config_utils.py:28-35 (`_config_override_path`), :88 `CONFIGS = read_config()` (local.service_conf.yaml would be /tmp/local.service_conf.yaml, absent on the container tmpfs) -> common/settings.py:440-454 `QDRANT = get_base_config("qdrant", {...})` (the yaml block wins, default only when the key is absent) -> rag/utils/qdrant_conn.py:99-114 `url = http://forktest-qdrant:6333`. No QDRANT env override exists; the only other `QdrantClient(` is scripts/migrate_qdrant_text_lexical.py (not a test). The vendored tree contains no lab host name (qdrant-go, mysql-go, minio-go, kvrocks-go, nats-go).
- Live read-only probes: qdrant-go runs image sha256:92c40506 = `qdrant/qdrant@sha256:057ee3a8...` (the digest the script pins; present locally, so `--pull never` works); qdrant-go's DNS names on the lab network are only `qdrant-go` and its id, so the fork default host `qdrant` does not resolve there. Lab-network DNS names: kvrocks-go, minio-go, api/ragflow-api, nats-go, mysql-go, ingestor, qdrant-go (none is a fork default host). No `forktest` container or network is left now.
- `bash -n` OK, shellcheck clean, `"${FT_DB//_/\\_}"` expands to `forktest\_<ts>\_<pid>` (tested); worktree `git status` unchanged after Codex.

### Round-1 findings
| # | Closes? | Evidence |
|---|---|---|
| F1 | CLOSED | forktest.sh:99-100 escapes `_` in the GRANT only; CREATE/DROP keep the literal name. Records show `forktest\\_...` because `mysql --batch` escapes the backslash in output; the stored grant is `forktest\_...`. |
| F2 | CLOSED (pre-existing-name case) | forktest.sh:95-98 flag after a successful CREATE; cleanup :78-83 drops only flagged objects. Residual signal window: R2-1. |
| F3 | CLOSED | forktest.sh:84-87 collects failures, prints NOT removed, turns rc 0 into 3; non-zero rc kept (130/143/run status). |
| F4 | CLOSED for the configured path; direct reach retained and documented | Config names forktest-qdrant (:125) on a per-run `--internal` network (:101-104), tmpfs, no ports. qdrant-go, kvrocks, MinIO, NATS, api, ingestor stay reachable by name on the lab network (script :34-36, README say so). Design :476 overstates it: R2-3. |
| F5 | MITIGATED | `--init` (:112): tini forwards INT/TERM to sh, sh exits, tini exits, the container stops and `--rm` removes it before docker run returns; then the EXIT trap runs. A SIGKILLed docker CLI still leaves the container running: R2-2. |

### Findings
| UNIT | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|
| R2-1 Low, acquisition signal window | gap (record) | Bash runs the INT/TERM trap after the current foreground command; a signal during a successful CREATE DATABASE / CREATE USER / `network create` / `docker create` exits before the `created_*=1` line, so cleanup skips that resource and reports success. Sub-second window, Ctrl-C/timeout only; never deletes anything not ours. | forktest.sh:93-105 (create then flag pairs), :72-83 | forktest.sh only. Fix if wanted: block INT/TERM (`trap '' INT TERM`) around each create+flag pair and re-arm, or report `created_*` per step. VERIFIED (control flow) |
| R2-2 Low, unowned test container | gap (record) | The test container has no name and cleanup does not remove it. If the docker CLI dies (SIGKILL) while the container runs, cleanup removes Qdrant, fails `network rm` (endpoint still attached; reported, exit non-zero) and drops the database and user under the running tests. Normal completion and INT/TERM are fine (docker run with `--rm` returns after removal). | forktest.sh:112, :69-90 | forktest.sh only: `--name ${FT_DB}_run` + `docker rm -f` first in cleanup. Pre-existing pattern (r1 F5), newly consequential. VERIFIED (lifecycle), not exercised |
| R2-3 Low, doc overstatement | fix wording | Design §4.2 says "so no test reaches the live `qdrant-go`" and "`--init`, so INT/TERM reach pytest"; the script/README correctly say nothing in the config points at qdrant-go but it stays reachable by name, and tini signals sh, not pytest (pytest dies with the container). | vendor_per_file_commit_design.md:476-477; forktest.sh:34-36 | design doc only. VERIFIED |

Production: no configured destination is a production host; the test container joins only two internal networks (per-run and the lab network, whose members are lab-only and whose host-gateway ports were CLOSED in r1). Not re-probed this round.

### Tests touched
None (harness and docs). Records re-run after the fix; each ends "removed what the run created (database 1, user 1, network 1, qdrant 1)". The exit-3 path (docker wrapper refusing `network rm`) is the implementer's claim, not re-run here; the code path at :84-87 is consistent with it.

### Verdict
SHIP (last round). F1-F3 closed, F4 closed for every configured path, F5 mitigated. No Critical/High/Medium remaining. Remaining risk, all Low and recorded as binding on the next change to forktest.sh: R2-1 (leak on a signal in the acquisition window), R2-2 (orphaned runner if the docker CLI is SIGKILLed; regression-adjacent: pre-existing pattern, newly consequential with per-run network/Qdrant), and the documented F4 residual that a test naming a lab container (qdrant-go, kvrocks, MinIO, NATS, api, ingestor) directly would reach it. R2-3 is a two-line doc fix.
