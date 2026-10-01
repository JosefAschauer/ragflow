# Go migration audit checkpoint — 2026-10-01

This record distinguishes inherited observations from new advisor-observed checks. The initial draft summarized the [execution ledger](../go_migration_execution.md), [connector coverage](../../../spikes/qdrantcontract/COVERAGE.md), and [vision ownership spike](../../../spikes/visioncontract/OWNERSHIP.md) without rerunning them. Later continuation sections record actual commands and results. The [source plan](../../../../ragflow_p1/docs/develop/go_qdrant_vision_implementation_plan.md) remains the Python-fork authority; the [vision seam RFC](../rfc_go_vision_seam.md) records the decision boundary. No corpus content, credential or secret is included here.

## Advisor continuation: observed live checks

The user requested continued implementation through the remaining gates, plus RFCs, audit logs, and local Git commits. No push or production cutover is authorized. Serena was activated for `ragflow_go`; its references confirm the production `Execute` call into `processOutput` and the existing in-memory real-pipeline insertion capture test.

At 07:03 UTC, the advisor ran integration-tag `TestVisionStoreQdrant119` in a disposable read-only BusyBox runner, local image ID `sha256:c6348fa86ba0fb2108c9334f5fe913ddc6d853313e655891f133a0127c30099f`, on only `ragflow-go-lab_qdrant-go-private`, with 256 MiB/no extra swap, 0.5 CPU, 32 PIDs, no capabilities, and only the static test binary mounted read-only. Runtime preflight passed and selected TCP probes to `172.18.0.11:6333`, `172.18.0.1:6333`, and `172.20.0.1:6333` were blocked. These probes are not exhaustive isolation proof.

Run `ragflow_conformance_20261001t0706a` observed Qdrant 1.19.0 and no preexisting collections. Creation, schema reuse/conflict checks, and quantization reversal passed. Five-point insertion then failed with HTTP 422, `indices: ... must be unique`; see [raw output](qdrant_conformance_20261001a.log). Cause is under investigation: the fixture declares a single sparse index, so neither connector blame nor a fixture workaround is justified yet. Cleanup removed only the newly created disposable collection; independent `GET /collections` returned `[]`. No corpus was imported.

Production Qdrant health was HTTP 200 before and after (0.000805 s and 0.000428 s for individual probes, not a latency benchmark). A resource sample reported lab memory 22.89 MiB and production Qdrant memory 881.5 MiB. Root free space was about 64 GiB before image preparation; the separate lab disk about 1.2 TiB. This tiny trial does not clear sustained-load safety.

The read-only build audit found missing native dependencies and host toolchain mismatches, not an application-code failure. The advisor resolved and fetched `infiniflow/github_action_runner@sha256:7b5d9359faca5fc584dc3430d06be6c32d96c1859ccd24eb271a4f569cc0b380` (2,052,801,772 compressed bytes). Build success is not claimed. A recorded chunk-capture implementation is in progress; no ownership gate has passed.

## Inherited checkpoint; not rerun for the initial document draft

| Area | Previously observed result | Limit |
| --- | --- | --- |
| Connector scaffold | 28 top-level Go tests plus table subtests passed under race; `go vet ./...` passed. Independent review corrected separate dense/sparse prefetch budgets and the Python global default of 512. A reproduced second-update `NaN` partial-write defect was corrected by whole-batch vector validation and serialization before HTTP. | In-process fake transport, not live conformance or a transaction. Transport/server errors can still leave earlier writes. |
| Vision contract | 11 Python offline tests passed (9 prototype, 2 schema); Pyright reported zero errors and one JSON-schema source-resolution warning. | Synthetic envelopes; no fork parser, Go caller, datastore, model, or persisted chat reference. |
| Migration tooling | `tools/gomigration` tests and vet passed in prior review; planned and runtime lab preflights passed. | Root native build and product parity remain open. |
| Lab | Only the verified-empty `qdrant-go` container was recreated. Storage bind resolves from `/home/jo/rf/qdrant_go_data` to `/mnt/backup/ragflow-go-lab/qdrant`; read-only config bind is `/home/jo/rf/config_go/qdrant-go.yaml`. Host runtime preflight passed, and `GET /collections` inside the lab returned an empty list. Private network, no published ports, pinned image and resource/I/O limits were observed. | No corpus write, Go application, NATS/MySQL lab, load trial or exhaustive isolation proof. Recheck reachability after topology changes. Old named volume retained. |
| Source and index | Final read-only source manifest matched its original baseline for HEAD, tree, dirty/untracked lists and artifact hashes. CodeGraph was initialized and later reported current. Production container IDs/start times were unchanged at that checkpoint. | Manifest is not a cold backup. None of these checks proves application behavior. |
| Build | `bash build.sh --test ./tools/gomigration` stopped before tests because this worktree lacks the offline BPE table and `office_oxide` library; separate Go tooling tests passed. | Repository-wide native build gate is open. |

