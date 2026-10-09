# Lab test-data export/import tool: implementation report (2026-10-09)

Package `internal/forkquery/labdata/` (uncommitted, branch `spike/go-qdrant-rc1`). Built to
`lab_test_data_import_plan_v2.md` + `lab_test_data_import_plan_v2_1.md` (G1-G9), with the measured facts of
`review_lab_test_data_import_plan.md` and `review_lab_test_data_import_plan_v2.md`.

**Outcome.** The package compiles, is gofmt-clean and `go vet`-clean (`cgo static manual` tags). All 38 unit
tests pass in the pinned builder, and the manual runners compile. Ten guard mutations each made a test fail
(table below). Nothing was exported or imported. No write reached the lab or production. Probes were read-only:
production MySQL `SELECT` (read-only session), Qdrant `GET`/`scroll`, `ls` of the MinIO data dir and
`docker inspect`/`port`; on the lab, `SELECT` and `docker inspect`. Nothing was committed.

## 1. State found and what changed

The previous agent's package compiled, and its tests passed on the first builder run (6.5 min, of which about
230 s were sqlite DDL fsyncs on the throttled disk). The review against the plan found these gaps and bugs, all
now fixed:

| # | Finding | Fix |
|---|---|---|
| 1 | `LabTargets.Verify` refused host addresses from `net.InterfaceAddrs()` of the **importer's container**. Inside a container on the lab network that list holds only loopback and the importer's own address, so the host's LAN IP, `docker0`, `172.18.0.1` and the lab gateway `172.20.0.1` were never refused in a real run. The fixture hid this. | `host_addrs` is now a required field of the targets file, filled by the main session on the host with `ip -4 -o addr`. It is merged with the container's own addresses, and both lists are required. |
| 2 | Resume broke on a crash between a collection's create and its `done` entry: the second `PUT` returns 409. | `writeCollection` completes a collection the journal began. It creates the missing payload indexes and compares the params and payload schema with production. It refuses a collection that exists but that the journal never began. |
| 3 | Resume broke when a SQL phase committed but its `done` entry was not written (duplicate keys on re-insert). Phase-2 ids came from `GenerateToken`, so a resume could never find its own rows. | Each phase is all-or-nothing: fully present means mark it done, fully absent means insert, partly present means refuse with "roll back". Phase-2 ids are derived from the manifest sha256 and the document id. |
| 4 | Journal and report were written into the export dir, which G9 mounts read-only. | `ImportConfig.StateDir` (`LAB_IMPORT_STATE_DIR`), defaulting to the export dir. |
| 5 | Import over a journal: the header was written before the absence check, so a refused import left a journal that blocked the next import. After a rollback, a new import was impossible. | The absence check runs before the journal opens. An import over a journal that ends in a completed rollback renames it to `import_journal.<ts>.rolledback.jsonl`. |
| 6 | The journal synced once per object (tens of thousands of fsyncs). | One journal entry per 256 objects (`keys` listed) and one per SQL phase (`rows` listed). Rollback deletes exactly those. |
| 7 | The MinIO guard and ledger used the decoded path, so a key containing `?` read as a query string and was refused. | The ledger target is the escaped path (`%3F`), so only a real query string is refused. Production keys contain no `?` or `#` (probe: 0 of 92 locations). |
| 8 | The read-only session was set but never checked. | After `SET SESSION TRANSACTION READ ONLY`, a guarded `SELECT @@session.transaction_read_only` must return 1. Production MySQL 8.4.5 answers 1 (probe). |
| 9 | An integer Qdrant id would be upserted as a string, which Qdrant rejects. | `upsertJSON` writes integer ids as numbers. Production ids are UUIDs, so this is latent. |
| 10 | The create body passed `null` members (`optimizer_config.max_segment_size: null`, …). | Null members of the config objects are dropped. A null and an absent key both mean the server default. |
| 11 | Export re-read every batch file (≈16 GB) to collect image references. There was no check that a point is selected by only one store of a collection. | References are collected while scrolling. A per-collection digester (`manifest.digests`) fails on a duplicate id, and the importer checks the export files against `manifest.digests` before the lab read-back. |
| 12 | The G2 "after" snapshot ignored tasks that became active during the export. | The export aborts when the after snapshot has active tasks. |
| 13 | `tenant_model` query built `model_name IN ()` when no dataset named a vision model (syntax error). | Explicit error. |
| 14 | `columns.go` held a hand copy of `service.ApplyComponentScopedParserConfig` and loaded the DSL its own way ("pure-Go package cannot import" was false). | Calls `service.LoadPipelineDSL` and `service.ApplyComponentScopedParserConfig`, as `CreateDataset` does. The false "CGO_ENABLED=0" claim is gone from `doc.go`. |
| 15 | The model `extra` check matched `:80`/`:8080` substrings (missed `:8000`, nested values). The instance `extra` was replaced wholesale. | A recursive check: any URL or `host:port` at any depth other than `http://model-egress:18080` is refused. The instance keeps its `extra` and only `base_url` is rewritten. Only the `default` instance is accepted. |
| 16 | The import accepted a missing Qdrant image id. The ledger line count was not compared with the manifest. | Production and lab image ids must both be recorded and equal (measured today: both `sha256:92c40506…`). Ledger entry counts must equal the manifest's. |
| 17 | Tests: no test of `loadExport` (confirm variable), `assertAbsent`, `compareSnapshots`, resume, the read-back digest, or the export's guarded scroll. sqlite on disk took 230 s. | New tests (below). An in-memory fake Qdrant REST server drives the real `Qdrant` client, plus a fake object store, in-memory sqlite, and tmpfs temp dirs. The package's tests now run in 0.3 s. |

Files: `doc.go guard.go ledger.go prodmysql.go qdrant.go objects.go points.go selection.go labproof.go export.go
columns.go importer.go` and tests `guard_test.go labproof_test.go points_test.go selection_test.go columns_test.go
importer_test.go export_test.go fakes_test.go testhelpers_test.go`, plus the manual runners
`export_manual_test.go`, `import_manual_test.go` (`//go:build manual`).

## 2. Plan items as built

