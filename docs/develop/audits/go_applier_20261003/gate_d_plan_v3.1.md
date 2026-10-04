# Gate D plan v3 — fork-profile dispatch and document lifecycle (2026-10-04)

Supersedes v2 (review_gate_d_plan_v2.md: REVISE). D1 (F1 fix, L16) is committed (`6d3d69650`).
Operator decisions stand: engine route C, per-dataset persisted profile, fail closed.
This is the last plan round before implementation; anything still blocking goes to the operator.

## Sub-gate order
DR (lab runtime) can proceed in parallel with D0; D6 needs both.
D0 profile store + engine adapter → D2 selector/admission → D3 plan + ranges → D4 accounting →
D5 ownership, purge and barrier → DR lab runtime → D6 real-server evidence.

## D0 — Profile store and Qdrant engine adapter
**Profile and fork configuration (V1).** Fork-owned tables, created by Go migration, no change to
upstream entities or to the component-scoped `parser_config`:
- `fork_dataset_profile(kb_id PK, profile, parser_config JSON, create/update times)`. The row is
  written server-side at dataset creation when the operator selects the fork profile (lab
  configuration `fork_profile.default_for_new_datasets`), or by an explicit admin call. Immutable
  while the dataset has documents (enforced on the stored row, not the request).
- `fork_document_config(doc_id PK, kb_id, parser_config JSON)` — the fork's per-document
  parser_config overrides (flat fork keys: `layout_recognize`, `task_page_size`, `pages`,
  `raptor`, `toc_extraction`, `enable_vision_rag`, …).
- Admission, the plan mode and the canonical `task` read these, never upstream `parser_config`.
- Editing them from the UI is a product gate (frontend), recorded as a parity row; until then the
  admin call and the lab bootstrap set them.

**Engine registration hunks (V2), each listed with an invariant (L17):** `engine/global.go` qdrant
case; a `qdrant` config section (URL, timeout) and the lab yaml; `DOC_ENGINE` env validation
(`server/config/environments.go:154-160`); `GetAllConfigs` case (`server/config.go:192-211`);
`internal/engine/qdrant` package doc no longer says "not a DocEngine".

**Per-method contract (V3/K8)** — every DocEngine method is classified; nothing is silently
unsupported:
- Native, fork shapes pinned against vendored `qdrant_conn.py`: `Ping`; `ChunkStoreExists`
  (returns errors, never swallows them — divergence from `index_exist`, V7); `DeleteChunks` with
  conditions `{doc_id}`, `{kb_id}`, `{id: [...]}` (id-scoped for `chunk.go:1351`, V4);
  `GetChunk`; the bounded `Search` shapes the lifecycle reaches (rerun/delete compile-type and
  image-reference reads: `knowledge_compile_status.go:67`, `document_parse.go:189-190`,
  `document_crud.go:318,420`) implemented as filtered scrolls; metadata store on
  `ragflow_doc_meta_<tenant>` (dense `[0.0]`, payload `{id, kb_id, meta_fields}`, ids via
  `_to_qdrant_point_id`, replace-or-delete+insert updates) with every caller's condition shape
  pinned (`{id}`, `{doc_id}`→`{id}`, `{id:[...]}`, KB-scoped enumeration for summary/flattened
  APIs — V5/K7); `DropChunkStore`/`DropMetadataStore` for tenant/kb scope (admin user delete).
- Refused with `ErrUnsupported` and a parity row each: content-bearing `InsertChunks`/
  `UpdateChunks` (sidecar + gateway only), retrieval `Search` (query seam, later gate), memory
  (`memory_message_service.go:357-362`), skills (`skill_indexer.go`), tenant `CreateChunkStore`
  API (refused explicitly), chunk list/edit UI (product gate).

## D2 — Selector and admission
- Branch in `defaultRunDocumentTask`: a `fork_dataset_profile` row ⇒ `runForkDocument`, never the
  canvas path; canvas pipelines refused in fork datasets.
- Admission = explicit allowlist of **observed** (parser_id, layout) pairs (V11): naive+Docling,
  naive+DeepDOC (outline PDF trials). Plus the fork's own predicates run in plan mode
  (`is_vision_enabled_for_doc`, `toc_extraction`, `raptor.do_raptor`, compilation templates, LLM
  extras, mother chunks, artifact enrichment, visual graph): any ⇒ permanent error naming the
  stage ⇒ FAILED. Each refusal is a parity row with its owning gate.

## D3 — Plan and per-range execution
- Plan mode runs vendored `queue_tasks` with recording adapters, including Go-supplied
  `DocumentService.get_chunking_config` and `get_composite_model_name_by_id` (V10) from the D0
  tables and the tenant model records.