No new conformance, native build, or canonical-chunk result is claimed here. Those audits were **RUNNING** at handoff and require a later dated record with command, environment, output, fixture/hash and reviewer before any status changes. Phase 1 cold backup and clean-room baseline, Phase 2 acceptance, product parity, and production approval remain pending.

## Reproduction commands recorded in the ledger and spike records

Run only in the appropriate isolated environment. The `/tmp/compose-go-lab-effective.json` file is the previously resolved effective Compose model; regenerate and inspect it before a new preflight. The ledger quotes the baseline, config preflight and lab recreation commands verbatim; planned/runtime preflight lines below expand its abbreviated `preflight --stage ...` references with the same tool, cache and Compose model. Commands that create manifests or start a container are historical reproductions, **not** authorization to alter live state. `rtk` may prefix shell commands in this checkout without changing their semantics.

```bash
GOCACHE=/tmp/gomigration-go-cache GOPROXY=off go run ./tools/gomigration baseline --source /home/jo/rf/ragflow_p1 --output tools/gomigration/source_baseline.json
docker compose -f docker/compose.go-lab.yml config --format json
GOCACHE=/tmp/gomigration-go-cache GOPROXY=off go test ./tools/gomigration
GOCACHE=/tmp/gomigration-go-cache GOPROXY=off go run ./tools/gomigration preflight --stage config --compose-json /tmp/compose-go-lab-effective.json
GOCACHE=/tmp/gomigration-go-cache GOPROXY=off go run ./tools/gomigration preflight --stage planned --compose-json /tmp/compose-go-lab-effective.json
GOCACHE=/tmp/gomigration-go-cache GOPROXY=off go run ./tools/gomigration preflight --stage runtime --compose-json /tmp/compose-go-lab-effective.json
python3 -B -m unittest discover -s spikes/visioncontract -p 'test_schema.py' -v
python3 -B -m unittest discover -s spikes/visioncontract -p 'test_prototype.py' -v
```

From `spikes/qdrantcontract`, the recorded connector checks are:

```bash
go test -race -count=1 ./...
go vet ./...
```

The ledger also records `bash build.sh --test ./tools/gomigration` as **stopped before tests**, not passing. It records the one-time container recreation command below; do not rerun it as part of this audit without a fresh isolation review:

```bash
docker compose -f /home/jo/rf/ragflow_go/docker/compose.go-lab.yml -p ragflow-go-lab up -d --no-deps --pull never qdrant-go
```

## Superseding follow-up records

Append a dated audit record for each result, rather than changing this checkpoint's provenance:

| Record slot | Required evidence | Current status |
| --- | --- | --- |
| Pinned Qdrant live conformance | Exact test command, image digest/version, effective isolated config, collection schema, request/result summary, scoped cleanup and failure output. | RUNNING; no result entered. |
| Native build and binary startup | Exact `build.sh` command, asset preparation, selected linker, test/build output and changed server-mode help runs. | RUNNING; no result entered. Prior root build blocked by assets. |
| Canonical parser and query/stream seam | Recorded fork and Go chunk fixtures with hashes, strict IDs/geometry/provenance comparison, delegated authorization/revocation, terminal citation round-trip, changed-file count and explicit proceed/stop decision. | RUNNING; no result entered. |
| Phase 1 and later gates | Cold restore, exact product fixtures, single mutation applier, full Phase 6 parity, Phase 7 conversion, newer-tag rehearsal, rollback drill and explicit owner approval. | PENDING. |

The Python vision/fusion/citation/settings and rf-chat behavior remains the oracle while these gates are open. A test-model smoke result must be labeled as plumbing evidence, not real-model quality or full parity.

## 07:22 UTC — live VisionStore conformance passed

The second diagnostic run (`ragflow_conformance_20261001t0713b`, [raw output](qdrant_conformance_20261001b.log)) failed for explicit sparse indices `[1]`, `[1,2]`, and `[]`. Inspection of Qdrant 1.19's untagged REST Vector schema identified a different cause: integer-looking JSON tokens let a two-row multivector deserialize as SparseVector. Sol added floating-token serialization to dense/multivector upserts, vector updates and queries, without changing values or sparse indices. Whole-batch validation remains in place. The advisor reviewed these paths and independently reran `GOCACHE=/tmp/qdrantcontract-go-cache GOPROXY=off go test -race -count=1 ./...`: PASS.

INTENT: code does encode integral dense floats as integer JSON tokens; the failed live upsert expects Qdrant to recognize a two-row multivector; the Qdrant 1.19 REST schema tries sparse vectors before multivectors.

After a fresh runtime preflight PASS, the advisor compiled with `GOCACHE=/tmp/qdrantcontract-go-cache GOPROXY=off CGO_ENABLED=0 go test -c -tags integration -o /tmp/qdrantcontract-conformance-20261001c.test` and ran the same bounded private-network runner with `QDRANT_CONFORMANCE_ENDPOINT=http://qdrant-go:6333`, fresh prefix `ragflow_conformance_20261001t0721c`, and `-test.run '^TestVisionStoreQdrant119$' -test.v -test.count=1 -test.timeout=150s`.

