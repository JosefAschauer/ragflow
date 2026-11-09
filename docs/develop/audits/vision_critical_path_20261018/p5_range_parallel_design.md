# Design v1: a fork document's canonical ranges run in parallel, index stays in range order (P5, 2026-11-09)

Input: enumeration `p5_enum_range_parallelism.md` with its r1 corrections (sol, all findings verified).

## Hard facts

- `fb0d696d` (1,006 pages, 168 ranges): lab about 100 s canonical (Docling, CPU, one core) + 40 s index per range,
  run one after another (`runner.go:360-394`): 6.6 h. Production: about 70 min, at most 125 s per range on average.
- Index is already serialized: tenant index lock `index_slots` 1, vision runtime lease `vision_slots` 1, and the Jina
  runtime runs one forward pass at a time (enumeration Q9). Running index calls in parallel gains nothing today and
  brings the High findings (shared ids, compensation deleting another range's points, `chunk_ids` writes).
- Canonical range k needs nothing from range k-1 (Q2). Its only shared state is the Docling working copy
  `/tmp/docling/<source name>` (written and unlinked per call) and the 1 GiB `/tmp` tmpfs.
- Ingestor container: 8 CPUs, 20 GiB, 5 workers (one document each); a CPU sidecar parse peaks about 3.3 GiB RSS
  (`compose.go-app.yml:112-115`). Five workers already fit five canonical children.
- Chunk ids, object keys and vision page-unit ids are distinct for ranges that share no page; overlapping ranges
  (production emits e.g. [0,12] and [0,6]) repeat them (r1 finding 4).

## Claim

With canonical calls of one document run ahead of its index calls, a lone large Docling document runs at the index
rate (about 40 s per range: `fb0d696d` about 1.9 h instead of 6.6 h), with no change to what is written.

## Units

**U1 — private Docling directory (sidecar, `canonical_bootstrap.py`).** Each child sets `DOCLING_OUTPUT_DIR` to a
fresh `tempfile.mkdtemp(prefix="docling-", dir="/tmp")` instead of the shared `/tmp/docling`, and removes it on exit.
Also fixes the pre-existing collision of two same-named documents in different workers. Failure: mkdtemp fails →
the child fails → the range fails as today. Pins: two concurrent children with the same source name both succeed;
the directory is gone after the child exits (success and error).

**U2 — canonical pipeline (`Runner.run`).** Canonical calls run in a bounded pool, ahead of the index loop; the
index loop is unchanged and consumes results strictly in range order, so `CompleteRange`, the progress "index"
steps, counts and the ordered metadata fold keep today's order and values.
- At most `K` canonical calls of the run in flight (U3); each holds one slot of the lab-wide canonical slot lock
  (U3) while its child runs.
- A run whose plan has two ranges sharing a page, or whose source is held by the large-source gate, uses `K = 1`
  (today's behaviour: shared ids, and the gate's memory bound is per call).
- Canonical's own writes (`RecordObject`, then `PutObject`) happen in its goroutine; the run's object keys are
  distinct (non-overlapping ranges), inventory is unique on (doc, bucket, key).
- Failure state: the first error in range order ends the run. An error of range j cancels the pool's context (its
  children's process groups are killed, `process_linux.go:10-29`), the pool is waited for, no index call starts
  after it, and the run returns `rangeError` of the lowest failed range. Objects already stored are found by the
  existing purge (by doc_id). A lost lease cancels the run context: same path.
- Memory held: at most `K` decoded canonical results waiting for the index loop (the loop is the consumer, the pool
  stops refilling while `K` results wait).

**U3 — bounds.** Two settings in the ingestor config: `fork_canonical_parallel` (per run, `K`, default from M) and a
lab-wide canonical slot lock `fork_canonical_slots` (Kvrocks `SlotLock`, `C` slots, default 5 = today's maximum of
five concurrent canonical children). Every canonical call takes one slot, so total canonical children stay ≤ `C`
whatever `K` is; a run with other documents active simply gets fewer slots. Failure: the slot wait ends with the
canonical budget (81 min) → that range fails as a canonical timeout. Gap: slot acquisition is unfair polling
(enumeration Q6); a run waits behind others' calls, never forever while slots free up.

**U4 — tests.** Concurrency-safe fakes (`fakeSidecar`, `fakeStore`: mutex). Order pins rewritten to the new contract:
index calls in range order; canonical in flight ≤ `K` and ≤ `C`; overlap and gated sources run sequential (the
`large_source_test.go` interleaving pins stay as they are); an error stops further index calls and returns the
lowest failed range; cancellation waits for in-flight canonicals; metadata fold, counts and `CompleteRange` order
unchanged (`TestRunnerIndexesEachRangeAndFoldsMetadata`, `TestFoldEqualsApplyingEachRangeInTurn`,
`TestRunCarriesTheSettingsGeneration`). `go test -race` on forkrun.

## Measurement M (before choosing defaults)

States: `K` = 1, 2, 3, 4 with `C` = 5, one document alone (`fb0d696d`, first 24 ranges) and one with four other
documents running. Numbers: wall time per range, ingestor cgroup peak memory (`memory.peak`), CPU, `/tmp` peak use,
index idle time between ranges. Claim each proves: the index rate is reached (idle ≈ 0) at the chosen `K`; peak
memory stays below 20 GiB with headroom at `C`. Control: `K` = 1 on the same ranges (today's numbers).

## Not changed (gaps, binding)

- G1: index calls stay serialized; parallel index needs the shared-identity and compensation design (r1 findings 2-4).
- G2: progress steps keyed by bounds under-count equal-bound ranges (pre-existing, register if not there).
- G3: production runs index per range in parallel tasks; the lab keeps order for the reasons above.
