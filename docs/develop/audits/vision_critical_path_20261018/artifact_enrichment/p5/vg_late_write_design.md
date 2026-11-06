# VG late write after verify 0 (F4) and the fixed 15/40 split (R2-2): design

Date 2026-11-06. Branch `spike/go-qdrant-rc1` at `73a6cbc60`. Design only; no code, no lab writes. Inputs:
`review_vg_flag_on_plan_r1.md` F4 (:67-77), `review_vg_diff_r2.md` R2-2 (:27-35), `vg_unit_plan.md` "Diff review"
(:546-566), `vg_followup_design.md` v7.1 §1 (:80-116, wipe rule :107-110), V3/V4/V8 (:135-140), invariants L39/L40
(`docs/develop/go_lab_rebase_prompt.md:2563`, `:2659`; the wipe sentence `:2710-2712`), contract
`vision_sidecar/CANONICAL.md` "Visual-graph mode `fork-vg.v1`" (:459).

**Outcome in one line.** The late write is reachable (Qdrant applies an operation after the client disconnects, and
the Go wipe fences nothing when its id snapshot is empty), and it closes with a one-call change: the wipe deletes by
the full filter `kb_id ∧ visual_graph_kwd = vg1`, unconditionally, because Qdrant 1.19 resolves a filter delete only
after draining every earlier-submitted operation. R2-2 gets a one-budget split (optional, liveness only).

## Qdrant semantics (lab `qdrant-go` runs the compose digest, image label `v1.19.0`; sources read at tag `v1.19.0`)