The raw equal-value proof returned 422 for integer tokens and 200/completed for floating tokens. The complete suite then passed in 15.42 seconds: schema/conflict/quantization reversal, five-point insertion, scope-protected reads/payload/vector changes, paged scroll, dense/sparse/cascade query, sparse cleanup, document deletion and foreign-dataset survival. A sixth diagnostic point was deleted before the main fixture. Final independent `GET /collections` returned `[]`; production Qdrant health was HTTP 200. IDs and start times of all six baseline production containers were unchanged.

- Test binary SHA-256: `dd7ed2d144981f2beccf77e23aa923a27bca0ea75a159fde2bcfc3582115b036`.
- [Passing raw log](qdrant_conformance_20261001c.log) SHA-256: `80c687c6a0f54b0deac7c533a8b2859c6ba1cbae52b224bb1e0d4188643269c9`.
- Earlier failures remain recorded, not relabeled green. This clears only bounded VisionStore conformance, not root engine registration, text retrieval, canonical ownership, query-stream parity or full Phase 2.
- Local groundwork commit: `c1dba7ff4`. No push or production restart occurred.

Native preparation used the new isolated `/mnt/backup/ragflow-go-lab/build` tree. The first builder image completed, but apt warned that the base image's mode-755 `/tmp` prevented signature-index refresh; it reused cached indexes. The image is not accepted as the final builder. A correction restores normal sticky `/tmp` permissions and makes apt index refresh fail closed. The base's mode-750 `/home/alice` also needs traversal permission for the documented UID-1000 runner. These changes are confined to the derived image, not the host.

## Native preparation continuation

The connector/RFC/audit checkpoint was committed locally as `a37f13323`; no push. The corrected builder's strict apt refresh passed without the earlier warning; installed versions were `libpcre2-dev 10.42-4ubuntu2.1`, `libsimde-dev 0.7.2-6`, and `pkg-config 1.8.1-2build1`.

The source-only read-only C++ run used `CC=clang CXX=clang++ bash build.sh --cpp` in the lab builder, two pinned CPU cores, 4 GiB memory/no extra swap, 256 PIDs, no network/capabilities and separate-disk output. `nproc` returned 2; Clang and LLD reported 20.1.8. It built `librag_tokenizer_c_api.a` and renamed 837 bundled RE2 symbols successfully; see [C++ output](native_cpp_20261001.log).

The first canonical capture attempt stopped before compiling: `Required: v0.1.9; found: 0.1.12` for the runner's actual office_oxide archive. Earlier seed-version assumptions were incorrect. The advisor fetched the exact release URL from `download_go_deps.py`, confirmed GitHub asset metadata (13,011,581 bytes), and verified SHA-256 `45b17660d0b53c87a80ec3f29feadc0b51ea8e0dcbd80d2ddbc339cdbabeb7a6`. The mismatched lab cache is preserved as `build/native/office_oxide.runner-0.1.12`; no host library was replaced. The lab's office cache now has 0.1.9. The pdf_oxide marker independently reported 0.3.73.

Sol made the builder reproducible with that checksum-required office release override. Final image build passed as `sha256:5537cf9f9ccc4c1bc9991959d1a6227e6b7387a1a1947c9417ac8722e5a25ea8`; see [final image build](native_builder_image_20261001c.log). The capture container uses the preceding image `sha256:caf99bc94ebf27df11866e8b87983f8071e072e8918df3a279e52223d37df5c5` with the exact same corrected office library mounted from the lab cache. No source version pin or native guard was weakened.

The second capture preparation attempt exposed `build.sh`'s generated `/src/.cache/ort_dynamic_list.txt`, which could not be written through a read-only source mount. The advisor added a dedicated `build/script-cache` bind and an empty ignored source mount point; source remains read-only. The third attempt passes native checks and is compiling. These two preparation failures are recorded as [attempt a](canonical_capture_20261001a.log) and [attempt b](canonical_capture_20261001b.log), not test failures or parity results.

All cache/resource files are under the new lab build subtree, except the ignored 1.7 MiB BPE asset and empty generated mount points in `ragflow_go`. The host shared Go cache was copied read-only, never modified by the lab build. Root free space remained about 58 GiB, data disk about 1.2 TiB. Compilation has `GOPROXY=off`, `GOTOOLCHAIN=local`, `GOMAXPROCS=2`, `GOFLAGS='-p=2 -buildvcs=false'`, a 900-second outer timeout and a 180-second test timeout. No Go application, NATS, SQL or model-service network is attached.

The user then explicitly relaxed the conservative build limits, noting about 32 GiB free RAM. The advisor observed about 30 GiB available and 16 online CPUs, and changed only the running disposable capture container to 8 CPUs (cores 0–7), 12 GiB memory and 12 GiB total memory+swap (no extra swap). Docker inspection confirmed `NanoCpus=8000000000`, `Memory=12884901888`, `MemorySwap=12884901888`. Its already-running compiler retains its launch-time `-p=2`/`GOMAXPROCS=2`; subsequent builder invocations and the documented recipe use 8 for both. Production containers and Qdrant lab limits are unchanged.
