# Design v3: a fork document's canonical ranges run ahead of its in-order index (P5, 2026-11-09)

Input: enumeration `p5_enum_range_parallelism.md` with its r1 corrections. Review round 1 (sol, Codex BLOCK, verified
SHIP WITH FIXES, `p5_review_range_design_r1.md`): v2 answers findings 1-10 (marked D-n). Round 2 (sol, SHIP WITH FIXES, `p5_review_range_design_r2.md`): v3 folds
F1-F5 in (marked R2-n). Reviews are closed; remaining risk is listed under the gaps.

## Hard facts

- `fb0d696d` (3.9 MB, 1,006 pages, 168 ranges): lab about 100 s canonical (Docling) + 40 s index per range, one after
  another (`runner.go:360-394`): 6.6 h. Observed during that run: one core busy, GPU 0 %, although canonical is a
  GPU mode (`canonical_bootstrap.py:245`, device mapped). Production: about 70 min, at most 125 s per range on average.
- Index is already serialized: `index_slots` 1, `vision_slots` 1, and the Jina runtime runs one forward pass at a time.
  Parallel index gains nothing today and brings the shared-id and compensation hazards (enumeration r1, 2-4).
- Canonical range k needs nothing from range k-1. A later canonical cannot change what an earlier index reads for
  ranges that share no page (review r1 "verified clean": the index reads objects by its attempt's key set, checkpoints
  are task-scoped, settings and LLM cache belong to the index stage, the canonical child has no network or ORM).
- Shared canonical state: the Docling working copy `/tmp/docling/<source name>` and the 1 GiB `/tmp` tmpfs.
- Ingestor: 8 CPUs, 20 GiB, 5 workers (one document each); CPU sidecar parse peak about 3.3 GiB RSS.

## Claim

With look-ahead canonical calls, a lone large Docling document runs at about the index rate (`fb0d696d` about 1.9 h
instead of 6.6 h). What is written, and in which order, stays as today; documents without free look-ahead slots run
exactly as today and never wait for one.

## Units

**U1 — per-call Docling directory (sidecar `canonical_bootstrap.py`; Go `forkrun`).** In canonical mode only (D9),
Go passes the directory per call (R2-1: `isolate()` runs before the request is read, so the child cannot derive it
from the request): a per-call copy of the canonical `Command` carries `FORK_CANONICAL_WORKDIR=/tmp/docling/<ledger
id>` (the ledger id is hex). `isolate()` reads it before `os.environ.clear()`, accepts only that exact shape
(`/tmp/docling/` + hex), creates it, writes the inert config inside it, and sets `DOCLING_OUTPUT_DIR` to it, still as
the `os.environ.update` keyword (pin `test_q1e_prod.py:883-893`). Without the variable (other modes, the harness)
`/tmp/docling` as today. Cleanup is owned by Go, not the child (D6: SIGKILL, SIGXCPU and the OOM killer skip Python
cleanup): after the child is reaped, on every outcome, the runner removes that directory (same tmpfs).
Fixes the same-name collision between workers (pre-existing). Failure: removal error → logged, not a range failure.
The pre-existing `/tmp/canonical-*` leak of `write_inert_config` (`canonical_bootstrap.py:344`, 64 live, small) is
lab-only sidecar code, not a production bug: in canonical mode it moves under the same per-call directory and goes
with it; other modes keep it (gap G5).

**U2 — look-ahead pipeline (`Runner.run`).**
- The window is tied to the **index position** n (R2-2): the range the index loop needs next. Only canonical(n)
  runs without a slot, and it starts when the index loop needs range n and no look-ahead already ran it, exactly as
  today (D5: it never waits). Look-ahead covers ranges n+1 … n+K-1 only, each started only if it gets a canonical
  slot at once (non-blocking try, U3); the next try is when a canonical or an index finishes. With `K` = 1, `C` = 0 or
  no free slot this is today's loop step for step.
- The index loop is today's loop: strictly in range order, it takes range i's finished canonical result, emits the
  "canonical a-b" Step, then indexes, `CompleteRange`, the "index a-b" Step, counts and the ordered metadata fold
  (D7: Steps, lifecycle rows and the progress mirror keep today's order; the canonical Step is emitted when the
  index loop reaches the range, later than today).
- **Sequential runs (D1):** a plan with two ranges sharing a page, or a source held by the large-source gate, runs
  today's loop unchanged (no look-ahead goroutine at all), so `large_source_test.go:117-147` stays as it is.
