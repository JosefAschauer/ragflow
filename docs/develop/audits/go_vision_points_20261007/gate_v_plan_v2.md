# Gate V — vision points (plan v2, 2026-10-07)

Supersedes v1 after gpt-6.1-sol review (`review_gate_v_plan_v1.md`: DO NOT SHIP, 18 findings, all
verified against the vendored fork and the lab code). Research: `vision_points_map.md`.
Operator decisions (2026-10-07): the lab shares production's `jina-hf-runtime` with at most one
vision range in flight; production is idle now. Read-only access to production is always
permitted.

## Outcome

A PDF in a fork-profile dataset with `enable_vision_rag` on ingests in the lab as the vendored
fork does: text chunks (Gate D), then per range the fork's vision units (page, region,
structural), encoded by the Jina v4 runtime and SPLADE, stored as points in
`ragflow_<tenant>_<kb>_vision` plus JPEG page/crop images in the dataset bucket. Every write passes
the Go gateway and is tied to this document's exact unit ids. Go owns cleanup and cancellation.
Purge, rerun, delete, dataset delete and status toggle cover vision.

## Scope

In: PDFs on the naive/general parser, DeepDOC and Docling layouts, `vision_sparse_mode`
`sentence_transformers` and off, quantization none/int8/binary, `vision_token_pool`,
`vision_global`, as the dataset sets them.

Refused, fail closed with a reason naming the stage: `artifact_enrichment`, `visual_graph`, `toc`,
`figure_description`, `llm_extras`, `parent_chunks`, RAPTOR, structure compile; sparse modes
`bm25`, `fastembed`, `minicoil` (review 17); VISUAL (image) documents and reflowable/adaptive-scope
vision (parity backlog, below); chunk edit/switch/delete on documents with vision points; changing a
dataset's vision settings while its vision collection exists. Retrieval is the query-seam gate.

## Design

### V1 Seam: the fork's vision step inside index mode, with every input named
Index mode calls the vendored vision step after its text insert, as the fork's task does
(`task_executor.py:3092-3144`). It cannot run on today's inputs (review 1); v2 adds:

Request fields (`canonical_index.py` `REQUEST_FIELDS`, strict):
- `source`: the PDF bytes, carried as the canonical request carries them, counted against the
  existing `MAX_INPUT` budget (checked; the source cap `MAX_SOURCE` already bounds it).
- `vision_model_config`: credential-free config of the `vision_retrieval` model, resolved by Go
  (V4).
- `object_snapshot`: the range's canonical objects Go validated and stored this run, keyed by
  `bucket` and `key`, for `id2image` of region units.

Adapters (each named, each pinned):
- `settings.DOC_ENGINE_QDRANT` is true inside index mode (the sidecar clears the environment).
  This changes a global the text path also reads, so the Gate D text readback (s1, O1/O2 Docling
  self-consistency) is re-run after the change.
- `get_vision_model_config_by_name` / `get_model_config_by_id` for `LLMType.VISION_RETRIEVAL`
  return the request's `vision_model_config` (no SQL); any other model lookup is refused.
- `STORAGE_IMPL.get` serves only `object_snapshot` keys and raises `SideEffectDenied` for any other
  key (`id2image` swallows `Exception`, not `BaseException`; review 13), so a refusal fails the
  task instead of dropping region units. `STORAGE_IMPL.put` goes to the gateway `/objects/put`.
- Progress: the vision step receives the bound task progress callback (`ctx.progress_cb`), as in
  the fork, mapped to the index mode's progress channel (review 1: raw `progress` raises).
- Cleanup and cancel: Go owns both. `cleanup_partial_document_index` is replaced by an adapter that
  re-raises the original error untouched (no DB, no store calls; review 2: the fork's version would
  hit the DB guard and replace the real error). `has_canceled` stays Go's: the gateway refuses
  mutations of a cancelled attempt, and the runner purges.
- `endpoints()` returns the vision runtime's host:port as a second pair when it differs from the
  embedding model's (lab: same jina egress, so no new pair).

### V2 Gateway
- The attempt gains `VisionCollection` (`ragflow_<tenant>_<kb>_vision`, derived by Go) and
  `VisionUnits`: the exact id set Go computes for the range (review 5), using ports of the fork's
  id functions, pinned against fork-computed ids:
  - page units: pages in the 1-based interval (from_page, to_page] (review 18), from doc id and page;
  - region units: from the canonical chunk ids of the range;
  - structural units: from the canonical chunks' `source_blocks_json` block ids.
- Create body: equal to what qdrant_client 1.18 sends for the dataset's settings (null fields
  omitted): `vision_dense`/`vision_late` multivector (MaxSim, cosine, `hnsw_config.m=0`),
  optional `vision_global` (m=16), quantization per `vision_quantization`, `on_disk`, sparse
  `sparse` (IDF), `on_disk_payload`, no `text_lexical`. An existing collection is judged by the fork
  code itself through the read-only GET (the fork accepts any collection with the two
  multivectors); the gateway does not add Go's stricter `InspectVisionCollection` check (review 11).
