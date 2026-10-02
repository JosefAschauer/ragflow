# Isolated Go lab infrastructure — October 2, 2026

The standalone `docker/compose.go-stack.yml` defines fresh MySQL, MinIO-compatible object storage, NATS JetStream, and Kvrocks only. It never includes the Go app, a sidecar, Elasticsearch, Infinity, or the existing Qdrant container. Do not merge it with another Compose file. Its project is **ragflow-go-stack**; the existing Qdrant project remains **ragflow-go-lab**. All four services attach only to external network `ragflow-go-lab_qdrant-go-private`. Preflight requires that existing bridge to be internal and rejects unexpected attached containers. Do not recreate or modify it.

INTENT: code has a Qdrant-only lab and no isolated Go dependency stack; the task expects fresh isolated infrastructure with the app disabled; the RFC requires connector and canonical-chunk ownership gates before application startup.

The infrastructure budget is 8 GiB RAM and 7 CPUs across four independently limited services (MySQL 3 GiB/2 CPU, MinIO 2 GiB/2 CPU, NATS 1 GiB/1 CPU, Kvrocks 2 GiB/2 CPU). Existing Qdrant adds its unchanged 4 GiB/2 CPU budget. Memory-swap equals memory, so new containers cannot consume swap. Each service has 256 PIDs, three 10 MiB log files, and `/dev/sda` limits of 20 MiB/s read and 10 MiB/s write. Aggregate disk limits are per-container, not a shared 10 MiB/s ceiling. MySQL uses a 512 MiB buffer pool and conservative IO capacity without relaxing transaction durability. JetStream limits disk storage to 2 GiB and memory storage to 128 MiB; the Go task stream separately limits itself to 1 GiB. This is a bounded initial lab, not a load-test budget or disk quota. Stop trials before filesystem reserves are breached.

The Go startup path in `cmd/ragflow_server.go:490-529` initializes SQL, DocEngine, Kvrocks, object storage, and NATS. `internal/server/config.go:104` requires analytic configuration, but `internal/engine/clickhouse/clickhouse_ee.go` is currently a no-op driver with no connection initializer. **ClickHouse is not proven necessary for this checkout's API startup and is excluded.** The staged config explicitly reserves `clickhouse-go:9000` with a fresh unused password rather than inheriting production defaults. Reassess if the driver implementation changes. No no-op readiness service has been added.

`service_conf.go-lab.yaml.tmpl` follows the actual Go config keys, including `ragflow.http_port`, `admin.http_port`, and the mandatory `kvrocks.host` host:port format. It is deliberately rejected today at the unsupported `doc_engine: qdrant` branch. No speculative Qdrant config section has been invented. There is no application image, command or profile to enable. Future public ingress is reserved for `0.0.0.0:13000` and `0.0.0.0:19380`; internal API/admin ports are 9380/9381. No port is published now. Native runtime libraries, DeepDoc resources, tokenizer dictionary and BPE packaging must be independently verified before adding an application service.

## Advisor preparation after review

These commands are for the main advisor. The implementation worker did not run them, generate actual private configs, read actual credentials, start containers, download images, or commit. The advisor supplied the four inspected digests below; the helper now requires exactly those pins. Image-specific entrypoint/secret-file behavior and runtime readiness remain advisor gates. The compose variables are required and every service has `pull_policy: never`; missing or unapproved digests fail closed. Do not substitute a floating tag or use a pull to clear this gate.

Read-only inventory, using the known source image versions as candidates:

```bash
rtk docker images --format '{{.Repository}}:{{.Tag}} {{.ID}}'
rtk docker image inspect mysql:8.4 --format '{{json .RepoDigests}} {{json .Config.Entrypoint}} {{json .Config.User}}'
rtk docker image inspect pgsty/minio:RELEASE.2026-03-25T00-00-00Z --format '{{json .RepoDigests}} {{json .Config.Entrypoint}} {{json .Config.User}}'
rtk docker image inspect nats:2.14.2 --format '{{json .RepoDigests}} {{json .Config.Entrypoint}} {{json .Config.User}}'
rtk docker image inspect apache/kvrocks:2.16.0 --format '{{json .RepoDigests}} {{json .Config.Entrypoint}} {{json .Config.User}}'
```

If any candidate is absent, stop and report the missing image. Confirm from locally available image/source material that MySQL supports both password `_FILE` variables, the selected MinIO-compatible image supports both root `_FILE` variables, and its nonroot entrypoint can read the private mounts. Verify NATS can read the 0600 config with its runtime UID (host owner must match if it drops privileges). Kvrocks runs explicitly as root with the native `kvrocks` entrypoint and a read-only rendered config; version 2.16+ is required by the repository TTL contract. Never print private file contents. Inventory cannot establish these entrypoint contracts by itself.

