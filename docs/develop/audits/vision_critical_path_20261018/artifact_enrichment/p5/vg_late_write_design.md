# VG late write after verify 0 (F4) and the fixed 15/40 split (R2-2): design v2

Date 2026-11-06, v2 after review r1 (`review_vg_late_write_design_r1.md`, sol, OK WITH FIXES; all nine findings
folded, the F4 scoping as the operator decided). Branch `spike/go-qdrant-rc1`. Design only; no code, no lab writes.
Inputs: `review_vg_flag_on_plan_r1.md` F4 (:67-77), `review_vg_diff_r2.md` R2-2 (:27-35), `vg_unit_plan.md` "Diff
review" (:546-566), `vg_followup_design.md` v7.1 §1 (:80-116, wipe rule :107-110), V3/V4/V8 (:135-140), invariants
L39/L40 (`docs/develop/go_lab_rebase_prompt.md:2563`, `:2659`; the wipe sentence `:2710-2712`), contract
`vision_sidecar/CANONICAL.md` "Visual-graph mode `fork-vg.v1`" (:459).

**Outcome in one line.** The late write is reachable (Qdrant applies an operation after the client disconnects, and
the Go wipe fences nothing when its id snapshot is empty); it closes for the build-failure wipe with one server-fenced
filter delete, and for the three other wipe callers with the same delete behind a writer-evidence predicate (§3.1),
because the fenced delete holds the shared tenant collection's update fence. R2-2 gets a one-budget split (optional,
liveness only).

**Upstream sources.** Qdrant tag `v1.19.0` = commit `74f3e85b9473c62560006c043e13737ce6b48412` (the lab `qdrant-go`
runs the compose digest, image label `v1.19.0`); actix-http 3.13.1 = `actix/actix-web` tag `http-v3.13.1`, commit
`a945e09da884351ebaec2c3d521008e0046c5f3c` (Qdrant's `Cargo.lock:61-62`). The cited files are retained as flattened
copies in `p5/qdrant_src_v1.19.0/` (README there lists each path); line numbers below refer to those copies. Go
1.27.1 `net/http/transport.go:2332` (`(*persistConn).cancelRequest` → `closeLocked`).

## Qdrant semantics

| Question | Answer | Source |
|---|---|---|
| Does an upsert or delete with `wait=true` keep running after the client disconnects? | **Yes.** The REST handler awaits the update inline (`src/actix/api/update_api.rs:32-77`); the per-shard work is spawned on the collection's `update_runtime` and only its `JoinHandle` is awaited (`lib/collection/src/collection/point_ops.rs:234`): a dropped handler detaches the task, it does not cancel it. The handler is not even dropped on an orderly close: actix-http treats a read EOF as `READ_DISCONNECT` (`h1/dispatcher.rs:1156-1157`, `:1278-1285`) and starts shutdown only when no service call is in flight or `h1_allow_half_closed` is off (`:1360-1365`); the default is on (`actix-http/src/config.rs`, `h1_allow_half_closed: true`) and Qdrant sets only keep-alive, request-head and disconnect timeouts (`src/actix/mod.rs:182-191`). A reset before any read ends the dispatcher (`:1167-1176`), which drops the handler; the spawned update still runs. Go closes the connection on a cancelled request with a FIN (nothing of the response was read). | files named |
| Ordering on one collection | Per shard, applied order = WAL order: one update worker drains one bounded channel (200, `operations/shared_storage_config.rs:16`) in FIFO order (`update_workers/update_worker.rs:123-136`); a submit awaits the disk-space check (`shards/local_shard/shard_ops.rs:77`), holds `update_lock.read()` (`:79`), reserves a channel slot, writes the WAL under its lock and sends in the same critical section (`:121-151`). Two plain submits are ordered by who reserves first; tokio's semaphore and `RwLock` are FIFO. No cross-request ordering is promised to clients beyond that. The lab text collection is one shard on one node. | `shard_ops.rs:61-158` |
| Can a later delete-by-filter with `wait=true` plus a count fence an earlier in-flight upsert? | **Yes, for every upsert holding or granted `update_lock.read` before the delete's fence.** A delete by filter is "filter-resolving" (`lib/shard/src/resolve.rs:35-47`: `DeletePointsByFilter` true, `DeletePoints` by ids false). It takes `update_lock.write()` (waits out in-flight submits, blocks new ones), sends a `Plunger` and waits for it (the single worker answers it in queue order after every operation ahead of it is applied, `update_worker.rs:213-217`), resolves the filter against that state, then appends one id-based record (`shards/local_shard/resolve_submit.rs:9-27`, `:84-127`). The resolver scans every segment with `DeferredBehavior::WithDeferred` (`lib/shard/src/update/helpers.rs:87-95`), so deferred points, if any, are included; the lab has none anyway (`optimizer_config.prevent_unoptimized` unset by default, `operations/config_diff.rs:187`, `:632`; the fork's create body is pinned to `vectors`, `sparse_vectors`, `on_disk_payload`, `forkindex/gateway.go:624-641`). REST `wait=true` is `WaitUntil::Visible` (`shard_trait.rs` `impl From<bool>`, `src/common/update.rs:1256`), answered `Completed` after the apply (`update_worker.rs:194-203`), so a count or scroll after it reads the post-delete state. The REST `timeout` parameter only bounds the wait (`WaitTimeout`, `shard_ops.rs:195-216`); the operation still applies. There is no server-side bound on an operation shorter than the client's deadline. **Cost:** the fence is the collection's `update_lock`, not the dataset's: every other dataset's writes to the tenant collection wait for the fence, the drain, the resolution scan and the append (`resolve_submit.rs:86-127`). | files named |

