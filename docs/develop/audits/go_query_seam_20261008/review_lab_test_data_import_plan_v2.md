# Review: lab test data import plan v2 (round 2, 2026-10-09)

Reviewer: codex gpt-6.1-sol (profile: default). Codex had no production access; it reviewed against HEAD
`9c07d934d` and left the tree as it found it (`git status` unchanged). Every finding below was re-checked
against the code. Production was read only: MySQL `SELECT` via `docker exec rf-mysql-1` after
`SET SESSION TRANSACTION READ ONLY`; Qdrant `GET`, `points/count` and payload-only `points/scroll` on
localhost:6333. The lab was read with `SELECT` and `docker inspect`. Nothing was written. Raw Codex output:
`/tmp/ragflow-go-codex-review-labimportv2-85e652c2.out`. Codex findings C1-C3 appear here as G1, G3 and G4.

## Scope

`docs/develop/audits/go_query_seam_20261008/lab_test_data_import_plan_v2.md` at `9c07d934d`, against round 1
(`review_lab_test_data_import_plan.md`, F1-F11). Code read: `vision_sidecar/vendor/rag/nlp/search.py:613-710`,
`vision_sidecar/vendor/rag/visual_graph.py:60-300`, `qdrant_conn.py:168-182,1297-1326`,
`internal/ingestion/forkrun/{purge,runner,store}.go`, `internal/ingestion/service/fork_document.go`,
`internal/service/document/{document_list,document_parse,document_ingest}.go`, `internal/dao/{document,file,fork_profile}.go`,
`internal/forkquery/gateway.go:575-617`, `internal/engine/qdrant/connector.go:205-208`, and the fork's
`document_service.py:1467-1511,1698-1752`.

## Findings