| Plan item | Implementation | Unit test |
|---|---|---|
| Production read-only, three clients, ledger per client (§2, G9) | `ProdMySQL` (one TCP connection, `SET SESSION TRANSACTION READ ONLY`, read-only verified, `SelectGuard` on every statement: single statement, no comment, no `INTO`/`OUTFILE`/`DUMPFILE`, no locking read); `NewProdQdrant` (`guardedTransport`: `GET /collections/<c>`, `POST …/points/scroll`, `POST …/points/count`, no query string); `NewProdObjectStore` (minio-go, region `us-east-1` set so no `?location`; `GET`/`HEAD` of `/<bucket>/<key>` only). Every request is recorded (flushed) before it is sent, refusals are recorded too; `CheckLedgerFile` re-admits every line at the end of the export and again at import. | `TestSelectGuardAdmitsOnlyPlainSelects`, `TestProdMySQLRefusesBeforeSending`, `TestQdrantRouteGuard`, `TestMinioRouteGuard`, `TestGuardedTransportLedgersAndRefuses`, `TestGuardedTransportReadsAnObjectKeyWithAQuestionMark`, `TestCheckLedgerFileAdmitsOnlyProductionReads`, `TestExportStoreReadsThroughTheGuard` |
| Paced scrolls (F11) | Pages of 256 points (text, visual graph, doc meta) and 64 (vision), with `LABDATA_PAUSE` between pages (default 250 ms). No payload index or other write. | `TestSelectionStoresCopyTheVisualGraphOnlyWhereEnabled` (page sizes) |
| Selection (§1, F1) | text: `kb_id` + `doc_id ∈ parsed`; visual graph (TCM only): `kb_id` + `source_id ∈ parsed` + `visual_graph_kwd` not empty; vision: `doc_id ∈ parsed`; doc meta: `kb_id` + payload `id ∈ parsed`. Parsed means `run = '3'`; all 92 have `progress = 1` (probe). | `TestSelectionFilters`, `TestSelectionStoresCopyTheVisualGraphOnlyWhereEnabled`, `TestExportStoreReadsThroughTheGuard` (the fake evaluates the filters) |
| G2 consistency | Before and after: each document's `run, progress, chunk_num, update_time`, each dataset's `update_time`, every store count; active tasks (`0 ≤ progress < 1`, updated in the last hour). Abort on any difference. Both snapshots go in the manifest. | `TestCompareSnapshots` |
| Binary files + manifest sha256 | `batch-NNNNN.bin` per scroll page (`LABDATA1`, length-prefixed id, canonical payload, vectors in the G4 encoding); `manifest.json` lists every file's sha256, ledger counts, digests, column maps; `LAB_IMPORT_CONFIRM` = sha256 of `manifest.json`. | `TestBatchFileRoundTrip`, `TestLoadExportRefusesWithoutProof` |
| Objects (§1, G1, F5, F6) | `img_id`/`display_img_id` of every text and vision point (bucket must be the dataset), source at `(document.kb_id, document.location)` asserted equal to `file.location` with `source_type = knowledgebase`, thumbnail when not inline. Any missing object aborts with the list. Production layout: single bucket `ragflow`, no prefix (`/data/ragflow/<kb_id>/<key>`, measured). | `TestImageRefs`, `TestPhysicalObjectMapping` |
| G4 digest | Per point, every field length-prefixed (uint64 LE): id text, canonical payload (sorted keys, numbers as original text, strings as Go JSON), then per vector name in order: name, kind byte, dense float32 LE / multivector row count + per-row width + rows / sparse count + uint32 indices + float32 values in stored order. Collection digest: sha256 over id-ordered (id, sha256(point)). The same `Digester` hashes the export files and the lab read-back. | `TestDigestCoversEveryByte` (incl. sparse permutation/truncation, multivector row split/order), `TestImportVerifyCatchesACorruptedPoint` |
| Positive lab proof (§2, F2, G9) | `LabTargets` file: four containers with container, hostname, network `ragflow-go-lab_qdrant-go-private`, IP, alias; `production` IPs; `host_addrs`; `database`. `Verify` refuses loopback, unspecified, link-local, multicast, any host or importer address, any production IP, another network, shared IPs, missing lists. The dialers resolve the alias, require exactly the inspected IP, dial that IP and check the peer. MySQL must answer `SELECT DATABASE(), @@hostname` = `ragflow_go` + the container hostname; TCP proofs on MinIO :9000 and the API :9380. | `TestLabTargetsVerifyAcceptsTheLab`, `TestLabTargetsVerifyRefusesAliases` (loopback, ::1, 0.0.0.0, host LAN, lab gateway, docker0, production qdrant/mysql/minio, the importer's own address, …), `TestLoadLabTargets`, `TestPeerDialRefusesAnotherPeer` |
| Absence (§2 step 2) | Every planned SQL row, every collection, any object under each dataset bucket. Checked before the journal opens, so a refused import leaves nothing. | `TestImportRefusesPresentTargets` (object, collection, SQL row) |
| G3 journal: import / resume / rollback | `import_journal.jsonl` in the state dir: begin (synced) before and done after every object group, collection, batch file and SQL phase. resume skips done steps after checking them (object stat, collection exists, rows present, full digest) and completes begun ones. rollback deletes exactly what was begun (SQL rows, collections, objects), newest first. All modes run after the same lab proof. Phase 2 (COMPLETED records + inventory) is written last, after verification. | `TestImportWritesTheLabAndRollsBack`, `TestImportResumesAfterAFailedWrite`, `TestImportResumeRefusesWhatItDidNotWrite`, `TestJournalRequiresTheManifest` |
| Verification (§5) | Counts per store; full read-back digest per collection = export files = manifest; collection params and payload schema = production's; every object's sha256; every phase-1 row. | `TestImportVerifyCatchesACorruptedPoint`, `TestImportWritesTheLabAndRollsBack` |
| Column maps (F3, G5, G6, F7, F8) | §3 below. Strict: a production column neither mapped nor dropped fails the map. | `TestMapDocument`, `TestMapKnowledgebase`, `TestMapIdentityAndModels`, `TestVisionSettingsFor`, `TestFinishedParseMirrorsTheRunner`, `TestImporterRefusesABadExport`, `TestOrderFolders` |
| F9 confirm variable | `TestManualImportLab` skips unless `LAB_IMPORT_CONFIRM` is set; `newImporter` refuses unless it equals the manifest sha256. The export runner needs `LABDATA_EXPORT_RUN=1`. | `TestLoadExportRefusesWithoutProof` |

## 3. Column maps as implemented

Production and lab column lists were compared through `information_schema` (both read-only). The fixtures carry
every production column.

| Table | Map |
|---|---|
| knowledgebase | lab columns copied; `parser_id` canonical (`naive`→`general`); `parser_config` built with `CreateDataset`'s own steps (`service.LoadPipelineDSL`, `BuildParserConfig` over a request holding only production's `parent_child`, `ApplyParentChildChunkerConfig`, `service.ApplyComponentScopedParserConfig` with the tenant chat model); `doc_num/chunk_num/token_num` from the copy; all `*_task_id`/`*_task_finish_at` NULL; `visual_graph_task_id`, `structure_task_id`, `structure_task_finish_at` dropped; a `pipeline_id` refuses. |
| document | lab columns copied; `parser_id` canonical (forkrun maps back with `LegacyParserID`); `parser_config` = production's per-document config (NOT NULL in the lab); `progress` asserted 1, `run` asserted `'3'`; `chunk_num` = copied text points; `token_num` production; `run`, `meta_fields`, `artifact_enrichment_version` dropped. |
| file, file2document | verbatim; 5 folders (`/` self-parented and the tenant's, `.knowledgebase`, three dataset folders), inserted parents first. |
| tenant | id and name from production; model defaults from `LAB_DEFAULT_*` (the lab register path writes `user_default_llm`, which the lab config lacks; the lab's existing tenant carries `lab-chat-stub@chat-stub@OpenAI-API-Compatible`); `tenant_*_id` NULL; lab `parser_ids` literal; credit 512; status 1; production-only vision columns dropped. |
| user | export selects only `id, nickname`, timestamps; email `tcm-copy@lab.invalid`; `password`/`access_token` NULL; lab register defaults. An exported `password`/`access_token` column refuses. |
| user_tenant | verbatim owner row. |
| tenant_model_provider | verbatim (HuggingFace row of the tenant). |
| tenant_model_instance | `default` only (id `290fe40f…`); `api_key` never exported, written empty; `extra` kept with `base_url` → `http://model-egress:18080`; no other endpoint allowed. |
| tenant_model | rows the refs use (`tenant_embd_id` = `2c388462…` `jinaai/jina-embeddings-v4`, and the vision model by name), all on the default instance; `extra` must name no endpoint. |
| system_settings | `qdrant.text_lexical_migration.ragflow_<tenant>` verbatim. |
| fork_dataset_profile | `fork-python-v1`; `parser_config` = production's flat dataset config; `vision_settings` via `ForkProfileDAO.SetVisionSettings` from the four `visioncanonical` keys, checked against the vision collection (quantization none ⇔ no `quantization_config`; sparse mode ⇔ `sparse` vector). |
| fork_document_config | `doc_id`, `kb_id`, production `document.parser_config` (G6). |
| fork_object_inventory | one row per `img_id`/`display_img_id` object (owner = the point's `doc_id`), `task_id` = `import_<manifest sha256[:25]>`; sources and thumbnails copied but not inventoried (G1). |
| ingestion_task (G5) | per document, id fixed per export: `COMPLETED`, `user_id` = tenant, `dataset_id`, `component_total` 2, `schema` NULL, `pipeline_log_id` → the log row. No `task` ledger rows (the ingest endpoint skips COMPLETED documents unless delete is set; recorded). |
| pipeline_operation_log | `run_count` 1, `operation_status` 3, `task_type` Parse, `dsl` {}, `pipeline_id` NULL, `pipeline_title` = `parser_id`, `source_from` = `source_type` before `/`, `avatar` = thumbnail, `progress` 1, `process_begin_at`/`process_duration` from the document. The fields match the lab's 12 finished fork runs (probe: `pipeline_id` NULL, title = parser id, `dsl` {}, Parse, 3, `progress_msg` NULL; their `avatar` is NULL because those documents have no thumbnail, and `buildOpenLogInput` takes it from `doc.Thumbnail`). |
| ingestion_task_log | queued, running (type 1), two lifecycle rows phase 1 (`import points`, `import objects`, matching `component_total` 2), terminal `Task completed.` (type 2), as `insertEvent` writes them. |

## 4. Commands for the main session

Every command below is to be run by the main session. Nothing was run here.

### 4.1 Common: builder mounts

These arrays copy the mount and environment lines of the scratchpad's `builder-test.sh` unchanged. Each run
replaces that script's `--network none` and drops its `--device-read-bps`/`--device-write-bps` throttles; the
import needs them dropped (see §4.4). Both runs use `build.sh --test-manual` (tags `manual static`; `cgo` is
implicit). Pass `-timeout 0`, because `go test` otherwise kills the export after 10 minutes.

```bash
B=/mnt/backup/ragflow-go-lab/build
MOUNTS=(
  --mount type=bind,src=/home/jo/rf/ragflow_go,dst=/src,readonly
  --mount type=bind,src=$B/go-mod,dst=/build/go-mod
  --mount type=bind,src=$B/go-cache,dst=/build/go-cache
  --mount type=bind,src=$B/script-cache,dst=/src/.cache
  --mount type=bind,src=$B/cpp,dst=/src/internal/binding/cpp/cmake-build-release
  --mount type=bind,src=$B/bin,dst=/src/bin
  --mount type=bind,src=$B/deps/cl100k_base.tiktoken,dst=/src/ragflow_deps/cl100k_base.tiktoken,readonly
  --mount type=bind,src=$B/native,dst=/home/alice/ragflow-native-libs
  --mount type=bind,src=$B/tmp,dst=/build/tmp
)
BUILD_ENV=(
  -e GOMODCACHE=/build/go-mod -e GOCACHE=/build/go-cache -e TMPDIR=/build/tmp
  -e 'GOFLAGS=-p=8 -buildvcs=false' -e GOMAXPROCS=8 -e GOPROXY=off -e GOTOOLCHAIN=local
  -e MODEL_DIR=/opt/ragflow-deepdoc-models -e DEEPDOC_MODEL_DIR=/opt/ragflow-deepdoc-models
)
```

### 4.2 Export (production, read-only)

```bash
X=/mnt/backup/ragflow-go-lab/exports/2026-10-09-prod3b     # must be empty
P=/mnt/backup/ragflow-go-lab/exports/prod-secrets           # 0700, uid 1000
( umask 077; mkdir -p "$X" "$P"
  docker exec rf-mysql-1 printenv MYSQL_ROOT_PASSWORD > "$P/mysql-password"
  docker exec rf-minio-1 printenv MINIO_ROOT_USER     > "$P/minio-user"
  docker exec rf-minio-1 printenv MINIO_ROOT_PASSWORD > "$P/minio-password" )
QIMG=$(docker inspect qdrant --format '{{.Image}}')
docker run --rm --network host --read-only --user 1000:1000 --cap-drop ALL --security-opt no-new-privileges \
  --cpus 8 --cpuset-cpus 0-7 --memory 12g --memory-swap 12g --pids-limit 256 \
  "${MOUNTS[@]}" \
  --mount type=bind,src=$X,dst=/export \
  --mount type=bind,src=$P,dst=/run/prod-secrets,readonly \
  "${BUILD_ENV[@]}" \
  -e LABDATA_EXPORT_RUN=1 -e LABDATA_EXPORT_DIR=/export \
  -e LABDATA_PROD_MYSQL_PASSWORD_FILE=/run/prod-secrets/mysql-password \
  -e LABDATA_PROD_MINIO_USER_FILE=/run/prod-secrets/minio-user \
  -e LABDATA_PROD_MINIO_PASSWORD_FILE=/run/prod-secrets/minio-password \
  -e LABDATA_PROD_QDRANT_IMAGE="$QIMG" \
  -w /src ragflow-go-lab-builder:local /bin/bash -c \
  'bash build.sh --test-manual -run "^TestManualExportProduction$" -v -timeout 0 ./internal/forkquery/labdata/' \
  2>&1 | tee "$X.log"
sha256sum "$X/manifest.json"     # = LAB_IMPORT_CONFIRM (also printed by the test)
```

- The `printenv` lines write each secret straight to a file; nothing is echoed. Both images have
  `/usr/bin/printenv`. The env names were verified (names
  only): `MYSQL_ROOT_PASSWORD` in `rf-mysql-1`; `MINIO_ROOT_USER`/`MINIO_ROOT_PASSWORD` in `rf-minio-1`.
  `root@'%'` exists on production MySQL 8.4.5, so the published `127.0.0.1:3306` accepts root (probe).
- Defaults: tenant `18ae692a…`, datasets `Psychology,TCM,music`, visual graph `TCM`, `127.0.0.1:3306`,
  `rag_flow`, `http://localhost:6333`, `127.0.0.1:9000`, bucket `ragflow`, no prefix, pause 250 ms, 4 object
  workers (`LABDATA_OBJECT_WORKERS`, 1 to 8; see the speed-up section at the end) (all overridable: `LABDATA_*` in
  `export_manual_test.go`).
- Keep the log outside `$X`: the export refuses a non-empty directory.
- Delete `$P` after the export.
- Expected load: the text and visual-graph filters scan the unindexed collection, at 2-4 s per request (F11).
  That is about 160 pages for TCM text and about 1,350 for the TCM visual graph, so on the order of an hour or
  more. Vision is about 15 GB.

### 4.3 Lab backup (step 2) and the targets file

```bash
docker exec ragflow-go-stack-mysql-go-1 sh -c 'mysqldump -uroot -p"$(cat /run/secrets/mysql-root-password)" --single-transaction ragflow_go' \
  > /mnt/backup/ragflow-go-lab/db-backups/ragflow_go-pre-labdata-$(date +%Y%m%dT%H%M).sql
S=/mnt/backup/ragflow-go-lab/exports/2026-10-09-prod3.state   # writable state dir, uid 1000
mkdir -p "$S"
N=ragflow-go-lab_qdrant-go-private
lab() { printf '{"container":"%s","hostname":"%s","network":"%s","ip":"%s","alias":"%s"}' "$1" \
  "$(docker inspect "$1" --format '{{.Config.Hostname}}')" "$N" \
  "$(docker inspect "$1" --format "{{(index .NetworkSettings.Networks \"$N\").IPAddress}}")" "$2"; }
prod() { docker inspect "$1" --format '{{(index .NetworkSettings.Networks "rf_ragflow-network").IPAddress}}'; }
HOSTS=$(ip -4 -o addr | awk '{split($4,a,"/"); printf "%s\"%s\"", (n++?",":""), a[1]}')
cat > "$S/lab_targets.json" <<EOF
{"mysql": $(lab ragflow-go-stack-mysql-go-1 mysql-go),
 "qdrant": $(lab qdrant-go qdrant-go),
 "minio": $(lab ragflow-go-stack-minio-go-1 minio-go),
 "api": $(lab ragflow-go-app-api-1 ragflow-api),
 "production": ["$(prod qdrant)", "$(prod rf-mysql-1)", "$(prod rf-minio-1)", "$(prod ragflow_test)", "$(prod rf-redis-1)"],
 "host_addrs": [$HOSTS],
 "database": "ragflow_go"}
EOF
```

Measured today: MySQL `172.20.0.3` / hostname `2b54f3d780c3` / alias `mysql-go`; Qdrant `172.20.0.2`
`qdrant-go`; MinIO `172.20.0.6` `minio-go` (bucket `ragflow-go` present, prefix empty); API `172.20.0.7`
`ragflow-api`. Production: qdrant `172.18.0.11`, mysql `.4`, minio `.6`, ragflow_test `.14`, redis `.17`.
The lab API must be running, because the proof dials `ragflow-api:9380`.

### 4.4 Import, resume, rollback

```bash
X=/mnt/backup/ragflow-go-lab/exports/2026-10-09-prod3; S=$X.state; I=/home/jo/rf/config_go/secrets/infra
MODE=import      # then resume or rollback as needed
docker run --rm --network ragflow-go-lab_qdrant-go-private --read-only --user 1000:1000 --cap-drop ALL \
  --security-opt no-new-privileges --cpus 8 --cpuset-cpus 0-7 --memory 12g --memory-swap 12g --pids-limit 256 \
  "${MOUNTS[@]}" \
  --mount type=bind,src=$X,dst=/export,readonly \
  --mount type=bind,src=$S,dst=/state \
  --mount type=bind,src=$I/mysql-password,dst=/run/lab-secrets/mysql-password,readonly \
  --mount type=bind,src=$I/minio-user,dst=/run/lab-secrets/minio-user,readonly \
  --mount type=bind,src=$I/minio-password,dst=/run/lab-secrets/minio-password,readonly \
  "${BUILD_ENV[@]}" \
  -e LAB_IMPORT_CONFIRM=<manifest sha256> -e LAB_IMPORT_MODE=$MODE \
  -e LABDATA_EXPORT_DIR=/export -e LAB_IMPORT_STATE_DIR=/state -e LAB_TARGETS_FILE=/state/lab_targets.json \
  -e LAB_MYSQL_USER=golab -e LAB_MYSQL_PASSWORD_FILE=/run/lab-secrets/mysql-password \
  -e LAB_MINIO_USER_FILE=/run/lab-secrets/minio-user -e LAB_MINIO_PASSWORD_FILE=/run/lab-secrets/minio-password \
  -e LAB_MINIO_BUCKET=ragflow-go -e LAB_QDRANT_IMAGE="$(docker inspect qdrant-go --format '{{.Image}}')" \
  -e LAB_DEFAULT_LLM=lab-chat-stub@chat-stub@OpenAI-API-Compatible \
  -w /src ragflow-go-lab-builder:local /bin/bash -c \
  'bash build.sh --test-manual -run "^TestManualImportLab$" -v -timeout 0 ./internal/forkquery/labdata/' \
  2>&1 | tee -a "$S/import.log"
```

- `golab` holds `ALL PRIVILEGES ON ragflow_go.*` (`SHOW GRANTS`, read-only probe). The secret files are mode
  600 and owned by uid 1000, the container's user.
- `import`: proves the lab, asserts every target absent, then writes in this order: objects, collections,
  points, phase-1 SQL, verify, phase-2 SQL.
- `resume` continues the journal in `$S`.
- `rollback` deletes what the journal began, behind the same proof. It refuses, before any delete, while the lab
  holds work of its own on the imported tenant (a task or run log of an imported document that is not the
  import's, a document in an imported dataset or a dataset of the tenant that the import did not create). A later
  `import` keeps the rolled-back journal under a new name.
- One importer per state directory: `openJournal` holds an exclusive `flock` on `$S/import.lock`, and a second
  run on the same `$S` refuses.
- Drop `--device-write-bps` from the import run. The journal syncs once per object group and per batch file
  (about 5,000 syncs), and on the throttled disk a sync took about 1 s in the unit tests.
- Results: `$S/import_report.json` (digests, notes) and `$S/import_journal.jsonl`.

### 4.5 Identity steps (deferred to the main session)

The importer leaves `user.password` and `access_token` NULL. These steps were not implemented:

1. Set the password with admin `PUT /api/v1/admin/users/tcm-copy@lab.invalid/password` and body
   `{"new_password": <RSA-encrypted with conf/public.pem>}`. The admin server listens on :9381 in the API's
   network namespace.
2. Log in as the user.
3. Create an API token.

`ragflow-cli` (`internal/cli`) is the likely client because it encrypts the password. Run all three from a
container on the lab network.

## 5. Test results (pinned builder)

```
bash …/builder-test.sh ./internal/forkquery/labdata/ -count=1 -v
  38 top-level tests --- PASS (41 RUN incl. subtests)
  ok  	ragflow/internal/forkquery/labdata	0.310s
bash …/builder-test.sh -tags manual -run XXX_none ./internal/forkquery/labdata/ -count=1
  ok  	ragflow/internal/forkquery/labdata	0.021s [no tests to run]
go vet -tags 'cgo static manual' ./internal/forkquery/labdata/   (builder image, scratchpad builder-vet.sh)
  exit 0, no output
gofmt -l internal/forkquery/labdata/   (empty)
```

`-tags manual` on `build.sh --test` overrides its `-tags cgo,static`, so the second line compiled with
`manual` only. `go vet` with `cgo static manual` covers the full tag set.

## 6. Mutation checks (break → test fails → restore)

Each mutation was applied alone and run with `-run` through the builder. Each was restored before the next. A
final grep found no mutation markers, and the full suite passed afterwards.

| # | Guard | Mutation | Failing test(s) |
|---|---|---|---|
| 1 | SELECT guard: statement must start with SELECT | prefix check disabled | `TestSelectGuardAdmitsOnlyPlainSelects` (DELETE, UPDATE, SET, WITH… admitted); `TestProdMySQLRefusesBeforeSending` (panic: reached the connection) |
| 2 | SELECT guard: no INTO/OUTFILE/DUMPFILE | word check disabled | `TestSelectGuardAdmitsOnlyPlainSelects` (3 INTO forms admitted) |
| 3 | Ledger check (`AdmitProduction`) | returns nil | `TestCheckLedgerFileAdmitsOnlyProductionReads` (7 entries), `TestGuardedTransportLedgersAndRefuses`, `TestProdMySQLRefusesBeforeSending`, `TestLoadExportRefusesWithoutProof` (ledger with a PUT accepted) |
| 4 | Transport guard sends nothing refused | refused requests forwarded | `TestGuardedTransportLedgersAndRefuses` (PUT sent), `TestGuardedTransportReadsAnObjectKeyWithAQuestionMark` (`?location=` sent) |
| 5 | Lab proof: host addresses | host-address refusal disabled | `TestLabTargetsVerifyRefusesAliases` (host LAN, lab gateway, docker0, importer's own address) |
| 6 | Lab proof: production addresses | production refusal disabled | `TestLabTargetsVerifyRefusesAliases` (production qdrant, mysql, minio) |
| 7 | Lab proof: peer-checked dialer | resolution and peer checks removed, dial by alias | `TestPeerDialRefusesAnotherPeer` |
| 8 | Absence check | SQL, collection and object findings ignored | `TestImportRefusesPresentTargets` (3 subtests), `TestImportWritesTheLabAndRollsBack`, `TestImportResumesAfterAFailedWrite` |
| 9 | `LAB_IMPORT_CONFIRM` = manifest sha256 | comparison removed | `TestLoadExportRefusesWithoutProof` |
| 10 | Read-back digest | only counts compared | `TestImportVerifyCatchesACorruptedPoint` (permuted sparse indices passed) |
| 11 | Rollback deletes journaled rows | SQL rollback skipped | `TestImportWritesTheLabAndRollsBack` (22 rows left), `TestImportResumesAfterAFailedWrite` |

Not covered by a unit test:

- `connect()` as a whole: the `labpeer` dialer registered with the MySQL driver, `ProveMySQL` (needs a MySQL
  server), DNS of the aliases, and the TCP proofs. Each runs before any write, in every mode.
- The `TestManualImportLab` skip when `LAB_IMPORT_CONFIRM` is empty (manual tag).

## 7. Open questions and findings

1. **G8 claim is not what the code does.** v2.1 G8 says "a re-parse of a `visual_graph_enabled` dataset's
   document is refused before any purge". The code disagrees:
   - The UI re-parse with delete runs `clearDocumentParseResults` → `forkGuard.Purge`
     (`internal/service/document/document_parse.go:92, 151-156`). That purge removes the document's points and
     inventoried images first.
   - Only afterwards does the sidecar plan refuse `visual_graph` (`vision_sidecar/canonical_plan.py:394-395`;
     `forkrun/runner.go:241-246`).
   - A re-parse with delete of a copied TCM document therefore leaves the document with no points and its
     graph rows stale.
   - The runner's own purge keys on `task` ledger rows, which the copy does not have, so the runner itself does
     not purge first.
   - The importer's report states this. Rollback does not recover it: since fix round 2 rollback refuses while
     the re-parse's task and run log exist (see "Fix round 2"). Recovery is the step-2 lab backup, or by hand:
     stop the run, delete its task, events and run log, roll back, remove the objects the re-parse wrote, and
     re-import. Do not re-parse copied TCM documents. The plan-before-purge defect stands: a pre-purge refusal
     would be a lab code change outside this package.
   - Update 2026-10-09 (plan-before-purge, rebase invariant L32, commits `5575cda07`/`f966790c0`): a re-parse with
     delete of a fork-profile document is now admitted before any purge, and a `visual_graph` refusal changes
     nothing (`TestForkReparseRefusalLeavesTheDocumentUntouched`); without a `fork_sidecar.admit` block every such
     re-parse is refused by name. This holds once the lab API runs a binary built from those commits; the step-2
     backup is then no longer the only recovery. It stays the recovery for a re-parse made by an older binary.
2. **Cosine re-normalization risk for the digest.** Every dense vector and multivector is Cosine. Qdrant
   normalizes on upsert unless the squared length is within its tolerance of 1. If any stored production vector
   falls outside that tolerance, the lab stores slightly different float32 values. The full read-back digest
   would then fail. The failure is loud, before phase 2, and rollback is available. This could not be checked
   without writing to the lab.
3. **Identity steps** (§4.5) are not implemented in Go: `ChangePassword` needs an RSA-encrypted password and
   admin credentials. Decide whether the main session runs them with `ragflow-cli`, or whether a follow-up adds
   them to the importer.
4. **Tenant chat model.** With `LAB_DEFAULT_LLM=lab-chat-stub@…`, the copied tenant names the lab chat model.
   No provider or instance row for it is copied, so chat (Q2), and a re-parse that needs the LLM, will not
   resolve it until such rows exist. Q1 retrieval does not use it. The alternative is empty defaults, which is
   what the register path writes, since the lab config has no `user_default_llm`.
5. **`knowledgebase.parser_config` for TCM** carries production's `parent_child` (`use_parent_child: true`), so
   the chunker gets `children_delimiters`. This affects only the upstream Go pipeline, which fork-profile
   datasets do not run. Confirm that is the intended "create path" shape.
6. **Lab collection list for step 2.** The plan's "record the lab collection list" is not done by the importer:
   `qdrant-go` is unpublished and the importer only checks the target collections are absent. The main session
   records the list from a container on the lab network, if wanted.
7. **Import run-time behaviour to expect.**
   - `assertAbsent`, the phase-1 check in `verify` and the resume presence checks issue one `COUNT` per
     planned row. With TCM's image inventory that is tens of thousands of small queries, a few minutes of log
     silence that is not a hang.
   - The phase-2 journal `begin` line lists every inventory row. Since the first fix round `readJournal` reads
     the whole file without a line bound, so memory scales with the journal (tens of MB for about 1e5 inventory
     rows); the earlier 64 MB line limit no longer exists.
8. **Re-export drift.** G2 aborts on any change during the export. If production is in use, the export may
   need a quiet window. Round 2 measured the four TCM documents reset on 2026-10-08, and they are excluded by
   `run = '3'`.

## Fix round (review_labdata.md)

All seven findings of `review_labdata.md` were re-checked against the code first; each held at the cited lines.
Only `internal/forkquery/labdata/` changed. Nothing was exported or imported, and no production or lab service was
contacted; only unit tests ran, in the pinned builder (`--network none`).

### Changes per finding

1. **High: guard word split** (`guard.go:35-38`, `:47-54`). `SelectGuard` now refuses `INTO`, `OUTFILE` and
   `DUMPFILE` as case-insensitive substrings anywhere in the statement, not as space-separated words. This also
   closes `'x'INTO`, ``INTO`x` `` and `\v`/`\f` separators. Before choosing substrings, every statement the package
   sends was checked: the 16 statement templates (15 in `export.go`, `sessionCheck` in `prodmysql.go`), their table and column names, and
   their interpolated values. Those values are 32-hex ids, the dataset names `Psychology`, `TCM` and `music`,
   the `vision_retrieval_id` model name and `qdrant.text_lexical_migration.ragflow_<hex>`. None contains a
   refused fragment. If a future literal does contain one, such as a dataset named "Sleep", the export is refused
   rather than run. The ledger re-check (`ledger.go:108`) calls the same function, so it is fixed too. Pins:
   six quote-, backtick-, `\v`-, `\f`-, lower-case- and newline-joined forms in
   `TestSelectGuardAdmitsOnlyPlainSelects`, and four forms in `TestCheckLedgerFileAdmitsOnlyProductionReads`.
2. **Medium: cached rows vs the before snapshot** (`export.go:179-181`, `:317-355`; `importer.go:429-431`). The new
   `checkCachedRows` compares each `document` row's `run`, `progress`, `chunk_num` and `update_time`, and each
   `knowledgebase` row's `update_time`, with `snapshot_before`. It also flags a duplicate row, a snapshot entry
   with no row and a row with no snapshot entry. `Exporter.run` calls it right after the before snapshot and fails
   the export on any difference. `loadExport` calls it on `sql/document.json` and `sql/knowledgebase.json`, so an
   export made before this fix is checked at import and needs no re-export when its rows agree. The test fixture
   export (`fakes_test.go` `buildExport`) now carries a consistent `snapshot_before`. Pins: `TestCheckCachedRows`
   (eight stale or missing cases) and the "stale document rows" case in `TestLoadExportRefusesWithoutProof`. The
   `Exporter.run` call site has no unit pin, because `ProdMySQL` has no fake; it was checked by reading the code.
3. **Medium: torn final journal line** (`importer.go:151-182` `readJournal`, `:118-128` `openJournal`,
   `:353-358` log). `readJournal` reads the whole file. It parses every newline-terminated line, and any malformed
   one still fails. It ignores a final line without a newline, whether or not that line parses, and returns the
   length of the complete lines. The doc comment records why dropping that line is safe: a `begin` is synced
   before its write starts, and a `done` only repeats a step. For resume and rollback, `openJournal` truncates
   the file to the complete lines before it opens the file for append, and the importer logs how many bytes it
   cut. A terminated final line that does not parse is not the signature of a torn append, and it still fails.
   One side effect: `readJournal` no longer uses a 64 MB `bufio.Scanner`, so the line bound in §7.7 is gone.
   Memory now scales with the journal size. Pin: `TestImportRecoversFromATornJournalLine`. It covers resume
   over a half-cut `batch begin` (completes, journal re-reads clean, all rows present), rollback over the same tear
   (lab empty, journal ends in `rollback done`), and a malformed middle line and a malformed terminated final
   line (resume and rollback both refuse). Edge case not changed: if the journal holds no complete line (a
   header write torn, or an empty file), every mode, including `import`, refuses with "does not belong to this
   export". The empty-file case behaved this way before. Nothing was written after the header, so the recovery
   is to delete the journal file by hand.
4. **Low: locking reads and side-effect functions** (`guard.go:40-43`, `:53-54`). The locking-read check runs on
   whitespace-collapsed text (`strings.Fields`, which includes `\v`, `\f`, CR and LF). `GET_LOCK`, `RELEASE_LOCK`,
   `RELEASE_ALL_LOCKS`, `IS_FREE_LOCK`, `IS_USED_LOCK`, `SLEEP`, `BENCHMARK` and `LOAD_FILE` are refused as
   substrings. Pins: five spacing forms and ten function forms in `TestSelectGuardAdmitsOnlyPlainSelects`; two in
   `TestCheckLedgerFileAdmitsOnlyProductionReads`.
5. **Low: `SET NAMES` from the charset param** (`prodmysql.go:37`, `:57-73`, `:75-91`; comment `guard.go:11-13`).
   The param was removed, not ledgered. The go-sql-driver v1.7.0 source in the builder's module cache shows that
   the driver then sends no statement of its own:
   - `NewConfig` sets `Collation: utf8mb4_general_ci` (`dsn.go:71`, `collations.go:11`). The collation travels as
     id 45 in the handshake response (`packets.go:343`, `collations.go:68`).
   - With empty `Params`, `handleParams` (`connection.go:49-89`) runs no `SET`. A `charset` param would send
     `SET NAMES` (`:58`).
   - `NewConfig` sets `MaxAllowedPacket` to 4 MiB (`dsn.go:72`, `const.go:13`), so `Connect` skips
     `getSystemVar("max_allowed_packet")` (`connector.go:121-129`).
   - `normalize` (`dsn.go`) and `ResetSession` (`connection.go`) send nothing.
   - `COM_QUIT` on close is a protocol command, not a statement.

   The config is built in `prodMySQLConfig`. The existing read-only check is now `sessionCheck`, one ledgered
   `SELECT` that also reads `character_set_client/connection/results`, and the connection is refused unless all
   three are `utf8mb4`. The charset is therefore verified on the session, not assumed. The claims "only non-SELECT
   statement" (`guard.go`) and "only these appear" (G9) hold as written. G9's text sits in the plan files, which
   this round did not edit. Pin: `TestProdMySQLConfigSendsNoStatement` (no params, handshake collation, packet
   size set, and `sessionCheck` passes the guard).
6. **Low: resume uploads never-begun object groups unchecked** (`importer.go:849-861`). On resume, an object
   group the journal never began is first checked with `Stat` on every key, and resume refuses if any key exists
   ("exists and this import did not write it"). This mirrors `writeCollection`. The first import keeps its
   stronger `assertAbsent` check, which requires every dataset bucket to be empty, so it adds no per-object
   `Stat`. Pin: `TestImportResumeChecksObjectGroupsItNeverBegan`. A foreign `img1` is refused and left
   unchanged. With the key absent, resume uploads all four objects.
7. **Low: rollback by `document_id`** (`importer.go:662-682`, `:746`). The phase-2 rows are now journaled,
   verified and rolled back by their own ids: `ingestion_task` by `id = runID("ingestion_task", doc)`,
   `pipeline_operation_log` by `id = runID("pipeline_operation_log", doc)`, and `ingestion_task_log` by the
   import's own `task_id`, as before. The new `Importer.absent` keeps the `document_id` rows of `ingestion_task`
   and `pipeline_operation_log` for `assertAbsent` only, so any task or run log of a document still blocks an
   import. Those rows are not journaled, verified or deleted. Pin: `TestImportRollbackLeavesANewerRunAlone`.
   After import, a simulated re-parse deletes the imported task and creates a RUNNING task, a run-2 log and an
   event. Rollback then leaves those three rows and removes the import's log and events. A re-import is refused
   on `ingestion_task[document_id=…]`.

   Open point: rollback still removes the document and dataset rows under such a newer task, leaving it
   orphaned. The review's alternative, refusing rollback while a non-import task exists, was not added. It is a
   policy choice for the main session.

### Mutation checks (break → pin fails → restore)

Mutations were applied in three combined runs (logs `labfix-mut{1,2,3}.log` in the session scratchpad). Each
target test is affected by exactly one mutation of its run. All mutations were removed afterwards (`grep MUTATION`
returns nothing) before the final green runs.

| # | Mutation | Failing pin(s) |
|---|---|---|
| M1 | Guard reverted to the old word split | `TestSelectGuardAdmitsOnlyPlainSelects` (`'x'INTO OUTFILE'…'`, ``INTO`x` ``, `\v`, `\f`, lower-case, `1=SLEEP(60)`); `TestCheckLedgerFileAdmitsOnlyProductionReads` (4 ledger forms) |
| M4a | Locking check on raw `upper` instead of collapsed | `TestSelectGuardAdmitsOnlyPlainSelects` (5 spacing forms); `TestCheckLedgerFileAdmitsOnlyProductionReads` (`FOR\nUPDATE`) |
| M4b | `refusedFragments` cut to INTO/OUTFILE/DUMPFILE | `TestSelectGuardAdmitsOnlyPlainSelects` (10 function forms); `TestCheckLedgerFileAdmitsOnlyProductionReads` (`GET_LOCK`, `SLEEP`) |
| M5 | `cfg.Params = {"charset": "utf8mb4"}` restored | `TestProdMySQLConfigSendsNoStatement` |
| M2a | `checkCachedRows` returns nil | `TestCheckCachedRows` (all 8 cases); `TestLoadExportRefusesWithoutProof` |
| M2b | `loadExport` ignores the check | `TestLoadExportRefusesWithoutProof` ("stale document rows was accepted") |
| M3a | Reader parses the unterminated final line (old behaviour) | `TestImportRecoversFromATornJournalLine` (torn journal unreadable) |
| M3b | `openJournal` does not truncate | `TestImportRecoversFromATornJournalLine` (journal unreadable after resume: the next entry is appended to the fragment) |
| M3c | Reader skips malformed lines | `TestImportRecoversFromATornJournalLine` (middle and terminated-final malformed lines accepted by resume and rollback) |
| M6 | Resume check disabled | `TestImportResumeChecksObjectGroupsItNeverBegan` (foreign object overwritten) |
| M7a | Phase-2 `Where` back to `document_id` | `TestImportRollbackLeavesANewerRunAlone` ("rollback deleted the newer task") |
| M7b | `assertAbsent` without `absent` rows | `TestImportRollbackLeavesANewerRunAlone`. Without them, the re-import gets past the absence check and writes objects, points and phase 1 before failing on the UNIQUE `document_id` |

### Final results

- `builder-test.sh ./internal/forkquery/labdata/ -count=1`: `ok  	ragflow/internal/forkquery/labdata	0.453s`
  (`labfix-final.log`).
- The same run with `-vet=all` (all vet analyzers, through `build.sh --test`): `ok  	ragflow/internal/forkquery/labdata	0.512s`
  (`labfix-final-vetall.log`).
- `gofmt -l internal/forkquery/labdata/` in the builder: no output.
- Standalone `go vet` in the builder fails before reaching the package, because it lacks the CGO include flags
  that `build.sh` sets (`office_oxide.h` not found). The `-vet=all` test run above covers the package instead.
- Unrelated and not fixed in this round: `TestCheckLedgerFileAdmitsOnlyProductionReads` used `t.TempDir()` instead
  of `fastTempDir` and took 16.6 s in one run on the builder's throttled disk. Correction (`review_labdata_fix.md`
  finding 4): `Ledger.Record` flushed with `write(2)` but did not `fsync` at the time, so "its ledger syncs every
  entry" was wrong and the cause of the 16.6 s was not measured. Fix round 2 adds the `fsync` and moves the test
  to `fastTempDir`.
- Not exercised: the runtime utf8mb4 session check has not run against a real MySQL 8.4. It fails closed, refusing
  the connection, if the handshake collation does not set all three `character_set_*` variables.

## Fix round 2 (review_labdata_fix.md)

All four findings of `review_labdata_fix.md` were re-checked against the code first; each held at the cited lines.
Only `internal/forkquery/labdata/` changed, plus this report and the Status column of the review. Nothing was
exported or imported, no `manual` test ran, and no production or lab service was contacted; only unit tests ran,
in the pinned builder (`--network none`) against a scratch copy of the committed tree with this package
replaced (the working tree carries concurrent edits by other sessions).

### Changes per finding

1. **High: deny-list guard replaced by a template allow-list** (`statements.go` new; `guard.go` `SelectGuard`;
   `prodmysql.go` `Select`; `export.go` call sites). The review's token rule (only `COUNT`/`IN`/`AND`/`OR` before
   `(`) was not used: it is a third deny-style patch over free text. Instead every statement the export sends is
   declared once, in `statements.go`, as a template with typed placeholders, and `SelectGuard` admits a
   statement only when it matches one template's shape exactly.
   - **Shapes** (15 registered; the reviewer's "15 + 1" counted the file query twice, for files and for
     folders, which share one template):
     | Template | Text (placeholders in braces) |
     |---|---|
     | `selectSessionCheck` | `SELECT @@session.transaction_read_only AS ro, @@session.character_set_client AS cs_client, @@session.character_set_connection AS cs_connection, @@session.character_set_results AS cs_results` |
     | `selectDatasetsByName` | `SELECT * FROM knowledgebase WHERE tenant_id = {id} AND name IN ({names}) ORDER BY name` |
     | `selectParsedDocuments` | `SELECT * FROM document WHERE kb_id = {id} AND run = '3' ORDER BY id` |
     | `selectDocumentStates` | `SELECT id, run, progress, chunk_num, update_time FROM document WHERE id IN {ids}` |
     | `selectDatasetStates` | `SELECT id, update_time FROM knowledgebase WHERE id IN {ids}` |
     | `selectActiveTasks` | `SELECT COUNT(*) AS n FROM task t JOIN document d ON d.id = t.doc_id WHERE d.kb_id IN {ids} AND t.progress >= 0 AND t.progress < 1 AND t.update_time > {int}` |
     | `selectFile2Documents` | `SELECT * FROM file2document WHERE document_id IN {ids} ORDER BY id` |
     | `selectFiles` | `SELECT * FROM file WHERE id IN {ids} ORDER BY id` (files and folder chain) |
     | `selectTenant` | `SELECT * FROM tenant WHERE id = {id}` |
     | `selectUser` | `SELECT id, nickname, create_time, create_date, update_time, update_date FROM user WHERE id = {id}` |
     | `selectUserTenant` | `SELECT * FROM user_tenant WHERE user_id = {id} AND tenant_id = {id} AND role = 'owner'` |
     | `selectProvider` | `SELECT * FROM tenant_model_provider WHERE tenant_id = {id} AND provider_name = 'HuggingFace'` |
     | `selectInstance` | `SELECT id, instance_name, provider_id, status, extra, create_time, create_date, update_time, update_date FROM tenant_model_instance WHERE provider_id = {id} AND instance_name = 'default'` |
     | `selectTenantModels` | `SELECT * FROM tenant_model WHERE instance_id = {id} AND (id IN {ids} OR model_name IN ({names})) ORDER BY id` |
     | `selectLexicalMigration` | `SELECT * FROM system_settings WHERE name = 'qdrant.text_lexical_migration.ragflow_{hex}'` |
   - **Value classes.** `{id}` = `'[0-9a-f]{32}'`; `{ids}` = `('hex32'(,'hex32')*)`; `{hex}` = bare
     `[0-9a-f]{32}` inside the template's own literal; `{int}` = `[0-9]{1,19}`; `{names}` = comma-separated
     `'[A-Za-z0-9 _./-]{1,128}'`. No class admits a quote, backslash, parenthesis, operator, `@`, `:`, `=`,
     backtick or non-ASCII byte, so each value is one closed literal or a number and an admitted statement holds
     no free-form text. The tenant id, dataset ids, provider and instance ids are 32-hex in production (the tenant
     `18ae692a…` and the fixture rows); the names are `Psychology`, `TCM`, `music` and the model names
     `jinaai/jina-embeddings-v4` and `vidore/colqwen2.5-v0.2`, all inside the name class. A value outside its
     class (a dataset named `Notes (2024)` or `O'Brien`, a non-hex id) fails the export closed at render time,
     before a statement exists; the attempt is ledgered as refused, so the ledger check fails too. `sqlString` and
     `sqlIDList` are deleted: rendering validates and quotes.
   - **Single source.** Each pattern is compiled from the template text (`\A` + quoted literal segments +
     class patterns + `\z`), and `newSelectTemplate` registers it. `ProdMySQL.Select(ctx, template, values...)`
     takes a template, not a string, so no call site can send other text; it renders, then runs `SelectGuard`
     on the rendered text, then ledgers and sends. `AdmitProduction` (the ledger re-check at export finish and in
     `loadExport`) calls the same `SelectGuard`, so the ledger check uses the same allow-list. `matchTemplate`
     also refuses a statement that matches two shapes.
   - **Secondary defence.** The old checks (one statement, no comment, `refusedFragments`, locking reads) still
     run after the allow-list; they were not extended.
   - Pins: `TestSelectGuardAdmitsEveryRenderedTemplate` renders every registered template with realistic values
     and requires each to be admitted and matched by exactly itself; a registered template without sample
     values fails it. `TestSelectTemplatesAreTheOnlyStatements` parses the package's non-test files and fails if
     a `newSelectTemplate` call is not a package-level declaration, if a `selectTemplate` is built any other way,
     or if the number of declarations differs from the registry. `TestSelectGuardAdmitsOnlyExportTemplates`
     refuses the reviewer's cases (`asynchronous_connection_failover_add_source(…)`,
     `innodb_set_open_files_limit(…)`, `innodb_redo_log_archive_start(…)`, `WAIT_FOR_EXECUTED_GTID_SET(…)`,
     `SOURCE_POS_WAIT(…)`, `@x:=1`, `LAST_INSERT_ID(1)`, `sys.format_bytes(…)` with and without a space before `(`, `` `sys`.`ps_thread_id` ``), a
     function spliced into each value class (`{id}`, `{ids}`, `{names}` by call and by quote break, `{int}`,
     `{hex}`), and extra text around a rendered template (trailing clause, trailing `UNION`, leading text,
     leading or trailing space, lower case, a tab, upper-case hex), plus the earlier deny-list cases.
     `TestSelectTemplateRenderRefusesValuesOutsideTheirClass` covers 18 values outside their class.
     `TestCheckLedgerFileAdmitsOnlyProductionReads` and `TestProdMySQLRefusesBeforeSending` were rewritten on
     templates. The fixture ledger in `fakes_test.go` now holds a rendered template instead of `id = 'x'`.
2. **Medium: rollback refuses when the lab changed since the import** (`importer.go` `assertNoLabWork`, called
   first in `rollback`). Before any delete, four read-only queries look for (a) `ingestion_task` rows of imported
   documents whose id is not `runID("ingestion_task", doc)`, (b) the same for `pipeline_operation_log` with
   `runID("pipeline_operation_log", doc)`, (c) `document` rows in imported datasets that are not imported
   documents, (d) `knowledgebase` rows of the imported tenant that are not imported datasets. Any row refuses
   with "rollback refused, nothing was deleted", the table and ids found (up to 10 per kind), the collections
   that would go, and the manual recovery: stop the run, delete that lab work, rerun rollback, or restore the
   step-2 backup. Nothing is journaled on a refusal. Pins: `TestImportRollbackRefusesOverANewerRun` (replaces
   `TestImportRollbackLeavesANewerRunAlone`: after a simulated re-parse, rollback refuses, names the newer task
   and run log, and changes no planned row, collection, object or journal line; after the newer run's rows are
   deleted by hand, rollback finishes and the lab is empty) and `TestImportRollbackRefusesOverLabWork`, one
   subtest per kind (a)–(d), each asserting the refusal names its row, nothing changed, and rollback succeeds
   once the row is gone. The G8 note in `import_report.json` (`writeReport`) and §7.1 now say that rollback does
   not recover a re-parse of a copied TCM document; the plan-before-purge lab defect stands.
3. **Low: exclusive journal lock** (`importer.go` `lockStateDir`, `openJournal`, `journal.close`). `openJournal`
   first takes `flock(LOCK_EX|LOCK_NB)` on `StateDir/import.lock` and holds it until `close`; every error path
   releases it. The lock is a sibling file, not the journal, because import renames a rolled-back journal and a
   lock on the old inode would not exclude a process opening the new one. A second importer refuses with
   "another importer uses this state directory" before reading or truncating the journal. Pin:
   `TestJournalLockExcludesASecondImporter` (import, resume and rollback all refuse while held, the journal is
   unchanged, resume opens after close).
4. **Low: ledger durability** (`ledger.go` `Record`). `Record` now calls `l.file.Sync()` after the flush, and the
   comment says so. Cost: one `fsync` per production request; the export makes on the order of 2 × 120k object
   requests (HEAD and GET) plus the scroll pages, so expect minutes of added run time on an unthrottled disk.
   No unit pin: an `fsync` is not observable from a test. The two ledger tests that used `t.TempDir()` now use
   `fastTempDir`. The "Final results" bullet of the first fix round is corrected above.

### Mutation checks (break → pin fails → restore)

One mutation per builder run, applied to the scratch tree copy only (script `labfix2-mut.py`, logs
`labfix2-mut-<id>.log` in the session scratchpad); the copy was re-synced from the package after each run and
`grep MUTATION` finds nothing in the package or the copy.

| # | Mutation | Failing pin(s) |
|---|---|---|
| M1a | `{id}` class widened to `.*` | `TestSelectGuardAdmitsOnlyExportTemplates` (`{id}` splice, trailing clause, `UNION`, trailing space, upper-case hex); `TestCheckLedgerFileAdmitsOnlyProductionReads` (`id = 'a'`, spliced and trailing forms) |
| M1b | `{ids}` widened to `.*` | `TestSelectGuardAdmitsOnlyExportTemplates` (`{ids}` splice) |
| M1c | `{names}` pattern widened to `.*` | `TestSelectGuardAdmitsOnlyExportTemplates` (`{names}` call and quote break) |
| M1d | `{int}` widened to `.*` | `TestSelectGuardAdmitsOnlyExportTemplates` (`LAST_INSERT_ID(1)` as the integer) |
| M1e | `{hex}` widened to `.*` | `TestSelectGuardAdmitsOnlyExportTemplates` (literal break in the setting name) |
| M1f | `\z` anchor dropped | `TestSelectGuardAdmitsOnlyExportTemplates` (trailing clause, `UNION`, space); `TestCheckLedgerFileAdmitsOnlyProductionReads` |
| M1g | `\A` anchor dropped | `TestSelectGuardAdmitsOnlyExportTemplates` (leading `SELECT @x:=1 UNION`, leading space) |
| M1h | `SelectGuard` without the allow-list (deny checks only) | `TestSelectGuardAdmitsOnlyExportTemplates` (the reviewer's functions); `TestCheckLedgerFileAdmitsOnlyProductionReads` |
| M1i | the `system_settings` template not registered | `TestSelectGuardAdmitsEveryRenderedTemplate`; `TestSelectTemplatesAreTheOnlyStatements` (15 declarations, 14 registered) |
| M1j | render's name check accepts anything | `TestSelectTemplateRenderRefusesValuesOutsideTheirClass` |
| M1k | render's hex check removed | `TestSelectTemplateRenderRefusesValuesOutsideTheirClass` |
| M1l | a `selectTemplate{…}` literal added in `export.go` | `TestSelectTemplatesAreTheOnlyStatements` |
| M1m | a `newSelectTemplate` call inside `exportTables` | `TestSelectTemplatesAreTheOnlyStatements` |
| M1n | a package-level `selectTemplate{…}` right after `newSelectTemplate` in `statements.go` | `TestSelectTemplatesAreTheOnlyStatements` (`statements.go:107:48: selectTemplate built outside newSelectTemplate`) |
| M2a | `assertNoLabWork` returns nil | `TestImportRollbackRefusesOverANewerRun`; all four `TestImportRollbackRefusesOverLabWork` subtests |
| M2b | check (a) `ingestion_task` removed | `TestImportRollbackRefusesOverANewerRun` (refusal does not name the task); `…OverLabWork/task` |
| M2c | check (b) `pipeline_operation_log` removed | `TestImportRollbackRefusesOverANewerRun`; `…OverLabWork/run_log` |
| M2d | check (c) `document` removed | `…OverLabWork/document` |
| M2e | check (d) `knowledgebase` removed | `…OverLabWork/dataset` |
| M2f | the check runs after the deletes (deferred) | `TestImportRollbackRefusesOverANewerRun`; all four `…OverLabWork` subtests |
| M3a | no `flock` | `TestJournalLockExcludesASecondImporter` |
| M3b | `close` keeps the lock | full run: `TestImportWritesTheLabAndRollsBack` (lock held), then `TestImportResumesAfterAFailedWrite` panics and ends the run; with `-run TestJournalLockExcludesASecondImporter`: that pin fails ("resume after the first importer closed: … is held") |

Finding 4 (`fsync`) has no pin.

### Final results

- `builder-test.sh` equivalent on the scratch tree (committed `b6a5cb904` + this package),
  `./internal/forkquery/labdata/ -count=1`: `ok  	ragflow/internal/forkquery/labdata	0.678s` (`labfix2-final.log`).
  With `-vet=all`: `ok  	ragflow/internal/forkquery/labdata	0.678s` (`labfix2-final-vetall.log`).
- `builder-test.sh ./internal/forkquery/labdata/ -count=1` on the live working tree, concurrent edits included,
  compiled and passed at the time of the run: `ok  	ragflow/internal/forkquery/labdata	0.637s` (`labfix2-worktree.log`).
- No package outside `internal/forkquery/labdata/` imports it (`grep` for the import path), so the changed
  `ProdMySQL.Select` signature and the deleted `sqlString`/`sqlIDList` have no other callers.
- `gofmt -l internal/forkquery/labdata/` in the builder: no output (`gofmt-exit=0`). Standalone `go vet` still stops
  at the missing CGO include flags (`office_oxide.h`), as in the first fix round; the `-vet=all` run covers it.
- Not exercised: the templates against a real MySQL 8.4 (the export has not run). If a production id or name falls
  outside its class, the export refuses before sending that statement. The rollback checks ran on SQLite only;
  they use plain `IN`/`NOT IN` through GORM, the same as `countRows` on MySQL.

## Operator change 2026-10-09: export while production parses

The first production export (`2026-10-09-prod3.log`) stopped at the before snapshot: "209 task rows of the
selected datasets are in flight". Those tasks belonged to documents the export does not select. Two TCM
documents are at `run = '1'`, and the export selects only `run = '3'` documents. The operator decided the
export copies the three datasets while production keeps parsing those other documents. Its output goes to the
new directory `2026-10-09-prod3b` (§4.2). The prod3 directory holds only the refused run's three ledger files.

What changed (`internal/forkquery/labdata/`):

- **Active tasks are scoped to the selected documents.** `selectActiveTasks` (`statements.go:33`) is now
  `SELECT COUNT(*) AS n FROM task WHERE doc_id IN {ids} AND progress >= 0 AND progress < 1 AND update_time > {int}`,
  and `{ids}` is the selection's document ids (`export.go:312`). `snapshot` itself refuses when the count is
  above 0, with the message "N task rows of the selected documents are in flight …" (`export.go:323`). Both the
  before and after snapshots go through `snapshot`, and `run` labels the error with its phase ("export: snapshot
  before: …" or "… snapshot after: …", `export.go:222`, `:239`). A missing or unparsable count row now fails the
  export. Before this change it was silently read as 0.
- **Dataset consistency compares columns, not `update_time`.** Every parse in a dataset moves `doc_num`,
  `chunk_num`, `token_num` and `update_time`/`update_date` on the knowledgebase row
  (`document_service.increment_chunk_num`, `atomic_increase_doc_num_by_id` in the fork). The importer
  recomputes the three counters from the copy (`ColumnMaps["knowledgebase"]`, `mapKnowledgebase`). Those five
  columns are `datasetVolatileColumns` (`export.go:58`), and every other column is compared.
  `selectDatasetStates` is now `SELECT * FROM knowledgebase WHERE id IN {ids}` (`statements.go:32`).
  `selectDatasetsByName` is also `SELECT *`, so the snapshot row and the shipped row hold the same columns.
  `datasetState` (`export.go:62`) maps each compared column to the sha256 of its text, or to `NULL`. It sees an
  added column and a missing column. `diffDatasetState` (`export.go:79`) names the columns that differ.
  `compareSnapshots` (before against after, `export.go:347`) and `checkCachedRows` (shipped rows against before,
  `export.go:393`) both use it. The importer's `loadExport` calls `checkCachedRows` against
  `snapshot_before`, so the import applies the same rule.
- **Manifest.** `Snapshot.Datasets` is now `map[kb_id]DatasetState` (JSON `datasets`, column to digest), in place
  of `datasets_update_time`. `ManifestFormat` is now `labdata-export-2`, so the import refuses a manifest in the
  old shape by its format name.
- Unchanged: the document state comparison (run, progress, chunk_num, update_time of each selected document),
  the Qdrant count comparison, and the statement allow-list design (each statement is still one declared
  template with typed placeholders).

Compared knowledgebase columns: 42 of the 47 in the production schema (the fixture row, measured 2026-10-09):

| Group | Columns | Why compared |
|---|---|---|
| Copied by `mapKnowledgebase` | `id`, `tenant_id`, `name`, `avatar`, `language`, `description`, `embd_id`, `tenant_embd_id`, `permission`, `created_by`, `similarity_threshold`, `vector_similarity_weight`, `parser_id`, `pagerank`, `status`, `create_time`, `create_date` (also copied but not compared: `update_time`, `update_date`) | The lab row takes them as shipped. `tenant_embd_id` also selects the `tenant_model` rows. |
| Read by the export/import | `parser_config` | The vision settings (`vision_quantization`, `vision_sparse_mode`, `vision_sparse_model_id`, `vision_retrieval_id`, `enable_vision_rag`), `parent_child`, the `fork_dataset_profile` flat config and the `vision_retrieval_id` model lookup all come from it. |
| Asserted empty | `pipeline_id` | `mapKnowledgebase` refuses a non-empty value. |
| Dropped by the import (written NULL) | `graphrag_task_id`, `graphrag_task_finish_at`, `raptor_task_id`, `raptor_task_finish_at`, `mindmap_task_id`, `mindmap_task_finish_at`, `wiki_task_id`, `wiki_task_finish_at`, `skill_task_id`, `skill_task_finish_at`, `structure_graph_task_id`, `structure_graph_task_finish_at`, `structure_mindmap_task_id`, `structure_mindmap_task_finish_at`, `timeline_task_id`, `timeline_task_finish_at`, `session_graph_task_id`, `session_graph_task_finish_at`, `session_essence_task_id`, `session_essence_task_finish_at`, `visual_graph_task_id`, `structure_task_id`, `structure_task_finish_at` | The operator excluded only the recomputed counters and the update stamps. A per-document parse does not write these columns. A dataset-level task does, and it rewrites stores the export copies, so a change here fails closed. |

Excluded: `doc_num`, `chunk_num`, `token_num` (recomputed by the import), `update_time`, `update_date`.
Correction (fix round below, finding 3): the import does copy `update_time`/`update_date` into the lab
row (`colReader.base()`, `columns.go:157-159`, called by `mapKnowledgebase`). They are volatile
informational stamps, and the lab row keeps the shipped (selection-time) value. They belong in the
"Copied by `mapKnowledgebase`" group, but they are not compared.

Residuals as first written here, corrected by the fix round below (findings 1 and 4):

- ~~A visual-graph rebuild during the export fails it.~~ This was false. A VG build runs under
  `doc_id = graph_raptor_x`, rewrites the marker rows under deterministic ids and does not write
  `visual_graph_task_id` again (`task_handler.py:601`), so it could finish between the two counts with
  the same count and the same knowledgebase row. The export now reads the task rows that every
  `*_task_id` names and compares them (fix round, finding 1). Finding 4 also corrected this text: when
  TCM's two `run = '1'` documents finish, the export does not fail on it. TCM's
  `visual_graph_enabled` is `true` (measured 2026-10-09). But `_maybe_queue_visual_graph` returns without
  queuing while the recorded task `fefd8e2c…` stands at 0.392398 (`document_service.py:1738-1741`), and
  nothing consumes `te.*.visual_graph`. Queuing would change `visual_graph_task_id`. It changes no count.
- A RAPTOR or GraphRAG dataset task that writes `parser_config` (`task_executor.py:2952`, `:3009`) also fails
  the export.

Pins (`export_test.go`, `importer_test.go`):

- `TestSnapshotRefusesOnlyTasksOfTheSelectedDocuments` runs the real rendered statements on an in-memory
  SQLite through `ProdMySQL` (`prodSQLite`). The selected dataset also holds a `run = '1'` document with an
  in-flight task. That task passes `selectScope`, the before snapshot and `checkCachedRows`. Finished (1),
  failed (-1) and stale (2 h old) tasks of the selected document are not counted. A counter/update stamp
  `UPDATE` passes `compareSnapshots`, and a `visual_graph_task_id` change fails it. An in-flight task of the
  selected document fails the after snapshot, and `run` fails at "snapshot before".
- `kbVolatileChanges` covers the 5 excluded columns, and each change must pass. `kbIncludedChanges` must
  fail: `parser_config`, a vision setting inside it, `embd_id`, `tenant_embd_id` set to NULL, a NULL
  `description` set to `''`, `visual_graph_task_id`, an added column and a missing column. Both sets run
  through `TestCompareSnapshots`, `TestCheckCachedRows` and `TestLoadExportRefusesWithoutProof` (the
  import's `loadExport`).
- Allow-list tests: the samples, the refused splice strings and the render cases use the new templates.

Mutation checks (break, the pin fails, restore; logs `exportscope-mut-*.log`):

| # | Break | Failing pins |
|---|---|---|
| M1 | active tasks joined on `kb_id IN {kb ids}` (the old statement) | `TestSnapshotRefusesOnlyTasksOfTheSelectedDocuments` (the other document's task refuses the before snapshot) |
| M2 | no refusal on an active count | `TestSnapshotRefuses…` (after: the selected document's task passes) |
| M3 | `progress >= 0` removed | `TestSnapshotRefuses…` (the failed task counts) |
| M3b | `update_time` bound set to 0 | `TestSnapshotRefuses…` (the stale task counts) |
| M4 | the included test columns made volatile | `TestCompareSnapshots`, `TestCheckCachedRows`, `TestSnapshotRefuses…`, `TestLoadExportRefusesWithoutProof` |
| M5 | `update_time`/`update_date` compared | `TestCompareSnapshots`, `TestCheckCachedRows`, `TestSnapshotRefuses…`, `TestLoadExportRefusesWithoutProof` |
| M5b | counters compared | `TestCompareSnapshots`, `TestCheckCachedRows`, `TestSnapshotRefuses…`, `TestLoadExportRefusesWithoutProof` |
| M6 | NULL digested as `''` | `TestCompareSnapshots`, `TestCheckCachedRows`, `TestLoadExportRefusesWithoutProof` |
| M7 | `compareSnapshots` ignores column differences | `TestCompareSnapshots`, `TestSnapshotRefuses…` |
| M8 | `checkCachedRows` ignores column differences | `TestCheckCachedRows`, `TestLoadExportRefusesWithoutProof` |
| M9 | `diffDatasetState` one-way (misses a column only on one side) | `TestCompareSnapshots`, `TestCheckCachedRows`, `TestLoadExportRefusesWithoutProof` |

Results: `builder-test.sh ./internal/forkquery/labdata/ -count=1` passes (`exportscope-final.log`), and
`gofmt -l` is clean. The new statements ran on SQLite only. The export has not run against MySQL 8.4 with
them.

## Fix round (review_export_scope.md) and speed-up

Scope: `internal/forkquery/labdata/` only, plus this report and the Status column of
`review_export_scope.md`. Nothing was exported or imported. No `manual` test ran. The tool was not
connected to production or the lab. Production was read only through `docker exec rf-mysql-1 … mysql`:
the knowledgebase `*_task_id` columns, the `task` column types, and the new statement's rendered text.
Only unit tests ran, in the pinned builder (`--network none`).

### Part 1: the five findings

1. **High: dataset-level tasks.** New template
   `selectTaskStates = SELECT id, progress, update_time FROM task WHERE id IN {ids}` (`statements.go`).
   `snapshot` → `snapshotTasks` collects every non-empty `*_task_id` of the knowledgebase rows read in the
   same snapshot (`datasetTaskIDs`). It records `Snapshot.Tasks` (`dataset_tasks`: id → progress and
   update_time as the server prints them). A named id without a row is recorded as `{absent: true}`.
   The snapshot refuses while a row has `0 <= progress < 1` and `update_time` falls inside
   `inFlightWindow` (1 h, the same bound as `selectActiveTasks`). A running row with a NULL or
   unparsable `update_time` refuses, and so does an unparsable `progress`. `compareSnapshots` refuses any
   before/after difference, including a row that appears or disappears. When no id is named, no
   statement is sent: `{ids}` refuses an empty list, and that refusal would fail the ledger check. On
   production (2026-10-09 23:05, read-only) TCM names `graphrag_task_id 586a97c6…` (progress -1,
   update_time 1785192377852) and `visual_graph_task_id fefd8e2c…` (0.392398, 1785607798002 =
   2026-08-01). Both pass the in-flight rule. Psychology and music name no task. The rendered statement
   ran through the mysql CLI (text protocol, the same text the Go driver gets). It did not run through
   the Go driver. Consequence: settling, deleting or re-running TCM's stale VG task during an export,
   or starting a `-t visual_graph` executor, is now refused by the export instead of passing silently.
2. **Medium: source_id rewrites. Digest option chosen.** For every visual-graph store, `snapshot`
   scrolls with only `source_id` and no vectors (`Qdrant.ScrollFields`, page 1024,
   `with_payload: {"include": ["source_id"]}`, `with_vector: false`). It digests each point's
   `(id, source_id)` (`sourcePoint` + the existing `Digester`; a missing `source_id` digests as
   `null`). `exportStore` computes the same digest from the copied points (`StoreResult.sources`).
   `run` requires before = copy (`checkCopiedSources`, right after the stores) and before = after
   (`compareSnapshots`). The digest catches the rewrite whatever its cause. The run-state option would
   have depended on listing every fork path that calls `detach_document_qdrant_ownership`.
3. **Low: comment.** The `datasetVolatileColumns` comment now says `update_time`/`update_date` are
   volatile informational stamps and that the lab row keeps the shipped value. The report's column table
   is corrected above.
4. **Low: texts.** The `snapshot` comment is rewritten. The "Residuals" text above is corrected and
   records the measured flag and task state. `ManifestFormat` is now `labdata-export-3`: the snapshot
   gained `dataset_tasks` and `visual_graph_sources`, so a `-2` manifest (exported without these checks)
   is refused. `loadExport` now also re-applies `compareSnapshots(before, after)` and
   `checkCopiedSources`.
5. **Low: count row.** `activeTaskCount` (strict `strconv.ParseInt`) is pinned through `snapshot` by a
   canned `database/sql` connector. It returns no row, two rows, `zero` and NULL, answers a real
   `COUNT(*)` never gives.

Fixture change: the fixture knowledgebase row named `deadbeef`/`cafe`/`beef`, which the `{ids}` class
refuses. It now names three 32-hex ids. Production's two are used, plus one finished task, with matching
`task` rows in `prodSQLite` (`fixtureTaskStates`).

### Part 2: where the time went (measurements)

prod3b: 16,905.6 s in total. From the three ledgers' timestamps (`2026-10-09-prod3b/ledger/*.jsonl`;
the log has no times):

| Phase | Requests | Wall time | Per request |
|---|---|---|---|
| Selection, snapshot, Qdrant stores | 2,390 qdrant + 24 mysql | 17:32:47 → 18:38:36 (65.8 min) | scroll 1.0–2.5 s/page |
| Object HEAD pass | 65,074 | 6,308 s (1 h 45 min) | p50 61 ms, p90 148, p99 446, mean 97 |
| Object GET pass | 65,074 | 6,645 s (1 h 51 min) | p50 74 ms, p90 182, p99 378, mean 102 |
| Snapshot after | 1 mysql | refused at 22:14:32 | |

Per 1,000 objects: HEAD 55–179 s, GET 68–215 s. The windows vary 3× with disk load.

Benchmark (`Record`'s body copied verbatim from `ledger.go` into a standalone program, temp dir
`/mnt/backup/ragflow-go-lab/build/tmp/expfix-ledgerbench-7640e619`, removed afterwards; XFS on the
rotational `/dev/sda2`; host load average 4.5, 2026-10-09 ~23:00; 500 entries each):

| Case | Record p50 | mean | p99 |
|---|---|---|---|
| fsync per entry | 53.0 ms | 65.4 ms | 237 ms |
| fsync per entry, plus a 134 KiB object file write per entry (prod3b mean object size) | 56.2 ms | 56.6 ms | 180 ms |
| no fsync | 1.3 µs | 1.5 µs | 4.3 µs |
| no fsync, with the object writes | 2.6 µs (object write ~40 µs) | | |

Attribution at p50: HEAD 61 ms ≈ 53 ms fsync + ~8 ms request and bookkeeping. GET 74 ms ≈ 56 ms fsync +
10 ms `Pause/25` + ~8 ms GET, sha256 and file write. The per-entry fsync was therefore about 75–87% of
every object request, about 2 h of the 3.6 h object phase at p50. The tail above p50 matches fsync
under disk contention (bench p99 180–237 ms). The pause was 65,074 × 10 ms ≈ 11 min. The ~8 ms request
time is inferred (gap minus bench fsync). It was not measured against production MinIO. The Qdrant
phase is bound by the filter scan per page, not by the ledger (2,390 × ~55 ms ≈ 2 min of 66), and Part
2 does not change it.

### Part 2: design

- **Ledger** (`ledger.go`). `Record` still writes each entry through to the file (`Flush`, i.e.
  write(2)) before it returns, and `guardedTransport`/`ProdMySQL.Select` send only after that. A process
  that dies at any point therefore leaves every attempted request in the file, as before. Durability
  against a host or kernel crash is now batched. The file is synced once 256 entries are unsynced
  (`ledgerSyncEvery`), at most 1 s after an unsynced entry was written (`ledgerSyncAfter`, a timer), on
  `Sync` (the exporter calls it at the end of every phase of `run`), and on `Close`. `Export` closes
  (and so syncs) every ledger on every exit, the error path included (`closeLedgers`; before, a failed
  run returned without closing them, which was harmless only while every entry was synced). Trade-off: a host crash can lose at most the last 256 entries or the last second of them. A
  failed sync is sticky: every later `Record`, `Sync` and `Close` returns it, so no request leaves after
  durability failed.
- **Objects** (`export.go` `exportObjects`, `copyObject`, `forEachIndex`; `objects.go` `CopyTo`). Both
  passes (HEAD all, then GET all) run `ExportConfig.ObjectWorkers` requests at once: default 4, refused
  outside 1–8, `LABDATA_OBJECT_WORKERS` in the manual test. Every request is still ledgered on its own.
  Results land in slices indexed by the sorted key order, so `manifest.Objects` and the missing-object
  message do not depend on completion order (pinned: workers 1 and 4 give equal records). The first
  error cancels the context of the remaining requests, no further index is handed out, and that error
  is returned. An object is streamed into its file through sha256 (`io.MultiWriter`). It is no longer
  held whole in memory, so memory does not grow with workers × object size. The byte count is still
  checked against the HEAD size. The production MinIO transport keeps 8 idle connections per host
  (`http.DefaultTransport` keeps 2), so the workers reuse connections.
- **Request rate on production MinIO (the trade-off to own).** Each worker waits `Pause/25` (10 ms at
  the default 250 ms) after each request. The HEAD pass now pauses too; it did not before. In prod3b the
  per-entry fsync throttled production by accident to about 10–16 requests/s on both passes. The new
  upper bound is `workers / (request time + Pause/25)` ≈ 4 / (8 ms + 10 ms) ≈ 220 requests/s at the
  defaults. That is about 15–20× prod3b's rate and about 4× what the original `Pause/25` intent gives
  sequentially (≈ 55/s). It is an estimate (the 8 ms is inferred). The dials:
  `LABDATA_OBJECT_WORKERS=1` gives ≈ 55/s (the original intent), and `LABDATA_PAUSE` scales the
  per-request wait (`Pause/25`). The default of 4 is the conservative end of the requested 4–8 range. It
  was chosen without a measurement of production MinIO's headroom.
- **(d) Reuse from a previous export: skipped.** A HEAD gives only size and ETag. The ETag is the MD5 of
  the content only for single-part, unencrypted uploads. The contract "the copy equals one production
  state" needs the bytes read inside the snapshot window, and a file from an earlier directory cannot
  vouch for that without a GET, which is the cost reuse would save. key + size + sha256 cannot be proven
  without reading the object.

### Expected runtime (estimates, not measured against production)

| Phase | prod3b | Expected |
|---|---|---|
| Selection, snapshot before, stores | 65.8 min | ≈ 64 min, plus the source_id scroll |
| source_id scroll (before and after) | none | 312 pages of 1,024 each (TCM VG 318,884 points); the full VG scroll took ~1.04 s/page at 256. Per-page filter-scan time without vectors is unknown: +10 to +45 min for both |
| Objects (HEAD + GET) | 3 h 36 min | 65,074 × (~8 + 10 ms) / 4 ≈ 5 min per pass, ≈ 510 ledger syncs × ~55 ms ≈ 0.5 min, 8.7 GB written to the HDD: ≈ 10–15 min |
| `finish` (sha256 of every file, ~26 GB) | not reached | unmeasured; a few minutes at HDD read speed |

Total ≈ 1 h 20 min – 2 h 5 min instead of 4 h 42 min. prod3b's failure was the selected-document check
working as intended ("20 task rows of the selected documents are in flight" at the after snapshot,
because production re-parsed a selected document). It was not a defect. A window 2–4× shorter shrinks
that exposure but does not remove it.

Operator notes: the review's pre-import gate is moot, because prod3b wrote no manifest. The next export
must come from this code (format `-3`) into a new, empty directory. `export_manual_test.go`'s
`LABDATA_EXPORT_DIR` default still names `2026-10-09-prod3`, so pass `LABDATA_EXPORT_DIR` as in §4.2.

### Pins

- `export_snapshot_test.go`: `TestSnapshotRecordsAndRefusesDatasetTasks`. The real rendered statements
  run on SQLite. Abandoned, failed and finished tasks pass. The cases: an abandoned task's progress or
  stamp moving, its row vanishing, and finishing or failing just now all fail `compareSnapshots`. A
  running build (0.5 or 0, recent) refuses. NULL `update_time` while running refuses. Unparsable
  progress refuses. Another tenant's running task passes. With no task ids, the ledger holds no task
  statement and no refusal. `TestSnapshotDigestsVisualGraphSources` checks the digest value, a single
  source-only scroll without vectors, copy = before, a `source_id` rewrite with an unchanged count
  failing `compareSnapshots`, the same rewrite before the copy failing `checkCopiedSources`, and no
  source scroll for a dataset without a VG. `TestSnapshotRefusesAnUnreadableTaskCount` covers finding 5.
- `export_test.go`: `TestCompareSnapshots` gains the task and source cases.
- `importer_test.go`: `TestLoadExportRefusesWithoutProof` adds a `labdata-export-2` manifest, After
  task/source/document moves, and a copied VG digest that differs.
- `export_speed_test.go`:
  - `TestLedgerBatchesSyncs`: 600 entries give 2 syncs, then `Sync` and `Close` each sync once, and
    every entry is in the file when `Record` returns.
  - `TestLedgerSyncsWithinTheInterval`: an interval sync happens, and a failed interval sync makes the
    next `Record` fail unwritten.
  - `TestGuardedTransportLedgersBeforeSending`: the entry is in the file when the request leaves, and
    nothing leaves after a failed sync.
  - `TestExportObjectsReadsConcurrentlyAndDeterministically`: at most 4 in flight and more than 1,
    records equal for 1 and 4 workers, sorted, bytes and sha256 correct.
  - `TestExportObjectsRefusesMissingShortAndFailedObjects`.
  - `TestExportRefusesObjectWorkersOutOfRange`.
  - `TestExportRunOnFakes`: the whole `run` + `finish` on SQLite, the fake Qdrant and the fake objects.
    Only explicit syncs are allowed, and it checks exactly 3/3/0 phase syncs, nothing unsynced when
    `run` returns, the tasks and source digests in the manifest, and that the import's `loadExport`
    admits the export.
- Allow-list: `selectTaskStates` has a sample in `selectTemplateSamples`
  (`TestSelectGuardAdmitsEveryRenderedTemplate`). `TestSelectTemplatesAreTheOnlyStatements` counts it,
  16 declarations. Two splice/trailing-call refusals were added to `TestSelectGuardAdmitsOnlyExportTemplates`.

### Mutation checks (break → pin fails → restore)

One mutation per builder run, on a scratch copy of the committed tree with this package
(`expfix-tree`, script `expfix-mut.py`, logs `expfix-mut-<id>.log` in the session scratchpad). The copy
equals the package afterwards (`diff -r`), and `grep MUTATION` finds nothing.

| # | Break | Failing pins |
|---|---|---|
| T1 | dataset task rows not read | `TestSnapshotRecordsAndRefusesDatasetTasks`, `TestExportRunOnFakes` |
| T2 | running dataset task not refused | `…DatasetTasks/build_running`, `/build_starting_at_0` |
| T3 | recency ignored (the abandoned task refuses) | `…DatasetTasks`, `TestSnapshotDigestsVisualGraphSources`, `TestSnapshotRefusesOnlyTasksOfTheSelectedDocuments`, `TestExportRunOnFakes` |
| T4 | progress 0 not running | `…DatasetTasks/build_starting_at_0` |
| T5 | progress 1 running | `…DatasetTasks/finished_just_now` |
| T6 | `compareSnapshots` ignores task changes | `TestCompareSnapshots`, `TestLoadExportRefusesWithoutProof`, five `…DatasetTasks` subtests |
| T7 | NULL `update_time` of a running task tolerated | `…DatasetTasks/running,_update_time_NULL` |
| T8 | task statement sent with no ids | `…DatasetTasks` (refused render in the ledger) |
| T9 | unparsable progress tolerated | `…DatasetTasks/progress_unparsable` |
| S1 | `compareSnapshots` ignores the source digest | `TestCompareSnapshots`, `TestLoadExportRefusesWithoutProof`, `TestSnapshotDigestsVisualGraphSources` |
| S2 | the digest ignores `source_id` | `TestSnapshotDigestsVisualGraphSources` |
| S3 | snapshot records no source digest | `TestSnapshotDigestsVisualGraphSources`, `TestExportRunOnFakes` |
| S4 | copy not compared with before | `TestSnapshotDigestsVisualGraphSources`, `TestLoadExportRefusesWithoutProof` |
| S5 | the source scroll carries vectors and full payload | `TestSnapshotDigestsVisualGraphSources` |
| C1 | a missing or extra count row reads 0 | `TestSnapshotRefusesAnUnreadableTaskCount` |
| C2 | an unparsable count reads 0 | `TestSnapshotRefusesAnUnreadableTaskCount` |
| I1 | import skips before/after | `TestLoadExportRefusesWithoutProof` |
| I2 | import skips copy/before sources | `TestLoadExportRefusesWithoutProof` |
| F1 | import accepts any manifest format | `TestLoadExportRefusesWithoutProof` |
| L1 | sync per entry | `TestLedgerBatchesSyncs`, `TestLedgerSyncsWithinTheInterval`, `TestExportRunOnFakes` |
| L2 | no count-triggered sync | `TestLedgerBatchesSyncs`, `TestGuardedTransportLedgersBeforeSending` |
| L3 | no interval sync | `TestLedgerSyncsWithinTheInterval` |
| L4 | `Close` does not sync | `TestLedgerBatchesSyncs` |
| L5 | `Record` leaves the entry in the user-space buffer | `TestGuardedTransportLedgersBeforeSending`, `TestLedgerBatchesSyncs`, `TestLedgerSyncsWithinTheInterval` |
| L6 | a failed sync is not sticky | `TestLedgerSyncsWithinTheInterval` |
| R1 | no sync at the end of `run` | `TestExportRunOnFakes` |
| W1 | workers ignored (serial) | `TestExportObjectsReadsConcurrentlyAndDeterministically` |
| W2 | unbounded concurrency | `…ConcurrentlyAndDeterministically`, `TestExportObjectsRefusesMissingShortAndFailedObjects` |
| W3 | object keys not sorted | `…ConcurrentlyAndDeterministically` |
| W4 | missing objects ignored | `…MissingShortAndFailedObjects` |
| W5 | short read ignored | `…MissingShortAndFailedObjects` |
| W6 | the first error does not cancel | `…MissingShortAndFailedObjects` |
| W7 | the first error is swallowed | `…MissingShortAndFailedObjects` |
| W8 | worker bound not enforced | `TestExportRefusesObjectWorkersOutOfRange` |
| W9 | object not hashed | `…ConcurrentlyAndDeterministically` |

S2 and W7 first failed to compile (an unused variable). They were rewritten to compile and re-run;
the table shows the re-runs.

### Results and what is not verified

- `builder-test.sh ./internal/forkquery/labdata/ -count=1` on the live tree: `ok … 9.929s`
  (`expfix-final.log`). On the scratch tree (committed `0f9a7ab20` + this package): `ok … 1.712s`
  (`expfix-final-tree.log`). With `-race`: `ok`, no `DATA RACE` (`expfix-final-race.log`; the new
  tests ran verbosely with `-race` in `expfix-race.log`). Baseline before any change:
  `expfix-baseline.log`. `gofmt -l internal/forkquery/labdata/`: no output.
- Not verified:
  - `ScrollFields` against a real Qdrant (fake only), and its cost.
  - `selectTaskStates` through the Go driver against MySQL 8.4 (the CLI ran the same text).
  - Production MinIO's request time and headroom at 4 workers.
  - `finish`'s hashing time.
  - The runtime projection as a whole.
  - The intermediate phase-end syncs: only the final one is mutation-tested; the exact count 3/3/0 is
    asserted.
  - The idle-connection setting, the per-request pause and parent-context cancellation in
    `forEachIndex`: design, not pinned.
