# U7 diff review (astra, concurrency pass, one round)

- Reviewer: codex gpt-6-astra (profile: default), Codex 0.174.0 app binary, `exec -s read-only`; every finding re-verified by the Claude reviewer agent against source.
- Provenance caveat: the Codex thread produced the U7 concurrency report (session 01a24f28-ae3b-7842-9c35-109578beccb4) and then received a second, unrelated turn (the sol r2 register/golden brief) in the same thread; that second answer is ignored here. Tree left clean (only this file added).
- Scope: `git diff 7291cb22c..666ee6021 -- internal/` at HEAD 666ee6021 (26 files; non-test: dao/kb.go, engine/qdrant/{vision,storage}.go, forksettings/{dataset,vision}.go, service/dataset/{fork_routes,fork_vision_settings}.go). Nothing under internal/ingestion/forkrun/ or forkindex/ is in the diff, so fence-side code is pre-existing.

## Impact checked

CodeGraph CLI was initialized and used by both reviewers (callers/callees/impact); git grep for callbacks (Serena unavailable).

- BumpVisionGeneration (dao/kb.go:453): production caller applyInTx (fork_vision_settings.go:422) only; plus TestBumpVisionGenerationIsACompareAndSet. Only writer of knowledgebase.vision_generation besides migration DDL.
- planForkVision (:314): caller updateForkDatasetVision (:284) only. countForkVisionPoints (:367): caller planForkVision (:335) only.
- applyInTx (:416): caller updateForkDatasetPass (fork_routes.go:561) inside ForkProfileDAO.UpdateConfig's nested tx (fork_profile.go:290) inside the outer `dao.DB.WithContext(ctx).Transaction` (fork_routes.go:524), ctx = the tenant-lock `held` context.
- WriteVisionState (fork_profile.go:168): applyInTx only. SetVisionSettings (fork_profile.go:68): CodeGraph shows tests only; git grep finds the runtime callback SQLStore.RecordVisionSettings (forkrun/store.go:105) bound as VisionAttempt.Record (forkrun/runner.go:1061) and used by visionSettingsGate (sidecar.go:555) -- a CodeGraph callback miss.
- checkSettingsGeneration: ProcessSidecar.Index (sidecar.go:274, :283, :297 under holdTenant), Enrich (enrich.go:340 under Exclusive), visual-graph vgLease fence (visualgraph.go:195, at each acquire). Readers resolve to SQLStore.SettingsGeneration.
- visionSettingsGate (sidecar.go:548): newGateway (:536, index), Enrich (enrich.go:356).
- Gateway constructors: index (sidecar.go:526), enrichment (enrich.go:347), visual graph (visualgraph.go:206; no VisionCollection, vision reads only, gateway.go:899-915), abstain export (abstain.go:57/:73; object reads only, gateway.go:430).
- Tenant lock: forkSettingsLock = IndexLockKey(TenantCollection(tenant)) Exclusive, TTL 5 min, renew 1 min (fork_vision_settings.go:66-82); index holds a slot (sidecar.go:401-419), enrichment and visual graph Exclusive.

## Findings