- Per range, in order: canonical mode → **object inventory row written before each Put** (K3) →
  object Put (generation re-checked) → index mode through the in-process gateway → range ledger
  `task` row (`chunk_ids` checkpoint).
- Availability: the index-mode adapter for `DocumentService.get_by_id` reads the document status
  live through a gateway endpoint at insert time (fork semantics; V14).
- `ApplyForkCanonical` becomes the object-only applier; its row-write path and the tests that pin
  it (`fork_canonical_test.go:58-93`, `fork_canonical_chain_test.go:75`) are rewritten with L4.
- Metadata deltas merged per range in range order; `PipelineResult.Metadata` is nil afterwards so
  `docState.apply` does not merge twice (V14).
- Progress spec and recorded divergences as v2 (plus the `progress_msg` and
  `artifact_enrichment_version` reset divergences — C11/C12).

## D4 — Accounting
As v2 (absolute; TOC/RAPTOR unreachable while refused); CANONICAL.md text corrected.

## D5 — Ownership, purge and barrier
- **Run ownership lease (K1).** A per-document Kvrocks lease (`forkrun_<doc_id>`, owner = ingestor
  instance + delivery, renewed like the Gate C+B collection lock, `AcquireWithin`/`Renew`/`Owned`)
  covers pre-run purge, ranges, accounting and the fork part of settlement. A delivery that cannot
  acquire it Nacks (redelivery later) and does nothing. Every Go mutation and every gateway
  admission checks `Owned()`; loss ⇒ Stop + compensate + permanent stop of this delivery.
- **Collection lock** is taken by the gateway only around schema and migration-state mutations
  (create, PATCH, payload index, state writes); point writes need only the document lease, so
  documents of one tenant index concurrently.
- **Barrier (V9/K2) = the range ledger rows (SQL)**, as in the fork: a FAILED/STOPPED fork
  document keeps its range rows until the purge succeeds; the purge deletes them last.
  Re-queue/rerun is refused while rows remain: hunks before `clearDocumentParseResults`
  (`document_parse.go:90`) and in `createAndEnqueueWithKBCache` (`ingestion_task_service.go:597`).
- **Purge retry sweep:** at ingestor startup and periodically, documents with ledger rows and a
  terminal FAILED/STOPPED task are purged (under the document lease). No Kvrocks TTL marker.
- **Purge content:** text points by doc, vision points by doc (per-dataset and legacy collections),
  metadata, objects = inventory ∪ `img_id`/`display_img_id` from text and vision points, then
  document counts zeroed with the KB decrement (L16 shape; F2), then ledger rows. Idempotent.
- **Upstream paths (K5/K6/V4):** one hook interface on the document service; for fork datasets
  the hook replaces the engine-data section at the top of: `clearDocumentParseResults`,
  `deleteDocumentFull`, `RemoveDocumentKeepFile` (purge first, failure propagated), parser-change
  reset (`document_parse.go:431`), dataset delete (`dataset/crud.go:681`, kb-scope purge),
  `tenant.go:407`, `connector.go:1249`. `chunk.go:1351` (selected chunk ids) uses the id-scoped
  native delete plus those chunks' images, never the document purge. Pin per path.
- Restart semantics and divergences as v2.

## DR — Lab runtime (V12/K9), before D6
- **App image:** the Go server built in the offline builder plus native libs, DeepDoc `.ort`
  models, ORT, dictionary/wordnet, cl100k — from the already prepared builder resources; startup
  verified per mode (`--api`, `--ingestor`) with the binary's help and a real start.
- **Sidecar execution model:** a long-running `vision-runner` container on the lab internal
  network (no Docker socket anywhere). It accepts one job per request and runs each job in a fresh
  child process with the existing `canonical_bootstrap` guards (read-only root, per-job tmpfs,
  process recording, egress only to the model forwarder for index jobs). Isolation drops from
  per-job container to per-job process inside a dedicated container — recorded as a divergence
  from the Gate C+B trials and an invariant.
- **Bootstrap:** migrations, an admin user and tenant, an embedding provider pointing at the egress
  forwarder (local Jina, no key), a fork-profile dataset.

## D6 — Real-server evidence
Scenarios as v2 (1–8), entered through the real API and NATS. The oracle for the multi-range PDF
is an **operator decision**: (a) a read-only export of an existing production document's text
points from production Qdrant (touches production data read-only, like the earlier weight-cache
hash check), or (b) the vendored fork's own multi-task path run in the sidecar (proves
orchestration, not production parity).

