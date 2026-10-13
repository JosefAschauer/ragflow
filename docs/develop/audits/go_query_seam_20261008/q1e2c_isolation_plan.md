# Gate Q1 — slice Q1-e2c plan: take the production harness off the host network (2026-10-13)

**Status: deferred, not built (operator, 2026-10-13).** Isolation guards only against code that deliberately evades
the in-process guards, and the vendored production code contains none (FX3–FX5: zero refusals, proof equal every
run). The residual risk, a write over the MySQL or MinIO connections the harness needs, is not closed by isolation
either; only read-only production credentials (option 3) would close it. The in-process guards and the per-run proof
stay, and their limits are recorded in L14 Q1-e2b. Unresolved advisor notes, kept for a future revival:
- probe the harness network's own bridge gateway on every production port, as a hard gate;
- q1e-prod services run inside the lab window (P3 needs both sides), so the window's `Q1E_SERVICES` list and its
  topology assertion must name them;
- the former loopback allowlist moves to the refused probe set, reusing `canonical_bootstrap.allow_endpoint`.

Operator decision, 2026-10-12: do this before Q1-e3 ("option 1"). It enforces the production harness's network
boundary outside the Python process, so that code which evades the in-process guards (native code, children, the
limits recorded in L14 Q1-e2b) still cannot reach production services other than the allowed ones.

## Facts (read-only, 2026-10-13)
- Today the harness runs `docker run --network host` (`q1e_driver.py` `HarnessProcess.command`). Its allowlist,
  `127.0.0.1:{16333, 3306, 9000, 18111, 18112}`, is enforced only in-process (`q1e_prod_retrieval.py` SocketGuard
  and the canonical_bootstrap audit hook).
