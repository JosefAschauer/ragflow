Reviewer: codex gpt-6-astra (profile: default), codex 0.174.0, runtime 146 s, exit 0, session 01a24fec-f8ef-7863-afde-48b956d21f1b

**SHIP WITH FIXES.** One new concurrency defect: overlapping failed PageRank saves can restore an unapplied value and make a retry skip the store update. No additional worker-publication, wait, or duplicate-submission defect found.

Reviewed `5e32962f4..098477b58` at verified HEAD `098477b58cc04aa46396f2d37820dba37a7296de`. Tests were inspected as evidence, not executed; the reported 100 mutant kills and green tiers remain unverified here.

## Impact checked

Ran CodeGraph `impact submitForkVisionConverge`, `callers updateForkDatasetPass`, and `impact writeBackForkPagerank` from the specified worktree.

- Submission has one production site: `updateForkDatasetPass`.
- Its callers are `updateForkDataset` and the two pass sites in `updateForkDatasetVision`.
- `UpdateForkDataset` owns the shared `forkSave` and calls `answer` once.
- Write-back is reached through `forkPagerankNotApplied` after the committed pass’s PageRank failure.

Inspected the DAO read and shared PageRank timeout only to resolve the requested lock and timing questions.

## 1. Goroutine cleanup and publication

**UNIT:** `submitForkVisionConverge`, `wait`  
**SEVERITY:** None for terminating execution  
**VERDICT:** PASS, subject to the liveness qualification in question 3  
**REASON:** After slot acquisition, defers execute publication/recovery → close `done` → release slot → `wg.Done`. Normal and recovery publication are mutually exclusive. Recovery logging catches its own panic. `wait` reads `handle.outcome` only after receiving from `done`, establishing the required happens-before relation, and returns a copy.

No double publication or publication after close was found. However, a permanently queued or blocked worker cannot execute its cleanup. Also, receiving `done` does not prove that the subsequent slot release and `wg.Done` have already executed.

**EVIDENCE:** [fork_vision_converge.go:63](/home/jo/rf/ragflow_go-prc267u0/internal/service/dataset/fork_vision_converge.go:63), lines 63–85, 102–104, 111–124. Panic-once and panic-always tests assert outcome, drain completion and empty slots at [fork_vision_converge_test.go:387](/home/jo/rf/ragflow_go-prc267u0/internal/service/dataset/fork_vision_converge_test.go:387).  
**SCOPE:** Worker cleanup and outcome synchronization.

## 2. Wait boundary, negative duration and timer ownership

**UNIT:** `forkVisionConvergeHandle.wait`, `forkSave.answer`  
**SEVERITY:** None  
**VERDICT:** PASS  
**REASON:** The first select only waits; the second select provides the single authoritative completion observation. If timer and completion are simultaneously ready, either initial choice leads to that same final observation.

Completion visible at the final observation is accepted—even after the nominal deadline. Completion after that observation cannot revise the returned answer. This is explicitly pinned observation-time semantics, not a timestamp check.

Negative remaining duration makes the timer immediately eligible; it does not grant another ten seconds. `Stop` is deferred. The timer is private and never reused, so an undrained event does not create a persistent timer leak.

**EVIDENCE:** [fork_vision_converge.go:111](/home/jo/rf/ragflow_go-prc267u0/internal/service/dataset/fork_vision_converge.go:111), [fork_routes.go:485](/home/jo/rf/ragflow_go-prc267u0/internal/service/dataset/fork_routes.go:485). Expired-handle checks: [fork_vision_converge_test.go:427](/home/jo/rf/ragflow_go-prc267u0/internal/service/dataset/fork_vision_converge_test.go:427). Finished-after-deadline answer semantics: [fork_vision_converge_route_test.go:463](/home/jo/rf/ragflow_go-prc267u0/internal/service/dataset/fork_vision_converge_route_test.go:463).  
**SCOPE:** Deadline ties, overdue entry and response snapshot.

## 3. Slot starvation and submitting-request deadlock

**UNIT:** Worker admission and `ConvergeVisionQuantization` termination  
**SEVERITY:** Operational limitation explicitly accepted by R1  
**VERDICT:** PASS against the binding design; lifetime is unbounded  
**REASON:** Yes, a worker can hold a slot indefinitely:

- Context deadlines cannot force a synchronous call that ignores cancellation to return.
- Repeated changes to the observed `(generation, mode)` reset `stalled`. Sustained changes with continued mismatches can prevent termination indefinitely. Saves that leave that pair unchanged do not reset it.
- Four such workers block all subsequent slot acquisition; queued goroutines and wait-group entries can accumulate.

No submitting-request self-deadlock was found. Submission occurs after `Transaction` returns successfully, so the submitting transaction has released its row locks. The converge reads through `dao.DB`, without acquiring the tenant lock. On the vision path that tenant lock can remain held during post-commit work, but it is released before `answer` joins. There is no circular wait between those paths.

**EVIDENCE:** [fork_vision_converge.go:65](/home/jo/rf/ragflow_go-prc267u0/internal/service/dataset/fork_vision_converge.go:65), lines 65–71 and 131–156; [converge.go:77](/home/jo/rf/ragflow_go-prc267u0/internal/forksettings/converge.go:77), lines 77–119; [fork_routes.go:790](/home/jo/rf/ragflow_go-prc267u0/internal/service/dataset/fork_routes.go:790), lines 790–808; [fork_profile.go:127](/home/jo/rf/ragflow_go-prc267u0/internal/dao/fork_profile.go:127); [fork_vision_settings.go:275](/home/jo/rf/ragflow_go-prc267u0/internal/service/dataset/fork_vision_settings.go:275). R1 explicitly accepts this lifetime at [u8_design.md:112](/home/jo/rf/ragflow_go-prc267u0/docs/develop/audits/prc267_go_plan_20261205/u8_design.md:112).  
**SCOPE:** Termination and lock dependency only.