## 1. Enumeration: gateway forwards on the VG path that can mutate Qdrant

All go through `Gateway.forward` (`internal/ingestion/forkindex/gateway.go:908-929`) on `ProcessSidecar.HTTPClient`
(120 s, `internal/ingestion/service/fork_document.go:92`). The child's Qdrant client gives up at 60 s
(`vision_sidecar/canonical_index.py`, pinned by `vgForkClientTimeout`, `forkrun/vg_lease.go:41`).

| # | Forward | Where | Deadline | What Go knows when the deadline fires |
|---|---|---|---|---|
| F1 | `PUT /collections/ragflow_<t>/points?wait=true` (the build's upsert of up to 64 rows), `pointWrite` | route `gateway.go:579-580`; `forwardFenced` `gateway.go:862-875`, `forkindex/visualgraph.go:360-375`; fence `forkrun/visualgraph.go:437-481` | fence wait 15 s (`vg_lease.go:34`, `visualgraph.go:449`), then one 40 s context for the token read and the forward (`visualgraph.go:68`, `:457`, `:480`) | `Mutated` was set before the forward started (`forkindex/visualgraph.go:368-370`, `:208`); `forward` returns the context error; `recordBackend("fenced forward failed")`, sticky, and 502 (`gateway.go:886-892`). The write is unknown: landed, in flight, or lost. |
| F2 | `POST /collections/ragflow_<t>/points/delete?wait=true` `{"points": ids}` (the fork's delete of the previous graph: `QdrantConnection.delete` scrolls the ids, then deletes 256 per call, `DEFAULT_SCROLL_BATCH_SIZE`, `vendor/rag/utils/qdrant_conn.py:57`, `:1873-1891`), `pointWrite` | route `:583-585`; check `checkVisualGraphDelete` reads the ids back first (`forkindex/visualgraph.go:278-306`, unfenced read on `r.Context()`) | as F1 | as F1. A delete by ids is not filter-resolving: it has no server fence of its own. |
| F3 | Schema routes of index mode (`PUT /collections/<c>`, `PATCH`, `PUT .../index`, `PUT .../vectors/<n>`; `:570-577`), admitted on a VG attempt, fenced, not `pointWrite` | `gateway.go:862-875` | as F1 | backend failure, 502; `Mutated` untouched. Idempotent schema calls; no rows. |
| W | The wipe today: `WipeVisualGraph` (`internal/engine/qdrant/visual_graph.go:81-108`): W1 scroll the ids of `kb_id ∧ vg1` (256 per page, `storage.go:293-318`); W2 `POST points/delete?wait=true` with `kb_id ∧ has_id(slice) ∧ vg1` per 256 ids (`storage.go:337-354`), **no call when W1 found no id**; W3 scroll limit 1, any row is an error (`visual_graph.go:100-106`) | four callers, §3.1 | a failed W2 or W3 is the caller's error; the rows stay. |

Same gateway, other paths (checked, out of scope here): an index attempt forwards on `r.Context()` with no Go deadline
(`gateway.go:877`); its compensation deletes the journalled ids by `{"points": ids}` (`forkindex/state.go:304-327`),
which is not filter-resolving, so it relies on FIFO order only, and the index path has no verify step. An enrichment
attempt has no compensation (`state.go:252-253`). A purge's detach (`DetachDocumentOwner`, `visual_graph.go:31-76`)
scrolls before it writes and is exposed to the same class. These are recorded, not designed.

## 2. The failure sequence

| Step | What happens | Evidence |
|---|---|---|
| S1 | The child inserts a batch: F1 arrives at the gateway, passes the fence, `Mutated=true`, the forward starts at T0. | `forkindex/visualgraph.go:363-372` |
| S2 | Qdrant parses the body and submits: `update_from_client` → `update_runtime.spawn` → `update_local` (`local.read()`, rate limiter only under strict mode) → `submit_update` → disk check → `update_lock.read()` → reserve → WAL write + send → wait for the apply. | `point_ops.rs:161-234`, `replica_set/update.rs:41-140`, `shard_ops.rs:61-158` |
| S3 | T0+40 s: the forward's context ends; Go closes the connection; `forward` returns the error; the backend failure is recorded (sticky) and the child gets 502. | `visualgraph.go:457`, `gateway.go:886-892`, `transport.go:2332` |
| S4 | Qdrant keeps the operation: the handler continues on the FIN, and the spawned update is detached either way. The upsert is appended and applied when its turn comes, whenever that is. | Qdrant table |
| S5 | The child's `insert` catches the error, sleeps 1 s and retries once (`ATTEMPT_TIME = 2`): a second F1 with the same point ids. The retry only keeps the child going and makes the repeated upsert idempotent (same ids, same payload): the build cannot end `success` any more, since success requires `run.Backend == ""` (`forkrun/visualgraph.go:242-243`) and the recorded failure stays. Either the retry fails too and the child raises at once, or the child finishes its batches and the build still ends `failed`; both end with `Mutated`, so W runs, at the earliest about T0+81 s plus the exit. | `qdrant_conn.py:55`, `:1707-1718`; `forkrun/visualgraph.go:206-215`, `:242-256`; `gateway.go:886-892` |
| S6 | W1 scrolls. The first upsert of a build follows the fork's own delete of the old graph (`vendor/rag/visual_graph.py:2213-2224`), so when the late upsert is not yet applied **W1 finds no id, W2 issues no delete, and W3 reads 0**: `Wiped=true`, `ended: failed`. Nothing fenced the in-flight upsert. | `storage.go:337-354` (no delete for an empty snapshot), `visual_graph.go:97-107` |
| S7 | The upsert applies after W3: up to 64 `vg1` rows of a failed build stay, unseen by any check, until the next build's delete (F2) or a dataset delete. The §1 rule "never a partial graph" (design :107-110, L40 :2710-2712) is broken silently. | S4 |
| S6' | Variant with rows at W1 (a later batch failed): W2's `has_id` selector excludes the unapplied rows, but W2 is a filter delete, so Qdrant applies the late upsert before resolving W2 (`resolve_submit.rs:84-100`); the rows survive W2 and W3 sees them: `failed` with "wipe left ... rows", `Wiped=false`. Detected, not silent; the rows still stay. | `resolve.rs:35-47`, `visual_graph.go:104-106` |

Reachability. S7 needs the upsert's apply to lag more than about 80 s behind its arrival while W1 and W3 complete:
a full update queue (200 operations) or a long apply ahead of it (a large delete, a purge's detach, an optimizer
holding the segment) on the shared tenant collection. The same lag is what makes F1 time out in the first place, so the
two conditions are correlated, not independent. The variant where the upsert has not yet been granted
`update_lock.read` when the wipe's fence is taken (parked at the disk-space check, `shard_ops.rs:77`, or before
`submit_update`) needs a pre-submit stall of the same length; on the lab's single node the only locks on that path
(`shards_holder` read, `local` read) are held for writing by shard transfers and resharding, which do not occur
there, and no stall at the disk check has been observed. The gap is therefore **reachable (S6/S7), under load, and
bounded by the fence below**; it is not "not reachable".

## 3. Options and recommendation

| Option | Verdict | Why |
|---|---|---|
| A. Drain in-flight forwards before the wipe | Already there, and insufficient | `Stop` waits for admitted mutations (`gateway.go:336-353`), but at S3 the forward has already returned: Go holds nothing to drain; the in-flight work is inside Qdrant. |
| B. Wipe, wait, re-verify with a bound tied to Qdrant's request timeout | Rejected | Qdrant has no server-side bound on applying an accepted operation (REST `timeout` bounds the wait only, `shard_ops.rs:195-216`; actix timeouts cover the request head and the disconnect). There is nothing to tie the wait to; any constant is a guess. |
| C. Generation tag on points | Rejected | Changes the fork's row shape (golden field sets, `forkindex/visualgraph.go:85-95`, contract "Families") and every reader; far outside the smallest change. |
| D. Server-side timeout shorter than the client's | Rejected | Does not exist in Qdrant 1.19 for the apply (see B). |
| **E. Fenced wipe: one delete by the full filter** | **Recommended, scoped per caller (§3.1)** | `WipeVisualGraphFenced` issues one `POST /collections/<c>/points/delete?wait=true` with `{"filter": kb_id ∧ visual_graph_kwd = vg1}` (`scopedFilter(scope, nil, marker)`), with no id snapshot and no `has_id`, then the existing W3 verify. Qdrant takes the update fence, drains everything granted the read lock before it, resolves the filter against that state and deletes it; `wait=true` returns after the apply, so W3 is a real verification. Today's `WipeVisualGraph` (snapshot path) stays for the callers without writer evidence; `DeleteMatchingPoints` and its other callers are untouched. |

**Failure state of E.** (1) The delete's wait covers the fence, the drain and the apply: under the same lag that
caused F1 to time out it can exceed the engine client's per-request timeout (`qdrant.timeout`, lab 60 s,
`/home/jo/rf/config_go/service_conf.go-lab.yaml:69`, `engine/global.go:75-76`); the wipe then errors and the caller
handles it as it handles a failed W2 today (§3.1). Detected and logged, not silent. (2) Not covered: an upsert that is
granted `update_lock.read` only after the wipe's fence (parked at the disk check or before `submit_update`; not
reachable on the lab's single node, no stall observed). (3) **Collection-wide cost.** The fence blocks every write to
the tenant collection (every dataset of the tenant) for the drain, the resolution scan and the append; with E it is
paid on every build-failure wipe, including one with no row to delete, and on the §3.1 callers when the predicate
holds. (4) **One WAL record.** The resolved delete is one WAL record carrying every matched id (`resolve_submit.rs:24-27`,
"Splitting oversized resolutions is a follow-up"). The fork's own wipe does not do this: it deletes by id lists of
256 (`qdrant_conn.py:1873-1891`), so a graph-sized single record is a new size class. **Gate:** before E runs on
TCM-sized graphs, measure on the lab, after the running build, the WAL record of one fenced delete of TCM's graph
(row count, record bytes, request wall time, against `wal_capacity_mb`); the implementer records the numbers in the
P5 run log. **Fallback if too large:** E' keeps today's `has_id` slices (each already a filter delete, fenced, with a
256-id record) and appends one full-filter delete as the fence, which then resolves to the stragglers only (a small
record), then W3. E' costs one extra fence per wipe and is otherwise E.