- Upsert: ≤4 points per request and the existing 64 MiB body cap (review 12); storage id =
  `uuid5(NAMESPACE_URL, "ragflow:" + payload.id)` with `payload.id` ∈ `VisionUnits`; `doc_id`,
  `kb_id` equal the attempt's; `source_chunk_ids_kwd` ⊆ canonical chunk ids; vector names and
  dimensions as created; `img_id`: page and structural units `<kb_id>-<unit id>` of an object this
  attempt put; region units the canonical chunk's own `img_id` and `display_img_id` (review 4).
- `/objects/put`: bucket = kb_id, key ∈ page/structural `VisionUnits`, body JPEG as `image2id`
  writes it (review 3), size within the per-object cap. Inventory row first, then put; the object
  joins the attempt's compensation set (review 8).
- Journal keyed by (collection, storage id); compensation deletes journalled ids in both
  collections and all objects put by the attempt (review 8).
- `available_int`: mirrored exactly; every vision unit carries 1 and the vision insert skips
  `_apply_document_availability` (verified by review). Recorded as fork defect F-V-1: a document
  disabled at insert gets enabled vision points until its next status toggle.
- Lock: the existing tenant lock `forkindex_ragflow_<tenant>` spans the index call, so vision
  creates need no second lock; it also serializes fork ingestion per tenant during GPU encoding,
  which enforces the operator's one-range-at-a-time rule (review 15).

### V3 Failure and atomicity
A failed or cancelled range is compensated by the gateway journal (text, vision, objects of that
attempt). Earlier completed ranges of the same document are removed by the runner's purge on
failure, the next run's pre-run purge, or the 30 s sweep (L24, including the recorded
RUNNING-orphan deviation). "Leaves nothing" holds after that sweep, not instantly (review 7);
acceptance reads back after it, including a test where a later range fails.

### V4 Models
- Go resolves `vision_retrieval_id` (name first, then `tenant_vision_retrieval_id`, as the fork)
  through the provider-instance tables, with `profile` and `runtime_model_name`; credential stays in
  `/run/secrets/model-api-key`.
- SPLADE `naver/splade-v3-distilbert`: copied read-only from production's HF cache, `refs/main`
  snapshot hash recorded and pinned in the provenance manifest (review 16); runs on CPU in the
  sidecar (the fork's device selection; `DEVICE=cpu`). No hub download, no new egress.

### V5 Lifecycle and purge
- `EnginePurger` gains the vision store. Per-dataset collection: `CleanupDocument`. Legacy
  `ragflow_<tenant>_vision`: a narrow primitive that deletes by `doc_id` without the `kb_id` filter
  when the collection exists (the fork's kb-less retry; review 9). Image refs from the payloads of
  both collections plus the inventory (review 14).
- Dataset delete drops the per-dataset vision collection under the guard
  (`DropVisionCollection`) and removes the dataset's legacy points (review 10).
- Status toggle: the fork's `update_vision_doc_availability` step for documents with vision points.
- Accounting: vision never changes `chunk_num`/`token_num` (pinned).

### V6 Budget and memory
Vision runs inside the range's index call (3 h). Peak RSS measured for one O2 range with SPLADE on
CPU before the live gate; above the 12 GiB container limit, stop and report.

## Invariants (into the rebase prompt with the code)
- L25: vision runs as fork code inside index mode; named adapters only; Go owns cleanup/cancel.
- L26: the gateway admits only the attempt's vision collection, the fork's create body, and points
  and objects whose ids Go computed for the range; journal and compensation span both collections
  and the objects.
- L27: the purge and dataset delete cover vision points (per-dataset and legacy) and images.
- Pins: id ports vs fork ids; every gateway check; each adapter; purge; toggle; accounting;
  every refusal under Scope. Each mutation-checked.

## Acceptance
1. Unit tier and sidecar tests in the lab runtime; every new pin mutation-checked.
2. Gate D text readback re-run after the `DOC_ENGINE_QDRANT` adapter (s1, O1/O2 Docling
   SELF-CONSISTENT).
3. Oracle = the current vendored fork (review 6). Recordings of an O2 range (pages 97–108; Docling,
   because DeepDOC varies per F-D6-2; one DeepDOC range as a secondary run) equal what the lab
   stored point by point and object by object: ids, payloads, object bytes exactly; vectors within
   a tolerance calibrated beforehand from repeated encodes of the same pages on the runtime
   (production idle), not a guessed floor.
4. Drift witness only: production O2 (revision `b086aeef2`) for pages 97–132, unit counts per kind
   and page and payload fields, each difference attributed to a fork commit after `b086aeef2`
   (vision_provenance, native-prose page dropping, `vision_context_only_b`, `navigation_kind_kwd`,
   upright landscape encoding, new chunk ids) or left UNRESOLVED.
5. Lifecycle live: rerun-with-delete, delete, dataset delete, status toggle, cancel mid-vision, a
   forced encode failure in the first and in a later range; Qdrant and MinIO readback after the
   sweep.
6. Review: gpt-6.1-sol on this plan, then on the diff.

## Parity backlog opened by this gate
VISUAL (image) documents through vision; reflowable and adaptive-scope vision; chunk
edit/switch/delete on vision documents; vision settings changes on existing collections;
`artifact_enrichment` and `visual_graph` (separate gates).