| # | Severity | Section | Issue | Fix | Status |
|---|---|---|---|---|---|
| G1 | High | §3 L65 with §1 L17 | "fork_object_inventory: one row per copied object" also inventories each document's **source file** (`document.location`) and its **thumbnail**. `EnginePurger.PurgeDocument` removes every inventoried object of the document (`purge.go:65-105`), and it runs on every re-parse with delete (`document_parse.go:91-95` → `clearDocumentParseResults` → `forkGuard.Purge`, `:151-157`) and on document delete. A UI re-parse of a copied document therefore deletes its own source PDF; the run then fails in `SourceBytes` (`runner.go:214`), and the document can be recovered only by re-copying it from production. The inventory also feeds `/objects/get` (`gateway.go:596-617`), so the source file becomes readable through the rerank-image route. The lab runner never inventories either: 0 of the lab's 689 inventory rows name a `document.location` or `thumbnail`. The fork deletes thumbnails only on document delete (`document_service.py:770`), never on re-parse. (Codex C1.) | Inventory only the objects named by `img_id`/`display_img_id` of copied text and vision points, owned by their `doc_id`. Source files and thumbnails are copied but not inventoried. | VERIFIED (code; lab SELECT) |
| G2 | Medium | §1 table and L14, §5 | Production changed between round 1 and this round, and the plan has no export-consistency check. TCM vision is now 58,884 points in total (round 1: 60,917 across 41 documents). TCM visual-graph rows are now 345,404 (77,430 entities and 267,974 relations); round 1 counted 348,035 (78,353 and 269,682). The TCM knowledge-graph total is 345,409 (round 1: 348,040). Four TCM documents were reset on 2026-10-08 between 19:51 and 21:00 UTC: `run = 0`, `chunk_num = 0`, points gone. That was after plan v1's measurements (committed in `8a15271b0` at 19:16 UTC), so the plan's counts predate the resets rather than having been measured with different filters. The export reads ≈16 GB over hours from a store the operator is using. A document reset or rebuilt during that window yields a manifest that matches no production state, for example `document.run = '3'` rows whose points were half deleted, or relations naming purged points. The lab-against-manifest digest (§5) cannot detect this. Today nothing is running: no in-flight task for these three datasets (the only `task` row with `progress < 1` dates from 2026-05-09), and the TCM `visual_graph_task_id` task has stood at progress 0.39 since 2026-08-01. | Before and after the export, record each selected document's `(run, progress, chunk_num, update_time)`, each dataset's `knowledgebase.update_time` and every selection count (text, visual graph, vision, doc meta). Abort if anything changed or any task of the three datasets has `0 ≤ progress < 1` and was updated recently. Fill §1's "(measured at export)" with the export-time numbers, and drop round 1's stale figures. | VERIFIED (production counts and timestamps, read-only) |
| G3 | Medium | §2 L39-40, §4 | A partial import has no recovery path. Step 2 asserts that every target is absent and backs up only `mysqldump` plus a list of collections. The import then creates collections and runs thousands of independent upserts and puts (`UpsertPoints` commits per request, `connector.go:417`). If a batch or a put fails midway, collections, points and objects remain, the re-run refuses because the targets now exist, and restoring the dump does not remove them. (Codex C3.) | Record every resource the import creates (collections, buckets, keys, SQL ids) in an import journal as it goes. Add a scoped rollback that deletes exactly the journaled resources and is bound to the same positive lab proof, or a resume mode bound to the manifest sha256. Write the documents' COMPLETED ingestion records last, after verification. | VERIFIED (plan level; `connector.go:417`) |
| G4 | Medium | §5 L78 | The digest "sorted payload JSON + every named vector's float32 bytes" leaves out the sparse **indices**. The text collection carries two sparse vectors (`sparse`, `text_lexical`, both `modifier: idf`) and the vision collection carries SPLADE `sparse`. A sparse vector is `uint32` indices plus values (`connector.go:205-208`). Copied indices could be permuted or truncated and the digest would still pass. The digest also leaves undefined the multivector row boundaries, the point ordering and the canonical form of payload JSON numbers. (Codex C2.) | Define the digest per point: the point id; canonical payload JSON (sorted keys, numbers in their original form); then, per vector name in sorted order, its kind, the dense float32 bytes, for a multivector the row count and each row, and for a sparse vector `uint32` indices followed by float32 values in index order. Points are ordered by id. | VERIFIED |
| G5 | Low | §3 L59-62 | "A terminal successful ingestion record the way the lab records a finished fork parse" does not name the rows, and the document column map omits `document.parser_config` (`NOT NULL` in the lab). What the lab records, measured on its 12 COMPLETED fork documents: an `ingestion_task` row (`status = COMPLETED`, unique per `document_id`, `pipeline_log_id` → a `pipeline_operation_log` row; `schema` NULL); `task` ledger rows (`task_type = ''`, `progress = 1`) that every inventory row's `task_id` names (689 of 689); and document `progress = 1`, `chunk_num`, `token_num`, `process_begin_at`, `process_duration`. The lab `document` has no `run` column, so the list status comes from `ingestion_task` alone (`dao/document.go:163-167`, `document_list.go:322-325`). Ledger rows are optional, provided the omission is stated: the runner's purge-before-run keys on them (`runner.go:203-212`), but the ingest endpoint skips a COMPLETED document unless `delete` is set (`document_ingest.go:93-96`), and the delete path purges through the guard regardless. The connector path (`sync_document.go:199`) needs a connector that is not copied. Production holds parse ledger rows for every selected document (Psychology 194, TCM 2,264, music 115, all `progress = 1`; the lab `task` table has the same columns minus `chunk_credit`). | Name the record set: `ingestion_task` (COMPLETED; `user_id` = tenant; `dataset_id`; a `pipeline_operation_log` row or `pipeline_log_id` NULL, decided and recorded) and document `progress`/counters from production. Either copy the `task_type = ''` ledger rows, with `chunk_credit` dropped and the inventory `task_id` set to one of them, or record why they are omitted (the reasons above). Set `document.parser_config` to the dataset's component-scoped config, as upload writes it (`document_upload.go:45-50`). | VERIFIED (lab SELECT, production SELECT, code) |
| G6 | Low | §3 L61-64 | Two conditionals that the code already decides. (a) `fork_document_config` exists in both migration lists, and the runner **replaces** the profile config with it (`runner.go:225-233`). Production `document.parser_config` is the fork's per-document snapshot, so the "else dropped" branch would make a lab re-parse run on the dataset config instead. (b) Folders: `GetRootFolder` finds the root as `tenant_id = ? AND parent_id = id` and creates a new one when none exists (`file.go:157-178`). Copying production's self-parented root, `.knowledgebase` and the three dataset folders gives the lab user a consistent tree; re-parenting would need a root that a direct insert never creates. | State: copy into `fork_document_config`; copy the 5 folder rows. Assert that the copied root has `tenant_id` = the tenant and `parent_id = id`. | VERIFIED |
| G7 | Low | §5 L81 | Verification runs vision retrieval "on each dataset" once Q1-d3 is deployed. TCM vision retrieval is refused until Q1-vg is deployed: at HEAD `shapes.go` admits none of `visual_graph_kwd`, `important_kwd` or `from_entity_kwd`/`to_entity_kwd`, and `GatewayRefused` is a `BaseException` (`canonical_query.py:55`) that the `except Exception` at `search.py:707` does not catch. | Order the checks: Psychology, music and TCM text after Q1-d3; TCM vision after Q1-vg. Before Q1-vg, assert the TCM vision refusal as an expected negative. | VERIFIED |
| G8 | Low | §1 L14, §3 | Nothing in the lab owns the lifecycle of the copied visual-graph rows. They carry `source_id` but no `doc_id` and have `available_int: 0`. Go's purge deletes text rows by `doc_id` only (`purge.go:107-110`), and Go has no `visual_graph_kwd` or `source_id` code. After a lab re-parse or delete of a copied TCM document, its relations remain and name vision point ids that no longer exist. The expansion then skips them silently (a missing fetch is a `continue`). The fork's `_purge_document_chunks` keeps them too (`document_service.py:1467-1511`), but the fork rebuilds the graph at batch tail (`_maybe_queue_visual_graph`, `:1698-1752`). The lab cannot rebuild it. | Record the limitation in the plan and the Q1-vg plan: re-parsing a TCM document in the lab degrades its visual-graph neighbours until a lab graph build exists. Comparisons against production use unmodified documents. | VERIFIED (code) |
| G9 | Low | §2 L30, §3 L46-49, §6 | Three gaps in the run mechanics. (a) The MinIO bullet ("`docker exec rf-minio-1 mc`-free path") is garbled. It means a host-side Go client on the published `:9000`. minio-go issues `GET /<bucket>?location=` before its first request unless a region is configured, so the request ledger must admit that read or the client must set the region. (b) The identity steps (`ChangePassword`, login, token) go through the lab API, `ragflow-go-app-api-1` (172.20.0.7). It is on the same internal network and publishes nothing, so these calls must also run from inside the network, and the positive proof does not cover that endpoint. (c) The importer must run "in a container on" `ragflow-go-lab_qdrant-go-private`, a network with `internal: true`. The plan does not say which image runs a `manual`-tier test that needs `build.sh`'s CGO libraries, or how the ≈16 GB export dir is mounted read-only. | State the MinIO endpoint and the region (or admit `?location`). Prove the API endpoint the same way (its container IP). Name the importer's container: a prebuilt test binary in a throwaway container on the lab network, with the export dir mounted `:ro`. | VERIFIED (b, c; `docker network inspect`); SUSPECTED (a; minio-go behaviour not run here) |

