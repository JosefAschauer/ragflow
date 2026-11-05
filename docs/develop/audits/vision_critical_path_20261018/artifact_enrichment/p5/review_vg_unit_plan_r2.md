# Review r2 (final, cap): fold of r1 into vg_unit_plan.md (a2e9312a0..cd4269c0e)

Reviewer: codex gpt-6.1-sol (profile: default). Raw output: /tmp/claude-1000/-home-jo-rf-ragflow-go/f67549cd-8524-4f0d-a4c1-2aebdac68968/scratchpad/codex_r2.out (final report from line 6029). Diff under review: /tmp/claude-1000/-home-jo-rf-ragflow-go/f67549cd-8524-4f0d-a4c1-2aebdac68968/scratchpad/r2.patch (221 lines). Every finding below was re-opened by the reviewer agent in the plan @ cd4269c0e and in vg_followup_design.md. Tracked files unchanged in both trees after the run (only untracked .codegraph/, .serena/ and pre-existing untracked audit dirs).

## Impact checked
- Codex, CodeGraph CLI in /home/jo/rf/ragflow_go-vg (initialized), node/callers/impact:
  PurgeDocument (purge.go:66; Runner.Run runner.go:298, Guard.Purge purge.go:386, purgeForkDocument fork_document.go:382);
  forkPurgeCandidates (fork_document.go:319; sweep + recheck); hold (lease.go:67; HoldRunLease, HoldLease, Index, Enrich);
  NewLock/AcquireWithin/Renew/Owned/Release (redis.go:1040/1092/1121/1135/1150); deleteUserData/deleteExternalData/
  deleteDatabaseRows (user_delete.go:65/226/484; external :85 before txn :93); dropUserChunkStore (:462) and qdrant
  DropChunkStore (docengine.go:634, dataset-scoped DeleteChunks{kb_id}); decideForkVision (def fork_vision_settings.go:166,
  call fork_routes.go:510 inside txn :481 / callback :501); IngestionTaskDAO.Delete (ingestion_task.go:101; Remove,
  rollbackCreatedTask); MarkEnrichmentDue (enrichment_marker.go:48); check_source_name (canonical.py:173; read_source,
  check_document).
- Proposed symbols EndBuild, ArmBuild, BumpPurgeToken, ReadFence, ErrBuildRowChanged, holdSplit, VisualGraphKeysChanged:
  absent from the tree (expected, plan contracts only); their ownership was checked against the plan text, not code.
- Reviewer agent: direct reads of the plan @ cd4269c0e (U1 :120-143, U2 :146-160, U4 :182-213, U5 :215-235, U8 :269-301,
  U10 :328-360, U11 :362-389, deps/waves :420-441) and design :100-115, :247, :280, :298, :331, :365-410, :428.
- Serena: not run (plan review; no method value or callback symbol changes).

