# Gate V — vision points (plan v1, 2026-10-07)

Research: `vision_points_map.md` (file:line anchors for every fact used
here). Standing rules: L1–L24 (`../../go_lab_rebase_prompt.md`), the seam RFC, `CANONICAL.md`.
Operator goal (L11): implement the fork's vision ingestion at 100%, Go the single applier, the
seam narrow, upstream mechanisms where they work.

## Outcome

A PDF in a fork-profile dataset with `enable_vision_rag` on ingests in the lab exactly as the fork
does: text chunks (Gate D), then per range the fork's vision units (page, region, structural),
encoded by the same Jina v4 runtime and SPLADE model, stored as Qdrant points in
`ragflow_<tenant>_<kb>_vision` plus page/crop images in the dataset bucket. Every write passes
the Go gateway; every failure leaves nothing (inv #1, #89); purge, rerun, delete and status
toggle cover vision (inv #3, #4).

## Scope

In: PDFs on the naive/general parser (already the only admitted plan shape), DeepDOC and Docling
layouts, `vision_sparse_mode` `sentence_transformers` and off, quantization none/int8/binary,
`vision_token_pool`, `vision_global` as the dataset sets them.

Still refused (fail closed, unchanged message naming the stage): `artifact_enrichment`,
`visual_graph`, `toc`, `figure_description`, `llm_extras`, `parent_chunks`, RAPTOR, structure
compile; reflowable (non-PDF) vision; chunk edit/switch/delete on documents that have vision
points (refused with a named reason until the chunk-lifecycle gate); changing a dataset's vision
settings while its vision collection exists (refused until the settings gate). Retrieval of vision
points is the query-seam gate; acceptance here is by readback.

## Design

### V1 Seam: the fork's vision step runs inside index mode, unchanged
Index mode already runs the fork's embed → create_idx → insert for a range through the gateway.
The fork runs vision in the same task right after the text insert
(`task_executor.py:3092-3144`). Index mode calls the same vendored function after its insert, with
the same arguments the fork passes (task row, effective parser config as
`_effective_vision_parser_config` resolves it, range, the Go-validated canonical chunks). Rendering,
unit building, encoding, `image2id` and `QdrantConnection.create_vision_idx`/`insert` run as fork
code; only adapters change, as for text. Rejected: vectors in the JSON result (a range can exceed
the 64 MiB result cap; it would move `_make_point` out of fork code); a separate sidecar mode (a
second process per range repeats imports and model loads, and splits one fork task into two
compensation scopes).

Region units read their crop bytes with `id2image(chunk.img_id)`. Index mode has no storage
reader. Go passes the range's canonical objects (already validated and stored by Go in this run)
into the index request as an authorized read snapshot keyed by `bucket-key`; the adapter serves
`id2image` from it and refuses any other key.

### V2 Gateway: one attempt, two collections
- The attempt gains `VisionCollection` = `ragflow_<tenant>_<kb>_vision`, derived by Go.
  `ordinaryCollection` stays as is for the text collection; a separate predicate admits exactly
  the attempt's vision collection. The legacy tenant-wide `ragflow_<tenant>_vision` is never a
  write target (the fork writes only per-dataset; inv #4 legacy is read/delete only).
- Create: the body must equal the schema Go's `qdrant.InspectVisionCollection` accepts for the
  dataset's settings (two multivector vectors, `hnsw_config.m=0`, optional `vision_global` with
  m=16, quantization per `vision_quantization`, `on_disk`, one IDF sparse vector `sparse`, no
  `text_lexical`, `on_disk_payload`). An existing collection whose schema does not match is
  refused as the fork refuses ("stale schema"), never repaired. Create runs under a per-collection
  Kvrocks lock, as the text create does (`fork_document.go:72-80`).
- Upsert: each point's payload `doc_id`/`kb_id` equal the attempt's; `page_num_int` inside the
  range; `source_chunk_ids_kwd` ⊆ the attempt's canonical chunk ids; the storage id equals
  `uuid5(NAMESPACE_URL, "ragflow:" + <unit id>)` with the unit id taken from the payload (`id`)
  and of the fork's xxh64 hex shape; `img_id`, when present, equals `<kb_id>-<unit id>` of an
  object this attempt stored; vector names and dimensions equal the collection's. Every id is
  journalled before forwarding. Batch limits as the fork sends them (≤4 points, ≤24 MiB).
- `available_int`: mirror the fork exactly (units carry 1; the fork does not apply document
  status to vision points at insert). If the document is disabled at insert this differs from text
  rows; record it as fork defect F-V-1 if confirmed, do not "fix" it in the lab.
- Compensation deletes journalled ids in both collections and the attempt's stored objects.

### V3 Page and crop images
`image2id` puts PNGs with bucket = kb_id, key = unit id. New gateway route `/objects/put`: the key
must be a unit id of this attempt's document shape, the body a PNG within a size cap; Go writes the
inventory row before the put (as canonical objects do, `runner.go:240-257`), then puts. Purge reads
the inventory, so an orphan from a crash between put and upsert is still removed.

### V4 Models
- `vision_retrieval_id` resolves through the same provider-instance tables as the embedding
  model: extend the fork model resolver with a vision-retrieval lookup (factory, name, api_base,
  `profile`, `runtime_model_name`); the request carries a credential-free config, the key stays in
  `/run/secrets/model-api-key`.
- Endpoint allowlist: the sidecar admits the vision runtime host:port. In the lab it is the same
  jina egress as the embedding model (`ragflow-go-egress-jina-egress-1`), so the allowlist gains no
  host unless the configs differ; if they differ, it admits both resolved pairs.
- SPLADE `naver/splade-v3-distilbert`: copied read-only from production's HF cache (exact snapshot
  revision production loaded) into `.runtime/vision/hf-cache`, run on CPU in the sidecar
  (`DEVICE=cpu` is already set). No hub download, no new egress. Recorded in the provenance
  manifest.

### V5 Lifecycle and purge
- `EnginePurger` gains the Qdrant vision store: `CleanupDocument` over the per-dataset and legacy
  names, with the fork's kb-less retry for legacy points; page images through the inventory.
  Reparse, delete, dataset delete, file delete and connector sync all use this one path (L24).
- Status toggle: the Go availability update gains the fork's vision step
  (`update_vision_doc_availability`) for documents with vision points.
- Accounting: vision points never change `chunk_num`/`token_num` (L16/L19 unchanged; pinned).

### V6 Budget and memory
Vision runs inside the range's index call (3 h bound) under the attempt's locks. Measure peak RSS
for an O2 range with SPLADE on CPU before the live gate; if it exceeds the 12 GiB container, stop
and report rather than lowering batch sizes away from the dataset's settings.

## Invariants (into the rebase prompt with the code)
- L25: vision runs as fork code inside index mode; the gateway admits exactly the attempt's
  per-dataset vision collection, the fork's schema and scope-checked points; images go through
  `/objects/put` with inventory first.
- L26: the purge covers vision points (per-dataset and legacy) and page images.
- Pins: gateway create/upsert/object checks (each mutation-checked), purge, availability toggle,
  accounting, the refusals listed under Scope.

## Acceptance
1. Unit tier: gateway vision routes and refusals, resolver, purge, toggle; every new pin
   mutation-checked. Sidecar tests in the lab runtime.
2. Self-consistency (D6 method): a recording of an O2 range (pages 97–108, DeepDOC, vision on,
   sparse on) equals what the lab stored, point by point and object by object, apart from vectors
   from the GPU runtime, which are compared by tolerance (below). Two recordings bound the run to
   run variance (DeepDOC text varies per F-D6-2; vision units derived from varying chunks vary with
   them; page units do not).
3. Production oracle O2 (doc `a01897d88c2011f183980f225967c07d`, revision `b086aeef2`): for pages
   97–132, unit counts per kind and page equal production's; payload fields equal production's
   except fields added after `b086aeef2` (`source_pdf_sha256`, `source_region_provenance`) and
   ids (which hash the doc id); page-unit dense vectors cosine ≥ 0.999 to production's for the
   same page (same runtime model); sparse top-k term overlap reported (CPU vs CUDA), not gated.
4. Lifecycle live: rerun-with-delete, delete, status toggle, cancel mid-vision, and a forced
   encode failure each leave the expected state (no vision points, no images, no text after a
   failure; availability flipped after a toggle), verified by Qdrant and MinIO readback.
5. Review: gpt-6.1-sol on this plan, then on the diff.

## Operator decision needed
- GPU runtime use: lab vision ingestion sends page images to the production `jina-hf-runtime`
  `/pooling` on the shared RTX 3090 (egress approved 2026-10-03 for this runtime). Accept, with
  lab ingestion of vision limited to one range at a time? Or schedule it off-hours, or provision a
  lab-owned runtime?
