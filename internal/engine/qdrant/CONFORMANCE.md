# Isolated Qdrant 1.19 VisionStore conformance

`conformance_integration_test.go` is a black-box `integration`-tag test of the
existing `VisionStore`. It does not start Qdrant, change Compose, contact a model,
or use a real corpus. The ordinary unit tests use fake HTTP transports and run
independently. A successful compile or skipped test is **not** live conformance.

Two live attempts on 2026-10-01 stopped at the first five-point upsert with
HTTP 422 (`docs/develop/audits/qdrant_conformance_20261001{a,b}.log`). Changing
the explicit sparse indices to `[1]`, `[1,2]`, and `[]` did not change the
`points[0].vector.?.indices: must be unique` response. The failed body encoded
the two identical `vision_late` rows as integer JSON tokens. In Qdrant 1.19's
[REST Vector definition](https://github.com/qdrant/qdrant/blob/v1.19.0/lib/api/src/rest/schema.rs#L36-L65), the untagged sparse variant precedes the multivector variant. The working hypothesis is that two integer-token rows deserialize as a sparse vector with duplicate indices. The Go connector now emits floating JSON tokens for dense and multivector values, without changing their values; sparse indices remain integers.

Before the five-point insert, the live test sends two bounded raw requests to
its freshly created collection using one numeric point ID. They have identical
decoded JSON values and differ only in dense/multivector number tokens. It
expects HTTP 422 for integer tokens and HTTP 200 for floating tokens, then
deletes the probe point. On 2026-10-01 the advisor observed that proof and the
remaining suite pass in 15.42 seconds on pinned Qdrant 1.19.0, using prefix
`ragflow_conformance_20261001t0721c`. Independent cleanup verification returned
an empty collection list. See [raw result](../../docs/develop/audits/qdrant_conformance_20261001c.log).
This confirms the wire diagnosis and this bounded VisionStore test, not the
root DocEngine, text retrieval, full vision pipeline, or product parity.

## Execution gate

The main agent arranges and reviews the live run. Use only the Qdrant instance
from `docker/compose.go-lab.yml`: the pinned `qdrant/qdrant` digest on the
internal `ragflow-go-lab_qdrant-go-private` network. Before attaching any runner,
repeat the lab runtime preflight and negative production reachability checks in
`docs/develop/go_migration_execution.md`. Confirm the Qdrant container identity,
private network membership, no published ports, storage bind, and free-space
limits. Do not attach the runner to a production network. Run one suite at a
time; never use `-parallel` or `-count` above 1 for the live test.

Use a fresh, single-use prefix of the form
`ragflow_conformance_<12-24 lowercase letters or digits>`. The exact endpoint
must be `http://qdrant-go:6333`. Both environment variables are required; if
both are absent the test skips, and if either is wrong it fails before writes.
The test reads `/` for version 1.19.x and `/collections` before it creates
anything. It refuses **any** existing collection whose name begins with the
prefix. Never reuse a previous prefix, even if a previous run left an empty
collection. The test creates only `<prefix>_vision` and deletes only that
successfully created collection during Go test cleanup. It requires observing
the first collection PUT before registering cleanup, so a matching-schema
reuse race cannot authorize deletion. A failed creation call
is deliberately not auto-cleaned because ownership would be uncertain; inspect
that name manually before deciding what to do. Preflight failures perform no
cleanup or writes. All other collections remain untouched.

Compile and vet from the repository root, without live credentials:

```sh
GOCACHE=/tmp/qdrantcontract-go-cache GOPROXY=off go test -tags integration -run '^TestVisionStoreQdrant119$' -count=1 ./internal/engine/qdrant
GOCACHE=/tmp/qdrantcontract-go-cache GOPROXY=off go vet -tags integration ./internal/engine/qdrant
```

With no opt-in environment, the first command reports a skip. For a reviewed
live run, build a disposable static test binary locally and use a preloaded,
digest-pinned minimal runner image on the lab's private network. The main agent
must choose and inspect that image and its mount/network settings. For example,
the runner's process should execute the equivalent of:

```sh
QDRANT_CONFORMANCE_ENDPOINT=http://qdrant-go:6333 \
QDRANT_CONFORMANCE_PREFIX="$FRESH_PREFIX" \
/runner/qdrantcontract.test -test.run '^TestVisionStoreQdrant119$' -test.v -test.count=1
```

Set `FRESH_PREFIX` to the reviewed single-use name only after the runtime
checks; never leave it empty or reuse a prior value.
Build the binary with `CGO_ENABLED=0 go test -c -tags integration` from this
module. The runner needs only the binary, the two environment variables, and
the private network. No application, NATS, MySQL, model service, host port, or
corpus mount is needed. The test's HTTP client ignores proxy environment
variables and refuses redirects.

## Covered behavior and limits

The suite uses **five fixture points** plus one temporary raw probe point,
never more than five points at once, and vectors of **eight dimensions**. It
creates, inspects, reuses an identical schema, refuses a conflicting schema,
and cycles `none → int8 → binary → none`. It checks a batch with external IDs,
named dense/late/global/sparse vectors, scoped point and batch reads, a
two-point scroll page, payload set/delete with canonical fields retained, and
`update_filter` behavior through `UpdateNamedVectors`. It exercises dense and
sparse query plus the global/pooled/late/sparse cascade, then dataset-scoped
sparse cleanup and document-scoped point deletion. It confirms that a second
dataset's point survives both operations. Final collection cleanup is scoped
to the exact collection created by this run.

`QueryHybrid` intentionally rejects vision collections; text collection
creation is unsupported by this spike, so this suite cannot exercise text RRF
hybrid behavior. The cascade's sparse branch is the feasible vision analogue.
Five points cannot exercise the connector's 256-point mutation paging, but the
two-point scroll page exercises cursor handling. This is connector behavior
conformance, not product parity or a corpus ingestion test.

Record the full test output, Qdrant version, image/container identity, exact
prefix, preflight results, remaining collections, and any cleanup failure.
On a server failure, keep the connector unchanged and send the reproducible
request stage and error to the main agent for review.
