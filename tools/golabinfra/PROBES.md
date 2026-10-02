# Infrastructure readiness probes

The infrastructure manifest uses lab service names, the `golab` SQL user and
`ragflow_go_lab` database. This script tests only those services. It does not
invoke Docker, start applications, load model credentials or inspect existing
objects, keys, collections, streams or SQL tables.

The operator must verify and pin the Python **3.13** image digest, attach only
`ragflow-go-lab_qdrant-go-private`, mount the **fresh lab**
`config_go/secrets/infra` read-only at `/run/lab-secrets`, and mount the copied
SSD site-packages read-only. Do not mount production credentials or the
authoritative fork checkout. Dependencies are PyMySQL, MinIO and urllib3 plus
their copied dependencies; missing dependencies fail readiness. No packages
are installed by the probe. Use Linux, one main Python thread and unbuffered
output. The operator owns container/image/network/mount verification.

Inside that container, with this directory mounted read-only at `/probes` and
the copied site-packages at `/opt/lab-site-packages`, invoke:

```sh
PYTHONPATH=/opt/lab-site-packages python3.13 -B -u /probes/probe.py \
  --secrets-dir /run/lab-secrets \
  --negative 172.18.0.11:6333
```

Repeat `--negative IPv4:PORT` for every additional explicit production endpoint
the main operator supplies. Up to 16 additional entries are accepted. The
production Qdrant address `172.18.0.11:6333` is always checked, even when omitted
from arguments. Negative probes send **no bytes**, use no credentials and only
attempt a TCP connection. Any connection success stops all positive probes.
Refusal, timeout or network/access denial passes that individual check; this
observes reachability at the probe instant, not a complete network policy audit.
Positive DNS resolution is IPv4-only and performed before reading credentials;
any resolution to a supplied negative IP fails closed on every port. Positive
clients use those pinned numeric addresses to avoid subsequent DNS changes.

The checks are:

| Service | Observation | Mutation and cleanup |
| --- | --- | --- |
| mysql-go:3306 | Authenticate as `golab` to `ragflow_go_lab`; `SELECT 1` returns `(1,)` | None; close connection |
| minio-go:9000 | `/minio/health/ready` returns 200; write and read identical small bytes | New UUID `golab-probe-…` bucket and object; remove that exact object and bucket |
| nats-go:4222 | Parse INFO, request `$JS.API.INFO`, validate account-info response without API error | Ephemeral connection subscription, auto-unsubscribe; no stream mutation |
| kvrocks-go:6379 | AUTH; SET unique `golab-probe-…` key with EX 30 NX; GET exact bytes | DEL only that generated key using one fresh authenticated cleanup connection |
| qdrant-go:6333 | GET `/healthz` returns 200 | Read-only; no collection access |

Only `mysql-password`, `minio-user`, `minio-password` and `kvrocks-password`
are read. Root SQL and application/model secrets are never read. Secret reads
are bounded to 4 KiB and trailing newline handling preserves other bytes.
HTTP redirects and urllib3 retries are disabled, including MinIO SDK calls.
SDK preloaded/error bodies are capped before caching in the inspected urllib3
response API. Successful streaming reads are bounded by the probe itself.
MinIO uses a fixed region to avoid discovery against existing buckets.
RESP2 encoding follows the
[Redis protocol specification](https://redis.io/docs/latest/develop/reference/protocol-spec/).
The copied PyMySQL `connections.py` and MinIO `api.py` were inspected for their
timeout and client signatures. No runtime dependency imports were used during
offline implementation tests.

Each socket connect/read/write has a 3-second timeout. Linux SIGALRM also caps
each negative probe at 5 seconds, DNS resolution at 10 seconds, and each service
at 35 seconds (including imports, DNS-independent connections and cleanup).
MinIO work has a 15-second wall cap and each exact cleanup operation a separate
5-second cap; Kvrocks work has 10 seconds and cleanup 8 seconds. Wire protocols
and HTTP bodies are limited to 64 KiB, with at most 32 NATS control frames.
There are no unbounded retries. Maximum configured run budget is 270 seconds;
the operator should impose an outer **300-second** container/process timeout.

Failed read/write attempts still trigger exact cleanup after acknowledged bucket
creation; both MinIO cleanup operations are attempted even if one fails. A
cleanup failure fails readiness. If bucket creation itself loses its response,
ownership is unconfirmed: no deletion occurs and `cleanup_unconfirmed` fails
readiness. A bucket may remain in that case; the operator must investigate this
failed disposable lab run. The script never lists or deletes unrelated names.
Kvrocks uses a 30-second TTL as secondary protection, and a known NX collision
causes no GET or DEL. A failed cleanup is not treated as success because of TTL.

Output is JSON lines containing fixed probe labels, status and sanitized codes;
no exception text, responses, configuration, secret values or argument values
are printed. Dependency stdout/stderr is discarded without buffering, and
Python logging is suppressed during checks. Exit 0 means every check passed;
1 means probe failure; 2 means
invalid arguments. Service failures are reported independently once isolation
and DNS have passed. Live readiness and Python 3.13 image/dependency compatibility
must still be verified by the operator; offline tests do not claim either.

Offline validation, requiring no third-party packages or infrastructure:

```sh
python3 -B -m unittest discover -s tools/golabinfra -p test_probe.py -v
```
