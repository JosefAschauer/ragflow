# Gate V — vision points (plan v3.1, 2026-10-07)

Supersedes v2 after gpt-6.1-sol round 2 (`review_gate_v_plan_v1.md`, "Round 2": DO NOT SHIP,
R2-1..R2-14, verified; one claim corrected: production runs SPLADE on CUDA, `torch.cuda` true in
`ragflow_test`). v2 superseded v1 (18 findings). Research: `vision_points_map.md`.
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
Index mode calls the vendored vision step after its text insert, as the fork's default executor
does: the refactored `TaskHandler` path (`TE_RUN_MODE=0`, L9; `task_handler.py:1023-1052`), not
the legacy `do_handle_task` (R2-10). It cannot run on today's inputs (review 1); v3 adds:

Request fields (`canonical_index.py` `REQUEST_FIELDS`, strict):
- `source`: the PDF bytes, carried as the canonical request carries them. `MAX_INPUT` is the
  base64 of `MAX_SOURCE` plus 8 MiB (`canonical.py:21-22`); the vision fields below are small, so
  the budget holds only because object bytes do not travel in the request (R2-2). The Python and Go
  caps stay paired and the boundary is pinned (largest source plus maximal vision fields admitted,
  one byte more refused).
- `vision_model_config`: credential-free config of the `vision_retrieval` model, resolved by Go
  (V4), with a strict field set and no `id` (R2-9).
- `object_keys`: the (bucket, key) list of the range's canonical objects Go validated and stored
  this run. Bytes are read through a read-only gateway route `/objects/get` that serves only these
  keys (R2-2).

Adapters (each named, each pinned):
- `settings.DOC_ENGINE_QDRANT` is true inside index mode (the sidecar clears the environment).
  This changes a global the text path also reads, so the Gate D text readback (s1, O1/O2 Docling
  self-consistency) is re-run after the change.
- `get_vision_model_config_by_name` for `LLMType.VISION_RETRIEVAL` returns
  `dict(vision_model_config, api_key=<model key file>, model_type="vision_retrieval")`, as
  `canonical_index.py:229` does for embedding (R2-1: `model_instance` reads `api_key`). Legacy
  `tenant_vision_retrieval_id` refs (tenant_llm, carry `id`, usage accounting hits SQL) are refused
  with a named reason (R2-9). Any other model lookup is refused.
- `STORAGE_IMPL.get` reads `/objects/get` for `object_keys` only and raises `SideEffectDenied` for
  any other key (`id2image` swallows `Exception`, not `BaseException`; review 13), so a refusal
  fails the task instead of dropping region units. `STORAGE_IMPL.put` goes to `/objects/put` and
  returns a non-None value as the real store does, because `image2id` fails closed on None
  (`base64_image.py:118-131`; R2-11). Both pinned.
- `settings.QDRANT.sparse_model` stays `{}` in index mode (pinned): the flag above must not switch
  on text sparse vectors, which production configures as `token`.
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
  writes it (review 3), size within the per-object cap. Inventory row first (idempotent per key),
  then put; the object joins the attempt's compensation set (review 8). `/objects/get`: read-only,
  only the attempt's `object_keys`.
- `VisionUnits` is an admission superset: the fork drops native-prose pages and regions and units
  whose crop fails, so the stored set may be smaller; equality is checked in acceptance 3. The
  structural-id port copies the fork's `str()`/`int()` coercions, index counting, surrogatepass
  encoding and duplicate block ids (`task_executor.py:625-663,781-812`), with adversarial pins
  against fork-computed ids (R2-12).
- Journal keyed by (collection, storage id); compensation deletes journalled ids in both
  collections and all objects put by the attempt (review 8).
- `available_int`: mirrored exactly; every vision unit carries 1 and the vision insert skips
  `_apply_document_availability` (verified by review). Recorded as fork defect F-V-1: a document
  disabled at insert gets enabled vision points until its next status toggle.
- Locks: the tenant lock `forkindex_ragflow_<tenant>` spans the index call, so vision creates need
  no second lock (review 15). The operator's at-most-one-range rule for the shared runtime is a
  lab-wide Kvrocks lease `fork_vision_runtime`, held by a range only while its vision step runs
  (acquired by Go before the index call when the range has vision, renewed, released after);
  a second range waits (R2-4). Pinned with two tenants.
