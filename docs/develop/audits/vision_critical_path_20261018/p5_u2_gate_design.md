# Design: U2, the source bound with a large-source gate (P5, 2026-11-09, v3)

Operator decision 2026-11-09: one large document at a time, the plan included (the first of the two options in
`p5_bounds_design.md` "Review"). Enumeration: `p5_enum_source_bound.md`. This design replaces the blocked U2 section
of `p5_bounds_design.md`. v2 folds in the sol review (`p5_review_u2_gate_design.md`, F1-F9), v3 round 2
(`p5_review_u2_gate_design_r2.md`, R2-1 to R2-7).

## Claim and scope

At most one **fork-profile** source above 128 MiB is held by the ingestor at a time, and every fork path that reads
a source is covered. Non-fork datasets are out of the claim (F1): their pipeline reads whole sources through
`FetchBinary` (`component/parser.go:675-686`, `chunker/pdfcrop_cgo.go:40-45`, uncapped `Get` in
`document_storage.go:47-58`). They are bounded today only by the 128 MiB upload cap, which this design does not
change; a connector can store more (SharePoint default 256 MiB, `syncer/connector/sharepoint.go:44`). Recorded gap,
pre-existing, upstream code: no TCM or fork dataset takes that path. It goes into the execution ledger at the
merge (R2-7).

## Hard facts

- Two fork paths read a source: `Runner.Run` (`forkrun/runner.go:254`) and `EnrichmentBackfill.Queue`
  (`forkrun/enrichment.go:776`), whose only caller is `ResolveMarker` (`enrichment_marker.go:157`) from the marker
  pass. Enrich and visual-graph requests carry no source (review: confirmed).
- `Run` keeps the source and its base64 (`src`) alive from `runner.go:254-264` until it returns: the plan and every
  canonical and index range get `src`. The ranges run one after another (`runner.go:326, 340`), each a child
  process that holds its own copies.
- `Run` runs under the document's run lease, taken at delivery (`ingestion_service.go:584`), after the task is
  already RUNNING and its document reset (`ingestion_service.go:596, 647`).
- The broker redelivers after `AckWait` 60 s with back-off, at most 16 times (`engine/nats/nats.go:95-104,
  277-285`): about 14 minutes in all. A large run takes hours, so the gate waits inside the run. The heartbeat
  keeps the message alive for the whole wait (InProgress; the stream has no MaxAge).
- Slotted locks (`forkrun/slot_lock.go`) over Kvrocks keys exist; `SlotLock.Shared(ctx, 1)` is the single lock on a
  base key, renewed (`lease.go hold`); a lost lease cancels the context. The Kvrocks lock is not FIFO.
- The TCM dataset parses with DeepDOC (`layout_recognize` unset): Docling's `/tmp` source copy is not on its path.
  The ingestor's `/tmp` is a 1 GiB tmpfs counted against its 20 GiB limit.
- Stored large sources: four TCM PDFs, 198-270 MB; the largest is 270,257,515 bytes.

## G1: the large-source gate (Go)