- **Contexts and failure (D2):** every canonical, canonical(n) included (R2-5), runs under a pool context derived from the run context; index
  calls run under the run context, never the pool's. The run records the **origin error**: the first error that is
  not a cancellation the pool itself caused (a canonical error, an index error, a store error). On the origin error
  the pool context is cancelled (look-ahead children killed, `process_linux.go:10-29`), errors that follow from that
  cancellation are discarded, an index call already running is not cancelled and finishes (its own success or
  failure), no further index starts, every child is reaped and every slot released, and the run returns
  `rangeError(origin range, origin error)`. A lost run lease cancels the run context: today's `leaseError` path.
  Objects stored by look-ahead canonicals are found by the existing purge (inventory first, purge by doc_id).
- Memory held: at most `K - 1` finished results waiting (nothing starts beyond n + K - 1).

**U3 — look-ahead slots.** A lab-wide Kvrocks `SlotLock` `fork_canonical_lookahead` with `C` slots, taken only by
look-ahead calls, with a non-blocking try (no wait, so no busy error, D5). Any try error (Kvrocks down, intent
contention) means no look-ahead now and is logged; it never fails the run (R2-3). Total canonical children are at most
5 (heads, one per worker) + `C`. Settings `canonical_parallel` (`K`) and `canonical_lookahead_slots` (`C`),
defaults from M; `C` = 0 or `K` = 1 is today's behaviour.
- **Lease lapse (D3):** the slot is a capacity budget, not a safety lock: the canonical child runs under the pool
  context, not the slot's held context; a lapsed slot lease is logged and the child finishes. No slot event ever
  reaches the caller as `context.Canceled`.
- **Release (D4):** every slot is released explicitly after its child is reaped (success, error, cancellation),
  never left to its 5-minute TTL.
- **Lock order (D10, rebase invariant L26):** run lease → large-source gate → (look-ahead slot | vision lease →
  tenant lock). A look-ahead slot is held only around one canonical call (the child and its object writes) and never while acquiring another lock;
  index locks are taken by the index loop, never under a slot. No cycle.

**U4 — tests.** Concurrency-safe fakes (`fakeSidecar`, `fakeStore`, `gateSidecar`, `recordingSidecar`: mutex);
`go test -race` on forkrun. Pins: index in range order; look-ahead in flight ≤ `K - 1` and ≤ `C`; no free slot →
today's interleaving; overlap and gated sources → today's interleaving (existing pins unchanged); an index error
with look-ahead in flight returns the index error, kills look-ahead, reaps, releases slots, no further index; a
look-ahead canonical error after a lower range's index started returns that canonical error once the index
finishes; a canonical cancelled by the pool is never the returned error; a slot lease lapse does not fail the
range; per-call directory removed after success, error and kill; counts, metadata fold and `CompleteRange` order
unchanged (`TestRunnerIndexesEachRangeAndFoldsMetadata`, `TestFoldEqualsApplyingEachRangeInTurn`,
`TestRunCarriesTheSettingsGeneration`).

## Measurement M (chooses K and C; D8)

- First: does canonical use the GPU for Docling ranges (`nvidia-smi` per-process memory and utilisation during one
  range)? If yes, GPU memory per child joins the bound.
- States: control = today's binary (sequential); new binary with (`K`, `C`) in (2,1), (3,2), (4,3); one document
  alone (`fb0d696d`, first 24 ranges); then the same with four other documents running (their heads take no slot).
- Numbers: wall time per range, index idle time between ranges, ingestor cgroup `memory.peak`, GPU memory, CPU, `/tmp`
  peak, look-ahead tries without a slot. Claims: the chosen (`K`, `C`) reaches idle ≈ 0 alone; with five documents
  the peak memory stays below 20 GiB and the `/tmp` peak below 1 GiB, each with headroom (R2-4: a look-ahead child
  killed by ENOSPC or the OOM killer would become the origin error); the other documents' per-range time does not
  grow.

## Not changed (gaps, binding)

- G1: index calls stay serialized; parallel index needs the shared-identity and compensation design.
- G2: progress steps keyed by bounds under-count equal-bound ranges (pre-existing; overlapping plans run sequential).
- G3: production runs each range as its own task, index included; the lab keeps the index order for the reasons above.
- G4: look-ahead requests carry their own base64 source copy (about 1.33 × source in Go per call); bounded by
  `K - 1` per run and `C` lab-wide, gated (large) sources never look ahead.
- G5: `write_inert_config` directories of non-canonical modes still leak in `/tmp` (lab-only, small).
- G6 (r2): a per-call directory left by an ingestor restart during a call stays in `/tmp` until a startup sweep
  (not built; Low).