| Question | Answer | Source |
|---|---|---|
| Does an upsert or delete with `wait=true` keep running after the client disconnects? | **Yes.** The REST handler awaits the update inline (`src/actix/api/update_api.rs:32-77`); the per-shard work is spawned on the collection's `update_runtime` and only its `JoinHandle` is awaited (`lib/collection/src/collection/point_ops.rs:234`), so a dropped handler detaches the task, it does not cancel it. The handler is not even dropped on an orderly close: actix-http 3.13.1 (`Cargo.lock:61`) treats a read EOF as `READ_DISCONNECT` (`h1/dispatcher.rs:1156-1157`, `:1278-1285`) and starts shutdown only when no service call is in flight or `h1_allow_half_closed` is off (`:1360-1365`); the default is on (`actix-http/src/config.rs`, `h1_allow_half_closed: true`) and Qdrant sets only keep-alive, request-head and disconnect timeouts (`src/actix/mod.rs:182-191`). A reset before any read ends the dispatcher (`:1167-1176`), which drops the handler, and the spawned update still runs. Go closes the connection on a cancelled request (`net/http/transport.go` `(*persistConn).cancelRequest` → `closeLocked`, Go 1.27.1): a FIN, since nothing of the response was read. | code above |
| Ordering on one collection | Per shard, applied order = WAL order: one update worker drains one bounded channel (200, `operations/shared_storage_config.rs:16`) in FIFO order; submit holds `update_lock.read()` (`shards/local_shard/shard_ops.rs:79`), reserves a channel slot, writes the WAL under its lock and sends in the same critical section (`:121-151`). Two plain submits are ordered by who reserves first; tokio's semaphore and `RwLock` are FIFO. No cross-request ordering is promised to clients beyond that. The lab text collection is one shard on one node. | `shard_ops.rs:61-158` |
| Can a later delete-by-filter with `wait=true` plus a count fence an earlier in-flight upsert? | **Yes, for every upsert that reached `submit_update` before the delete took the fence.** A delete by filter is "filter-resolving" (`lib/shard/src/resolve.rs` `is_filter_resolving`: `DeletePointsByFilter` true, `DeletePoints` by ids false). It takes `update_lock.write()` (waits out in-flight submits, blocks new ones), sends a `Plunger` through the queue and waits for it (everything appended so far is applied), resolves the filter against that state, then appends one id-based record (`shards/local_shard/resolve_submit.rs:9-27`, `:84-127`). The plunger is answered by the same single worker, in queue order, after every operation ahead of it has been applied (`update_workers/update_worker.rs:123-136`, `:213-217`). REST `wait=true` is `WaitUntil::Visible` (`shard_trait.rs` `impl From<bool>`, `src/common/update.rs:1256`), answered `Completed` after the apply (`update_worker.rs:194-203`), so a count or scroll after it reads the post-delete state. **Condition:** deferred points (rows hidden from reads until optimized) exist only under `optimizer_config.prevent_unoptimized` (`local_shard/mod.rs:302-305`, `update_worker.rs:161`), an `Option<bool>` that defaults to unset (`operations/config_diff.rs:187`, `:632`, `:657`); the lab collection is created with exactly `vectors`, `sparse_vectors`, `on_disk_payload` (`gateway.go:624-641` pins the fork's body) and its PATCH route admits sparse params only, so deferred points are off and the resolver's per-segment scan (`resolve.rs:177-181`, `points_by_filter`) sees every applied row. The REST `timeout` parameter only bounds the wait (`WaitTimeout`, `shard_ops.rs:195-216`); the operation still applies. There is no server-side bound on an operation shorter than the client's deadline. | code above |

## 1. Enumeration: gateway forwards on the VG path that can mutate Qdrant

All go through `Gateway.forward` (`internal/ingestion/forkindex/gateway.go:908-929`) on `ProcessSidecar.HTTPClient`
(120 s, `internal/ingestion/service/fork_document.go:92`). The child's Qdrant client gives up at 60 s
(`vision_sidecar/canonical_index.py`, pinned by `vgForkClientTimeout`, `forkrun/vg_lease.go:41`).

| # | Forward | Where | Deadline | What Go knows when the deadline fires |
|---|---|---|---|---|
| F1 | `PUT /collections/ragflow_<t>/points?wait=true` (the build's upsert of up to 64 rows), `pointWrite` | route `gateway.go:579-580`; `forwardFenced` `gateway.go:862-875`, `forkindex/visualgraph.go:360-375`; fence `forkrun/visualgraph.go:437-481` | fence wait 15 s (`vg_lease.go:34`, `visualgraph.go:449`), then one 40 s context for the token read and the forward (`visualgraph.go:68`, `:457`, `:480`) | `Mutated` was set before the forward started (`forkindex/visualgraph.go:368-370`, `:208`); `forward` returns the context error; `recordBackend("fenced forward failed")` and 502 (`gateway.go:886-892`). The write is unknown: landed, in flight, or lost. |
| F2 | `POST /collections/ragflow_<t>/points/delete?wait=true` `{"points": ids}` (the fork's delete of the previous graph, ids scrolled first, 500 per call, `vendor/rag/utils/qdrant_conn.py:1873-1891`), `pointWrite` | route `:583-585`; check `checkVisualGraphDelete` reads the ids back first (`forkindex/visualgraph.go:278-306`, unfenced read on `r.Context()`) | as F1 | as F1. A delete by ids is not filter-resolving: it has no server fence of its own. |
| F3 | Schema routes of index mode (`PUT /collections/<c>`, `PATCH`, `PUT .../index`, `PUT .../vectors/<n>`; `:570-577`), admitted on a VG attempt, fenced, not `pointWrite` | `gateway.go:862-875` | as F1 | backend failure, 502; `Mutated` untouched. Idempotent schema calls; no rows. |
| W | The wipe: `WipeVisualGraph` (`internal/engine/qdrant/visual_graph.go:81-108`): W1 scroll the ids of `kb_id ∧ vg1` (256 per page, `storage.go:293-318`); W2 `POST points/delete?wait=true` with `kb_id ∧ has_id(slice) ∧ vg1` per 256 ids (`storage.go:337-354`), **no call when W1 found no id**; W3 scroll limit 1, any row is an error (`visual_graph.go:100-106`) | `forkrun/visualgraph.go:256` on the build lease's context; the engine client times out per request at the configured `qdrant.timeout` (lab 60 s, `/home/jo/rf/config_go/service_conf.go-lab.yaml:69`; `engine/global.go:75-76`) | a failed W2 or W3 ends the build `failed` with the wipe error, `Wiped=false` (`visualgraph.go:256-267`); the rows stay. |

Same gateway, other paths (checked, out of scope here): an index attempt forwards on `r.Context()` with no Go deadline
(`gateway.go:877`); its compensation deletes the journalled ids by `{"points": ids}` (`forkindex/state.go:304-327`),
which is not filter-resolving, so it relies on FIFO order only, and the index path has no verify step. An enrichment
attempt has no compensation (`state.go:252-253`). A purge's detach (`DetachDocumentOwner`, `visual_graph.go:31-76`)
scrolls before it writes and is exposed to the same class. These are recorded, not designed.

## 2. The failure sequence

| Step | What happens | Evidence |
|---|---|---|
| S1 | The child inserts a batch: F1 arrives at the gateway, passes the fence, `Mutated=true`, the forward starts at T0. | `forkindex/visualgraph.go:363-372` |
| S2 | Qdrant parses the body and submits: `update_from_client` → `update_runtime.spawn` → `update_local` (`local.read()`, rate limiter only under strict mode) → `submit_update` → `update_lock.read()` → reserve → WAL write + send → wait for the apply. | `point_ops.rs:161-234`, `replica_set/update.rs:41-140`, `shard_ops.rs:61-158` |
| S3 | T0+40 s: the forward's context ends; Go closes the connection; `forward` returns the error; 502 to the child. | `visualgraph.go:457`, `gateway.go:886-892`, `transport.go cancelRequest` |
| S4 | Qdrant keeps the operation: the handler continues on the FIN, and the spawned update is detached either way. The upsert is appended and applied when its turn comes, whenever that is. | Qdrant table above |
| S5 | The child's `insert` catches the error, sleeps 1 s and retries once (`ATTEMPT_TIME = 2`): a second F1 with the same point ids. If it succeeds the build goes on and the first write is harmless (same ids, same payload, idempotent). If it fails too the build raises; the process ends; `CallVisualGraph` returns; `Stop` has nothing in flight; outcome `failed`, `Mutated`, so W runs at about T0+81 s plus the exit. | `qdrant_conn.py:55`, `:1707-1718`; `forkrun/visualgraph.go:206-215`, `:242-256` |
| S6 | W1 scrolls. The first upsert of a build follows the fork's own delete of the old graph (`vendor/rag/visual_graph.py:2213-2224`), so when the late upsert is not yet applied **W1 finds no id, W2 issues no delete, and W3 reads 0**: `Wiped=true`, `ended: failed`. Nothing fenced the in-flight upsert. | `storage.go:337-354` (no delete for an empty snapshot), `visual_graph.go:97-107` |
| S7 | The upsert applies after W3: up to 64 `vg1` rows of a failed build stay, unseen by any check, until the next build's delete (F2) or a dataset delete. The §1 rule "never a partial graph" (design :107-110, L40 :2710-2712) is broken silently. | S4 |
| S6' | Variant with rows at W1 (a later batch failed): W2's `has_id` selector excludes the unapplied rows, but W2 is filter-resolving, so Qdrant applies the late upsert before resolving W2 (`resolve_submit.rs:84-100`); the rows survive W2 and W3 sees them: `failed` with "wipe left ... rows", `Wiped=false`. Detected, not silent; the rows still stay. | `resolve.rs`, `visual_graph.go:104-106` |

Reachability. S7 needs the upsert's apply to lag more than about 80 s behind its arrival while W1 and W3 complete:
a full update queue (200 operations) or a long apply ahead of it (a large delete, a purge's detach, an optimizer
holding the segment) on the shared tenant collection. The same lag is what makes F1 time out in the first place, so the
two conditions are correlated, not independent. The variant where the upsert has not yet reached `submit_update`
when the wipe's fence is taken needs a pre-submit stall of the same length; on the lab's single node the only locks
on that path (`shards_holder` read, `local` read) are held for writing by shard transfers and resharding, which do
not occur there. The gap is therefore **reachable (S6/S7), under load, and bounded by the fence below**; it is not
"not reachable".

## 3. Options and recommendation

| Option | Verdict | Why |
|---|---|---|
| A. Drain in-flight forwards before the wipe | Already there, and insufficient | `Stop` waits for admitted mutations (`gateway.go:336-353`), but at S3 the forward has already returned: Go holds nothing to drain; the in-flight work is inside Qdrant. |
| B. Wipe, wait, re-verify with a bound tied to Qdrant's request timeout | Rejected | Qdrant has no server-side bound on applying an accepted operation (REST `timeout` bounds the wait only, `shard_ops.rs:195-216`; actix timeouts cover the request head and the disconnect). There is nothing to tie the wait to; any constant is a guess. |
| C. Generation tag on points | Rejected | Changes the fork's row shape (golden field sets, `forkindex/visualgraph.go:85-95`, contract "Families") and every reader; far outside the smallest change. |
| D. Server-side timeout shorter than the client's | Rejected | Does not exist in Qdrant 1.19 for the apply (see B). |
| **E. Wipe by the full filter, unconditionally** | **Recommended** | `WipeVisualGraph` issues one `POST /collections/<c>/points/delete?wait=true` with `{"filter": kb_id ∧ visual_graph_kwd = vg1}` (`scopedFilter(scope, nil, marker)`), with no id snapshot and no `has_id`, then the existing W3 verify. Qdrant takes the update fence, drains everything appended before it, resolves the filter against that state and deletes it (`resolve_submit.rs:84-127`); `wait=true` returns after the apply, so W3 is a real verification. Every upsert that reached `submit_update` before the fence is gone before W3. One function changes (`engine/qdrant/visual_graph.go:97-99`); `DeleteMatchingPoints` and its other callers are untouched. |

**Failure state of E.** (1) The delete's wait covers the fence, the drain and the apply: under the same lag that
caused F1 to time out it can exceed the engine client's 60 s (lab); then the wipe errors, the build ends `failed`
with the wipe error, `Wiped=false`, and the rows stay until the next build's F2 or dataset delete, exactly as a failed
W2 does today (`visualgraph.go:256-267`, L40). This is detected and logged, not silent. (2) An upsert that reaches
`submit_update` only after the wipe's fence is not covered (the pre-submit stall above; not reachable on the lab's
single node). (3) One WAL record carries every resolved id (`resolve_submit.rs:24-27`): for a TCM-sized graph that is
one record of some 10^5 ids; the fork already runs filter deletes of this kind (`visual_graph.py:2219-2221` deletes by
marker), so no new size class is introduced, but the implementer measures the record once on the lab after the
current build. Unverified: whether `visual_graph_kwd` carries a payload index in the tenant collection (`kb_id` does);
without it the resolution scans the dataset's rows by `kb_id`, which the fork's own delete already does.

Not changed: the fork's F2 stays a delete by ids (the contract), the gateway's checks, the fence, the outcomes.

## 4. R2-2: the fixed 15 s + 40 s split

Today (`vgFence.run`, `forkrun/visualgraph.go:449-480`): wait up to 15 s for the fence lock, then one 40 s context for
the token read and the forward. (a) A forward of 40-55 s on a free fence fails although the child would wait 60 s.
(b) A 15 s wait behind a stalled bump returns `ErrLeaseUnavailable` (`forkrun/lease.go:19`, a plain error, not
wrapped by `forkindex.Verdict` at `visualgraph.go:454`), so `fenceRefused` records a backend failure and answers 502
(`forkindex/visualgraph.go:387-393`), not `superseded`.

(b) is covered for F1 and not for F2. The child's `insert` retries once after 1 s (`qdrant_conn.py:1707-1718`), and
the retry re-reads `BumpPending` and the token (`visualgraph.go:438-444`, `:463-475`): while the purge still waits,
the retry is refused as superseded; once it bumped, the token moved and the retry is superseded. Only a stall that
spans both attempts ends `failed`. The fork's `delete` (`qdrant_conn.py:1873-1900`) has no retry loop, so a 15 s
stall on F2, the build's first mutation, ends `failed` with retry+1 at once. The one-budget split below does not change
that (the wait cap stays 15 s); accepting it keeps the purge unstarved, which §10.1 row 1 of the design asks for.
No further change for (b).

(a) Recommended, small: **one budget**. `vgBuildMutationBudget = 55 s` (the existing sum, so the pinned `< 60 s`
invariant holds unchanged); `run` opens `budgetCtx = WithTimeout(ctx, vgBuildMutationBudget)` before the fence wait,
passes it to `AcquireWithin` (the lock's own wait stays 15 s, so a stalled bump is still given up early), and uses it
as `heldCtx` for the read and the forward. A free fence gives the forward about 55 s; a 10 s wait leaves 45 s; the
15 s cap keeps at least 40 s. The change is confined to `vgFence.run` and the constants in `vg_lease.go`/
`visualgraph.go`; the doc comments at `visualgraph.go:63-67` and `vg_lease.go:25-30` follow. Leave-as-is is also
correct (liveness only, two attempts per batch); the split costs five lines and removes a regression introduced by a
review fix, so it is worth taking in the same unit. Failure state: unchanged outcomes; a forward now fails at 55 s
instead of 40 s, still inside the child's 60 s.

## 5. Pins (one per cell, with the mutation that must make each fail)

| Pin | Tier, place | Cell | Asserts | Mutation that kills it |
|---|---|---|---|---|
| P-L1 | unit, `engine/qdrant/visual_graph_test.go` (`newMemEngine`) | E, empty snapshot | `WipeVisualGraph` on a dataset with no `vg1` row still issues exactly one `points/delete?wait=true` whose filter is `must [kb_id, visual_graph_kwd=vg1]` with no `has_id`, then the limit-1 verify scroll | restore the id snapshot (`DeleteMatchingPoints`): no delete call |
| P-L2 | unit, same file (adapt `TestWipeVisualGraphDeletesOnlyTheDatasetsMarkedRows`, `:424`) | E, rows present | rows 1 and 2 of kb1 go, the GraphRAG row and kb2's row stay; one write, filter as P-L1 | add `has_id` to the filter: the assert on the body fails |
| P-L3 | unit, `forkrun/visualgraph_test.go` (`vgStore`) | E, the S6/S7 sequence | `vgStore` gains a deferred mode: a `PUT points` is parked (not stored) and its response delayed past a test-shortened `vgBuildForwardTimeout`; a `points/delete` whose filter has no `has_id` first applies every parked upsert, then deletes (the modelled Qdrant fence, with the source lines in the test comment); parked upserts still pending at the end of the run are applied by the test ("late apply"). Script: `acquireStep`, `upsertStep`, `resultStep("error")`. Assert `run.Wiped`, outcome `failed`, backend failure recorded, and `graphRows()` empty after the final apply | wipe by `has_id` snapshot (old `:97`): no delete is sent for the empty snapshot, the parked upsert lands at the end, rows non-empty |
| P-L4 | unit, same | E, detected variant (S6') | old row present, parked upsert, failure: `Wiped=true` and zero rows; today's code ends `Wiped=false` with "wipe left" | as P-L3 |
| P-L5 | integration (`//go:build integration`), real Qdrant, after the TCM build | Qdrant semantics | throwaway collection: an upsert with `wait=true` whose context is cancelled after 1 ms (the connection closes); then a filter delete `wait=true`; count 0; count still 0 after 3 s. Control in the same test: without the delete, the count becomes 1 within 3 s (the late apply is real) | replace the filter delete with `{"points": ids}`: the control still passes, the fenced count may not; the test states that the control is the evidence for S4, the main path for E |
| P-R1 | unit, `forkrun/visualgraph_test.go` (extend `TestVGBuildFenceBoundsTheWaitTheReadAndTheForward`, `:1066`) | R2-2(a), free fence | forward deadline within `[start+54 s, start+56 s]` | keep `WithTimeout(ctx, 40 s)` after the lock: deadline at ~40 s |
| P-R2 | unit, same | R2-2(a), contended then free | fence held elsewhere for 3 s (test waits shortened proportionally) then released: forward deadline still at `start+budget`, not `acquired+budget` | derive the budget from the acquisition time: deadline later than `start+budget+1 s` |
| P-R3 | existing `:1092-1110` | wait cap | the wait still gives up within the build wait (`ErrLeaseUnavailable`) | pass the budget as the lock's wait: the wait exceeds the cap |
| P-R4 | existing `TestVGBuildMutationEndsBeforeTheForkClientGivesUp` (`forkrun/vg_lease_test.go:331`, reads the Python literal) | invariant | `vgBuildMutationBudget < vgForkClientTimeout` and the literal in `canonical_index.py` is 60 | set the budget to 60 |

## 6. Impact checked

- `WipeVisualGraph` (`codegraph callers`): `forkrun/visualgraph.go:256` (build), `service/fork_visual_graph.go:512`
  (U6 wipe of a gone dataset), `service/dataset/crud.go:573`, `:676` (dataset delete, A-F4); tests
  `engine/qdrant/visual_graph_test.go:377-410`, `:424`, `:448`, `docengine_test.go:843`. All four callers want the
  fenced semantics; `:424` changes its body assertion (P-L2), `:448` (`sticky`) keeps passing. The text-write fence
  (`assertTextWritable`, `:88`) stays before the delete. Caller deadlines: the build wipe runs on the lease context
  (no deadline; the engine client's 60 s per request bounds it); `crud.go:573` runs under `cleanupCtx` (5 min,
  `:501`); `crud.go:676` runs under `wipeCtx = VGFencedTxTimeout` (30 s, `:674`, `forkrun/purge.go:200`). The old
  path sent nothing on an empty snapshot; the fenced delete waits for the drain, so under lag the post-commit wipe
  can now hit its 30 s and fail where it used to pass vacuously. R2-3 already records that this failure is logged
  and never retried; E widens that recorded gap by the drain time and does not redesign it.
- `DeleteMatchingPoints` callers unchanged: `docengine.go:328`, `storage.go:325`, `vision.go:24`, `storage_test.go:410`.
- `vgFence.run` is reached only as the `Fence` hook (`forkrun/visualgraph.go:180` → `forwardFenced`,
  `forkindex/visualgraph.go:363`); `vgBuildForwardTimeout` is read at `visualgraph.go:457` and the test `:1066-1090`;
  `vgBuildFenceWait` at `vg_lease.go:74` and the tests that shorten it (`:1092-1094`). No other writer or reader.
- Contract: the request and result of `fork-vg.v1` are untouched; the Go wipe is not part of the wire contract.
- L40's wipe sentence (`go_lab_rebase_prompt.md:2710-2712`) gains "by the full filter, server-fenced" when E lands;
  `vg_unit_plan.md:560` (R2-2) is closed by §4.

Open: the WAL record size for a TCM-sized filter delete (measure once on the lab); the `visual_graph_kwd` payload
index; P-L5 needs the lab Qdrant and waits for the running build; `points_by_filter` (`lib/shard/src/update.rs`) was
not read, its per-segment scan is taken from the resolver's comment (`resolve.rs:177-178`). Unverified: no timing
experiment was run; every claim about Qdrant comes from the `v1.19.0` sources named above, read offline. The
document is longer than one page because the brief's six sections each need their evidence.
