# U13 F11b plan: the carried live qdrant tests on the lab qdrant-go (2026-12-10)

Status: **PLAN r2.**
- Sol r1 (`review_r1.md`, copied here from the scratchpad) answered SHIP WITH FIXES. F1-F12 are folded in.
- Dry preflight, mutants and skipcheck were run with no Qdrant contact.
- Awaiting sol r2, the final round. No live unit has run yet.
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
  | 3 `docengine` | `TestDocEngineQdrantLive` (`docengine_integration_test.go:24`) | `<P>_text`, `ragflow_doc_meta_<P>tenant` | **none beyond the env guard.** It **deletes both names before it starts** (404 accepted). Its raw setup and cleanup requests use a plain `http.Client`, which honours proxy env and follows redirects. Connector calls refuse redirects (`connector.go:145`) | the same pair of deletes |
  | 4 `count` | `TestCountVisionPointsOnLabQdrant` (`vision_count_integration_test.go:22`) | `ragflow_<h(tenant)>_<h(kb)>_g4_vision`, `ragflow_<h(tenant)>_vision`, with `h(x)` = the first 32 hex of sha256(`<P>/x`) | refuses if either exists (`CollectionExists`); **no version check** | `http.DefaultClient` DELETE of what it created; **the HTTP status is ignored** |

  Units 1 and 2 share no name with each other, but **units 2 and 3 both use `<P>_text`**. An unanchored `-run` with
  the env set would run all four on one prefix. So each unit gets its own invocation, an anchored `-test.run`, and its
  own fresh prefix. The names of unit 4 look like real lab vision collections and do not carry the prefix. A grep for
  "conformance" would miss them, so every unit is checked by a **full collection-list diff**.
- **Coverage of CONFORMANCE.md.** By name, its gate covers unit 1 (`<P>_vision`). Unit 2 shares unit 1's
  `preflightQdrant119`.
  - Units 3-4 are in scope: `checklist.md:68` names both. Sol r1 confirmed this.
  - They run under the same gate plus the wrapper controls below.
  - The runner env holds no proxy variables. The host has no `~/.docker/config.json`, no `DOCKER_CONFIG` and no proxy
    env (sol r1).
- **Build (deviation, flagged):**
  - CONFORMANCE.md asks for `CGO_ENABLED=0 go test -c -tags integration`. The repo rule allows Go tests only through
    `build.sh`. But `build.sh --test` forces `CGO_ENABLED=1`, and its `-c` output is a dynamic cgo binary
    (203 MB, needs GLIBC 2.38/2.39).
  - The static binary was therefore built **outside build.sh**. This is an exception that the contract forces
    (CONFORMANCE.md:76-80); sol r1 accepted it. It ran in the builder image (`ragflow-go-lab-builder:local`,
    `--network none`, read-only source), with Go 1.27.4 from the build-wp17 module cache and `CGO_ENABLED=0`.
    `go vet -tags integration ./internal/engine/qdrant` passed in the same image.
  - The result is statically linked, sha256 `b7923432…8a618`, at `build-wp17/tmp/f11b_qdrant_static.test`.
  - `internal/common/libm_purego.go` is the `!cgo` twin, so the binary uses pure-Go libm. None of the four tests
    reaches it. Sol r1 checked this with codegraph: the purego twins have 0 callers, and the cgo callers (nlp `Weights`,
    the rerankers) are not on these paths.
  - Evidence: `res/probe_build.txt`.
- **Runner image:** `curlimages/curl@sha256:d9b4541e214bcd85196d6e92e2753ac6d0ea699f0af5741f8c6cccbfcf00ef4b`
  (image `fb8656c965b9`). It is preloaded and is the image F11's `go-lab-qdrant-it.sh` already uses. Its env keys are
  `PATH` and `CURL_CA_BUNDLE`, with no proxy variables. Its entrypoint is overridden with the test binary.
- **Runtime preflight tool is stale (deviation, flagged):**
  - `gomigration preflight --stage runtime` exits 1 with "effective Compose field must be an object". The tool was
    built from the main checkout; `go test ./tools/gomigration` is ok.
  - Its validator requires `blkio_config` and a 4 GiB cap. `c037621bfb` raised qdrant-go to 12g and removed the
    stale `/dev/sda` IO limits.
  - The storage also moved: the bind source is now `/home/jo/rf/ragflow-go-lab/qdrant`, on the **same filesystem**
    as `/` (both dev 64768). The tool's `labLink` `/home/jo/rf/qdrant_go_data` is gone, and so is its
    separate-device invariant.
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