- `ro` (`q1e_qdrant_proxy.py`, listening on 16333, control on 16399) and `q1e-model-host` (`q1e_model_server.py`,
  listening on 18111/18112, control on 18198, embed upstream `none`, rerank upstream production's reranker) are host
  processes started per phase (`q1e_driver.py:894-950`).
- Production publishes every port on 0.0.0.0 of the host:

  | container | host ports |
  |---|---|
  | rf-mysql-1 | 3306 |
  | rf-minio-1 | 9000, 9001 |
  | qdrant | 6333, 6334 |
  | rf-redis-1 | 6379 |
  | ragflow_test | 3300, 9380, 9382, 9384 |
  | jina-hf-runtime | 8081 |
  | jina-reranker-m0 | 8002 |

  A process in the host network namespace reaches all of them.
- Every production container sits on `rf_ragflow-network`, with aliases mysql, minio, qdrant and redis. The lab
  already joins single-destination forwarders to it (`jina-egress`, `q1e-embed-egress` and `q1e-rerank-egress` in
  `docker/compose.go-egress.yml`, network key `production`). The forwarders use the `golabegress` image, a raw TCP
  pipe with one fixed `EGRESS_TARGET` (`tools/golabegress/main.go`).
- Docker `internal: true` networks have no route to the host or the internet. The lab uses them for `q1e`,
  `q1e-egress` and `model-egress`.

## Design
### Networks (new, profile `q1e-prod`, both `internal: true`)
- **`q1e-prod`** (`ragflow-go-lab_q1e-prod`): the harness and its five allowed endpoints only.
- **`q1e-prod-up`** (`ragflow-go-lab_q1e-prod-up`): the upstream leg of `ro` and of the model host only.

### Services (new, profile `q1e-prod`, in `docker/compose.go-egress.yml`)
Hardening as the existing q1e blocks (read_only, cap_drop ALL, no-new-privileges, uid, limits).

| service | image | networks | role |
|---|---|---|---|
| `q1e-ro` | ragflow-go-lab-app:local, `/usr/bin/python3` | q1e-prod (alias `q1e-ro`), q1e-prod-up | `q1e_qdrant_proxy.py serve --listen 0.0.0.0:16333 --upstream http://q1e-prod-qdrant-egress:6333 --control 16399 --stores /stores`; control via `docker exec … ctl` |
| `q1e-model-host` | same | q1e-prod (alias `q1e-model-host`), q1e-prod-up | `q1e_model_server.py serve --embed 0.0.0.0:18111 --embed-upstream none --rerank 0.0.0.0:18112 --rerank-upstream http://q1e-prod-rerank-egress:18080 --control 18198 --stores /stores` |
| `q1e-prod-mysql-egress` | golabegress | q1e-prod (alias `prod-mysql`), production | `rf-mysql-1:3306` |
| `q1e-prod-minio-egress` | golabegress | q1e-prod (alias `prod-minio`), production | `rf-minio-1:9000` |
| `q1e-prod-qdrant-egress` | golabegress | q1e-prod-up, production | `qdrant:6333`; reachable from `q1e-ro` only |
| `q1e-prod-rerank-egress` | golabegress | q1e-prod-up, production | `jina-reranker-m0:8000`; reachable from `q1e-model-host` only |

So the harness's network namespace can reach exactly:
- `q1e-ro:16333`;
- `q1e-model-host:18111` and `:18112`;
- `prod-mysql:3306` and `prod-minio:9000`;
- the q1e-ro and q1e-model-host control ports (bound to 127.0.0.1 inside their own containers, so not reachable).

Qdrant is reachable only through `ro`'s admit filter. Redis, ragflow_test, the GPU runtimes directly, the host and
the internet are not routable.

### Harness container
- `--network ragflow-go-lab_q1e-prod` replaces `--network host`. Everything else in `HarnessProcess.command` stays.
- The conf rewrite points at the service names: MySQL `prod-mysql:3306`, MinIO `prod-minio:9000`, Qdrant
  `q1e-ro:16333`. The model base rewrite targets `q1e-model-host:18111` and `:18112`.
- The in-process SocketGuard and audit allowlist stay as defence in depth. They move from `127.0.0.1` to those
  names, resolved once at start-up to their addresses on `q1e-prod`, and admit only those (name, port) and (address,
  port) pairs.

### Driver
- `ro_server`/`model_host_server` become container lifecycles. They bring up the needed `q1e-prod` services with
  `docker compose -p ragflow-go-egress -f docker/compose.go-egress.yml --profile q1e-prod up -d <services>`, and run
  control through `docker exec … ctl`, as for `q1e-lab-proxy`. The existing Phase, rule 2 settle and late-list
  logic is reused unchanged.
- Each production phase, and P3's production side, does: up → probes → phase → `rm -sf` the six services →
  `network rm` both networks → topology assertion. Teardown runs in a `finally`.
- A new idempotent `prod-down` subcommand removes any leftover q1e-prod service or network (treating "already gone"
  as done), for a crashed driver.
- No `q1e-prod` service is running when the lab window enters or leaves; the two profiles never overlap.

### Probes (L14 Q1-e2c amendment; exact lists in the script)
Run from a short-lived probe container on `q1e-prod` (the harness's own network namespace), using
`egress_probe.py`:
- **expect:** `q1e-ro:16333`, `q1e-model-host:18111`, `q1e-model-host:18112`, `prod-mysql:3306`,
  `prod-minio:9000`.
- **block:**
  - `qdrant:6333`, `redis:6379`, `rf-redis-1:6379`, `mysql:3306`, `minio:9000` (production names directly);
  - `q1e-prod-qdrant-egress:6333` and `q1e-prod-rerank-egress:18080`;
  - the docker0 gateway and the `rf_ragflow-network` gateway (read with `docker network inspect`) on 3306, 6333,
    6379, 9000, 9380 and 8002;
  - the production containers' `rf_ragflow-network` addresses (read with `docker inspect`) on their ports;
  - an internet address.

Two more probe sets:
- from `q1e-ro`: expect `q1e-prod-qdrant-egress:6333`; block `q1e-prod-rerank-egress`, `prod-mysql`, `redis:6379`
  and the gateways;
- after teardown: both networks are gone, no q1e-prod container exists, and `jina-egress` is still running.

The existing in-process negative probes (`probe-sockets`) keep running inside the harness as well.

## What this does not change (stated limits)
- The MySQL and MinIO forwarders are raw TCP with production credentials. A guard bypass inside the harness could
  still send a write statement or a PUT over them. Read-only enforcement there stays in-process: the read-only
  session check, the statement guard and the MinIO GET/HEAD client. Closing that needs a SELECT-only MySQL user and
  a read-only MinIO key, which is a production change (option 3) and needs an operator decision.
- Process creation inside the harness is not blocked at the container level (option 2, deferred). Children share
  the harness's network namespace, so they get the same network boundary.
- Joining four new forwarders to `rf_ragflow-network` adds peers to production's network, as the existing q1e
  forwarders do. It changes no production container. The L14 amendment records it.

## Acceptance
- Tests and mutants:
  - the compose blocks (networks, internal flags, aliases, targets, hardening);
  - the conf rewrite to names and the resolved allowlist;
  - `HarnessProcess.command` without `--network host`;
  - the probe lists;
  - teardown in `finally` and `prod-down` idempotence.
  - Host suites green; `q1e2b_mutation_check.py` and `q1e2_mutation_check.py` all killed.
- Real run, production read-only, idle check before every step:
  1. proof before;
  2. probes up (all expect reachable, all block blocked);
  3. in-process `probe-sockets`;
  4. P2 production side and P4 production side against the r20261012t142057 stores under a new label;
  5. P3 production side;
  6. teardown, then probes down;
  7. proof after equal to before;
  8. `acceptance` with all_pass.
- Secret scan over the new evidence. Final lab state as before (conf sha256 `fb1828b7…`, no q1e containers or
  networks, api/admin/ingestor/jina-egress running).
- Production bug rule (operator, 2026-10-12): any production-code bug met on the way is fixed in the lab and entered
  in `docs/develop/production_bug_register.md`.

## Out of scope
Q1-e3 (the matrix, data gates, TCM `document_ids` block). Options 2 and 3.