### 3.1 Per-caller rule (operator decision on review finding 4)

A VG write of dataset K reaches Qdrant only through a gateway built with a `VisualGraph` attempt
(`forkindex.New`, `forkrun/visualgraph.go:184`), which exists only inside `ProcessSidecar.VisualGraph(K)`
(`:161-270`), called only by the sweep's `build` (`service/fork_visual_graph.go:347`) while the sweep holds the KB
lease `forkvg_K` (`VGLocks`, `:280`; L40). Writer evidence for K is therefore:

**W(K) := the key `forkvg_K` exists in Kvrocks, or K's build row has `ended ∉ {success, superseded, contended}`
(that is `""`, `shutdown`, `failed`, `exhausted`).**

Proof that ¬W(K) leaves no VG write of K queued in Qdrant. The key exists for the whole build and until the sweep's
release or the lease TTL (`RunLeaseTTL` 5 min, `forkrun/lease.go:28`), so "no key" means no build of K is running.
The row's `ended` is this attempt's end (`dao/visual_graph_ledger.go:39-49`, `:359-402`): `success` means every
forward answered 2xx with `wait=true`, so every write was applied before the build returned (no queued write);
`superseded` and `contended` mean either no row write was sent or the build's own fenced wipe verified 0 before the
end was written (a failed wipe turns the outcome into `failed`, `forkrun/visualgraph.go:256-267`), so nothing of this
attempt is queued. The other values are evidence: `""` is a lost lease (no end written, `fork_visual_graph.go:426-428`)
or a crash, both without a wipe; `shutdown` wipes nothing (`:440-441`, `forkrun/visualgraph.go:248-252`); `failed`
does not record whether its wipe verified, so it is treated as evidence; `exhausted` is written by `ArmBuild` over a
`""`/`failed` previous attempt (`:336-341`). A previous attempt's state is overwritten at the next arm, which happens
only after the lease lapsed; that bound is the residual named below. The probe is read-only: `Client.Get` or
`Client.TTL` on the key (`engine/kvrocks/redis.go:377`, `:1000`), a new helper `forkrun.VGLeaseHeld(ctx, kbID)`;
`Acquire` is not used (it would take the lease, `redis.go:1049-1058`).

