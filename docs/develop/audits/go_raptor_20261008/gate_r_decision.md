# Gate R — operator decision: RAPTOR stays refused (2026-10-08)

Operator (2026-10-08), after three plan reviews returned DO NOT SHIP: keep RAPTOR refused in the lab,
record the reason, continue with the next L11 gate. Choice "1" of three (refuse now / minimal
mirror-everything gate / plan v4).

## Reason
- Production has never run RAPTOR: 0 `raptor` tasks, 0 summary points in all 9 Qdrant collections, 0 KBs
  with `raptor_task_id` (`raptor_map.md` §4). `use_raptor: true` on 22/25 KBs comes from the default
  template and is not a trigger.
- The fork's clustering is not reproducible (F-R-1, `clustering_churn.md`: ARI 0.25–0.87 between runs on
  identical input; seeded UMAP gives identical labels), and layers follow LLM completion order (F-R-2). An
  exact oracle for clustered documents does not exist until production fixes both.
- The fork runs RAPTOR as one long dataset-level task with no enforced bound, no owner exclusion and
  several races (second task admitted mid-insert, wipe during insert, no coordination with document
  lifecycle). Fitting that into the lab's per-attempt gateway model needed new task, lease, fencing and
  recovery machinery; the three reviews (`review_gate_r_plan_v1.md` 25 findings, `_v2.md` 19, `_v3.md` 16)
  kept finding gaps in exactly that machinery (v3: the gateway's post-cancel refusal blocks the fork's
  rollback; per-batch document leases collide with ordinary parsing; check-then-act fencing; `Nak()`
  ignores back-off; unadapted embedding lookups).

## What stays as is
- Plan mode refuses `do_raptor` by name (`canonical_plan.py:377-381`); Go fails such a document with
  `ErrNotAdmitted` naming the stage; index mode refuses a `raptor` credit phase
  (`canonical_index.py:62-65`). `use_raptor: true` is admitted and does nothing at ingest, as in the fork.
- Go has no `/datasets/<id>/index` route (`internal/router/router.go:345-347`): a RAPTOR run request gets
  404. No code changed for this decision.

## Kept for a restart
- Research and evidence: `raptor_map.md`, `clustering_churn.md`, `preflight_isolation.md` (clustering
  runs under the sidecar isolation with no new allowance).
- Design history: `gate_r_plan_v1..v3.md` with the three reviews; v3 plus round 3's findings is the
  starting point.
- Fork defects F-R-1..3 in `../fork_defects_for_production.md`; review-derived candidates (not entered):
  credit drift (F-R-4), graph row silently not stored on Qdrant (F-R-5), no lifecycle coordination
  (F-R-6), second task admitted mid-insert (F-R-7), failed or crashed runs keep uncredited summaries that
  block regeneration (F-R-8).

## The refusal is temporary
Operator (2026-10-08, with the structure-compile decision): the goal stays 100% of the fork's features;
every refusal is temporary and is dealt with later. RAPTOR is on the deferred-refusal list in the ledger.
Routes back: production applies F-R-1/F-R-2 and the lab re-vendors them under L1/L13 (exact clustered
oracle), or the simpler "mirror the fork exactly, races included" variant (choice 2); start from plan v3
plus round 3's findings.