## F1-F11 resolved?

| Round 1 | Resolved? | Evidence |
|---|---|---|
| F1 visual graph | Yes | Option (a) was taken. The selector is correct (see the answers below) and the read is left to Q1-vg. Ordering of the TCM checks: G7. Lifecycle: G8. |
| F2 production writes | Yes | Positive identification. Measured: `ragflow-go-lab_qdrant-go-private` is `internal: true` (172.20.0.0/16). MySQL 172.20.0.3 (`@@hostname` `2b54f3d780c3` = the container's hostname; `ragflow_go` exists), Qdrant 172.20.0.2, MinIO 172.20.0.6, none published. Production containers are only on `rf_ragflow-network` (172.18.x). An importer on the internal network cannot reach production at all, and that is the strongest guarantee in the plan. Step 2 asserts absence instead of taking a snapshot. Wording: G9. |
| F3 column maps | Partly | Production-only columns are dropped, the kb config follows the create path, counters are recomputed, and models and identity are specified. The terminal record set and `document.parser_config` are not named (G5); `fork_document_config` and the folders are still conditional (G6). |
| F4 verification | Partly | Every point is digested and every object is hashed. The digest omits sparse indices (G4), and the export has no consistency check (G2). |
| F5 object fields | Yes | `img_id`, `display_img_id` and the thumbnail are named, and a missing object aborts the export. Inventory scope: G1. |
| F6 storage address | Partly | `(document.kb_id, document.location)` is asserted equal to `file.location`. The folder choice is left open (G6). |
| F7 identity | Yes | Direct insert, `ChangePassword`, login and a lab token, with tenant default models from the create path. |
| F8 models | Yes | The `default` instance keeps its id and name. `base_url` `http://model-egress:18080` matches the lab's existing `jina-runtime` instance `extra`. `forkquery`'s resolver does not read `tenant_model_group*`. |
| F9 manual run | Yes | One MySQL route (`docker exec`), and `LAB_IMPORT_CONFIRM` must equal the manifest sha256. |
| F10 invariants | Yes | The plan now cites the `.claude/CLAUDE.md` Boundary, L14 and L18. |
| F11 production load | Yes | Pages of 64 and 256 with a pause between pages, and no payload index. Round 1's "quiet hour" was dropped; G2's before/after check covers the risk that matters more. |

## Answers to the review questions

**(1) Visual-graph selection.** The expansion reads only `visually_similar` **relations**. It runs two
searches on `ragflow_<tenant>` filtered by `kb_id`, `knowledge_graph_kwd = relation`, `visual_graph_kwd = vg1`,
`important_kwd = visually_similar` and `from_entity_kwd` or `to_entity_kwd` ∈ the candidates' figure names
(`search.py:663-676`). It reads `from_entity_kwd`, `to_entity_kwd` and `weight_int`. `neighbor_point_ids` parses
`fig:<doc_id>:<page>:<point_id>` (`visual_graph.py:216-294`), and the neighbours are fetched by point id from
the vision collections (`qdrant_conn.py:1297-1326`; id → `uuid5(NAMESPACE_URL, "ragflow:<id>")`). **Entities are
not read** by Q1. Copying them is harmless and follows the operator's decision; record them as unused by Q1.
Measured in production (read-only, today):
- The selector `source_id ∩ parsed ≠ ∅` selects the **entire** TCM visual graph: 77,430 of 77,430 entities and
  267,974 of 267,974 relations. All 41,237 `visually_similar` relations are selected; all have no `doc_id` and
  `available_int: 0`; `source_id` has one element in 30,254 of them and two in 10,983.
- 195 selected relations have one endpoint in one of 4 documents outside the parsed set (all reset on 2026-10-08,
  `run = 0`). Their 119 distinct neighbour points are **absent in production too**: a has-id scroll of the vision
  collection found 0 of 119, while a positive control found 200 of 200 sampled in-scope endpoints. Production and
  lab therefore skip them identically (`fetched.get(pid)` is None → `continue`). They do consume a neighbour slot
  in both, because `neighbor_point_ids` caps by `max_per_hit` before fetching.
- Every in-scope endpoint is a vision point of a copied document, so `_doc_exists_cache` drops no neighbour.

**(2) Lab document status.** See G5. A finished fork parse in the lab is an `ingestion_task` with status COMPLETED.
Status is not stored on the document.

## Verified clean

- **Production safety of the export.** The plan uses three clients, each with a ledger. MySQL is reached only
  through `docker exec`, with SELECT enforced in code and a read-only session. Qdrant gets only GET, scroll and
  count. MinIO gets only GetObject and StatObject (plus G9a). Nothing writes production.
- **Qdrant version.** Production `qdrant` and lab `qdrant-go` run the same image id (`sha256:92c40506…`). The plan
  still states equality rather than asserting it at run time; a one-line `GET /` comparison would close that.
- **Vision settings.** `SetVisionSettings(ctx, db, kbID, map[string]string)` exists (`fork_profile.go:62`). The lab's
  recorded snapshots use the four keys the plan copies.
- **Purge sweep.** `forkPurgeCandidates` selects only FAILED or STOPPED ingestion tasks (`fork_document.go:296-319`),
  so COMPLETED imports are never swept.
- **Model groups.** Production and lab both have `tenant_model_group*` tables. `forkquery/route/models.go` does not
  read them; they matter only to the model-management UI.

## Tests touched

None. This is a plan review; no code changed.

## Verdict

**SHIP WITH FIXES.** Codex's verdict was DO NOT SHIP, on C1-C3. This review accepts all three, as G1, G3 and G4. It lowers the verdict because each is a plan amendment with a clear fix and no open design choice, unlike round 1's F1 and F2. Round 1's blockers are resolved: the visual-graph choice is made and the selector is
correct, and production is protected by positive identification on an internal network. Before implementation,
amend the plan for G1 (inventory only run-output images), G2 (export consistency check: production is live and
has drifted since round 1), G3 (import journal and rollback) and G4 (a complete digest definition). G5-G9 are
amendments that settle the open conditionals and the run order.