Create `/home/jo/rf/config_go/images.go-stack.env` as an owner-only 0600 **nonsecret** file containing exactly these four keys with the locally inspected repository digests, without quotes or shell expansion:

```dotenv
GOLAB_MYSQL_IMAGE=mysql@sha256:2764fe573c51062d1eadd39a78cc60aa85359bffec2451b7a9660f531bcfb53e
GOLAB_MINIO_IMAGE=pgsty/minio@sha256:a72bf37c235a83a73890d2a46c5b36801fed61c335175e0396070bf84a8bbb98
GOLAB_NATS_IMAGE=nats@sha256:bbfbb6c4cdaeb8a2e3ca57d3de30463a66a6c5181f324f3b680bcf858833d377
GOLAB_KVROCKS_IMAGE=apache/kvrocks@sha256:9e632c317c83c80d92f1c9d22ac6aa9f64d149e1f04ff2af5f15a5768a01c4b7
```

These are advisor-inspected pins for MySQL 8.4, pgsty/minio RELEASE.2026-03-25T00-00-00Z, NATS 2.14.2 and Kvrocks 2.16.0. The advisor fetched NATS/Kvrocks; the worker performed no Docker operation in this review fix. Preflight requires the exact frozen digests, verifies local presence and matches the dedicated pin file, rejecting inherited overrides. The worker has not independently verified image contents, entrypoints or runtime readiness.

Inspect paths before creating anything. The four data children must be absent or independently verified empty and owned exclusively by this new lab. Do not reuse directories containing unknown data. No named volume, production mount or production source tree is used:

```bash
rtk proxy ls -ld /mnt/backup/ragflow-go-lab /home/jo/rf/config_go
rtk proxy ls -ld /mnt/backup/ragflow-go-lab/mysql /mnt/backup/ragflow-go-lab/minio /mnt/backup/ragflow-go-lab/nats /mnt/backup/ragflow-go-lab/kvrocks
# Only after verifying those four exact children are absent:
rtk proxy install -d -m 0750 /mnt/backup/ragflow-go-lab/mysql /mnt/backup/ragflow-go-lab/minio /mnt/backup/ragflow-go-lab/nats /mnt/backup/ragflow-go-lab/kvrocks
rtk proxy env GOPROXY=off GOTOOLCHAIN=local GOCACHE=/tmp/golabinfra-go-cache go run ./tools/golabinfra generate-private /home/jo/rf/ragflow_go
```

Run from `/home/jo/rf/ragflow_go`. The generator requires the existing config directory and validates both `secrets` and `secrets/infra` as current-owner 0700 directories. It creates all output files exclusively as 0600, syncs each file before closing, and syncs its parent directory after successful creation. New secret directory entries are also synced. It generates independent random 48-hex-character passwords and a 20-hex-character MinIO access key. All templates execute fully in memory before any directories or outputs are created, so template/key errors leave no generated outputs. Existing output or an existing infra secret directory causes refusal; partial filesystem write/sync failures still need advisor inspection, not blind retry. It never reads or modifies `secrets/tcm-model-credentials.json`. Model credentials are unnecessary for infrastructure startup. Private files are plain native service config/secret files protected by filesystem permissions, not committed templates. Database/object-store state and credentials must be backed up together before any later recreation; changing the files alone does not rotate an initialized database.

## Preflight and infrastructure-only start

Use one exact file, a fixed project, a dedicated nonsecret env file, and a clean environment. Never source the shared `.env`. Do not use `COMPOSE_FILE`, profiles, overlays or `--remove-orphans`:

```bash
rtk proxy env -i PATH="$PATH" HOME="$HOME" docker compose \
  --project-name ragflow-go-stack \
  --env-file /home/jo/rf/config_go/images.go-stack.env \
  -f /home/jo/rf/ragflow_go/docker/compose.go-stack.yml \
  config --format json > /tmp/compose-go-stack-effective.json
rtk proxy env GOPROXY=off GOTOOLCHAIN=local GOCACHE=/tmp/golabinfra-go-cache \
  go run ./tools/golabinfra --compose-json /tmp/compose-go-stack-effective.json
```

