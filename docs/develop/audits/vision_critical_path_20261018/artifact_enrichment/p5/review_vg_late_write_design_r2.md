# Review r2: vg_late_write_design.md v2 (commit 490c057f0, delta 0f0730406..490c057f0)

Reviewer: codex gpt-6.1-sol (profile: default), TIER regular, round 2 of 2 (the cap). Codex output retained in the
session scratchpad as `codex_latewrite_r2.out`. Every finding below was re-checked against the code by the invoking
reviewer agent; R2-5..R2-9 were added in that verification; R2-1's severity was lowered from Codex's High (reason in
the row). Read-only: no lab, Qdrant or database touched. `git status` after the run: the only new modification is
`p5/lock_order_r2_4_design.md`, which Codex did not touch (read-only sandbox, no patch in its log); a parallel session
edits it.

## Impact checked

CodeGraph CLI (impact, callers, callees), Serena `find_referencing_symbols` (the `Fence` callback), grep for literals.

| Symbol | Found |
|---|---|
| `WipeVisualGraph` | 4 production callers: `forkrun/visualgraph.go:256`, `service/fork_visual_graph.go:512`, `service/dataset/crud.go:573`, `:676`. Doubles: `vgDeleteEngine` (`crud_visual_graph_delete_test.go:99`), `vgGraphEngine` (`fork_visual_graph_test.go:219`); real engine via `vgStore` in forkrun. Guard pins `docengine_test.go:843`, `visual_graph_test.go:377-448`. |
| `WipeVisualGraphFenced` (proposed) | Absent. Belongs on concrete `*qdrant.DocEngine` and the three local `visualGraphWiper` interfaces; the shared `engine.DocEngine` interface (`engine/engine.go:42`) is not involved. |
| `ProcessSidecar.VisualGraph` | Sole production caller: sweep `build` (`fork_visual_graph.go:347`) under `holdLease` (`:268`, release deferred `:274`). The only `forkindex.New` with a `VisualGraph` attempt is `forkrun/visualgraph.go:184`; `enrich.go:287` and `sidecar.go:365` build other attempts. |
| `forkvg_K` (`VGLocks`, `vg_lease.go:56-61`) | Held by the sweep's `build` path and by `deleteOffMarker` (`fork_visual_graph.go:294`); released explicitly on return (`vg_lease.go:185`), not only by TTL. |
| Build-row `ended` (`dao/visual_graph_ledger.go`) | Writers: `ArmBuild` (`:296-347`, `exhausted` and the new attempt's `""`), `EndBuild` (`:359-402`, demotes `success` to `superseded` at `:374-381`). |
| `VGLeaseHeld` (proposed) | Absent. Candidate reads: `Client.Exist` (`redis.go:364`, returns errors), `Get` (`:377`, returns errors), `TTL` (`:1000`, swallows errors as `-2`). Test seam `vgKvrocks` is unexported (`vg_lease.go:44`). |
| Other VG writers | `DetachDocumentOwner` (payload rewrite/deletes, under `forkvg_detach_K`; creates no row); `DropChunkStore → DeleteChunks` (deletes); `forkquery/labdata` importer (manual-only tool into absent targets, not a runtime path). None creates a vg1 row outside the build gateway at runtime. |

## Q1: r1 findings

| r1 | Verdict | Evidence |
|---|---|---|
| F1 | RESOLVED | P-L3 drains on every filter-carrying delete, P-L4 restated accordingly (design :174-175). |
| F2 | RESOLVED (sentence, gate); fallback claim overstated, see R2-3 | design :90-97 |
| F3 | RESOLVED for the main pin; the optional variant repeats the defect, see R2-4 | design :176 |
| F4 | RESOLVED as recorded impact (:573, :676, collection-wide fence, design :82-97, :123-128); the new §3.1 proof has gaps, R2-1, R2-5, R2-6 | |
| F5 | RESOLVED | design :28, :86-87 |
| F6 | RESOLVED | design :57, :140-141 |
| F7 | RESOLVED | design :155-156, :174, :181 |
| F8 | RESOLVED | design :39, :173, :187 |
| F9 | RESOLVED | 19 tracked files under `p5/qdrant_src_v1.19.0/`, README names tag object and commit `74f3e85b…`; `lib_shard_src_update_mod.rs:56-57` now carries `delete_points_by_filter`, closing r1's "not checkable". Authenticity not re-fetched (offline). |

## Findings

| # | UNIT | VERDICT | REASON | EVIDENCE | SCOPE | Status |
|---|---|---|---|---|---|---|
| R2-1 | §3.1 proof, residual list | Medium (Codex: High) | "A previous attempt's state is overwritten at the next arm, which happens only after the lease lapsed" is false. A `shutdown` (or `failed`) attempt releases `forkvg_K` explicitly on return; the marker stays due, so another ingestor can acquire and `ArmBuild` at once, overwriting `ended` with `""`. If that attempt ends `superseded`/`contended` without a mutation (settings refusal at acquire), or `success`, and releases, W(K) is false while the earlier attempt's timed-out upsert may still be queued in Qdrant; `crud.go:573`/`:676` then take the snapshot path and can verify 0 before it applies. Needs no TTL lapse. Lowered to Medium: the exposure is today's (all four callers use the snapshot path now), v2 narrows it and introduces no regression; the defect is an overclaimed proof and an unnamed residual, and the consequence is the same class as the named one (at most the in-flight batches of a deleted dataset, invisible to retrieval). | design :117-119; `fork_visual_graph.go:268-275`; `vg_lease.go:182-187`; `forkrun/visualgraph.go:229-230` (shutdown, no wipe), `:236-239` (settings superseded), `:249-251` (no wipe when `!Mutated`); `dao/visual_graph_ledger.go:323-347` | §3.1 only: either name this residual (shutdown/failed/lease-lost followed by an immediate re-arm whose attempt ends without draining) or carry the evidence across the arm (e.g. a verdict flag set by an evidence end and cleared only by a fenced wipe that verified 0). No time constant. | VERIFIED |
| R2-2 | §3.1 `superseded` and `:512` row | Low | `superseded` has a third origin: `EndBuild` demotes a `success` when the token moved or the KB row is gone; that run never entered the wipe switch, so "the build's own fenced wipe verified 0" is not why nothing is queued. The conclusion survives: success means every forward answered 2xx and the child sends `wait=True` (`qdrant_conn.py:1712`, `:1892`), so every write was applied. Also ":512 W(K) is never true" is literally false (the sweep holds `forkvg_K` there); the rule there is unconditional, so harmless. | `dao/visual_graph_ledger.go:374-381`; `forkrun/visualgraph.go:242-244`, `:249-251`; design :113-114, :126 | Proof wording | VERIFIED |
| R2-3 | E' fallback | Low (Codex: Medium) | "the trailing full-filter delete resolves to the stragglers only (a small record)" holds for the build wipe (`:256`, the gateway is stopped, stragglers ≤ the in-flight batches) but not for `crud.go:573` with W(K) true: a build armed on the new token may still be inserting while the snapshot slices run, and the trailing delete resolves all rows written meanwhile into one record. Bounded by the build's write throughput during the wipe, not by 256. With an empty snapshot E' is E. Fence correctness of E' is fine (each `has_id` slice and the trailer are filter-resolving, `resolve.rs:35-47`, `resolve_submit.rs:84-127`). | design :95-97, :127; `storage.go:337-354`; `resolve_submit.rs:24-27` | Restate the bound per caller; if the WAL gate fails, the :573 trailer needs the same measurement | VERIFIED |
| R2-4 | P-L5 optional variant | Low | The variant's mutation does not bite: with the upsert already queued ahead, an id delete of the same ids applies after it in FIFO order and also ends at 0 (r1 F3's point, repeated). The biting mutation is the snapshot path (no delete for an empty snapshot). | design :176; `shard_ops.rs:121-151`, `update_worker.rs:123-136` | P-L5 variant only | VERIFIED |
| R2-5 | `VGLeaseHeld` probe | Medium | The design allows `Client.TTL`, which returns `-2` for both an absent key and a Kvrocks error, so a failed probe reads as "no writer evidence" and selects the snapshot path; at `:676` the key is the only evidence. The design does not state what a probe error does. | design :119-121; `redis.go:1000-1010`; `Exist` `:364-374`, `Get` `:377-390`; `vg_lease.go:46-52` | Specify `Exist`/`Get` via `vgClient()` and fail closed: an error at `:573` fences (or fails the delete), at `:676` fences | VERIFIED |
| R2-6 | §3.1 predicate, P-L6 | Low | The no-key, no-build-row cell is not specified: a naive read of a missing row as `ended == ""` makes W(K) true for every fork dataset never built, reinstating r1 F4(a) (every fork dataset delete pays the collection-wide fence). Must be false (`ArmBuild` creates the row before any write, `visual_graph_ledger.go:306-320`). P-L6 also lacks a probe-error cell (R2-5) and a cross-attempt cell (R2-1). | design :106-107, :177 | P-L6 cells; the `dao` reader returns "no row" distinctly | VERIFIED |
| R2-7 | Probe test seam | Low | `vgKvrocks` is unexported in `forkrun`; P-L6's `crud.go` cells live in `service/dataset`. `VGLeaseHeld` needs to be an exported replaceable `var` (as `VGLocks` is) or those cells cannot be unit-tested. | `vg_lease.go:44`, `:56`; design :177 | Implementation shape §3.1 | VERIFIED |
| R2-8 | Interface split, guard pins | Low | Clean split on `*qdrant.DocEngine` plus the local interfaces, but §6 omits: `vgDeleteEngine` must gain `WipeVisualGraphFenced` (crud's interface needs both); the text-write fence table (`docengine_test.go:843`) and the scope guards (`visual_graph_test.go:384`, `:392`) pin only the snapshot method; the design says `assertTextWritable` stays before either delete, but no pin covers the fenced one. | `crud_visual_graph_delete_test.go:99`; `docengine_test.go:836-845`; `visual_graph.go:81-90` | Add the rows to P-L1/P-L2 or a P-L7 | VERIFIED |
| R2-9 | §3.1 reachability premise | Low, pre-existing | "A VG write reaches Qdrant only through a VisualGraph attempt" rests on the fork's behaviour: the index-mode `checkUpsert` checks id, kb_id, doc_id, availability and vector shape, not the absence of `visual_graph_kwd`; and the gateway forwards the child's query string unchanged, so `success ⇒ applied` rests on the fork sending `wait=True`. The fork does both today. | `gateway.go:954-990`, `:865`, `:881`, `:911`; `qdrant_conn.py:1712` | Record as premise; no change required | SUSPECTED (no shape seen that would emit it) |

## Q2-Q5

2. Reachability holds for the runtime build path (Impact table). `superseded ⇒ nothing queued` is right, with the
   reason corrected (R2-2). The named residuals are not the only ones: R2-1 (explicit release then immediate re-arm)
   is missing; the pre-read-lock stall and the `:573 → :676` window are named.
3. Yes, without a new writer: `Exist`/`Get` through `vgClient()`, fail closed, exported seam (R2-5, R2-7). The
   `WipeVisualGraphFenced` split is clean (R2-8 for the omitted double and guard pins).
4. E' is a correct fence fallback; its size bound holds for the build wipe and not for `:573` (R2-3).
5. P-L1..P-L4, P-L6 (for its stated cells), P-R1..P-R4 are sound with their named mutations; P-L5 main is a smoke
   check by design; the P-L5 variant has no biting mutation (R2-4); P-L6 misses three cells (R2-6).

## Remaining risk (round 2 is the cap; the operator decides)

- Pre-existing, narrowed by v2, not closed: late write after shutdown, lost lease, crash, a pre-read-lock stall; the
  explicit-release re-arm case (R2-1); the `:573 → :676` window; post-commit wipe never retried (R2-3 of the VG
  review); pre-fence gateway work outside the budget.
- Regression surface introduced by E (recorded in v2): collection-wide write block during the fence; dataset delete
  failing under lag at `:573`; graph-sized WAL record (gated, E' fallback, R2-3 bound).
- Design defects to fix at implementation (binding, not a further review round): R2-5 fail-closed probe, R2-6
  no-row cell, R2-7 seam, R2-8 pins, R2-1 residual named or evidence carried, R2-2/R2-4 wording.
- Not verified by anyone: timing, the WAL gate, mutation runs, source authenticity beyond the README hashes.

## Verdict

OK WITH RECORDED GAPS. Codex returned REWORK on R2-1 (as High); the reviewing agent lowered it because the gap is a
pre-existing exposure that v2 narrows without regression and the fix is confined to §3.1 (name the residual or carry
the evidence). If the operator wants the dataset-delete paths closed rather than narrowed, R2-1 is the one item
that needs a design change rather than a recorded gap.
