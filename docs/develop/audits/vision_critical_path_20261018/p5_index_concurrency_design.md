# Design: concurrent fork index calls per collection (P5 throughput, 2026-11-08)

Operator (2026-11-08): the P5 TCM parse projects about 100 h, "100h is not acceptable". The operator ordered the
production reranker stopped so the GPU has room, and approved the proposed fixes. v2 folds in the sol design review
(`review_concurrency_design.md`, BLOCK, F1-F7). Round 2 is the astra pass on the diff.

## Hard facts

- One index call at a time lab-wide. A vision range holds `fork_vision_runtime` (one holder, operator decision
  2026-10-07, L26) and then the tenant lock `forkindex_<collection>` for its whole index call
  (`internal/ingestion/forkrun/sidecar.go:171-209`). All TCM documents share one collection. On the CPU, index calls
  finished back to back, about one every 2.5 min.
- Enumeration: `scratchpad/enum_index_lock.md` (2026-11-08). The tenant lock is the only thing serializing these
  operations across documents:
  - the gateway's collection-wide schema routes: `PUT`/`PATCH /collections/<c>`, `PUT .../index`, `PUT .../vectors/<v>`,
    and `/state` writes (`forkindex/gateway.go:567-595`, `state.go:41-80`);
  - its per-document point writes, compensation, checkpoint and objects.

  Rollback and Compensate delete only journalled ids; filter deletes are enrichment-only. Checkpoints are per task.
  TOC ids are per document. The LLM cache is keyed by model and prompt (review, verified clean).
- Other holders of the tenant lock: enrichment for its whole call (`enrich.go:278`), the visual-graph build (lazy,
  `visualgraph.go:171, 330`), the settings route (try-acquire 5 s, `fork_vision_settings.go:73, 251`), and
  `tools/golabforkindex/main.go:187`, which has its own Kvrocks client.
- On a ready collection, the fork's ensure path sends exactly one mutation per text call: `_ensure_text_indexes` →
  `PUT /collections/<c>/index` for `content_with_weight` (`qdrant_conn.py:869-884`, `canonical_index.py:792`). It
  turns any error into a WARNING. `_ensure_sparse_schema`, `ensure_filter_indexes` and `create_vision_idx` on an
  existing collection only read. `TextLexicalMigrator.ensure_schema` writes only on its creation branch.
  `internal/forkquery/gateway.go:585 answerIndex` already answers that PUT locally when the live index matches.
- The shared Jina runtime is one uvicorn worker, `HF_RUNTIME_MAX_BATCH_SIZE=1`, about 0.36 s of GPU per image.
  Production runs up to 5 range tasks at once (`MAX_CONCURRENT_TASKS` default 5).
- The settings fence: under the tenant lock a settings change cannot commit (`sidecar.go:210-214`).
- Phase 1 (sidecar on the GPU, `ee50005d6`) is deployed: about 0.6-1.65 GiB of GPU memory and about 3.5 GiB peak RSS
  per sidecar, measured at 2 workers.

## Decision rules

- With one slot (`index_slots: 1`, `vision_slots: 1`), keys and lock events are today's. Every existing pin stays
  unchanged.
- A shared holder never changes the collection schema. Under shared, the gateway answers the ensure PUT locally when
  the live schema already matches, and refuses every other schema mutation.
- An exclusive holder excludes every shared holder, whatever slot count any process is configured with.

## Units