## Invariants
L4 rewritten; L17 engine registration hunks + per-method contract; L18 profile tables and
immutability; L19 admission allowlist + fail-closed predicates; L20 plan = fork code; L21 range
ledger, inventory-before-put, barrier; L22 run lease, generation fence, collection-lock scope;
L23 purge content and hook paths; L24 runner execution model.

# v3.1 — round-3 fixes folded in (review_gate_d_plan_v3.md: PROCEED WITH PLAN FIXES)

## D0 blockers resolved in text
**Complete per-method contract** (N8, C2). Any condition shape not listed returns ErrUnsupported.
| Method / call | Class | Note |
|---|---|---|
| `Ping`, `GetType` ("qdrant") | native | health checks green |
| `ChunkStoreExists`, `MetadataStoreExists` | native | return errors, never false-on-error |
| `DeleteChunks {doc_id}`, `{doc_id:[...]}`, `{kb_id}`, `{id:[...]}` | native | id-scoped for `chunk.go:1351` |
| `DeleteChunks {knowledge_graph_kwd, kb_id}` (`handler/dataset.go:858`) | refused | graph is a deferred parity row |
| `GetChunk` | native | |
| bounded lifecycle `Search` shapes (compile types, image refs) | native scroll | |
| retrieval `Search` | refused | query seam |
| `InsertChunks` | refused | sidecar + gateway only |
| `UpdateChunks {id:[...]} available_int` (`wiki_refresh.go:39-60`, availability toggle) | native | payload-only, fork semantics (`available_int` set on text points of the doc) |
| `UpdateChunks` rename with Go `title_tks` | refused | Go tokens differ from the fork's; parity row (rename needs a sidecar re-tokenize) |
| `SupportsPageRank` / `UpdateChunks {kb_id} pagerank` (`dataset/update.go:254,376`) | native if the fork stores `pagerank_fea` as payload (pin against vendor), else refused + row | resolved in D0 by reading the vendor |
| metadata `Create/Insert/Update/DeleteMetadata/DeleteMetadataKeys/Search(doc and kb scope)/Drop` | native | fork shape; all caller condition shapes pinned |
| `FilterDocIdsByMetaPushdown` | returns nil | nil = "not pushed down"; empty slice would mean "no matches" |
| `DropChunkStore`, `DropMetadataStore` | native | tenant/kb scope |
| admin user delete | native purge incl. vision collections/points (N9/C7) | |
| memory, skills, tenant `CreateChunkStore` API, chunk list/edit UI | refused | parity rows |

**Profile persistence protocol** (C1, N10): the kb row and the `fork_dataset_profile` row are
written in one transaction at the only create site (`dataset/crud.go:202`); a per-dataset lock
(the existing document-parse / dataset update lock or a Kvrocks lease) excludes uploads while a
profile changes; both tables join `dataModels` and `autoMigrateRuntimeModels` in `InitDB`
(`dao/database.go:406`); profile/config rows are deleted on dataset, document and user delete.
Go-only tables: AGENTS.md shared-schema rules do not apply (reviewer and Codex agree).

## Folded into D5 (resolve within the sub-gate)
- N1: take the run lease in `handleTask`'s RUNNING case, before `PrepareValidatedRun`, owner token
  unique per received delivery.
- N2/C3: on lease contention renew like `renewDuplicateHandle` (or delayed Nak ≥ lease TTL), never
  a plain Nak; the sweep also reaps orphaned RUNNING fork tasks whose lease expired.
- N4/C4: hold the collection lock for the whole index job while the collection is not ready
  (create/initialize/migration); point writes only after readiness; drop/migration protocol keeps
  point writes out.
- C5: `Gateway.Compensate` re-checks lease ownership (or compensation is left to the purge when
  ownership is lost).
- C6: `deleteDatasetEngineData` and `deleteConnectorDocumentChunks` return errors; their callers
  stop before deleting the ledger.
- N7: barrier = FAILED/STOPPED task AND ledger rows remain; checked before `DeleteIfTerminal`
  (`document_parse.go:165`) and in `createAndEnqueueWithKBCache`.

## DR runner — needs an operator decision (CANONICAL.md amendment)
Proposal from N5/C8/C9/N6: two long-running runners, no Docker socket.
- canonical runner: network none, reached through a Unix socket on a shared volume; per-job work
  directory (job-unique Docling output dir; no shared `/tmp/docling`); PID/memory limits per
  container; one job at a time per runner process slot.
- index runner: on a network with only the Go gateway and the egress forwarder; the gateway gains
  per-attempt routing and a per-attempt secret.
- `visioncanonical` gains a socket transport beside the local-executable caller (one transport
  path for the server; the local caller stays for tests only if still needed — otherwise removed).
