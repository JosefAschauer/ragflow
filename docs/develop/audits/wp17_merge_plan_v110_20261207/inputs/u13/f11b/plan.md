# U13 F11b plan: the carried live qdrant tests on the lab qdrant-go (2026-12-10)

Status: **PLAN, awaiting sol review. Nothing has touched Qdrant yet.**
Runner script: `f11b_unit.sh` (this directory). Evidence: `res/` (`.txt` only).

## Hard facts (observed this session)

- **Source:** wp17 worktree `/home/jo/rf/ragflow_go-wp17`, HEAD `ffdf1d59bb`, frozen and read-only. The
  contract is `internal/engine/qdrant/CONFORMANCE.md` §Execution gate (lines 26-80).
- **Tests:** all four are in package `internal/engine/qdrant`, tag `integration`. Each skips when both
  `QDRANT_CONFORMANCE_ENDPOINT` and `QDRANT_CONFORMANCE_PREFIX` are unset. Each fails before any request unless the
  endpoint is exactly `http://qdrant-go:6333` and the prefix matches `^ragflow_conformance_[a-z0-9]{12,24}$`.

  | Unit | Test (file:line) | Collections it creates | Own guards | Cleanup |
  | --- | --- | --- | --- | --- |
  | 1 `vision` | `TestVisionStoreQdrant119` (`conformance_integration_test.go:53`) | `<P>_vision` | `preflightQdrant119` (version 1.19.x, refuses any existing `<P>*`); a create tracker; no proxy; redirects refused | drops `<P>_vision` only after its own PUT was observed; verifies it is gone |
  | 2 `text` | `TestTextSimilarityVectorDeleteQdrant119` (`textvectors_integration_test.go:22`) | `<P>_text` | `preflightQdrant119`; no proxy; redirects refused | DELETE `<P>_text`; status checked |
  | 3 `docengine` | `TestDocEngineQdrantLive` (`docengine_integration_test.go:24`) | `<P>_text`, `ragflow_doc_meta_<P>tenant` | **none beyond the env guard.** It **deletes both names before it starts** (404 accepted). It uses a plain `http.Client`, which honours proxy env and follows redirects | the same pair of deletes |
  | 4 `count` | `TestCountVisionPointsOnLabQdrant` (`vision_count_integration_test.go:22`) | `ragflow_<h(tenant)>_<h(kb)>_g4_vision`, `ragflow_<h(tenant)>_vision`, with `h(x)` = the first 32 hex of sha256(`<P>/x`) | refuses if either exists (`CollectionExists`); **no version check** | `http.DefaultClient` DELETE of what it created; **the HTTP status is ignored** |

  Units 1 and 2 share no name with each other, but **units 2 and 3 both use `<P>_text`**. An unanchored `-run` with
  the env set would run all four on one prefix. So each unit gets its own invocation, an anchored `-test.run`, and its
  own fresh prefix. The names of unit 4 look like real lab vision collections and do not carry the prefix. A grep for
  "conformance" would miss them, so every unit is checked by a **full collection-list diff**.
- **CONFORMANCE.md covers only units 1-2.** Units 3-4 are in F11b because the row says "also not covered by F11";
  they run under the same gate plus the wrapper controls below. **Reviewer: confirm or drop units 3-4.**
- **Build (deviation, flagged):**
  - CONFORMANCE.md asks for `CGO_ENABLED=0 go test -c -tags integration`. The repo rule allows Go tests only through
    `build.sh`. But `build.sh --test` forces `CGO_ENABLED=1`, and its `-c` output is a dynamic cgo binary
    (203 MB, needs GLIBC 2.38/2.39).
  - The static binary was therefore built **outside build.sh**. It ran in the builder image (`ragflow-go-lab-builder:local`,
    `--network none`, read-only source), with Go 1.27.4 from the build-wp17 module cache and `CGO_ENABLED=0`.
    `go vet -tags integration ./internal/engine/qdrant` passed in the same image.
  - The result is statically linked, sha256 `b7923432…8a618`, at `build-wp17/tmp/f11b_qdrant_static.test`.
  - `internal/common/libm_purego.go` is the `!cgo` twin, so the binary uses pure-Go libm. No qdrant code path under
    test calls it (to be confirmed by the reviewer with codegraph).
  - Evidence: `res/probe_build.txt`.
- **Runner image:** `curlimages/curl@sha256:d9b4541e214bcd85196d6e92e2753ac6d0ea699f0af5741f8c6cccbfcf00ef4b`
  (image `fb8656c965b9`). It is preloaded and is the image F11's `go-lab-qdrant-it.sh` already uses. Its env keys are
  `PATH` and `CURL_CA_BUNDLE`, with no proxy variables. Its entrypoint is overridden with the test binary.
- **Runtime preflight tool is stale (deviation, flagged):**
  - `gomigration preflight --stage runtime` exits 1 with "effective Compose field must be an object". The tool was
    built from the main checkout; `go test ./tools/gomigration` is ok.
  - Its validator requires `blkio_config` and a 4 GiB cap. `c037621bfb` raised qdrant-go to 12g and removed the
    stale `/dev/sda` IO limits.
  - **No "preflight PASS" is claimed.** The wrapper checks the same facts directly (below).
  - Evidence: `res/preflight_tool_drift.txt`.
  - This is a tool drift to schedule, not a qdrant-go fault.