- Vision settings on an existing collection: Go stores the create-time vision settings
  (quantization, token pool, global, sparse mode and model) with the dataset's fork profile when
  the collection is first created, and refuses a range whose effective settings differ, naming
  the setting (R2-8). The fork itself would accept the change silently (`qdrant_conn.py:1032-1071`);
  the refusal is a recorded deviation until the settings gate ports the fork's side effects.

### V3 Failure and atomicity
A failed or cancelled range is compensated by the gateway journal (text, vision, objects of that
attempt). Earlier completed ranges of the same document are removed by the runner's purge on
failure, the next run's pre-run purge, or the 30 s sweep (L24, including the recorded
RUNNING-orphan deviation). "Leaves nothing" holds after that sweep, not instantly (review 7);
acceptance reads back after it, including a test where a later range fails.

### V4 Models
- Go resolves `vision_retrieval_id` by name through the provider-instance tables, with `profile`
  and `runtime_model_name`; legacy `tenant_vision_retrieval_id` refs are refused (R2-9); the
  credential stays in `/run/secrets/model-api-key`.
- SPLADE `naver/splade-v3-distilbert`: copied read-only from production's HF cache, `refs/main`
  snapshot hash recorded and pinned in the provenance manifest (review 16); runs on CPU in the
  sidecar (the fork's device selection; `DEVICE=cpu`). No hub download, no new egress. Done
  (`splade-weights.txt`: 10 files sha256-identical, offline load 6.9 s, 1.4 GiB). Any other
  `vision_sparse_model_id` is refused by name (R2-3). Production runs SPLADE on CUDA, so lab sparse
  values differ from production's (acceptance 4).

### V5 Lifecycle and purge
- `EnginePurger` gains the vision store. Per-dataset collection: `CleanupDocument`. Legacy
  `ragflow_<tenant>_vision`: a narrow primitive that deletes by `doc_id` without the `kb_id` filter
  when the collection exists (the fork's kb-less retry; review 9). Image refs from the payloads of
  both collections plus the inventory (review 14).
- Dataset delete drops the per-dataset vision collection under the guard
  (`DropVisionCollection`) and removes the dataset's legacy points (review 10).
- Status toggle: a Go primitive `SetVisionDocAvailability(kb, doc, available)` sets
  `available_int` on the document's points in the per-dataset collection and, when it exists, the
  legacy collection with the fork's retry without `kb_id` (`document_service.py:120-150`); tested in
  both directions (R2-13).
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
3. Oracle = the current vendored fork, recorded without the lab's adapters (R2-7). The recording
   harness runs the vendored fork's own `TaskHandler` path for the range in the lab Python runtime,
   outside the sidecar boundary: the fork's real `QdrantConnection` and `STORAGE_IMPL` against a
   throwaway Qdrant and MinIO started for the recording (internal network, no lab or production
   data), the same doc/kb/tenant ids as the lab document so unit ids match, and a model config
   written by hand from production's provider-instance row (read-only), not from Go's resolver.
   The DB lookups the fork makes are served by a fixture that holds exactly the rows the range
   needs, recorded in the evidence. Only the Jina runtime and SPLADE are shared with the lab run.
   The lab stores the same range through sidecar + gateway; then, for one O2 range (pages 97–108,
   Docling, because DeepDOC varies per F-D6-2) and one DeepDOC range (secondary):
   - unit id sets equal (not only ⊆ `VisionUnits`); payloads equal field by field; object keys and
     JPEG bytes equal;
   - dense and late vectors equal exactly (calibration: identical page images give
     bitwise-identical vectors, `runtime-calibration.md`);
   - sparse vectors (R2-5): both sides run SPLADE on CPU in the same image. Calibrate first by
     encoding the range's unit texts twice in two processes; if bitwise equal, require equality;
     otherwise require identical index sets and a value bound set from that calibration.
   The DeepDOC run is judged against a recording of the same parse (its canonical chunks are the
   recording's input), so F-D6-2 does not enter.
4. Drift witness against production O2 (revision `b086aeef2`, DeepDOC, SPLADE on CUDA; R2-6),
   compared with the lab's DeepDOC run for pages 97–132:
   - checks that hold if the port is right: page-unit JPEG bytes (production objects read-only)
     and page-unit dense/late vectors, which do not depend on the layout engine given equal DPI
     and autocrop settings; a difference is attributed (render library version, upright landscape
     encoding after `b086aeef2`) or reported UNRESOLVED;
   - attributed, not gated: region and structural unit counts and payload fields, with the classes
     layout variance (F-D6-2), fork commits after `b086aeef2` (vision_provenance, native-prose page
     dropping, `vision_context_only_b`, `navigation_kind_kwd`, upright landscape encoding, new chunk
     ids), and SPLADE CUDA vs CPU for sparse values.
5. Lifecycle live: rerun-with-delete, delete, dataset delete, status toggle, cancel mid-vision, a
   forced encode failure in the first and in a later range; Qdrant and MinIO readback after the
   sweep.
6. The spawned PDF renderer runs under `isolate()` (pinned; it never has).
7. Review: gpt-6.1-sol on this plan, then on the diff.

## Parity backlog opened by this gate
VISUAL (image) documents through vision; reflowable and adaptive-scope vision; chunk
edit/switch/delete on vision documents; vision settings changes on existing collections;
`artifact_enrichment` and `visual_graph` (separate gates).

## Round-3 amendments (v3.1; review round 3: SHIP WITH FIXES)

These supersede the sections above where they differ.

- R3-1 Input budget: index mode gets its own cap, paired in Python and Go: base64(`MAX_SOURCE`) +
  64 MiB (the canonical result cap the `chunks` field can carry) + an 8 MiB envelope. The full
  serialized request is pinned at the boundary (admitted at the cap, one byte more refused).
- R3-2 / R3-3 Acceptance-3 oracle (replaces the harness described in acceptance 3): an unadapted
  fork run, replayed. The vendored fork's own `TaskHandler` runs the whole range (parse, text,
  vision) in the lab Python runtime against a throwaway MySQL, Redis, Qdrant and MinIO started for
  the recording on an internal network (`DOC_ENGINE=qdrant`, `settings.QDRANT` equal to the lab's,
  `init_settings` from a recorded service conf). Seeded rows (tenant, KB, document, File2Document,
  task, provider/instance/model rows for the text embedding and the vision model, system settings)
  are hand-copied from production read-only with credentials replaced by the lab key, and recorded
  in the evidence; the task is built by hand and recorded. The oracle is that store: chunks, objects,
  text points, vision points. The lab side replays the recorded canonical chunks and objects through
  Go's `indexRange` (sidecar index mode + gateway) in a `manual`-tagged Go test, so both sides vision
  the same chunks and unit ids are comparable by construction; then the stores are compared as in
  acceptance 3. For the live lab runs (Docling) the precondition "lab chunk set equals the oracle's"
  is checked and rests on Gate D self-consistency. The harness runs with `OMP_NUM_THREADS`,
  `OPENBLAS_NUM_THREADS`, `MKL_NUM_THREADS` = 2 as `isolate()` sets them (R3-9), only while no lab
  vision range is in flight (R3-6), lives under `vision_sidecar/` as harness code (vendor tree
  unmodified), and its tests carry `manual` (R3-11).
- R3-4 Settings record: the create-time snapshot is stored in a fork-owned column of
  `fork_dataset_profile` (removed with the profile on dataset delete). The gateway writes and checks
  it under the tenant lock immediately before the create PUT, and checks it before every upsert. The
  compared keys are exactly those that change the collection schema or the stored vectors:
  `vision_quantization`, `vision_sparse_mode`, `vision_sparse_model_id`, `vision_retrieval_id`.
  `vision_token_pool` is not compared (no schema effect). `vision_global` is not a setting: the
  `vision_global` vector exists when the document's `vision_search_stages >= 3`; it is per document
  and admitted as the fork creates it. An existing vision collection without a record is refused by
  name.
- R3-5 Acceptance 3 adds a `vision_search_stages = 3` range with an exact comparison of the
  `vision_global` vector.
- R3-6 Lease order inside `Index()`, one cancel context: L24 run lease → `fork_vision_runtime` →
  tenant lock. The vision lease is held for the whole index call of a range that has vision (the
  predicate is a plan-mode flag set where `canonical_plan.py:285` decides vision). Waiting is bounded;
  a timeout fails the range before any write, with a named reason.
- R3-7 A model key stored as `api_key_payload` is refused by name.
- R3-8 Admitted model refs: only a `vision_retrieval_id` with at least two `@`
  (`model@instance@provider`); everything else is legacy and refused.
- R3-10 The vision step receives the same `chunks` object the insert mutated (pinned).
- R2-13 The status toggle needs a narrow filtered payload write on the vision collections (the text
  `UpdateChunks` and `Scope.validate` do not serve it).
