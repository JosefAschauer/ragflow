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
