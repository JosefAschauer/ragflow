# Lab test data: copy three production datasets into the lab (plan v2, 2026-10-09)

Replaces `lab_test_data_import_plan.md` after its review (`review_lab_test_data_import_plan.md`, DO NOT SHIP, F1-F11).
Operator decisions (2026-10-09): copy "the psychology and the 56 parsed tcm documents plus music … not more for now";
TCM's visual graph is **supported in Q1** (copy its rows; Q1 admits the read — slice Q1-vg, separate plan).

## 1. Scope (production, measured read-only)

Tenant `18ae692a25c011f0b40b0242ac140007`. Documents with `run = '3'`: Psychology 17, TCM 56, music 19 (92).

| Store | Selection | Psychology | TCM | music |
|---|---|---|---|---|
| text `ragflow_<tenant>` | `kb_id` + `doc_id ∈ parsed` (exactly the non-graph rows: no graph row carries `doc_id`) | 15,923 | 40,075 | 2,415 |
| text, visual graph | TCM only: `visual_graph_kwd` rows whose `source_id` ∩ parsed ≠ ∅ (relations ≈267,974 incl. 41,237 `visually_similar`; entities selected the same way) | 0 | (measured at export) | not copied (gate off) |
| vision `ragflow_<tenant>_<kb>_vision` | `doc_id ∈ parsed` | 2,968 | 58,884 | 3,626 |
| doc meta `ragflow_doc_meta_<tenant>` | `kb_id` + document id ∈ parsed | ≤7 | ≤94 | ≤18 |
| MinIO bucket `kb_id` | `(document.kb_id, document.location)` (the fork's address for `source_type = knowledgebase`, asserted equal to `file.location`), `img_id` and `display_img_id` of every copied text and vision point, `document.thumbnail` when non-empty and not inline | | | |

Not copied: unparsed documents, the 5 GraphRAG `subgraph` rows of TCM, music's visual graph (gate off), other
datasets, dialogs, canvases, API tokens, credentials. A referenced object missing in production aborts the export
(listed), never a silent gap. Expected export: text ≈1 GB, vision ≈15 GB float32 (TCM `vision_late` multivectors),
measured and recorded in the manifest; stored as binary (`.npy` per batch), not JSON.

## 2. Production safety (F2, F9, F11)

- Export runs **host-side**, read-only, through exactly three clients, each with a request ledger written to the
  export dir and checked at the end (only these appear): MySQL via `docker exec rf-mysql-1 mysql … -e "SELECT …"`
  (one route; a statement not starting with SELECT is refused in code; `SET SESSION TRANSACTION READ ONLY` first);
  Qdrant `http://localhost:6333` with `GET /collections/<c>`, `POST …/points/scroll`, `POST …/points/count` only;
  MinIO via `docker exec rf-minio-1 mc`-free path: the Go MinIO client against the production endpoint with
  `GetObject`/`StatObject` only (credentials read from production's config file, never printed or stored).
- Paced: scroll pages of 64 points for vision, 256 for text, a pause between pages; never a payload index or any
  write to speed it up.
- **Import identifies the lab positively**: every lab endpoint is resolved at run time from `docker inspect` of
  `ragflow-go-stack-mysql-go-1`, `qdrant-go`, `ragflow-go-stack-minio-go-1` (their IPs on `ragflow-go-lab_qdrant-go-private`);
  the importer runs in a container on that network; before any write it proves the target: MySQL `SELECT DATABASE(),
  @@hostname` = `ragflow_go` + the lab container's hostname; Qdrant and MinIO peer IP = the lab container's IP. Any
  production container IP or host interface address is refused (unit-tested with loopback and host-IP aliases).
- Step 2 (backup) uses the same proof and **asserts absence** of every target (collections, rows, objects); it takes
  `mysqldump ragflow_go` and records the lab collection list; no snapshot on any Qdrant.
- The manual test refuses to run unless `LAB_IMPORT_CONFIRM` equals the export manifest's sha256.

## 3. Lab rows (F3, F6, F7, F8)

Per-table column map, recorded in the importer and the manifest:
- **Identity**: insert `user`, `tenant`, owner `user_tenant` with id `18ae692a25c011f0b40b0242ac140007`, nickname from
  production, email `tcm-copy@lab.invalid`; the tenant's default models (`llm_id`, `embd_id`, `rerank_id`, …) set as
  the lab's create path sets them; then the password through admin `ChangePassword`, log in, create an API token (lab
  credentials only).
- **Models**: copy only the HuggingFace `default` instance (keep its id and name: the vision ref resolves by name),
  its provider row and the `tenant_model` rows the refs use (`2c388462…` = `jinaai/jina-embeddings-v4`); rewrite only
  `extra.base_url` → `http://model-egress:18080` and `api_key` → empty; assert no copied `extra` names a production
  host.
- **knowledgebase**: lab columns only (production-only `structure_task_*`, `visual_graph_task_id` dropped);
  `parser_config` as Go's create path writes it for a fork-profile dataset; counters (`doc_num`, `chunk_num`,
  `token_num`) recomputed from the copied subset; `fork_dataset_profile` (profile v1, `parser_config` = production's
  flat config) and the recorded vision settings (`ForkProfileDAO.SetVisionSettings` from the `visioncanonical`
  snapshot; checked equal to each vision collection's live config).
- **document**: lab columns only (`run`, `meta_fields`, `artifact_enrichment_version` dropped); each document gets a
  terminal successful ingestion record the way the lab records a finished fork parse (so it lists as DONE and a UI
  re-parse goes through the normal purge path); production `document.parser_config` → `fork_document_config` when
  that table holds per-document fork config (else dropped, recorded).
- **file / file2document**: copied with their 5 parent folder rows (three dataset folders, `.knowledgebase`, `/`) or
  re-parented under the lab user's root — whichever the lab's file manager expects (checked in code, recorded).
- **fork_object_inventory**: one row per copied object (`task_id` = a fixed import marker).
- **system_settings**: `qdrant.text_lexical_migration.ragflow_<tenant>` verbatim (any lab write to that collection
  needs it).

## 4. Qdrant and MinIO in the lab

Collections created with production's exact vector/sparse configs and payload indexes (same Qdrant v1.19.0);
points upserted with production ids, payloads and all named vectors, batch size bounded by `max_request_size_mb`
(computed from the measured point sizes), `wait=true`. Objects put under the same bucket/key.

## 5. Verification (F4)

- Counts per store and dataset equal the export manifest.
- A canonical digest (sorted payload JSON + every named vector's float32 bytes) of **every** point, per collection,
  equal between the export and a full lab read-back; every object's sha256 equal.
- The exporter's request ledgers contain only the admitted operations.
- After Q1-d3 is deployed: retrieval through `POST /api/v1/retrieval` on each dataset (text; vision incl. one rerank
  image read through `/objects/get`; one request restricted to `document_ids`), as the new lab user.

## 6. Tool

Go, `manual` tier, package `internal/forkquery/labdata` (`export_manual_test.go`, `import_manual_test.go`), unit tests
for the ledgers, the positive lab proof, the selection filters, the column maps. Run by the main session only.

## Invariants

`.claude/CLAUDE.md` Boundary (production read-only, lab writable after backup, never mounted at runtime: a one-time
copy); L14 (query-time encodes through the egress forwarder, operator decision 2026-10-09); L18 (fork config lives in
`fork_dataset_profile`).
