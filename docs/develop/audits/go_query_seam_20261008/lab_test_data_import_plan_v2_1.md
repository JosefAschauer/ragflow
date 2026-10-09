# Lab test data import — plan v2.1: amendments after review round 2 (2026-10-09)

On top of `lab_test_data_import_plan_v2.md`; review `review_lab_test_data_import_plan_v2.md` (SHIP WITH FIXES,
G1-G9). Each item replaces the v2 text it names.

- **G1 (inventory)**: `fork_object_inventory` lists only the copied `img_id` and `display_img_id` objects (as the
  lab's own runner does: 0 of its 689 rows are sources). Source files and thumbnails are copied to MinIO but **not**
  inventoried, so a re-parse or delete never purges the source and `/objects/get` never serves it.
- **G2 (consistency)**: before and after the export, snapshot every selected document's `run`, `progress`,
  `chunk_num`, `update_time` and every selection count (per collection and dataset, incl. the visual-graph
  selection); abort if anything changed between the two snapshots. The manifest records both.
- **G3 (recovery)**: the importer writes a journal (`import_journal.jsonl` in the export dir) of every created row,
  collection, point batch and object before and after each write. Modes: `import` (all targets absent, else refuse),
  `resume` (continue a journal whose manifest sha256 matches; verify what the journal says is written), `rollback`
  (delete exactly what the journal recorded, lab only, same positive proof). The COMPLETED ingestion records and the
  inventory rows are written last.
- **G4 (digest)**: per point: the id as text; the payload re-encoded canonically (keys sorted, numbers as their
  original JSON text, strings as Go's JSON encoding of the decoded value); every named vector in name order — dense:
  `float32` little-endian; multivector: row count (uint32 LE) then rows; sparse: count (uint32 LE), indices (uint32 LE)
  and values (`float32` LE) in stored order. Each field length-prefixed (uint64 LE). Points ordered by id text;
  per-collection sha256 over the concatenation. The same function hashes the export files and the lab read-back.
- **G5 (finished parse)**: per document one `ingestion_task` row with status COMPLETED linked to one
  `pipeline_operation_log` row, exactly as `forkrun` records a finished fork parse (fields as the runner writes them;
  read the code); document `progress` 1, `chunk_num`/`token_num` from the copied points, `document.parser_config` =
  production's document `parser_config` (NOT NULL in the lab). Production `task` ledger rows are not copied (the
  ingest endpoint skips COMPLETED documents unless delete is set; recorded).
- **G6**: `fork_document_config` rows copied from production's per-document fork config (the runner reads it,
  `runner.go:225-233`); all 5 folder rows copied (`GetRootFolder` finds the root by `parent_id = id`).
- **G7**: verification order: Psychology and music retrieval after Q1-d3 deploys; TCM text retrieval then; TCM vision
  retrieval after Q1-vg ships (before that an expected named refusal).
- **G8**: copied visual-graph rows have no `doc_id`, so a lab re-parse of a TCM document would leave its graph rows
  stale; the lab's plan mode refuses visual graph for ingestion (deferred list), so a re-parse of a
  `visual_graph_enabled` dataset's document is refused before any purge — verified by the importer's report (read the
  plan-mode refusal) and recorded in the ledger.
- **G9 (mechanics)**: the export runs in the pinned builder image with `--network host` (production's published
  `localhost:6333`, `127.0.0.1:3306`, `127.0.0.1:9000`); production MySQL through **one** route, TCP with a read-only
  session and the SELECT-only guard (no `docker exec` in Go); credentials passed as read-only files from production's
  config by the main session, never printed. MinIO via minio-go with an explicit region (no `?location` request); the
  ledger admits `GET`/`HEAD` object requests only. The import runs in the same builder image on
  `ragflow-go-lab_qdrant-go-private`; the identity steps (password, login, token) call the lab API `ragflow-api:9380` on
  that network, and the positive proof includes it (its IP = the lab API container's).
