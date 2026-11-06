# Review r1: vg_late_write_design.md (commit 0f0730406)

Reviewer: codex gpt-6.1-sol (profile: default), TIER regular, round 1 of 2. Every finding below was re-checked
against the code by the invoking reviewer agent; findings 4, 7, 8 and 9 were added in that verification. Read-only:
no lab, Qdrant or database was touched; `git status` unchanged after the run.

## Impact checked

CodeGraph CLI (impact/callers/callees), Serena `find_referencing_symbols` for the callback and the var reader.

| Symbol | Found |
|---|---|
| `WipeVisualGraph` | 4 production callers: build compensation `forkrun/visualgraph.go:256`, gone-dataset wipe `service/fork_visual_graph.go:512`, dataset delete `service/dataset/crud.go:573` (pre-transaction, error fails the delete) and `:676` (post-commit, logged only). Tests: `engine/qdrant/visual_graph_test.go:418`, `:444`, forkrun runner tests via `vgStore`. |
| `DeleteMatchingPoints` | `DeleteChunks`, `DeletePoints`, `VisionStore.DeleteMatchingPoints`, `WipeVisualGraph`. E leaves it unchanged. |
| `vgFence.run` | Only as the gateway `Fence` hook (Serena: callback reference) -> `forwardFenced` (`forkindex/visualgraph.go:360-375`). |
| `Mutated` | Writer `forwardFenced` (before the forward). Reader `ProcessSidecar.VisualGraph` (`forkrun/visualgraph.go:221`, selects compensation). |
| `VGFencedTxTimeout` | Readers `FencedTransaction` and (Serena) `wipeVisualGraphAfterDelete` (`crud.go:674`). Test writers shorten it. |
| `vgStore` | `newVGEnvPurged`/`vgEnv`; HTTP handler `visualgraph_test.go:175-225`. |

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | design :118-119; `forkrun/visualgraph_test.go:212-222` | The deferred mode drains parked upserts only for a filter without `has_id`. Qdrant drains on every `DeletePointsByFilter` (`resolve.rs:35-47`), and Go's old W2 sends `{"filter": kb ∧ has_id ∧ vg1}` (`storage.go:346-350`); the design's own S6' relies on that. Under the specified double, today's code on P-L4 deletes the old row, never drains, W3 reads 0, `Wiped=true`: P-L4's stated "today's code ends Wiped=false with 'wipe left'" is not what the double produces. | Drain parked upserts on any delete carrying `filter`; only a `{"points": ids}` delete skips the drain. | VERIFIED |
| 2 | Medium | design :78-82 | "The fork already runs filter deletes of this kind" is false: `visual_graph.py:2219-2221` calls `docStoreConn.delete`, which scrolls ids and deletes by `points_selector` id lists of 256 (`qdrant_conn.py:57`, `:1873-1891`). E introduces one WAL record of every resolved id (`resolve_submit.rs` header: "always one WAL record ... Splitting oversized resolutions is a follow-up"). A graph-sized record is a new size class. | Correct the sentence; make the measurement a gate before E lands on TCM-sized graphs, or keep E's filter delete but bound it (e.g. per-owner/batch filter) if the record proves too large. | VERIFIED |
| 3 | Medium | design :120 | P-L5's mutation does not bite: cancelling after 1 ms does not leave the upsert unapplied when the delete starts (an idle queue applies it in ms), and an id delete of the same ids also removes it by plain WAL order. The design itself says the mutant "may not" fail. | Relabel P-L5 as a cancellation-survival smoke check (the control) and drop the fence claim, or create a controlled backlog (a long apply ahead) so the mutant demonstrably fails. | VERIFIED |
| 4 | Medium | design :71, :128-137; `crud.go:571-575`, `:674-677`; `forkrun/visualgraph.go:256` | Impact under-recorded. E sends a fenced filter delete on every call, also when the dataset has no vg1 row. That (a) makes `crud.go:573` reachable: every delete of a fork-profile dataset (`forkProfile != nil`, VG used or not) now waits for the tenant collection's whole queue drain and, past the engine client's 60 s per request, returns an error that fails the dataset delete before its DB transaction, where today it passed vacuously; the design records only `:676`. (b) Holds `update_lock.write()` on the shared tenant collection for the drain (`resolve_submit.rs:86-100`), blocking every other dataset's writes in that collection meanwhile, now on every failed build and every fork dataset delete, not only when rows exist. | Record both in §3 failure state and §6; decide whether `:573` should skip the wipe when a cheap pre-scroll finds no vg1 row (safe there: no build can run after the dataset guard is held, verify the guard) or accept the delete failing under lag. Keep the unconditional form for the build wipe, which is the one that needs the fence. | VERIFIED (code); Qdrant lock behaviour from the offline source |
| 5 | Low | design :20, :71, :77 | "Every upsert that reached `submit_update` before the fence" overstates the boundary: a plain submit awaits `check_wal_disk_space()` before `update_lock.read()` (`shard_ops.rs:76-79`); one parked there when the delete's write lock is granted is not drained. | Phrase the guarantee as "every upsert holding or granted `update_lock.read` before the fence"; add the disk-check await to failure state (2). | VERIFIED (window is narrow; no stall observed) |
| 6 | Low | design :49, :94-96, :108 | S5: a successful retry does not save the build. `recordBackend("fenced forward failed")` (`gateway.go:886-892`) is sticky, and success requires `run.Backend == ""` (`forkrun/visualgraph.go:242-243`); the build ends `failed` and is wiped. The retry only makes the repeated upsert idempotent. | Correct S5 and the R2-2 liveness rationale (the retry keeps the child going, not the outcome). | VERIFIED |
| 7 | Low | design :118; `forkrun/visualgraph.go:68` | P-L3 needs a "test-shortened `vgBuildForwardTimeout`", but it is a `const`; after R2-2 the bound is the new `vgBuildMutationBudget`. | State that the budget becomes a `var` (as `vgBuildFenceWait` is) and that P-L3 shortens the budget, not the removed constant; P-R4 then reads the var. | VERIFIED |
| 8 | Low | design :31, :117, :131 | Citation drift: F2 deletes 256 ids per call (`DEFAULT_SCROLL_BATCH_SIZE`, `qdrant_conn.py:57`), not 500; `TestWipeVisualGraphDeletesOnlyTheDatasetsMarkedRows` is at `:418` (cited `:424`), the sticky test at `:444` (cited `:448`). | Fix the numbers. | VERIFIED |
| 9 | Low | design :14-20, :149 | The Qdrant evidence lives as flattened copies in a session scratchpad (`/tmp/claude-1000/.../scratchpad/qdrant-src/`), not named in the doc and not durable; there is no commit hash tying them to `v1.19.0`. | Name the upstream tag commit and retain the cited files (or their URLs at that commit) under the audit directory. | VERIFIED |

