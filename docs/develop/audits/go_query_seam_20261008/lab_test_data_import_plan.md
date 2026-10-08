# Lab test data: copy three production datasets into the lab (plan, 2026-10-09)

Operator instruction (2026-10-09): "For testing, the psychology and the 56 parsed tcm documents plus music can be
copied over to lab, not more for now." Same message: the shared Jina runtime for query-time encodes is approved
(plan `q1d3_plan_v2.md` A11). Uses: the Q1-d3 live smoke, Q1-e (the production comparison: this replaces the
plan's "one small production vision dataset"), Q2/Q3 chat and rerank tests.

## Scope (production read-only, measured 2026-10-09)

Tenant `18ae692a25c011f0b40b0242ac140007`. Only documents with `run = '3'` (parsed) and only their data:

| Dataset | id | parsed docs | text points (`ragflow_<tenant>`) | vision points (`…_<kb>_vision`) | doc meta points |
|---|---|---|---|---|---|
| Psychology | `119fa2d4b2a511f181271de208d4ec14` | 17 of 54 | 15,923 | 2,968 | 7 |
| TCM | `415b04a62bad11f1b4cf95d41b044d0b` | 56 of 376 | 40,075 | 58,884 of 60,917 | 94 (filtered to the 56) |
| music | `fb3d6b9e7c4811f1b87fb7e4956d8186` | 19 of 19 | 2,415 | 3,626 | 18 |

Not copied ("not more"): unparsed documents and their partial points; the knowledge-graph points of TCM and music
(text points with `knowledge_graph_kwd`, ≈348k and ≈39k; GraphRAG is refused in the lab, `use_kg` refused in Q1);
other datasets of the tenant (incl. "TCM Test"); users, dialogs, API tokens, credentials. All three datasets use
`jinaai/jina-embeddings-v4@default@HuggingFace` for text and vision and SPLADE `naver/splade-v3-distilbert`
(`sentence_transformers`) for the vision sparse leg; Psychology's `embd_id` is the tenant_model id
`2c388462a7a111f19b903bcfa63b3c9b` (the same model). No dataset has `tag_kb_ids`.

## Identity: production ids kept

Datasets, documents, chunk/point ids, object keys and the tenant id keep production's values, so Q1-e compares ids
directly and collection names match (`ragflow_<tenant>`, `ragflow_<tenant>_<kb>_vision`, `ragflow_doc_meta_<tenant>`).
In the lab the tenant is a new lab user with id = the production tenant id (lab email `tcm-copy@lab.invalid`, a lab
password and API token created by the lab's own Go API; no production user columns copied beyond the id and the
nickname). The lab's existing tenants and data are untouched (the ids do not collide: checked before writing).

## Steps

1. **Export (read-only, host side)** into `/mnt/backup/ragflow-go-lab/exports/2026-10-09-prod3/`:
   - MySQL `SELECT` only (`docker exec rf-mysql-1`, the `prod_models_export.py` rule): the 3 `knowledgebase` rows,
     the 92 parsed `document` rows, their `file` and `file2document` rows, the tenant's `tenant_model_provider` /
     `tenant_model_instance` / `tenant_model` rows the refs above resolve to (instance `api_key` never exported),
     the `system_settings` row `qdrant.text_lexical_migration.ragflow_<tenant>`.
   - Qdrant (production `localhost:6333`, GET and `POST …/points/scroll` / `count` only, never a write, no
     snapshot): each collection's info (vector config, sparse config, payload indexes); every point of the scope with
     payload and all named vectors (dense, multivector, sparse), by `kb_id` + `doc_id ∈ parsed` filters; text points
     additionally `knowledge_graph_kwd` empty.
   - MinIO (production, `GET`/list only, the production credentials read from its config, never printed): the
     objects the scope references — each document's source file (`file.location` in bucket `kb_id`) and every object
     key a copied point names (page images, crops: the payload `img_id` / image key fields, enumerated by the
     exporter from the payloads, not by a bucket-wide copy).
   - A manifest with counts and sha256 of every file; the export is checked complete (counts equal the table above;
     every referenced object present) before any import.
2. **Lab backup** (destructive-step rule): `mysqldump ragflow_go`, a `qdrant-go` snapshot of the collections that
   exist with the same names (none expected), a listing of the lab MinIO buckets involved; under the export dir.
3. **Import (lab only)**, refused if any target row, collection or object already exists (no merge, no overwrite):
   - lab MySQL: tenant + user (lab credentials) + user_tenant (owner); the model rows mapped to lab endpoints
     (`base_url` `http://model-egress:18080`, the lab's `jina-runtime` instance; empty `api_key`); the 3 datasets and
     their `fork_dataset_profile` rows (profile v1, `parser_config` = production's), the recorded vision settings
     (`ForkProfileDAO.SetVisionSettings` from the same `visioncanonical` snapshot the sidecar computes), the 92
     documents (+ file / file2document), `fork_object_inventory` rows for every copied object (task id: a fixed
     `import` marker), the lexical-migration `system_settings` row (production's value with the lab collection).
   - `qdrant-go`: collections created with production's exact configs and payload indexes; points upserted with
     production's ids, payloads and vectors (batches, `wait=true`); counts verified per collection and dataset.
   - lab MinIO: objects put under the same bucket/key; sizes and sha256 verified.
4. **Verification**: per dataset, lab counts = export counts (SQL rows, points per collection, objects); 20 sampled
   points per collection byte-equal (payload JSON, vectors float32); a lab read through `forkquery`'s gateway path (a
   delegation for one dataset) answers; the Go API lists the datasets and documents for the new lab user; nothing
   changed in production (a before/after `count` of the production collections and `SELECT count(*)` of the touched
   tables, same values).

## Tool

Go, `manual` tier (never CI), in a new package `internal/forkquery/labdata`: `export_manual_test.go` and
`import_manual_test.go` driven by env vars (paths, endpoints, credential files), as `forkrun/record_manual_test.go`
does. Production access goes through read-only clients: a MySQL connection that refuses any statement other than
`SELECT` (checked in code and with a read-only session `SET SESSION TRANSACTION READ ONLY`), a Qdrant client that only
issues GET and the scroll/count POSTs, a MinIO client that only issues GET/HEAD/list. The importer refuses to run
against production endpoints (host/port deny list: `rf-mysql-1`, `localhost:6333`, the production MinIO).
Unit tests (no services) for the read-only guards, the scope filters and the mapping (fake stores); the manual run is
the operation itself.

## Invariants touched

L1 (production read-only), the lab/production separation of `.claude/CLAUDE.md` (the lab never imports or mounts
production at runtime: this is a one-time copy of data, not a runtime dependency), L14 unchanged.

## Open for review

- Whether `knowledge_graph_kwd`-free is the right text filter (any other non-chunk kinds in the tenant collection that
  should be excluded or included for these documents).
- Whether the doc-meta collection and the lexical-migration row are needed now (Q1 refuses `metadata_condition`;
  ingestion into the copied datasets is not planned).