**U-1 `preflight`** (sol r1 F8): `f11b_unit.sh preflight`. It reads only daemon metadata, `df` and lab MySQL; there is
no Qdrant contact and no prefix.
- **PASS 2026-12-10:** `res/preflight_dry_20261210T140530Z.txt` and `…T140547Z.txt`, each with a `_prod.txt`
  production baseline.
- Six mutants each stopped the gate:
  - pids 2560;
  - a missing member;
  - the storage mount read-only;
  - `running_ingestion_tasks=9`;
  - a pool reserve of 9000 GiB;
  - and F1's `qdrant` vs `qdrant-go`, which now uses an exact token match.

**U0 `skipcheck`:** run the binary with no opt-in env on `--network none`.
- The script requires rc 0, 4 × `--- SKIP` and `PASS`.
- **PASS 2026-12-10:** `res/skipcheck.txt`.

**U1 `vision`, U2 `text`, U3 `docengine`, U4 `count`**, each run as `f11b_unit.sh <unit> <prefix>` (TMPDIR = the session
scratchpad).

**Input:** a fresh prefix `ragflow_conformance_f11b<u><UTC yyyymmddhhmm>`, for example
`ragflow_conformance_f11bv202612101500` (17 characters after the base). It is used once and never reused. The
`res/<unit>_<id>/` directory is created only after the preflight passes (F12), so a false stop does not burn a prefix.

**Preflight.** Each check refuses on mismatch. Together they stand in for the stale `gomigration` runtime stage:
- binary sha256;
- qdrant-go:
  - name, image ID, `Config.Image` = the compose digest ref, and the compose project/service labels;
  - running;
  - limits: memory and memswap 12 GiB, 2 CPU, `pids=256 ` exactly;
  - `json-file` log driver, 10m × 3;
  - no port bindings and no published ports;
  - exactly one network, the private one at 172.20.0.2;
  - exactly 2 mounts: the storage bind read-write and the config bind read-only;
- the network is internal, its member set exact, and no production container is on it (exact token match);
- 0 RUNNING/STOPPING `ingestion_task` (F9; a lab write during a unit would falsely stop the diff);
- disk:
  - if the data bind and `/` share a device, as they do now, the pool must have ≥ 130 GiB (100 + 30);
  - otherwise data must have ≥ 100 GiB and root ≥ 30 GiB;
  - both are measured in bytes.
- Checks dropped from the runtime stage, accepted:
  - the `labLink` symlink and separate-device invariant (the storage moved; see the hard facts);
  - blkio limits (removed on purpose in `c037621bfb`).
- The production baseline (Id, Image, StartedAt, Status) is taken first, before any probe (F12).

**Reachability** (F3), from a throwaway runner on the private network:
- qdrant-go by name must answer version 1.19.x.
- Production Qdrant's current IP(s), from a templated inspect of `qdrant`, must not connect:
  - an empty IP list stops the run;
  - probes run with `--connect-timeout 5 -m 8 -w %{time_connect}`;
  - only curl rc 7, or rc 28 with `time_connect` 0, counts as blocked;
  - anything else stops the run: docker rc 125, outer timeout 124, or a completed connect.
- Gateways `172.18.0.1` and `172.20.0.1` are probed the same way.
- The name `qdrant` is probed the same way, and rc 6 (not resolvable) is also accepted.

**Snapshot:** the full lab collection-name list. The run refuses if any name contains the prefix id, or if any expected
name already exists (`grep -xF`). This stands in for the guards units 3 and 4 lack: unit 3's pre-start delete and
unit 4's version check.

**Run:**
- container `f11b_<unit>_<id>`, private network only, `--read-only --tmpfs /tmp --user 1000:1000 --cap-drop ALL
  no-new-privileges`, 512 MiB, 64 pids;
- the binary is bind-mounted read-only, and the env holds only the two opt-in variables;
- `-test.run '^<Test>$' -test.v -test.count=1 -test.timeout=150s`, under `timeout 200`;
- the container is removed by its `--cidfile` ID, never by name (F6). An EXIT trap does the same on an interrupt.