- Job: a lab-wide lease `fork_large_source` (one holder, `SlotLock.Shared(ctx, 1)` on the ingestor's Kvrocks, as
  the vision lease) held by any fork path that reads a source larger than `largeSource = 128 MiB` (today's bound),
  from before `SourceBytes` until the path drops the source.
- `Run`: takes it right after the profile and defaults reads, before `SourceBytes`, when `doc.Size > largeSource`;
  holds it until `Run` returns; the rest of the run uses the gate's context. Lock order: run lease, gate, vision
  lease, tenant lock (L26 gains one step; review: no holder of a later lock takes the gate, no cycle). Before the
  wait, an Info log line names the document and the gate. Wait: `LargeSourceWait = 48h`.
- `Run` failure states (F3, F5): only `ErrLeaseUnavailable` from the gate becomes `ErrLargeSourceBusy` ("another
  large document held the large-source gate for 48 h; re-run"), and the task fails with **no fork-output write**
  (no purge, no ledger, no point, no object). The task's own start writes (RUNNING, the document reset, the logs)
  are already made, as for any failure before the plan today. A stop during the wait returns the context error
  (STOPPED), a lost run lease returns as a lost lease (redelivery), as at `sidecar.go:186-196`. A lost **gate**
  lease (R2-1): the gate's context is a child of the run context, and Plan and Canonical return a bare
  `context.Canceled`, which `runTask` (`ingestion_service.go:944-948`) would record as a user stop. `Run` therefore
  returns every error through `leaseError(gateCtx, err)`, so a lost gate is `errLeaseLost` (redelivery).
- `Queue` (F2): when `doc.Size > largeSource`, tries the gate once (wait 0) before `SourceBytes`, holds it through
  the plan and releases it when `Queue` returns; errors also pass `leaseError(gateCtx, err)`. Not free →
  `ErrLargeSourceBusy`, which wraps neither `errLeaseLost` nor `ErrNotAdmitted`, so it misses every earlier case of
  `ResolveMarker`'s switch (`enrichment_marker.go:157-174`). `ResolveMarker` gains the case
  `errors.Is(queueErr, ErrLargeSourceBusy)` → `MarkerLeft`, nil, placed **before** `case attempts+1 >=
  MaxEnrichmentRetries` (`:175`), so neither the exhaustion nor the count after the switch is reached. A marker
  waits as long as a large run holds the gate, and is never exhausted by it.
- Queue's wiring (R2-2b): `EnrichmentBackfill.LargeSourceLock`, set where the backfill is built
  (`service/fork_enrichment.go:268`) from the same Kvrocks lock as `Runner.LargeSourceLock`. A nil lock with a large
  document returns `ErrLargeSourceBusy` (left, not counted, and logged once per pass), never a counted error.
- Cost (F4, accepted by the operator's choice): each large `Run` waiting for the gate holds one of the 5 workers.
  The re-admission is one large document at a time (operator procedure, M below), so at most one worker waits.
  With more queued large tasks the non-FIFO lock can starve one; it fails with `ErrLargeSourceBusy` after 48 h.
- Known edge (review NOTE): the gate is keyed on `doc.Size`; admission stats the object (`admit.go:363`) and `Run`
  compares the size after the read (`runner.go:260`), so a row understating its object fails after one ungated
  read. Not changed.
- Wiring: `Runner.LargeSourceLock func(key string, wait time.Duration) Lock`, set in `fork_document.go` as
  `VisionLock` is. A nil lock with a large document fails the run before `SourceBytes`.
- Pins (one per cell): small source, gate not taken; large, gate taken before `SourceBytes` and released after
  `Run` returns, on success and on failure; a second large `Run` waits, then proceeds; the wait expiring gives
  `ErrLargeSourceBusy` with no purge, ledger or sidecar call; a stop during the wait gives the context error; a
  lost gate lease during a range gives `LeaseLost(parentCtx, err)` true and `errors.Is(err, context.Canceled)`
  false; `Queue` large with the gate held gives `ErrLargeSourceBusy` and no plan call; `ResolveMarker` over 4 passes
  with the gate held leaves the marker with `retry_count` 0, and from `retry_count = MaxEnrichmentRetries-1` leaves
  it (not exhausted); `Queue` with a nil lock and a large document gives `ErrLargeSourceBusy`; `Run` with a nil lock
  and a large document refused before `SourceBytes`. Mutants: drop the size test; release the gate before the
  ranges; move the busy case after the exhaustion case; drop the `leaseError` wrap.

## G2: the bound (Go and Python, with G1 in the same diff)

- Job: `maxSource` and `MAX_SOURCE` = 512 MiB = 536,870,912 (the smallest power-of-two MiB above 270,257,515).
  Derived caps follow by formula: `maxRequest`/`MAX_INPUT` 724,216,492; `maxIndexRequest`/`INDEX_MAX_INPUT`
  791,325,356; the stdin read; `DOC_MAXIMUM_SIZE`; `ChatModel.InputLimit` (follows `maxIndexRequest`, a read bound).
- `RLIMIT_FSIZE` (F7) is decoupled: its own constant `MAX_FILE = 512 MiB`, today's value. `4 * MAX_SOURCE` would be
  2 GiB, beyond the 1 GiB tmpfs. The limit is per file and the tmpfs is shared: a Docling source copy of up to
  512 MiB fits once; a Docling run that writes a file above 512 MiB fails with SIGXFSZ, named in the bootstrap
  comment. The TCM dataset does not use Docling.
- Unchanged: `DefaultMaxDocumentUploadBytes` (the TCM files are already stored); the per-object and per-range
  bounds.
- Pins (F6): `vision_test.go:277-279` and `test_canonical_index_vision.py:181-183` move to the new numbers;
  `document_reparse_test.go:630-636` moves its error text and its refusal fixture to 536,870,913; a new literal pin
  of 536,870,912 on both sides ties `maxSource` to `MAX_SOURCE`; `largeSource < maxSource`;
  `test_canonical_query.py:1433` pins `MAX_FILE`. The comments naming 128 MiB or 254,454,444 (`sidecar.go:28-29, 39`,
  `canonical.py:18`, `canonical_index.py:34`) change with it. `test_canonical_enrich.py:188` allocates MAX_INPUT+1
  bytes, about 724 MB (R2-6): the lab-image test run needs about 1.5 GB more.
- Failure state: a source above 512 MiB is refused at admission as today, with the new number.

## M: measurement (after deploy)

- Claim: one large fork source of up to 512 MiB runs beside four busy ordinary workers within the 20 GiB limit with
  a 4 GiB margin, and its `/tmp` use stays within the tmpfs.
- Load (F8a, R2-5a): the 270 MB PDF plus a queue of ordinary TCM documents (3-93 MB) at least four deep for the whole
  window: a loop re-queues a finished ordinary document so four workers stay busy; no other large task queued.
- Window (F8b, R2-4): from the gate's acquisition until `Run` returns (source read and base64 included), vision
  ranges included; peaks are reported per call kind (plan, canonical range, index range with vision), a child's
  kind read from its `canonical.py` mode argument in `/proc/<pid>/cmdline` (R2-5c).
- Reads (F8d, F8e): every 200 ms, the ingestor cgroup's `memory.current` and `memory.stat` (`anon`, `shmem`,
  `file`, `kernel_stack`, `pagetables`, `slab_unreclaimable`, `sock`); each sidecar child's `VmHWM` and `VmRSS` from
  `/proc/<pid>/status` (no code reports them); `/tmp` usage (`df`).
- Control: the same reads with the ordinary queue alone, same depth.
- Scaling (F8c, R2-5b): the extrapolated peak is the control's peak plus the large run's increment over it (anon +
  shmem) scaled by 512 MiB / 270,257,515; the report marks it extrapolated.
- Failure state (R2-3): a measured or extrapolated non-reclaimable peak (`memory.current` minus `file`) above
  16 GiB, or `/tmp` above 768 MiB, stops the
  re-admission of the other three; the design goes back to the operator (a lower bound, fewer workers beside a large
  one, or source streaming). No partial raise.
- Then the other three large PDFs are re-admitted one at a time, each after the previous one completed.

## Order and verification

G1 and G2 in one diff (G2 without G1 would admit four large sources at once), reviewed by sol, one astra pass on G1's
lock order and failure mapping only. `docker/go-lab-test.sh` for `forkrun`, `service` and `internal/service/document`;
the lab-runtime modules `test_canonical`, `test_canonical_index_vision`, `test_canonical_query`; `vendor_tool.py
verify`. Deploy with the post-parse checklist; then M.

## Implementation and review (2026-11-09)

`a1f53ff1c` (G1, G2) and the review fixes. Sol: SHIP with fixes (`p5_review_u2_diff_sol.md`: two stale rebase-prompt
passages and the L26 wording fixed, the lost-run-lease pin requires an error). Astra, one pass on G1's lock lifecycle
and failure mapping: SHIP (`p5_review_u2_diff_astra.md`). Recorded gaps, none a regression in the gate's mapping:
- A Kvrocks error (not contention) on `Queue`'s single gate try is a counted marker attempt, as any other transient
  store error there.
- While a large `Run` waits (up to 48 h) it holds its run lease: delete, re-parse or purge of that document is
  refused as busy meanwhile; a user stop still ends it.
- `holdSplit` tolerates a failed renewal for `ttl - renewEvery` (4 min), so two gate holders can briefly overlap
  after a Kvrocks fault (pre-existing, every `hold` lease).
- A re-run of an indexed large document that fails `ErrLargeSourceBusy` leaves FAILED plus the prior ledger, so the
  purge sweep removes the prior index, as for every failure before the plan (pre-existing).
