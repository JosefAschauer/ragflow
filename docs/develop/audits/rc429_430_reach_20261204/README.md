# RC-429 / RC-430 lab reach trace (2026-12-04)

Handover (f) item 2b. Question: can a canonical-mode sidecar path run the vendored `QdrantConnection.update`
(`vision_sidecar/vendor/rag/utils/qdrant_conn.py:1769`) so that it resurrects a point Go deleted (RC-429), or can a
sidecar whole-point writer race a Go writer and restore a stale field (RC-430)? Code read; nothing run.

## Guards (the class rests on these, not on "no callers")

G1. **Sidecar processes reach Qdrant only through a Go gateway.**
- The socket allowlist is `_CONNECT_ALLOW`, filled only by `allow_endpoint` (`canonical_bootstrap.py:106-115`).
- Index mode admits the gateway and the model endpoints, never Qdrant (`canonical_index.py:1042-1055`). Enrich, vg and
  abstain do the same through their own `endpoints` (`canonical.py` run_*_mode). Query and answer admit the start
  frame's `allow` list; answer also admits the lab database.

G2. **Mode by mode:**

| Mode | Connection | Write surface | Citation |
|---|---|---|---|
| parse | `settings.docStoreConn = Closed()` | none | `canonical_bootstrap.py:603` |
| plan | `DeniedDocStore` | none | `canonical_plan.py:132`, `:237` |
| query | `docStoreConn = Closed()` | none; the retrieval connection goes through forkquery | `canonical_query.py:615`, `internal/forkquery/gateway.go:142-158` |
| answer (and probe, which runs no `qdrant_connection`/`docStoreConn` of its own) | forkquery gateway (`canonical_answer.py:340`) | read only (routes GET, PUT /index answered without forwarding, POST points/query/scroll/by-id) | `internal/forkquery/gateway.go:142-158` |
| index, enrich, vg | forkindex gateway | the route table below | `internal/ingestion/forkindex/gateway.go:647-676` |
| abstain | forkindex gateway, `Abstain` attempt | object reads only | `gateway.go:420-425` |
| enrichment dry run | forkindex gateway | read allow-list only | `gateway.go:414-419` |
| validate, admit | no Qdrant connection | none | `grep -l 'qdrant_connection\|docStoreConn'` over `canonical_validate.py`, `canonical_admit.py`, `canonical_probe.py`: no match |

G3. **forkindex refuses whatever no route matches** (`gateway.go:874-884`). Enrichment-only routes are refused on
other attempts (`:886`), and visual-graph-only routes outside a vg attempt (`:891`).

G4. **The payload-only branch of `update` never lands in the lab.**
- That branch calls `client.overwrite_payload`.
- In qdrant_client 1.18.0, the version in the lab image (`/lab-python/.../qdrant_client-1.18.0.dist-info`, read in
  `ragflow-go-app-ingestor-1`), that call is `PUT /collections/{c}/points/payload` (`points_api.py:399-400`).
- No forkindex route admits `PUT …/points/payload`; only `POST` (set_payload, enrichment stamps) is admitted. It is
  refused at G3.

G5. **The upsert branch is admitted only for the attempt's own points:**
- canonical chunk ids with this attempt's kb/doc and the expected availability (`checkUpsert`, `gateway.go:1105`);
- this range's vision units (`checkVisionUpsert`, `visiongateway.go:251`);
- the enrichment attempt's groups, and the TOC point;
- on a visual-graph attempt, **dataset-scoped** vg1-marker rows (no doc_id, `source_id` within the dataset), every
  mutation forwarded inside the vg Fence (`checkVisualGraphUpsert`, `visualgraph.go:218`; `forwardFenced`,
  `gateway.go:1000-1013`).

G6. **The document-scoped deletes that take the fork run lease are ordered after a live run.** A live run refuses
the guard, and the caller fails with nothing changed (`purge.go:323-337`, invariant L24). Those deletes are:
- `deleteDocumentFull` (`document_crud.go:286-299`) and `RemoveDocumentKeepFile` (`:357`);
- `clearParseResults` (`document_parse.go:436`) and `PrepareForkReparse` (`document_reparse.go:39`);
- `CheckReset` (`fork_document_update.go:303`) and `deleteConnectorDocumentChunks` (`connector.go:1300`);
- the file deletes (`file_delete.go:110`, `:221`; `file_folder.go:726`) and the user delete (`user_delete.go:540`).