**Post:**
- take the collection list again and diff it in full (diff rc 2 stops the run);
- take the production snapshot again, which must be byte-identical.
- **The script deletes nothing** (F5, CONFORMANCE.md:47-49). Any new name goes to `leftover.txt`, labelled own or
  unexpected; any vanished name stops the run.
- If the post reads fail, the run stops with "check by hand" (F7). The EXIT trap prints an explicit "no verdict" for
  any unexpected exit.

**Gate (UNIT PASS):**
- rc 0;
- exactly one `=== RUN   <Test>`, then `--- PASS: <Test>` and a final `PASS`;
- no `--- FAIL` or `--- SKIP`;
- an empty collection diff;
- production unchanged.

**Failure state:**
- A failure stops the sequence; the unit's `res/` directory is the record.
- A leftover own-name collection is inspected by hand. Its fresh single-use prefix ties it to this run, but whether
  and how to delete it is the main agent's separate decision, recorded in the unit's directory. That holds after a
  killed run or a `-test.timeout` panic, where Go cleanup did not run, and for unit 4's status-blind cleanup.
- A creation error that the test reports as "inspect manually" is handled the same way.
- No prefix is rerun. A rerun takes a new prefix and needs the main agent's decision.

## Outputs and close-out

- `res/preflight_dry_*`, `res/skipcheck.txt`, and one `res/<unit>_<id>/` per unit holding:
  - `unit`, `preflight`, `prod_before`, `reach`, `collections_before`, `test`, `collections_after`,
    `collections_diff`, `prod_after`, `verdict`;
  - `leftover` when something was left.
- Tick checklist row F11b with these paths: PASS if all four units pass, otherwise PARTIAL/FAIL with the failing
  unit's record.
- A server error keeps the connector unchanged (CONFORMANCE.md). It becomes a register candidate (RC-633+) only after
  a reach check.
- Unrelated finding to schedule: the `tools/gomigration` validator drift (blkio, the 4 GiB cap, the storage link, the
  separate-device rule).

## Sol r1 disposition

| # | Disposition |
| --- | --- |
| F1 | Fixed: exact token match. A mutant re-run confirmed it. |
| F2 | Fixed: `df` and `stat` read separately, in bytes. |
| F3 | Fixed: rc and `time_connect` are checked per target; an empty IP list stops the run. |
| F4 | Fixed as listed in the Preflight section. The dropped checks are accepted and listed. |
| F5 | Fixed: the script deletes nothing; `-xF` matching. |
| F6 | Fixed: removal by `--cidfile` and an EXIT trap; skipcheck too. |
| F7 | Fixed: explicit stop messages and a trap message. |
| F8 | Fixed: the `preflight` mode, run. |
| F9 | Fixed: RUNNING/STOPPING ingestion tasks = 0. |
| F10 | Fixed: SKIP count = 4. |
| F11 | Fixed: table wording. |
| F12 | Fixed: the directory is created after the preflight, the baseline is taken first and includes image IDs, and diff rc is checked. |

## Sol r2 disposition (final round; `res/review_r2.txt`)

Verdict SHIP WITH FIXES, with no false-PASS or unowned-delete path.

| # | Disposition |
| --- | --- |
| R2-1 (a regression) | Fixed. `prod_snap` fails unless all 6 production lines are read. A mutant with a missing container stops with "production baseline unreadable". |
| R2-2 | Fixed. The cidfile is cleared after the `--rm` run, so there is no spurious second `rm`. |
| R2-3 | Fixed. A failed task query dies with its own message; a mutant pointed at a wrong database stopped. |
| R2-4 | Accepted. TMPDIR is the session-private scratchpad. |
| R2-5, R2-6 | Accepted, pre-existing NITs. The version bytes can only come from qdrant-go, and line 143 refuses a surviving id. |
| R2-7 | These runtime-stage checks are also neither gated nor run, and are accepted: restart policy, privileged, cap_add, devices, env, user, command (`preflight.go:189-196`), the bridge driver (`:212`), and the data directory being writable (`:283`). None of them changes what the runner can reach or what the tests can write. |

Remaining risk, all pre-existing:
- the reach, run and post code first meets real output in U1, and an untested shape stops the run;
- the gateway IPs are hardcoded;
- the probe containers are not tracked; curl `-m` bounds them;
- between the snapshot and the run, a test's own pre-delete could act on a fresh-prefix name.

Review is capped; the units run next.