Full preflight must pass immediately before startup. It checks frozen effective topology, all ancestor symlinks, exact bind paths, required nonempty private-file metadata, current-owner 0600 files with exactly one hard link, current-owner 0700 secrets directories, writable data children on the backup filesystem, separate root/data devices, at least 100 GiB data and 30 GiB root free, at least 16 GiB available RAM, swap/resource/log/IO limits, locally present approved images, and the existing internal network. It prints no credential values or credential hashes. `--config-only` checks topology only and explicitly reports the other gates as unchecked. The frozen `topology.json` is the reviewed Docker Compose v5 normalized policy, including extension fields; another normalization version must be reviewed rather than automatically accepted. Unknown nested fields fail closed by exact object comparison. The original Qdrant-only preflight is unchanged.

The default rejects the existing root-owned 0777 `/mnt/backup`. The user explicitly accepted that mount on this single-user machine without permission changes. For this accepted risk only, the advisor can repeat full preflight with:

```bash
rtk proxy env GOPROXY=off GOTOOLCHAIN=local GOCACHE=/tmp/golabinfra-go-cache \
  go run ./tools/golabinfra --compose-json /tmp/compose-go-stack-effective.json \
  --acknowledge-shared-backup-mount
```

The flag prints a warning to stderr and permits only the exact `/mnt/backup` ancestor, verified by `Lstat` as a real root-owned directory with mode 0777, during nonprivate data-directory checks below `/mnt/backup/ragflow-go-lab/`. It does not permit symlinks, other world-writable ancestors, world-writable lab roots/children, or any relaxation of private paths. Secret generation remains strict. No permissions change. Local processes able to write the shared mount can rename or replace lab directories, including between preflight and startup; child permissions do not eliminate this risk. Reassess this acknowledgment if machine access changes. All topology, filesystem, resource, image and network gates still apply; `--config-only` still cannot authorize startup.

The checker verifies paths and private file metadata, not private file contents or consistency after manual edits. Preserve the generator's outputs and review any manual change privately. It is a **pre-start** gate; image entrypoints may chown data directories on initialization, after which the original user-writability check can intentionally fail. Readiness and actual runtime settings need the separate checks below.

The main advisor reports full preflight passed with the explicit shared-backup acknowledgment and all four services started in the fresh exact lab paths. The inherited Kvrocks image healthcheck uses port 6666 and accepts `NOAUTH`; the lab config listens on 6379, so the container reported unhealthy. Compose now overrides that check with authenticated loopback port 6379 `PING`, requiring a successful client exit and exactly `PONG`. It mounts the existing fresh `/home/jo/rf/config_go/secrets/infra/kvrocks-password` read-only at `/run/secrets/kvrocks-password`, with host-path creation disabled. The shell reads it into `REDISCLI_AUTH`, requires a nonempty value and exports it to `redis-cli`; no password argument, echo, xtrace or permissive reply pipeline is used. Compose dollars are escaped as `$$`. Only this healthcheck and password bind were added to the frozen topology; other policy remains unchanged.

Before recreation, the main advisor must verify the pinned image's installed `redis-cli --help` or source documents `REDISCLI_AUTH` support. The implementation worker's host has no `redis-cli`, so that image-specific contract and live health remain unverified by the worker. The main advisor owns recreation of **kvrocks-go only**, retaining its initialized data and existing credentials. The now-root-owned initialized data directory may cause the original user-writability preflight check to reject with `data directory not writable by current user`; record the actual directory metadata and review it before recreation. Do not bypass that check, regenerate secrets, chown or delete data to clear it. This worker performed no Docker lifecycle operation.

After review and all gates above, start only these four services:

```bash
rtk proxy env -i PATH="$PATH" HOME="$HOME" docker compose \
  --project-name ragflow-go-stack \
  --env-file /home/jo/rf/config_go/images.go-stack.env \
  -f /home/jo/rf/ragflow_go/docker/compose.go-stack.yml \
  up -d --no-deps --no-build --pull never mysql-go minio-go nats-go kvrocks-go
```

This command creates only the new project containers. Qdrant is an external dependency and cannot be recreated by this definition. Do not treat process existence as readiness.

## Verification and rollback

Capture selected production container IDs/start times and production Qdrant health before and after as read-only evidence through the advisor's established procedure. Do not print their full inspection payloads or configurations.

```bash
rtk docker ps --filter label=com.docker.compose.project=ragflow-go-stack
rtk docker network inspect ragflow-go-lab_qdrant-go-private --format '{{.Internal}} {{range .Containers}}{{.Name}} {{end}}'
rtk docker inspect ragflow-go-stack-mysql-go-1 ragflow-go-stack-minio-go-1 ragflow-go-stack-nats-go-1 ragflow-go-stack-kvrocks-go-1 \
  --format '{{.Name}} {{json .Mounts}} {{json .NetworkSettings.Networks}} {{json .HostConfig.PortBindings}} {{.HostConfig.Memory}} {{.HostConfig.MemorySwap}} {{.HostConfig.NanoCpus}} {{.HostConfig.PidsLimit}} {{json .HostConfig.LogConfig}} {{json .HostConfig.BlkioDeviceReadBps}} {{json .HostConfig.BlkioDeviceWriteBps}}'
```