G6 does **not** cover two deletes. Neither gives RC-429's shape, because neither involves `update`:
- `ChunkService.RemoveChunks` (`internal/service/chunk/chunk.go:1366-1413`) deletes by doc_id (delete_all) or by ids,
  with no lease and no fork gate. The fork insert retries its upsert (`qdrant_conn.py:1755-1767`). An upsert that
  committed but lost its response can be re-sent after such a delete, which recreates the points. The retry still
  returns the earlier error, so the attempt fails and compensation runs (`forkrun/sidecar.go:366ff`): the
  recreation is transient. This is a separate insert-path candidate (prod twin: `rm_chunk` during a parse).
- `deleteDataset` snapshots the document ids (`dataset/crud.go:533`), leases only those (`:542`), and then drops the
  vision collection (`:599`) before the late-document recheck. A document created after the snapshot can lose
  vision output while its run is live. Reach is PLAUSIBLE; this is a separate candidate.

## Call sites

`update_callers_reach.md` lists the vendored call sites (29 rows; the `document_service.py` pairs share a row) of the docstore `update` (Sonnet subagent, AST call graph
plus chain reading).
- None is reached from a canonical-mode entry. Each row names the furthest caller.
- The ingest-side sites (`visual_graph.py:2724`, `chunk_post_processor.py:944`, `task_handler.py:1288`) are payload-only.
  Even if reached, they would be refused at G4, not raced.
- Lead check: `codegraph callers refresh_depicted_in_for_kb` lists test callers only, and vg mode enters at
  `canonical_vg.py:455`.

## Result

- **RC-429 → D (lab).** The class rests on G4 and G5 and on the absence of any canonical caller (table):
  - G4 refuses every payload-only write of `update`;
  - G5 limits its upsert to the attempt's own points, or to dataset vg rows inside the Fence;
  - no canonical-mode path calls `update` at all.
  
  G6 is supporting evidence, not the basis.
- **RC-430 stays C, provisional, with a named lab residual. The residual is in the insert, not in `update`:**
  - **The sidecar reads the document status at each insert, not once:**
    - the text rows at `chunk_service.py:335` (`_apply_document_availability`);
    - the vision points at `task_executor.py:1809` (`_document_disabled`);
    - the TOC point through `insert_chunks` (`post_processor.py:143`).
  - **Gateway handling:** it answers each status read live and caches the latest value (`serveDocumentStatus`,
    `forkindex/state.go:216-234`, wired at `forkrun/runner.go:954-959`). Its checks then admit only points that carry
    that value (`checkUpsert` and `expectedAvailability` `:1256`, `checkVisionPoint`). Go creates a new gateway for
    each range (`runner.go:946-970`).
  - **Two Go status writers take no run lease and run no running-task check:**
    - `BatchUpdateDocumentStatus` (`internal/service/document/document_dataset_update.go:35-162`; route
      `router.go:380`). With `chunk_num == 0` (first parse) it writes no store at all (`:114`).
    - `updateDocumentStatusOnly` (`document_parse.go:997-1025`, no `chunk_num` guard), called from
      `UpdateDatasetDocument` (`document_dataset_update.go:462`) and from the fork PATCH
      (`fork_document_update.go:197-212`). The PATCH takes the lease only when it also resets.
  - **The race:** a toggle between an insert's status read and its upsert leaves the points with the old
    `available_int`. Points written before the toggle keep the old value, and nothing re-applies availability after the
    attempt:
    - `DocumentStatus` is used only at `runner.go:959`;
    - no reconcile runs at range completion (`store.go:62`) or at document finalisation (`fork_document.go:279`).
  - **Contrast:** the Go-native pipeline re-reads the status right before its index write (`stampDocumentAvailability`,
    `internal/ingestion/task/pipeline_executor.go:646-658`). That is a ready model for the fix.
  - **Effect:** a document disabled during its fork parse can show up in retrieval, and the reverse. Mixed
    availability across ranges is PLAUSIBLE.
  - Prod twin: the fork's `_apply_document_availability` at insert start against the unlocked toggle. Prod's RC-430
    already lists the ingest insert as an unlocked writer.
  - The whole-point RMW clobber itself does not occur in the lab: Go writers are key-scoped (RC-430 entry), and G4/G5
    hold for the sidecar.

Not verified at runtime: the residual is a code read; no race was reproduced.

## Review

sol r1 (gpt-6.2-sol): Codex REVISE; the agent rated it APPROVE WITH CHANGES (`review_sol_r1.md`). The classes stand. Applied:
- F1/F2: G6 narrowed, with two separate candidates named;
- F3/F4: the toggle writers, and the read timing;
- F5: the G5 vg wording;
- F7: the row count, and the dataset_nav branch.

The lead re-checked F1 and F3 in the code: `RemoveChunks` has no fork guard, the insert retry loop exists, and so does
`updateDocumentStatusOnly`.