## 4. Multiple passes and handle ownership

**UNIT:** Commit point and retry control flow  
**SEVERITY:** None  
**VERDICT:** PASS  
**REASON:** One request can execute multiple passes but cannot submit multiple converges through this control flow. Vision/embedding pending signals originate inside the transaction and cause rollback before submission. A committed pass returns success or a route refusal, neither of which triggers another pass.

The same `forkSave` travels through all pass sites. `answer` joins its sole committed handle once, or no handle when no vision store exists.

**EVIDENCE:** [fork_routes.go:465](/home/jo/rf/ragflow_go-prc267u0/internal/service/dataset/fork_routes.go:465), lines 465–488, 531–549, 738–739, 778–808; [fork_vision_settings.go:283](/home/jo/rf/ragflow_go-prc267u0/internal/service/dataset/fork_vision_settings.go:283), lines 283–299.  
**SCOPE:** Submission count and handle selection; excluded pin gaps are not re-reported.

## 5. Overlapping failures restore an unapplied PageRank

**UNIT:** `forkPagerankNotApplied` / `writeBackForkPagerank`  
**SEVERITY:** Medium  
**VERDICT:** FIX  
**REASON:** The CAS protects a currently different value, but rollback chains are unsafe:

| Order | Request A | Request B | Row |
|---|---|---|---|
| 1 | Captures old `0`, commits `5` | | `5` |
| 2 | Store call remains pending | Captures old `5`, commits `7` | `7` |
| 3 | Store fails; CAS `5→0` affects zero rows | | `7` |
| 4 | | Store fails; CAS `7→5` succeeds | `5` |
| 5 | Retry `5` sees equality and skips the store | | `5` |

Choose store failures that apply nothing: chunks still hold `0`. Both write-back statements complete without database errors, yet the final row holds unapplied `5`. A retry of A can report success without repairing the chunks.

This is distinct from the excluded A-B-A case and failed-write-back gap. It requires two overlapping saves with failed store calls. The ordinary path releases its database locks before those calls; the tenant lock is not universally acquired.

The separate zero-row concern is sound: production constructs a PageRank update only when `n != old`. Thus a matching write-back necessarily changes the value. The checked-in lab DSN omits `clientFoundRows`, but changed-row semantics cannot produce a false zero from an unchanged assignment on this path. Zero can also mean deletion, so the WARN’s “newer value stays” wording is not universally literal.

**Recommended fix:** Serialize PageRank saves for the same dataset from old-value capture through store result/write-back, across replicas, or introduce reconciliation that does not treat an earlier unconfirmed save as an applied rollback baseline. Add the two-failure schedule above as a regression test.

**EVIDENCE:** Old-value capture and equality skip: [fork_routes.go:744](/home/jo/rf/ragflow_go-prc267u0/internal/service/dataset/fork_routes.go:744), lines 744–755. Post-commit store call: lines 790–815. Detached five-second write-back and CAS: [fork_routes.go:831](/home/jo/rf/ragflow_go-prc267u0/internal/service/dataset/fork_routes.go:831), lines 831–860. DSN: [database.go:331](/home/jo/rf/ragflow_go-prc267u0/internal/dao/database.go:331). Existing tests cover a concurrent different value and a no-concurrency control, not this rollback chain: [fork_pagerank_mysql_integration_test.go:26](/home/jo/rf/ragflow_go-prc267u0/internal/service/dataset/fork_pagerank_mysql_integration_test.go:26).  
**SCOPE:** New write-back concurrency/retry defect; demonstrated by code interleaving, not runtime reproduction.

## 6. Timeout ordering and late outcomes

**UNIT:** Per-call deadlines, route wait and PageRank write-back  
**SEVERITY:** None newly identified  
**VERDICT:** PASS against §7  
**REASON:** Each converge call gets a fresh ten-second context; the worker has no aggregate deadline. Queue time and prior post-commit work consume the route’s ten-second wait budget measured from submission.

The PageRank store call has its existing thirty-second bound, followed on failure by the detached five-second write-back. If those consume the wait budget, the join adds no fresh ten seconds. A response may therefore occur approximately thirty-five seconds after submission for these steps alone; the design permits that.

That is not a whole-route upper bound: §7 explicitly corrects the earlier claim for syncer publication. No new timing regression is reported for that recorded limitation. These context bounds also depend on callees honoring cancellation.

A late worker completion cannot overwrite an earlier response: the route uses its one returned snapshot, and the worker only publishes to its handle.

**EVIDENCE:** [fork_vision_converge.go:112](/home/jo/rf/ragflow_go-prc267u0/internal/service/dataset/fork_vision_converge.go:112), lines 112–124, 131–156; [update.go:26](/home/jo/rf/ragflow_go-prc267u0/internal/service/dataset/update.go:26), lines 609–615; [fork_routes.go:810](/home/jo/rf/ragflow_go-prc267u0/internal/service/dataset/fork_routes.go:810), lines 810–815, 841–843; [u8_design.md:694](/home/jo/rf/ragflow_go-prc267u0/docs/develop/audits/prc267_go_plan_20261205/u8_design.md:694) and [u8_design.md:758](/home/jo/rf/ragflow_go-prc267u0/docs/develop/audits/prc267_go_plan_20261205/u8_design.md:758). Both timeout orders are exercised in [fork_vision_converge_route_test.go:351](/home/jo/rf/ragflow_go-prc267u0/internal/service/dataset/fork_vision_converge_route_test.go:351).  
**SCOPE:** Ordering and response immutability.

The requested scratchpad file was **not written**: the read-only session’s escalation request failed with `Rejected("approval request failed")`. No repository files were modified.