- **Topology changed since 10-01:**
  - `ragflow-go-lab_qdrant-go-private` is `internal=true`. It now carries the whole lab stack: qdrant-go at
    172.20.0.2, api, ingestor, kvrocks, minio, mysql, nats and web.
  - 10-01 had only qdrant-go on it.
  - The wrapper pins that exact member set and refuses any production container on it.
- **qdrant-go:** image `sha256:92c4050629ef…12b3`, compose `/home/jo/rf/ragflow_go/docker/compose.go-lab.yml`,
  started 2026-10-11T10:24:39Z.
- **Production:** never touched. Read-only probes only: templated `docker inspect` (never a bare one) under
  `timeout`, plus connection attempts from the private network that are expected to fail.

## Units (sequential; stop at the first failure)

U0 `skipcheck`: run the binary with no opt-in env on `--network none`.
- Expect 4 × `--- SKIP` and `PASS`.
- This proves the binary, the runner image and the skip path, with no network.
- Failure state: stop; nothing ran against Qdrant.

U1 `vision`, then U2 `text`, then U3 `docengine`, then U4 `count`. Each is `f11b_unit.sh <unit> <prefix>`.
- **Input:** a fresh prefix `ragflow_conformance_f11b<u><UTC yyyymmddhhmm>`, e.g. `ragflow_conformance_f11bv202612101500`
  (17 characters after the base). It is used once and never reused.
- **Preflight**, each refusing on mismatch:
  - binary sha256;
  - qdrant-go name, image ID, running, no port bindings, its only network is the private one at 172.20.0.2, limits
    12 GiB / 2 CPU / 256 pids, and the mounts are recorded;
  - the network is internal, its member set exact, and no production container is on it;
  - disk reserves: data ≥ 100 GiB (`/home/jo/rf/ragflow-go-lab/qdrant`), root ≥ 30 GiB.
- **Reachability**, from a throwaway runner on the private network:
  - qdrant-go by name answers version 1.19.x;
  - these must all fail: production Qdrant's current IP(s), resolved by templated inspect of `qdrant`; gateways
    `172.18.0.1` and `172.20.0.1`; the name `qdrant`; all on `:6333`, with a 5 s cap.
- **Snapshots:**
  - production containers `qdrant ragflow_test rf-mysql-1 rf-redis-1 rf-minio-1 rf-chat-gui`: Id, StartedAt and
    Status;
  - the full lab collection-name list.
  - Refuse if any name contains the prefix id, or if any of the unit's expected names already exists. This covers the
    units with no own preflight (3: the pre-start delete; 4: the version check, which is done here instead).
- **Run:**
  - container `f11b_<unit>_<id>`, private network only, `--read-only --tmpfs /tmp --user 1000:1000 --cap-drop ALL
    no-new-privileges`, 512 MiB, 64 pids;
  - the binary is bind-mounted read-only;
  - env: only the two opt-in variables;
  - `-test.run '^<Test>$' -test.v -test.count=1 -test.timeout=150s`, under `timeout 200`;
  - the named container is `docker rm -f`ed afterwards, whatever happened.
- **Post:**
  - take the collection list again and diff it against the snapshot;
  - production must be unchanged;
  - a **leftover that is exactly one of the unit's expected names** is deleted. This covers a killed run or a
    `-test.timeout` panic, where Go cleanup does not run, and unit 4's unchecked cleanup;
  - any other new or vanished name is reported, left untouched, and stops the run.
- **Gate (UNIT PASS):**
  - rc 0;
  - exactly one `=== RUN   <Test>`, then `--- PASS: <Test>` and a final `PASS`;
  - no `--- FAIL` or `--- SKIP`;
  - an empty collection diff (after any own-name cleanup, which is recorded and makes the unit FAIL);
  - production unchanged.
- **Failure state:**
  - A failure stops the sequence. The unit's `res/` directory stays as the record.
  - A creation error that the test reports as "inspect manually" stops the run; that name is inspected manually.
  - No prefix is rerun. A rerun of a unit takes a new prefix and needs the main agent's decision.

## Outputs and close-out

- `res/skipcheck.txt` and `res/<unit>_<id>/`, holding `preflight`, `reach`, `prod_before`/`prod_after`,
  `collections_before`/`collections_after`/`collections_diff`, `test`, the optional `cleanup`, and `verdict`.
- Tick the checklist row F11b with these paths: PASS if all four units pass, otherwise PARTIAL/FAIL with the failing
  unit's record.
- A server error keeps the connector unchanged (CONFORMANCE.md). It becomes a register candidate (RC-633+) only after
  a reach check.
- Unrelated finding to schedule: the `tools/gomigration` validator drift.

## Questions for the reviewer

1. Is building the static binary outside `build.sh` acceptable? CONFORMANCE.md mandates `CGO_ENABLED=0 go test -c`,
   and `build.sh` cannot produce it. Or should the run use the dynamic `build.sh` binary in the app image instead?
2. Are the wrapper's substitute checks a sufficient stand-in for the stale runtime stage of `gomigration`?
3. Are units 3-4 in scope, and are their extra controls enough?
4. Does `f11b_unit.sh` have a path where it deletes something it does not own, or reports PASS on a run that did
   not happen?
