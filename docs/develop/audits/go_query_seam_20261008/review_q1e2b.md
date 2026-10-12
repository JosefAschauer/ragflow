# Review: Gate Q1 slice Q1-e2b (uncommitted, base e6ed585b4)

Reviewer: codex gpt-6.1-sol (profile: default), findings verified in-model against the code and evidence
(Codex read-only run; `git status` unchanged afterwards). Additional in-model findings are marked (in-model).

Scope: `git diff HEAD -- vision_sidecar/harness/q1e_driver.py docs/develop/go_lab_rebase_prompt.md vision_sidecar/README.md`;
new `vision_sidecar/harness/q1e_prod_retrieval.py`, `q1e_prod_proof.sh`, `q1e2b_mutation_check.py`,
`vision_sidecar/test_q1e_prod.py`; report `q1e2b_implementation_report.md`; evidence `q1e2b/r20261012t142057/`.
Host tests: `python3 -B -m unittest test_q1e_prod` -> Ran 42, OK. Nothing touching containers, production or the lab was run.

## Findings

| # | Severity | File:Line | Issue / failure scenario | Fix | Status |
|---|---|---|---|---|---|
| 1 | major | vision_sidecar/harness/q1e_prod_retrieval.py:435-444; canonical_bootstrap.py:106-109, 233-243 | Child processes escape every guard. The reused query-mode audit hook only *records* process events (`_PROCESS_EVENTS` -> `record_process`, return) and the multiprocessing spawn wrapper records and proceeds. With `--network host`, any `subprocess`/`os.exec*`/`posix_spawn`/mp-spawn child of the vendored code starts without the socket guard, statement guard, InertRedis or GuardedStorage and can reach 6333/6379/3306 directly. The harness never reports `cb`'s process inventory, so such a child would also be invisible in the evidence. No evidence the retrieval route spawns today; the boundary is not *guaranteed*. | In the harness, add an audit hook that raises on process creation (`subprocess.Popen`, `os.exec`, `os.posix_spawn`, `os.fork`, `os.system`) and replace `mp_util.spawnv_passfds` with a refusal, count them as a REFUSAL; emit `cb`'s process record in `stats`; negative test + mutant. | VERIFIED (mechanism) |
| 2 | major | vision_sidecar/harness/q1e_driver.py:806-807, 1286-1287; evidence q1e2b/r20261012t142057/p2/harness_conf.yaml:17, p4/prod/harness_conf.yaml:17 | The MinIO access key (`minio.user`, passed by the vendored client as `Minio(access_key=...)`) is kept in the "secret-free" conf and persisted in evidence, while the driver itself classifies it as a secret (`prod_secrets` reads `MINIO_ROOT_USER` and `scrub` redacts it; plan: "the MinIO pair" on stdin only). Committing the evidence publishes half the production MinIO credential pair. | Drop `minio.user` from the conf (main() already sets `minio_conf["user"]` from stdin); strip the value from both evidence `harness_conf.yaml` files before committing; extend `ConfTests` + mutant. | VERIFIED |
| 3 | major | vision_sidecar/harness/q1e_driver.py:1831-1854 | Gate (b)/(c) accounting conflates outcomes. Stages are paired with XL/XP POST entries by *index*; a stage whose answer is missing on one side is `unexercised` although it was sent, and every later stage of that case shifts and is reported `failed: different request keys`. Scenario: the production send of stage 2 of 5 raises (urlopen exception, nothing recorded) -> stages 2-4 are paired with the wrong XP entries and reported `failed: different request keys`, and stage 5 (which was answered) becomes `unexercised`; the failed/unexercised split is wrong. `compare` also never reads `p3/result.p3.json` `ok` (it reads only `p4_ok`), so a failed P3 phase is not visible in compare.json. (Not triggered in the dry run: 20/20 per side.) | Pair by request key (key the stage's untouched body as the proxy does), per side; a sent stage without a 2xx answer is `failed`; `unexercised` only when P3 never ran for it. Surface `p2_ok`/`p3_ok` next to `p4_ok`. Test + mutant. | VERIFIED |
| 4 | minor | vision_sidecar/harness/q1e_driver.py:1857-1864, 1847-1848 | `points_of` maps unparsable JSON or a missing `result` to `[]`, and `[] == []` passes; two 200 answers `not json` (or two empty results) count as a gate (b)/(c) pass. Dry-run rows are non-vacuous (1024/128/20/24 points). | Fail on unparsable/result-less answers; report both-empty as `vacuous`, not `passed`. | VERIFIED |
| 5 | minor | vision_sidecar/harness/q1e_driver.py:1658-1670, 1694-1700 | The proof accepts failed Redis reads: `{rc: 1, exists: null}` before and after compare equal and exit 0, silently removing the Redis coverage (dry run: rc 0, exists 1 both times). The single-key EXISTS/TYPE also cannot see new keys a harness Redis write would create; that is as claimed, but should be stated as the limit. | Abort the proof unless `rc == 0` and `exists in {"0","1"}`; state the coverage limit in the report. | VERIFIED |
| 6 | minor | vision_sidecar/harness/q1e_driver.py:1631-1639, 1673-1680; q1e_plan_v2_2.md:51-55; q1e2b_implementation_report.md:314-317 | V4 requires the ordered second digest for the small tables; only `document`, `file`, `task` may use the first form. All six use CRC32/BIT_XOR only; the sha256 covers `tenant_llm(id, used_tokens, update_time)` only. The report's "which V4 allows for large tables" is applied to `tenant_llm`, `knowledgebase`, `dialog`, which V4 does not allow. | SELECT `JSON_ARRAY(<all cols>)` ORDER BY pk for the three small tables (25/22/101 rows) and sha256 host-side in memory (no `SET` needed; never persist rows: `tenant_llm` has `api_key`). Correct the report sentence. | VERIFIED |
| 7 | minor | vision_sidecar/harness/q1e_driver.py:1088-1093, 1131 | The scrubber (a) skips secrets shorter than 4 chars and matches only the literal bytes, so JSON-escaped (`"`, `\`) or repr-escaped secrets survive in stdout-derived evidence and stderr logs; (b) (in-model) rewrites the *protocol stdout*, so the MinIO user `admin` (a common word, >= 4 chars) is replaced inside retrieval bodies on the production side only: a chunk containing "administration" becomes `<redacted>istration` in P4 prod `response.json` -> spurious gate (d) highlight/content diffs; only the `harness_scrubbed` count in `result.p2/p4.json` hints at it, compare does not. Dry run: `harness_scrubbed` 0. | Scrub stderr with literal, `json.dumps(v)[1:-1]` and `repr(v)[1:-1]` variants, no length floor; on stdout, do not rewrite: count matches and fail the case (evidence never silently altered). With finding 2 fixed the user need not be scrubbed. | VERIFIED |
| 8 | minor | vision_sidecar/harness/q1e_driver.py:1989-1999 (in-model) | Gate (d) folds only production `ro` replay misses into the row; lab-proxy (T4L), lab-model (T4M) and production-host (T4H) `unknown`/`past_count` failures are ignored. A miss there is reported as a parity difference (or a pass, if both sides degrade alike) instead of a replay failure; `p4_ok` is recorded separately but not tied to the row. | Read `p4/lab/<k>/end.proxy.json`, `end.model.json`, `p4/prod/<k>/end.host.json` failures too and mark the row. | VERIFIED |
| 9 | minor | vision_sidecar/harness/q1e_driver.py:812, 1021-1031, 1057; q1e_prod_retrieval.py:488-489 (in-model) | Env mirroring is deny-by-regex (`PASSWORD|KEY|SECRET|TOKEN|AUTH`). Vendor-read names such as `SERENEDB_DSN` (DSNs carry passwords) or `*_URL` with userinfo would be mirrored, passed to the harness and written to `env_mirror.json`. Mirrored values are applied after `cb.isolate()` and can override isolation-set variables (`HF_HUB_OFFLINE`, `DB_TYPE`, `CUDA_VISIBLE_DEVICES`, ...). Not triggered: the 11 mirrored names are benign. | Mirror an explicit allowlist (the measured retrieval-relevant names) or extend the regex to `DSN|PASS|PWD|CRED` plus a userinfo check on URLs; refuse names that `isolate()` sets. | VERIFIED |
| 10 | minor | vision_sidecar/harness/q1e_driver.py:1243-1247 (in-model) | Rule 2 across the start-up window covers `ro` only. `host` is not in `prior`, so a q1e-model-host request during harness start-up (outside any window) is never compared: `last["host"]` is first set at the first case's `end`. | Snapshot `host.server.state()["process"]` after start-up and pass it in `prior`. | VERIFIED |
| 11 | minor | vision_sidecar/test_q1e_prod.py; harness/q1e2b_mutation_check.py:33-150 | Tests and mutants cover the adapter *classes*, not their *installation* or the proof. Untested/unmutated: main()'s order (peewee/minio patches and the InertRedis swap before `import api.apps`), `init_command`, SocketGuard `install()`, `_url_open` install, the `model_instance` wrapper, storage/Redis `rebind`; the auth fixture (plan: every adapter has a negative test; no non-owner test); `proof_doc`/`cmd_proof`/`table_digest`/`redis_secret_key`; `cmd_probe_sockets` ok logic; `env_mirror`; the comment rule of StatementGuard (no mutant for `/*`/`#`/`--`); finding 1 (no process-creation guard at all). No test calls `main()`, so deleting e.g. line 511 (`redis_conn.REDIS_CONN = inert`) would fail no test. | Factor main()'s install steps into a function taking the modules, test it with fakes (order asserted: guard active before `api.apps` import), add a non-owner auth test, proof tests over a fake `prod_select`, and mutants for each install line, the comment rule and the Redis-proof rc check. | VERIFIED |
| 12 | minor | vision_sidecar/harness/q1e_driver.py:2041-2043, 2073-2089 (in-model) | `compare`/`proof_set` record but never evaluate the plan's acceptance conditions: usage sites limited to `llm_service.py:313/332` ("the others pinned as not reached"), `ro` forwarded writes 0, storage ops GET/HEAD only, socket refusals only from the probes. A regression would still yield the same "recorded" rows. | Turn these into explicit pass/fail fields in `proof_set` / the deviation table. | VERIFIED |

## Attribution of the two open measured results (code view)

- **Gate (a), points/scroll only.** Correctly attributed. Recomputed from the stores (Codex): every `points/query`
  body is equal on all four cases; the scroll differs; on `psy-q1-*` only the `match.any` order differs
  (`differ_only_in_match_any_order: true`), on `psy-q2-*` one id differs (overlap 23/24). The scroll is built
  in-process by the fork from the preceding live answers, and P4 (both sides fed L's answers) produced a production
  scroll identical to L's with no replay miss, so given equal inputs the body is deterministic. No harness path
  rewrites scroll bodies. The V3 per-key count flag on the scroll key is contract-correct (rule 7 groups by key) and
  restates the same body difference; it is not a retry.
- **Gate (c), exact vision SPLADE leg.** No harness bug can produce it as far as the code shows: the stage bodies
  extracted from L match the XL and XP recorded requests on both sides (same untouched-body key), both proxies run
  the same bind-mounted `q1e_qdrant_proxy.py` (docker/compose.go-egress.yml:264) with a deterministic R9 transform.
  The divergence is server-side. The cause is not established by the code or evidence: IDF statistics
  (modifier `idf`, different segment / indexed-vector counts) is plausible, but stored-vector divergence in the lab
  copy would produce the same picture. Discriminator (read-only): fetch the top-24 ids' sparse vectors from both
  collections (`POST .../points` with `with_vector: [<sparse name>]`) and compare; equal vectors -> IDF statistics.
  Code gap that hampers attribution: `gate_bc` reports `max_abs_score_diff` only when the id order is identical
  (null on all four (c) rows); add a per-id score diff over the overlap.

## Verified clean

- SocketGuard: only `127.0.0.1:<allowed>` resolves/connects; hostnames, `::1`, unix paths, non-int ports refused;
  SSL/asyncio connects go through the patched `socket.socket.connect`; `cb`'s audit hook backstops `sendto`,
  `sendmsg`, `gethostbyname`, `bind`. Production Redis host `redis:6379` is refused at resolve.
- Import order: `isolate()` before any vendored import; config secrets and `init_command` injected into
  `config_utils.CONFIGS` before `common.settings` is first imported (via `rag.utils.redis_conn`), and the peewee,
  MinIO HTTP and Redis replacements precede `import api.apps`.
- MySQL: `read_only_connect` is fail-closed on every new pooled connection (PooledDatabase -> MySQLDatabase._connect),
  retries reconnect through it; the statement guard is strict and the session READ ONLY is the backstop for
  raw-cursor paths. MinIO: GuardedStorage plus the `_url_open` GET/HEAD gate (the 43rd HTTP GET is most likely the minio client's bucket-location lookup; not confirmed). Model rewrite refuses unknown bases; usage recorder and Langfuse stub installed on the class.
- Retry path: `RetryingPooledMySQLDatabase._handle_connection_loss` (vendor db_models.py:370-386) does `close()` +
  `connect()`, so a reconnect goes through `PooledDatabase._connect` -> the patched `MySQLDatabase._connect` and is
  re-checked; pymysql re-runs `init_command` on its own connect (library behaviour, not checked locally: no pymysql
  on the host). `q1e_prod_ro.sh` (proof SELECTs) moves the MySQL password on stdin into `MYSQL_PWD` inside the
  container, with `--init-command` READ ONLY (q1e_prod_ro.sh:43-44).
- Secrets: never in any argv (harness `docker run`, `ro_exec`); MySQL/MinIO values captured from `printenv` stdout
  only; Redis password moves from the conf to `redis-cli` stdin inside the containers; dry-run evidence has no
  `<redacted>` and `harness_scrubbed` 0 (but see finding 2).
- GPU concurrency 1: phases are sequential; the shared core forwards under its lock; embedding upstream `none`
  (replay only); P2 rerank forwards 2 calls sequentially; P4 forwards nothing.
- The proof compares exactly what it states (6 table digests, tenant_llm usage sha256, 4 exact Qdrant counts,
  Redis key EXISTS/TYPE) and `after` must equal `before`; dry run equal.
- Gate (a) multiset, encode-hit, V3 F2 subtraction, rerank determinism and transcript logic match the contract; the
  mutation log reports 40/40 killed with the live tree unchanged (log read, not re-run).

## Tests touched

- Host unit run `cd vision_sidecar && python3 -B -m unittest test_q1e_prod`: Ran 42, OK.
- Mutation evidence: `q1e2b/mutation.log` read (40/40 killed, live tree unchanged); not re-run.
- No lab, container or production step executed (no docker, no driver phase, no proof, no window script).
- The Codex run was read-only (`-s read-only`); `git status --short` was identical before and after.

## Verdict

ACCEPT-WITH-FIXES. The dry run's boundaries held (0 refusals, 0 forwarded writes, proof equal), and the two open
measured results are attributed correctly. Before commit: fix 1 (process-creation guard), 2 (MinIO user out of the
conf and out of the two evidence files), 3 (gate (b)/(c) pairing and outcome split); the minors can follow in the
same fix round. Why 1-3 block commit: 1 leaves the "no production write" boundary unguaranteed under
`--network host`; 2 puts half a production credential into evidence that is about to be committed; 3 breaks the
failed/unexercised split this slice is meant to report. Codex's verdict was DO NOT SHIP, driven by 1-3; I downgraded
it because none of them affected the recorded run and each fix is local, not a rework. With fix 1, the rebase-prompt
amendment (`docs/develop/go_lab_rebase_prompt.md`, "refused before any packet") should also be qualified: the guard
is in-process, and child processes are blocked only once fix 1 lands.