Require exactly `qdrant-go` plus the four new lab names on that bridge, no published ports, only the documented mounts, and the planned limits. Inspect actual kernel `io.max` in each new container to confirm disk throttles were installed. Use image-supported local probes to establish SQL authentication/database existence, MinIO readiness and isolated bucket operations, NATS JetStream configuration, and authenticated Kvrocks SET/GET with expiry. First confirm available client tools; do not install tools or run an unpinned probe image. Credentials must be consumed from private mounted files within bounded advisor probes without echoing them or placing them in command arguments. These readiness probes are not yet implemented or observed by this worker. Repeat bounded negative reachability probes toward production endpoints/gateways after this network change, and monitor production latency, disk IO, free space, available RAM and swap during initialization. Stop on any unexpected attachment, reachable production target, resource regression or startup failure.

Rollback stops exactly the four new services, retains their data/config for inspection, and leaves the external network and Qdrant untouched:

```bash
rtk proxy env -i PATH="$PATH" HOME="$HOME" docker compose \
  --project-name ragflow-go-stack \
  --env-file /home/jo/rf/config_go/images.go-stack.env \
  -f /home/jo/rf/ragflow_go/docker/compose.go-stack.yml \
  stop mysql-go minio-go nats-go kvrocks-go
```

Do not use `down -v`, prune, delete lab directories, or operate on another project. A failed first initialization may leave partial database state; inspect it before retrying. This runbook authorizes no production mutation, corpus import, app startup or model-service network attachment.

## Offline verification observed

- `bash build.sh --test ./tools/golabinfra` failed before tests with `Error: office_oxide native library not found`. No download was attempted. `internal/development.md` confirms the native dependency requirement.
- Standard-library-only helper verification with `GOPROXY=off GOTOOLCHAIN=local GOCACHE=/tmp/golabinfra-go-cache go test -count=1 ./tools/golabinfra ./tools/gomigration` passed. Both packages were checked; the original Qdrant helper was not edited.
- `go vet ./tools/golabinfra ./tools/gomigration` passed with the same offline environment.
- The earlier suite ran actual offline Compose rendering with synthetic digests. The updated Compose test uses only the approved pins; this review-fix run skips that Docker CLI test to comply with the no-Docker instruction. Config topology validation tests run without Docker. No current runtime validation is claimed.
- Negative cases reject production storage/network, named volumes, host aliases/network, ports, shared env files, plaintext/env overrides, image overrides, privileged/socket mounts, automatic pulls, application profiles, writable secrets, unbounded or modified resource/log/IO budgets, missing/public/empty secret files, direct and ancestor symlinks, and insufficient disk/RAM reserves. Private-generation tests check fresh distinct credentials, full template rendering, and refusal to overwrite in `/tmp` only.

Review-fix tests additionally cover exact approved pins, hardlink rejection, directory permissions, owner mismatch without changing filesystem ownership, 20-character S3-safe access keys, overwrite refusal, and missing-template-key failure before any outputs. File and directory sync failures are propagated; filesystem durability under crash has not been tested.

Shared-mount exception verification passed with `rtk proxy env GOPROXY=off GOTOOLCHAIN=local GOCACHE=/tmp/golabinfra-go-cache go test -count=1 ./tools/golabinfra -skip '^TestActualOfflineCompose$'` and `go vet ./tools/golabinfra` under the same environment. Tests use synthetic root-owned mount metadata and temporary directories only: acknowledged-positive acceptance, strict default, exact path/scope, owner/type/mode rejection, and continued rejection of writable children/ancestors, symlinks and public private files. A config-only invocation with the acknowledgment printed both the warning and `CONFIG PASS`; full host/Docker preflight was not run by this worker. No shared mount permissions or runtime state were changed.

Remaining blockers: advisor entrypoint verification; private config/data preparation; actual host/network preflight and infrastructure readiness; registered Go Qdrant DocEngine/config; canonical-chunk and mutation ownership gates; complete native application resource packaging; actual Go/sidecar integration and parity. Vision source/dependencies are being provisioned separately under `ragflow_go/.runtime/vision` on SSD; infrastructure data locations remain unchanged. No working application stack or production acceptance is claimed.