### F1 -- Medium -- old-generation run can overwrite the post-bump settings record (W4-gated)
- UNIT: U7 bump path x forkrun vision record callback
- VERDICT: FAIL (extends W4's stated consequence; not covered by the D6/D7 text)
- REASON: after a bump the record is dataset-wide state for gN (applyInTx clears it, fork_vision_settings.go:435-439), but the runtime recorder `SetVisionSettings` is `UPDATE fork_dataset_profile SET vision_settings=? WHERE kb_id=?` with no settings- or vision-generation predicate, and the gate does not re-check the fence before calling it.
- EVIDENCE: dao/fork_profile.go:73; forkrun/store.go:105-107; forkrun/runner.go:1061-1063; sidecar.go:554-555 (absent collection -> Record); fence only at call entry sidecar.go:297.
- Interleavings (both need W4's lease lapse):
  (a) [Codex] route A counts gN-1 = 0 (absent), lease lapses, old run B takes the lock and passes its fence; A locks the profile row; B's gate sees gN-1 absent and its Record UPDATE waits on A's row lock; A commits bump + nil record + S+1; B's UPDATE then writes B's old snapshot into the record. The first gN ingest finds gN absent and records over it, so this ordering self-heals.
  (b) [agent] B passed its fence before the lapse and stalls; after A's commit a gN ingest records gN's snapshot and creates gN; B resumes, its gate (gN-1 absent) records its old snapshot over gN's. From then on every gN upsert compares against the old snapshot (compareVisionSettings) and is refused, and an in-place save compares record vision_retrieval_id (planForkVision :353): a persistent wedge while gN holds points.
- Regression?: the unguarded setter is pre-existing; the cross-generation consequence comes from this diff's bump-and-clear-record path. Classify: regression of consequence, pre-existing mechanism.
- SCOPE: an atomic predicate on the record write (e.g. `WHERE kb_id=? AND settings_generation=?` with the run's S, stale write rejected as ErrSettingsChanged) in dao/fork_profile.go SetVisionSettings + store.go + runner.go Record closure; or, if left, add this to the W4 row / D6-D7 as recorded. A separate preceding read would keep the race.

### F2 -- Low -- W4/R5 claim "its fenced call or U9's gate fails it" holds only for runs with a later fenced call
- UNIT: u7_design.md section 3 W4 row and R5 (documentation accuracy)
- VERDICT: FAIL (claim overstated)
- REASON: the fence is checked at call entry only. A run whose last index range (or a single-call enrichment) passed its fence before the lapse and writes after the commit has no further fenced call, and nothing checks the generation at completion: Output.SettingsGeneration only feeds the enrichment verdict. U9's gate does not exist yet. With healthy leases this window cannot open (the route cannot commit while an index/enrichment call holds the tenant lock), so it is W4-only.
- EVIDENCE: sidecar.go:297 (only entry fence); enrich.go:340; runner.go:465 and ingestion/service/fork_enrichment.go:39 (completion use of SettingsGeneration is the enrichment verdict, no compare).
- Regression?: pre-existing fence design; the overstated claim is U7's design text.
- SCOPE: design W4 row / R5 wording ("its next fenced call, if any; a run past its last fence completes; U9's gate once built"), or U9.

No other finding survived verification.

## Answers to the brief's questions

1. Count-to-commit window. With a valid tenant lease no writer can turn a count from 0 to non-zero or move vision_generation without detection: index and enrichment need the tenant lock the route holds exclusive; the visual-graph attempt carries no VisionCollection and only reads vision points; abstain export admits object reads only; purge/compensation only delete; toggles only set payload; another settings save is serialized and is caught by the locked generation check (:418) and the CAS (:422-428); dataset delete removes the rows so the locked read or CAS fails. The re-plan compares inputs and generation, not points: under W4 nothing re-counts (stated gap). Lease timing: TTL 5 min vs 10 s count deadline is ample; but lapse detection is renewal-goroutine driven -- `lockSet.renew` cancels only after a failed renew and >= ttl-renewEvery (4 min) since the last success (forkrun/slot_lock.go:204-213), and nothing checks ownership at COMMIT. The tx uses `held` (fork_routes.go:524), so a cancellation before COMMIT rolls back; a stall straddling COMMIT is W4. Pre-existing, SUSPECTED residual: `Renew(background)` has no deadline (slot_lock.go:204), so a hung Kvrocks call could delay lapse detection past the TTL (Kvrocks Renew body not read). Count goroutines: capacity-1 channels, results assigned only by the receiving goroutine; an early return cancels `counting` and both sends still complete without a receiver: no leak, no shared-state race. Process death: before COMMIT nothing is saved; counts write nothing.
2. W4 outcome. "Bump commits; the other run's points sit unread in gN-1" is correct but not exhaustive: F1 adds possible record overwrite in current SQL state. "Its fenced call or U9's gate fails it" is true only for a run that reaches another fenced call (F2); U9 gives no protection today.
3. R5. A run that read (N,S) meets ErrSettingsChanged at its next checkSettingsGeneration after a bump or in-place change: applyInTx increments settings_generation on every path, keep included (:438-439). Gateway writes after the entry fence are not per-write fenced (cancellation and record compare only); with healthy leases that is safe because the route cannot commit during the call. Two concurrent gN first ingests cannot both record with healthy leases: collectionReady requires a non-empty record, so a nil record forces Exclusive (sidecar.go:407-418, :440-449); with IndexSlots<=1 it is the single lock. An old-generation run can record into gN's state only under a lapse (F1).
4. Invariant verified: BumpVisionGeneration has one production caller, applyInTx; state.Generation++ and WriteVisionState follow in the same tx; every later error (WriteVisionState, propagate, markDatasetEnrichmentDue, MarkVisualGraphDue, parser_config UPDATE, rename, outer tx work) returns through UpdateConfig's nested tx to the outer Transaction and rolls back both.

## Verified clean
- countForkVisionPoints concurrency and error mapping (:367-404); CountVisionPoints 404->0 and scope refusals (engine/qdrant/vision.go).
- BumpVisionGeneration CAS form (dao/kb.go:462-465, UpdateColumn, bound params).
- Lock order: route takes the Kvrocks lock before any row lock; tx locks knowledgebase then profile (fork_routes.go:525, fork_profile.go:293).

## Verdict
SHIP WITH FIXES -- F1 either fixed (generation predicate on the record write) or recorded explicitly under W4/D6-D7; F2 is a design-text correction.

## Remaining risk
All residual risk is W4-gated (a >= 4 min stall or a hung renew while holding the tenant lock): stranded gN-1 points (declared), record overwrite (F1, new consequence of this diff), and a final-range run completing unfenced (F2, pre-existing). Under healthy leases no escaping interleaving was found. Not run: tests or fault injection; the Kvrocks Renew body and U9's lock survey (R4, known open).
