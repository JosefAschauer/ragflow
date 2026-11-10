# Design v1: a look-ahead canonical call starts only with free GPU memory (P5, 2026-11-10)

Operator choice (2026-11-10): option A of measurement M (`p5_range_parallel_measurement.md`), a GPU-memory check before
a look-ahead slot is used. Binding for later: Docling moves to the CPU (`GPU_MODES` without `"canonical"`) only after
a CPU measurement (same states as M2 below, canonical on CPU).

## Hard facts

- Deployed: K=1, C=0 (sequential). Look-ahead code: `internal/ingestion/forkrun/lookahead.go` (`fill` :137-180 tries
  the slot outside `a.mu`, `start` :199), slot lock `slot_lock.go` `Shared`, wiring
  `internal/ingestion/service/fork_document.go:134-138`, keys `server/config/fork_sidecar_config.go:48-49,296-297`.
- The ingestor gets the whole card through CDI (`docker/compose.go-app.yml:119`); the sidecar uses it for modes
  `canonical` and `index` when `/dev/nvidiactl` exists (`vision_sidecar/canonical_bootstrap.py:245,320`); without the
  device every child runs on the CPU.
- `nvidia-smi --query-gpu=index,memory.free --format=csv,noheader,nounits` works inside the ingestor (`0, 8344`);
  used + free = 24,117 MiB = CUDA's usable 23.55 GiB, so `memory.free` is the distance to the OOM point.
- M: the card is shared with jina-hf-runtime (8,056 MiB), vLLM (7,096) and production's `ragflow_server` (600):
  15,773 MiB before any run. A Docling canonical child reaches about 1,646 MiB (994 early in the call); an index child
  548-740. Five documents at K=1, C=0 peaked at 22,577 MiB used (about 1.5 GiB free); at (2,1) 23,980 (38-135 free);
  at (3,2) CUDA OOM failed 2 documents. Alone at (2,1): 18,423 used (about 5.7 GiB free), idle 0.
- Heads (canonical(n), one per worker) and index children take no slot and are not bounded by this design.

## Claim

With the check, (2,1) keeps the single-document gain (idle ≈ 0) and, with five documents, never starts a look-ahead
call that pushes the card to OOM: look-ahead runs when there is room and is skipped when there is not, exactly like a
taken slot (no wait, no failure).

## Units

**U1 — GPU probe (service wiring).** A `Runner` field `LookaheadGPUFree func(ctx) (freeMiB int64, gpu bool, err
error)`. The service implementation: no `/dev/nvidiactl` → `gpu=false` (children run on the CPU; no check, the same
rule as the sidecar's). Otherwise run `nvidia-smi` with the query above under a 5 s timeout and return the lowest
`memory.free` over the listed devices. Failure state: missing binary, non-zero exit, timeout or unparsable output →
`err` (U2 treats it as no look-ahead now).

**U2 — check in `fill`.** The probe runs outside `a.mu`, right after `a.slots.Shared` returned a slot and before
`a.mu` is taken again, so it is held only by the trying fill and only while a slot is held. Order inside `fill`:
unlock → `Shared` → probe (only if the slot was taken) → lock → decide (the existing `live && !a.started[j]` test
first; not wanted → release as today, no count). With C=1 the slot serializes look-ahead starts lab-wide; with C>1 two
fills of different documents can pass the check on the same free memory (G-b). Outcomes for a wanted range:
- `gpu=false` or `free ≥ R`: start as today.
- `free < R`: release the slot (outside `a.mu`, as the existing release path), count `gpuShort`; no look-ahead now,
  next try on the next finished canonical or index, as `noSlot` (no wait, no retry loop on its own).
- probe error: release, count `tryErrors`, log once per run with the error; never fails the run (as R2-3).
The look-ahead counters log line gains `gpu_short`.

**U3 — setting.** `fork_sidecar.canonical_lookahead_gpu_free_mib` (R), default 4,096, minimum 1 (the check cannot be
turned off while the device is present); validated at load like the other keys. Rationale for 4,096: a new child
needs about 1,650 MiB, and children already running can still grow about 650 MiB each from their early size; alone
(about 5.7 GiB free at (2,1)) the check passes, with five documents (about 1.5 GiB free) it fails. M2 confirms or
sets it.

**U4 — pins** (one per cell): no device → starts without probing; free ≥ R → starts; free < R → no start, slot
released, `gpuShort` counted, a later finish retries; probe error → no start, slot released, `tryErrors`, run not
failed; probe is never called without a held slot nor with `a.mu` held; K=1 or C=0 → probe never called; config
default/minimum. Mutation-test each pin (drop the check, invert the comparison, skip the release, probe before the
slot).

## Measurement M2 (after deploy; same harness as M, `p5_measurement_m/scripts`)

States, R default: (2,1) alone; (2,1) with the same five documents; control loaded taken from M. Claims: alone idle
mean ≤ 2 s (the gain stays); loaded: all five COMPLETED, no CUDA OOM, GPU used max ≤ 23,600 MiB (≥ 500 MiB free at
1 s sampling), the other documents' per-range time not above M's loaded control. Then the operator decides on
K=2, C=1. Restore the config, delete the throwaway dataset, as in M.

## Not changed (gaps, binding)

- G-a: heads and index children are unbounded; five documents at K=1, C=0 already come within about 1.5 GiB of the
  OOM point, and production's `ragflow_server` shares the card (a lab OOM can fail its allocations). Out of scope
  here; a GPU budget for all children is its own design.
- G-b: the check is a snapshot: a head, an external process, or (with C>1) another document's look-ahead starting just
  after it is not covered; R carries the margin and M2 measures it at C=1, the value to be enabled.
- G-c: if Docling later moves to the CPU, this check is removed with it (rebase prompt entry L26 names the coupling).
- Separate lab defect from M (not in this design): under CUDA OOM the task message says only `docling_partial`; the
  CUDA cause is lost.