## Narrow questions

1. Failure sequence: holds step by step. 40 s context at `forkrun/visualgraph.go:457`, `Mutated` set before the
   forward (`forkindex/visualgraph.go:368-370`), sticky backend failure and 502 (`gateway.go:886-892`), child
   `ATTEMPT_TIME = 2` with 1 s sleep (`qdrant_conn.py:55`, `:1707-1718`), the raise on reported errors
   (`visual_graph.py:2239-2241`), wipe -> `DeleteMatchingPoints` with no request on an empty snapshot
   (`storage.go:337-354`). S6/S7 follows conditionally on the apply lag described; correction in finding 6.
2. E: implementable inside `WipeVisualGraph` with `scopedFilter(scope, nil, marker)` and `c.request(... "/points/delete?wait=true" ...)`;
   guards and verify stay. It does not break the callers functionally, but widens two failure surfaces beyond what
   §6 records (finding 4). The `:676` widening of R2-3 is acceptable as a recorded, logged orphan-cleanup gap and is
   recorded correctly; `:573` is not recorded.
3. Spot checks pass against the offline copies: the filter delete takes `update_lock.write()`, sends a `Plunger` and
   awaits it before resolving (`resolve_submit.rs:84-127`); the worker answers the plunger in queue order
   (`update_worker.rs:213-217`) and sends `Completed` feedback after the apply (`:194-203`). Not checkable: that the
   copies are genuine v1.19.0 (finding 9); `points_by_filter` (`lib/shard/src/update.rs`) is absent from the copies.
4. R2-2: correct. A 55 s budget opened before the fence wait, with the lock's own 15 s cap, keeps the sum below the
   child's 60 s and inside `vgFenceTTL` (2 min). Pre-existing, unchanged by the split: the budget starts in
   `vgFence.run`, not at request arrival; `BumpPending` and, for F2, `checkVisualGraphDelete` on the unbounded
   `r.Context()` run before it and share the 5 s slack. P-R4 compares constants only and stays true once it reads the
   new budget.
5. Pins: P-L1, P-L2, P-R1..P-R4 are sound with named mutations. P-L3/P-L4 need the drain rule of finding 1 and the
   var of finding 7; with those, the deferred mode models the fence faithfully for the build path. P-L5 has no
   biting mutation (finding 3).

## Remaining risk

- Regression introduced by E (new, to be recorded): graph-sized WAL record (2); dataset delete failing under lag
  and the collection-wide write block on empty wipes (4).
- Pre-existing: the late-write exposure itself (F4); the post-commit wipe never retried (R2-3); pre-fence gateway
  work outside the budget (Q4); the disk-check window (5).
- Not verified by anyone: timing, mutation runs, the Qdrant source provenance, `points_by_filter`.

## Verdict

OK WITH FIXES.