| Caller | Rule | Bounds and cost | Failure state |
|---|---|---|---|
| Build-failure wipe, `forkrun/visualgraph.go:256` (`Mutated` true: a forward of this build may be in flight) | **always fenced** | build lease context (no deadline); engine client 60 s per request (lab); one collection-wide fence per failed build, rows or not | wipe error → `failed`, `Wiped=false`, rows stay until F2 of the next build or a dataset delete (today's state, L40); logged |
| Sweep's gone-dataset wipe, `service/fork_visual_graph.go:512` | **snapshot path (today's)**; W(K) is never true here | reached only from `end()` on a `superseded` end (`:461-462`), under this build's lease: with `run.Mutated` the build's own fenced wipe already verified 0 (else the outcome is `failed` and `:512` is not reached); without it this build sent no row write. `visualGraphPublishTimeout` 3 min context (`:493`), 60 s per request | logged only (`:513`). Residual: a previous attempt that lost its lease, whose queued write outlives the 5 min lease lapse plus this whole build; not credible, recorded |
| Dataset delete, pre-transaction, `service/dataset/crud.go:573` (`forkGuard` holds the documents' run leases, `:507`, not `forkvg_K`; a build can be running; the row and the build row still exist) | **fenced iff W(K)**, else snapshot | `cleanupCtx` 5 min (`:501`), 60 s per request; an error fails the dataset delete before its transaction (`:574`, user-facing, retryable); the fence blocks the tenant's writes for the drain | under lag the fenced delete can time out where the snapshot path passed vacuously: the delete fails and the user retries; recorded as a new, bounded regression surface |
| Dataset delete, post-commit, `crud.go:676` (row and build row gone; a build that armed on the delete's token after `:573` may have written, A-F4) | **fenced iff `forkvg_K` exists** (the only evidence left), else snapshot | under the fence lock, `wipeCtx = VGFencedTxTimeout` 30 s (`:674`, `forkrun/purge.go:200`); logged only (`:655-657`, R2-3) | the fenced delete can hit 30 s under lag: logged, never retried (R2-3, widened by the drain time). Residual: a build that armed after `:573`'s probe, wrote, and ended `shutdown` or lost its lease before `:676`'s probe with the key already released or lapsed; recorded |

Implementation shape: `DocEngine.WipeVisualGraphFenced(ctx, index, kbID)` beside `WipeVisualGraph`; the three
`visualGraphWiper` interfaces (`forkrun/visualgraph.go:146`, `service/fork_visual_graph.go:35`, `crud.go:683`) name
the method they use; `crud.go` evaluates W(K) once at `:572` (`VGLeaseHeld` + the build row's `ended` through a
small `dao` reader of the verdict) and the key probe again at `:676`.

Not changed: the fork's F2 stays a delete by ids (the contract), the gateway's checks, the fence, the outcomes.

## 4. R2-2: the fixed 15 s + 40 s split

Today (`vgFence.run`, `forkrun/visualgraph.go:449-480`): wait up to 15 s for the fence lock, then one 40 s context for
the token read and the forward. (a) A forward of 40-55 s on a free fence fails although the child would wait 60 s;
the recorded backend failure is sticky, so the build is lost at that first attempt whatever the retry does (§2 S5).
(b) A 15 s wait behind a stalled bump returns `ErrLeaseUnavailable` (`forkrun/lease.go:19`, a plain error, not
wrapped by `forkindex.Verdict` at `visualgraph.go:454`), so `fenceRefused` records a backend failure and answers 502
(`forkindex/visualgraph.go:387-393`), not `superseded`.

(b) is covered for F1 and not for F2. The child's `insert` retries once after 1 s (`qdrant_conn.py:1707-1718`) and
the retry re-reads `BumpPending` and the token (`visualgraph.go:438-444`, `:463-475`): while the purge still waits,
or once it bumped, the fence refuses the retry with `ErrVisualGraphSuperseded`, `vgSuperseded` is set
(`forkindex/visualgraph.go:381-382`) and the outcome switch takes `gateway.Superseded()` (`forkrun/visualgraph.go:231`)
before the recorded backend failure: the build ends `superseded`, no retry spent. Only a stall that spans both
attempts ends `failed`. The fork's `delete` (`qdrant_conn.py:1873-1900`) has no retry loop, so a 15 s stall on F2, the
build's first mutation, ends `failed` with retry+1 at once. Keeping the 15 s cap keeps the purge unstarved (§10.1
row 1 of the design); no change for (b).

(a) Recommended, small: **one budget**. `var vgBuildMutationBudget = 55 * time.Second` (a `var`, as `vgBuildFenceWait`
is, so tests shorten it; it replaces the `const vgBuildForwardTimeout`, `visualgraph.go:68`); `run` opens
`budgetCtx = WithTimeout(ctx, vgBuildMutationBudget)` before the fence wait, passes it to `AcquireWithin` (the lock's
own wait stays 15 s), and uses it as `heldCtx` for the read and the forward. A free fence gives the forward about
55 s; a 10 s wait leaves 45 s; the 15 s cap keeps at least 40 s. The pinned `< 60 s` invariant holds unchanged
(`TestVGBuildMutationEndsBeforeTheForkClientGivesUp`, `forkrun/vg_lease_test.go:331`, reads the Python literal), and
the sum stays inside `vgFenceTTL` (2 min). Pre-existing and unchanged: the budget starts in `vgFence.run`, not at
request arrival; `BumpPending` and, for F2, `checkVisualGraphDelete` on the unbounded `r.Context()` run before it and
share the 5 s slack. The change is confined to `vgFence.run` and the constants; the doc comments at
`visualgraph.go:63-67` and `vg_lease.go:25-30` follow. Leave-as-is is also correct (liveness only); the split costs
five lines and removes a regression introduced by a review fix. Failure state: unchanged outcomes; a forward now
fails at up to 55 s instead of 40 s, still inside the child's 60 s.

## 5. Pins (one per cell, with the mutation that must make each fail)

| Pin | Tier, place | Cell | Asserts | Mutation that kills it |
|---|---|---|---|---|
| P-L1 | unit, `engine/qdrant/visual_graph_test.go` (`newMemEngine`) | E, empty snapshot | `WipeVisualGraphFenced` on a dataset with no `vg1` row still issues exactly one `points/delete?wait=true` whose filter is `must [kb_id, visual_graph_kwd=vg1]` with no `has_id`, then the limit-1 verify scroll | route the fenced wipe through the id snapshot: no delete call |
| P-L2 | unit, same file (beside `TestWipeVisualGraphDeletesOnlyTheDatasetsMarkedRows`, `:418`, which keeps pinning the snapshot path) | E, rows present | rows 1 and 2 of kb1 go, the GraphRAG row and kb2's row stay; one write, filter as P-L1 | add `has_id` to the filter: the body assert fails |
| P-L3 | unit, `forkrun/visualgraph_test.go` (`vgStore`) | E, the S6/S7 sequence | `vgStore` gains a deferred mode: a `PUT points` is parked (not stored) and its response delayed past a test-shortened `vgBuildMutationBudget`; **any `points/delete` carrying `filter` first applies every parked upsert, then deletes** (the modelled Qdrant fence, `resolve.rs:35-47`; a `{"points": ids}` delete does not drain); parked upserts still pending at the end of the run are applied by the test ("late apply"). Script: `acquireStep`, `upsertStep`, `resultStep("error")`. Assert `run.Wiped`, outcome `failed`, backend failure recorded, and `graphRows()` empty after the final apply | the build wipe uses the snapshot path: no delete is sent for the empty snapshot, the parked upsert lands at the end, rows non-empty |
| P-L4 | unit, same | E, S6' | an old row present, a parked upsert, failure: `Wiped=true` and zero rows after the final apply. Under the double's drain rule, today's code sends the `has_id` delete, which drains (the parked upsert is stored) and removes the old row only; W3 finds the parked row: "wipe left", `Wiped=false`. With E the full-filter delete drains and removes both | the build wipe uses the snapshot path: `Wiped=false`, one row left |
| P-L5 | integration (`//go:build integration`), real lab Qdrant, after the TCM build | S4, cancellation survival (smoke check, no fence claim) | throwaway collection: an upsert with `wait=true` whose context is cancelled after 1 ms (the connection closes); the point exists within 3 s. This is the control that S4 is real; it has no biting mutation and claims nothing about E. Optional variant for E: queue a large filter delete ahead (a controlled backlog), cancel the upsert, fenced delete, count 0, then a `{"points": ids}` delete in its place leaves the late row | none (smoke check); the variant's mutation is the id delete |
| P-L6 | unit, `service/dataset` and `forkrun` tests | §3.1 predicate | W(K) true with the key present and no row; true with no key and `ended` `""`, `shutdown`, `failed`, `exhausted`; false with no key and `success`, `superseded`, `contended`; `crud.go:573` calls the fenced wipe exactly when W(K); `:676` exactly when the key exists | drop `shutdown` from the set: the `shutdown` cell fails; probe with `Acquire`: the key is taken during the test |
| P-R1 | unit, `forkrun/visualgraph_test.go` (extend `TestVGBuildFenceBoundsTheWaitTheReadAndTheForward`, `:1066`) | R2-2(a), free fence | forward deadline within `[start+54 s, start+56 s]` (budget shortened proportionally in the test) | keep a 40 s timeout after the lock: deadline at ~40 s |
| P-R2 | unit, same | R2-2(a), contended then free | fence held elsewhere for 3 s then released: forward deadline still at `start+budget`, not `acquired+budget` | derive the budget from the acquisition time: deadline later than `start+budget+1 s` |
| P-R3 | existing `:1092-1110` | wait cap | the wait still gives up within the build wait (`ErrLeaseUnavailable`) | pass the budget as the lock's wait: the wait exceeds the cap |
| P-R4 | existing `TestVGBuildMutationEndsBeforeTheForkClientGivesUp` (`vg_lease_test.go:331`) | invariant | reads the `vgBuildMutationBudget` var: `< vgForkClientTimeout`, and the literal in `canonical_index.py` is 60 | set the budget to 60 |

## 6. Impact checked

- `WipeVisualGraph` (`codegraph callers`, review r1 table): `forkrun/visualgraph.go:256` (build, becomes fenced),
  `service/fork_visual_graph.go:512` (unchanged), `service/dataset/crud.go:573` and `:676` (fenced behind W(K) and
  the key probe); tests `engine/qdrant/visual_graph_test.go:377-410`, `:418`, `:444`, `docengine_test.go:843` keep
  pinning the snapshot path; the fenced method gets P-L1/P-L2. The text-write fence (`assertTextWritable`,
  `visual_graph.go:88`) stays before either delete.
- `DeleteMatchingPoints` callers unchanged: `docengine.go:328`, `storage.go:325`, `vision.go:24`, `storage_test.go:410`.
- `vgFence.run` is reached only as the `Fence` hook (`forkrun/visualgraph.go:180` → `forwardFenced`,
  `forkindex/visualgraph.go:363`; Serena callback reference per review r1); `vgBuildForwardTimeout` is read at
  `visualgraph.go:457` and the test `:1066-1090`; `vgBuildFenceWait` at `vg_lease.go:74` and the tests that shorten
  it (`:1092-1094`). No other writer or reader.
- New surface: `VGLeaseHeld` (read-only Kvrocks probe) and a `dao` reader of the build row's `ended`; both reached
  from `crud.go` only. `VGFencedTxTimeout` readers (`FencedTransaction`, `wipeVisualGraphAfterDelete`) unchanged.
- Contract: the request and result of `fork-vg.v1` are untouched; the Go wipe is not part of the wire contract.
- L40's wipe sentence (`go_lab_rebase_prompt.md:2710-2712`) gains "the build wipe deletes by the full filter,
  server-fenced; dataset delete fences behind writer evidence" when E lands; `vg_unit_plan.md:560` (R2-2) is closed by §4.

Open: the WAL record gate (§3, measured on the lab after the TCM build; E' is the fallback); whether `visual_graph_kwd`
carries a payload index (the resolution scans by `kb_id` otherwise, as the fork's own delete does); P-L5 waits for the
lab. Unverified: no timing experiment and no mutation run yet; every Qdrant claim comes from the retained `v1.19.0`
copies, read offline. Residuals named in §3.1 are recorded, not closed. The document is longer than one page because
the brief's six sections each need their evidence.

## Review cap reached (r2, sol, 2026-11-06): OK WITH RECORDED GAPS (`review_vg_late_write_design_r2.md`)

Binding on the implementation, with no further design round:
- **R2-1 (operator 2026-11-06: recorded as a residual, not closed):** the cross-attempt residual. A `shutdown` or `failed` end releases `forkvg_K` at once, and a re-arm can then
  overwrite `ended`. W(K) can turn false while the old attempt's upsert is still queued. Either name it as a residual in
  §3.1, or carry the evidence across the arm with a flag that only a fenced wipe that verified 0 clears. This is the one
  item that needs an operator decision if the dataset-delete paths are to be closed rather than narrowed.
- **R2-2:** correct the wording. A success demoted to `superseded` never ran a wipe; nothing is queued because every
  forward returned 2xx with `wait=True`. `:512` holds the key, but it always takes the snapshot path.
- **R2-4:** P-L5's variant mutation is the snapshot path, not an id delete.
- **R2-5:** `VGLeaseHeld` uses `Exist`/`Get` through `vgClient()`, not `TTL`, and a probe error fails closed (fenced).
- **R2-6:** P-L6 gains the cells "no key and no row" (false), "probe error" (fenced) and the R2-1 cross-attempt cell.
- **R2-7:** `VGLeaseHeld` is an exported, replaceable var, as `VGLocks` is.
- **R2-8:** add the fenced method to `vgDeleteEngine`, a row in the text-write fence table (`docengine_test.go:843`),
  and rows in the scope guards (`visual_graph_test.go:384,392`).
- **Recorded:** R2-3 (E' bound per caller; measure the `:573` trailer under the WAL gate) and R2-9 (a premise:
  index-mode `checkUpsert` does not reject `visual_graph_kwd`, and the gateway does not force `wait=true`; both rely on
  today's fork behaviour).