| Unit | Job | Failure state |
|---|---|---|
| U1 slotted lock | `forkrun.SlotLock`. Slot 0 is the existing key, slot i > 0 is `key#i`, i < `MaxSlots` (a fixed constant, 8).<br>**Shared(n)**, n ≤ MaxSlots: wait while the writer-intent key `key#intent` is held; try slots 0..n-1 without blocking; poll until the wait bound; hold one slot.<br>**Exclusive**: take `key#intent`, then slots 0..MaxSlots-1 in ascending order, then release the intent once all are held. It is independent of the local n (F3).<br>Every slot (and the intent) is renewed from the moment it is acquired. One combined context is cancelled with the lost-lease cause if any of them lapses, including during acquisition (F5). Release frees everything taken. | Not acquired within the wait: the existing `ErrLeaseUnavailable` / `ErrVisionRuntimeBusy`, before any write. A partial acquire releases what it took. |
| U2 index modes | `ProcessSidecar.Index` takes the vision lease shared over `vision_slots`.<br>For the tenant lock it reads a new predicate, `collectionReady`: the text collection exists and the migration state is `complete`; for a vision range, the vision collection also exists and its create-time settings are recorded. Any read error or missing part is false (F2).<br>False: exclusive. True: shared, then the predicate is read again under the hold. If it is now false, release and take exclusive (F7).<br>The gateway gets the hold's mode. Under shared:<br>- `PUT .../index` is answered locally (200, without forwarding) only when the live `payload_schema` has that field with the identical schema, as in `forkquery.answerIndex`; otherwise it is refused (F1).<br>- Every other schema mutation (create, sparse patch, vectors, `/state` write) is refused with a named, retryable refusal, before any settings Record step (F7). | A refused schema mutation raises in the fork. Text points written before it are compensated by their journalled ids. Redelivery re-runs the range, and the predicate is false, so it runs exclusive. |
| U3 exclusive holders | Enrichment, the visual-graph lease, the settings route and `tools/golabforkindex` take the tenant lock with `Exclusive` (all MaxSlots plus the intent). | As today: busy refusal or wait. |
| U4 pins (both tiers that apply) | - With one slot: today's event sequences; the existing tests unchanged.<br>- Two shared calls of one collection hold at once; a third waits.<br>- Exclusive waits for both, then excludes them. A pending exclusive blocks new shared callers (F4).<br>- An exclusive holder configured with 1 slot still excludes shared holders on `key#1` and `key#2` (F3).<br>- A slot that expires during the acquisition cancels the hold (F5). A partial acquire leaves nothing held.<br>- Under shared: a matching ensure PUT is answered locally, a mismatching one is refused, and a create is refused before any Record step.<br>- A not-ready collection takes exclusive. A predicate that flips under shared escalates.<br>- Mutation-test the slot loop, the intent check, the shared/exclusive choice and the local answer. | `bash build.sh --test ./internal/ingestion/forkrun/... ./internal/ingestion/forkindex/... ./internal/service/dataset/...` |
| U5 docs | Amend L26: the order is unchanged and a hold is shared or exclusive. Record the 2026-11-08 operator decision beside the 2026-10-07 one. Correct the stale comments: "D5 narrows" at `fork_document.go:99-100`, and "serializes the fork's collection create and readiness steps" at `sidecar.go:138-139`. Deploy note: api, ingestor and admin restart together with the same binary; the lab tool is rebuilt (F3). | same commit |

Lab values: `index_slots: 3`, `vision_slots: 3`, `concurrent_workers: 5`, sized from the measured per-sidecar peaks
(5 × 3.5 GiB RSS within 20 GiB; 5 × 1.65 GiB GPU within the free GPU memory while the reranker is stopped). Expected:
the Jina GPU (about 2.8 images/s) is the ceiling.

Lock order is the same for every holder: run lease (L24), then vision (when the range has vision), then tenant,
released in reverse. An exclusive Index call for a vision range holds one vision slot while it waits for the tenant
lock, as today (F6). Shared holders hold one slot of each lock. Exclusive holders take the intent first and then
ascending slots. So no cycle.

## Verification

U4 green. One mutation per rule. After the deploy:
- 3 index calls in flight, shown by overlapping ranges in the task log;
- the Jina request rate;
- 0 shared-mode refusals on the TCM collection after its first range;
- the log scan.

The settings route refuses while ranges run, as today.