## Per round-1 finding
| Finding | UNIT | VERDICT | SEV (r1) | REASON / EVIDENCE |
|---|---|---|---|---|
| F-Q1a | U1/D-a | RESOLVED | Low | Every build-row writer CAS-es chunk_ids (plan :79-80); the exhausting arm writes the counted retry_count + `ended: exhausted` and refuses; an arm finding `exhausted` counts nothing (plan :80-82, pin :140). See "exhausted" below. |
| F-Q2a | U5 | RESOLVED | Medium | P7 now in U5 (plan :233). |
| F-Q2b | U4 | RESOLVED | Low | P2b/P25b paired as concurrent purges (plan :205-206). |
| F-Q2c | U8/U11 | RESOLVED | Medium | gate cell in U11 (plan :385-386); U8 keeps the mutation-read cell (:298-299). |
| F-Q2d | U1/U11 | PARTIAL | Medium (r1) | Publication fence placed: U1 EndBuild checks token == armed purge_token and KB row exists, else `superseded` (plan :129-133); U11 opens EndBuild's txn under the fence lock (:370); U1 DAO half + U11 publication pins (:141, :386). Remaining: see R2-1. |
| F-Q2e | U4/U5 | RESOLVED | Low | U4 stops at "purge-open row stays" (:207-208); U5 owns the sweep half (:232). |
| F-Q2f | U1/U11 | RESOLVED | Low | P6 split DAO half (:139) / sweep half (:384). |
| F-Q2g | U15 | RESOLVED | Low | Touches widened to the purge.go:32-37 comment (:420); U15 runs last, after U4, no overlap. |
| F-Q3a | U5 | RESOLVED | Medium | U5 Reads U4 (:216), graph arrow `U4 ───> U5` (:426), wave "U4 before U5" (:435). Go units are serial anyway, so the order is enforced. |
| F-Q3b | U9/U12 | RESOLVED | Medium | Sidecar units now one at a time (plan :437-440); one sidecar unit beside one Go unit, disjoint files (U9/U12 sidecar-only, Go units no sidecar file). |
| F-Q3c | U10/U11 | RESOLVED | Low | U10 only returns shutdown; U11 writes it through EndBuild before releasing the lease (:342-343, :379). No U1->U10 arrow needed. New gap in the write's context: R2-3. |
| F-Q4a | U11 | RESOLVED (mapping) | Medium | Outcome -> ledger write mapping matches design: lease lost no terminal write (design :111), shutdown writes `shutdown` (§8 row 3, design :298, precedence over the §1 diagram), others EndBuild (plan :377-381). Postcondition after an EndBuild failure is wrong for CAS loss: R2-2. |
| F-A5a | U4 hard facts | RESOLVED | Low | Anchors :102-106/:107-111/:112-116/:117-125/:129-137 (task delete :136) match purge.go. |
| F-A5b | U7/D-d | RESOLVED | Medium | deleteExternalData before txn (:85 vs :93); dataset-scoped DropChunkStore / DeleteChunks{kb_id}; no U3 wipe, no U3->U7 arrow (plan :48-49, :89-92). |
| F-A5c | U7 hard facts | RESOLVED | Low | def vs call distinguished (plan :53-56). |
| F-Q1b (r1 SUSPECTED, Low; outside the brief's enumerated list, noted only because the fold header says "all findings folded") | U2 | NOT FOLDED, not reopened | Low | U2 still "value = owner ... checked with Exist" with an unconditional Delete in U4 step 4 (plan :150, :187). r1 marked it SUSPECTED and bounded by the 2 min fence TTL; the fold header says "all findings folded" but this one is unchanged. Record as a gap or state the rule; no design cell is affected. |

## Questions asked
- **Publication fence (U1 EndBuild + U11 fence lock):** consistent with design §1 "success, token still P" and §10 (1) "the publication [is] refused" (design :105, :370). Transaction opened after the fence lock matches §10.1 row 4. Correct for success. For shutdown it adds a lock wait and a context dependency on a cancelled context: R2-3.
- **`ended: exhausted`:** consistent. The design's §10 list (design :393-395) is the set of attempt outcomes the arm reads to count; `exhausted` is not an attempt outcome but the persisted refusal state the design already requires (diagram :110 "exhausted until its revision moves"; R2-1 :247 "the retry and exhausted state lives on the build row ... exhausted until a marker write, or a completion later than the exhausted attempt's snapshot_ms"). Arm-time counting is preserved: the arm counts the previous attempt first (§10.1 row 5, design :428), then refuses at MaxRetries, and a later arm/stale reclaim (which is an arm per §9 row 8, design :331) does not count `exhausted` because it is neither empty nor `failed`. Snapshot_ms is not rewritten by the refusing arm, so the "completion later than the exhausted attempt's snapshot_ms" reset still keys on the right time. No conflict.
- **U11 lost-lease / EndBuild-failure states:** lost-lease mapping correct; EndBuild-failure postcondition wrong for ErrBuildRowChanged (R2-2); shutdown write context unspecified (R2-3).
- **U4->U5 arrow and sidecar serialization:** both correct, no new overlap or missing arrow found.

## Remaining findings

R2-1 | UNIT U1/U4/U10/U11 (P25a) | VERDICT PARTIAL (rest of r1 F-Q2d) | SEVERITY Low (Codex: Medium) | REASON P25a's last clause "and the graph holds no row owned only by the purged document" (design :400-401) has no named owner. Plan P25a cells cover the gateway refusal (U8 :296), the DAO superseded write (U1 :141) and the publication (U11 :386); none asserts the graph state. The case that needs it: the token moves after the build's last mutation, U10 returns `success` (no wipe), EndBuild writes `superseded`; the A-owned rows written before the bump must be removed by U4's detach, which runs after the bump (design :370-372). P10's coordinator half (:358) and P9 (:357) cover different interleavings (wipe / no mutation). | EVIDENCE plan :141, :296, :357-358, :386; design :370-372, :400-401 | SCOPE plan pin list only: add "P25a's graph cell" to U11 (end-to-end with a fake U10 and U4's real purge; U11 already runs after U4, add U4 to U11's Reads) or to U4 with a scripted pre-bump vg1 row. Severity reasoning: the code path is the D27 detach already pinned in U4; the gap is an unnamed cell, not a wrong behaviour. VERIFIED.

R2-2 | UNIT U11 | VERDICT NEW DEFECT (fold) | SEVERITY Low | REASON "An EndBuild that fails (including a lost compare-and-set) is logged; the row stays armed and the stale reclaim counts it" is false for ErrBuildRowChanged: a lost CAS means the row changed (re-armed by another holder after a stale reclaim, reset by new evidence, or deleted by DeleteDatasetRows), so it is not "our armed row" and stale reclaim of the current row counts by the current row's `ended`, not ours. A pin written to this sentence would assert a retry that the design does not give (design :280 R3-5, :331, :393-395). | EVIDENCE plan :79-80, :137-138, :382-383 | SCOPE U11 failure-state text: split (a) EndBuild txn error with the row unchanged -> stays armed, stale reclaim counts it (design §8 row 3: a failed shutdown write counts as a crash) from (b) ErrBuildRowChanged -> log, write nothing, leave the current row to its owner. VERIFIED.

R2-3 | UNIT U11 (with U2 fence lock) | VERDICT NEW GAP (fold) | SEVERITY Low | REASON The fold puts every EndBuild under the fence lock in a new transaction (:370) and makes U11 write `ended: shutdown` when "the ingestor context ends" (:342, :379). The plan names no context for that write. Taken on the ingestor context, the fence acquire (AcquireWithin) and the txn fail at once on a cancelled context, so every graceful shutdown is counted as a crash and P21's "3 graceful restarts => not exhausted" (design :298, :331, :408; plan :139) fails on the real path; a fake-U10 pin that never cancels the context would not notice. A held fence (purge waiting, TTL 2 min) can also stall shutdown. | EVIDENCE plan :342-343, :370, :379; U2 fence TTL :148; design :298 | SCOPE U11 job/failure text: the shutdown write runs on a detached, short-bounded context (e.g. context.WithoutCancel + timeout below the shutdown grace); the publication-fence lock is required only for `success` (the token compare is irrelevant to the other values), or state the bound; P21's shutdown cell cancels the real context. VERIFIED as a plan gap; the runtime failure is what the unstated choice leads to, not observed.

## Overall verdict: ACCEPT WITH RECORDED GAPS
All r1 findings except F-Q2d (partial) and F-Q1b (not folded, r1 SUSPECTED) are resolved without contradicting the design. No new orphan pin beyond R2-1, no missing dependency arrow (except U4 in U11's Reads if R2-1 lands in U11), no file overlap. The three remaining items are one-line plan-text fixes the implementer brief can carry; none reopens a design cell.

Remaining risk, by origin:
- R2-1 (P25a graph cell unnamed): pre-existing plan gap (r1 F-Q2d), incompletely folded; not a regression.
- R2-2 (CAS-loss postcondition): regression introduced by the fold's F-Q4a text.
- R2-3, split: (a) no context named for the shutdown write = pre-existing plan gap (pre-fold U10 already said "written as ended: shutdown before the lease goes" with no context; design §8 row 3 :298 names none); (b) a fence-lock acquire and a new transaction placed in front of that shutdown-time write = introduced by the fold (:370).
- F-Q1b (bump-pending unconditional delete): pre-existing plan gap from r1, bounded by the fence TTL; record or fix in U2.
Codex's verdict was NEEDS FIXES (R2-1 at Medium, R2-2); the reviewer agent rates R2-1 Low (unnamed cell over an already-pinned detach path) and therefore recommends ACCEPT WITH RECORDED GAPS. If the operator takes Codex's Medium, the verdict is NEEDS FIXES for plan text only.
