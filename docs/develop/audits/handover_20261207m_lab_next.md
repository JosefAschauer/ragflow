# Lab handover 2026-12-07m → next lab session

Supersedes `handover_20261207l_lab_next.md`. The following stay binding in full:
- the facts of 07l, 07k, 07j and 07i ("Facts settled from the prod port source");
- the binding facts of 07h, 07g, 07f, 07e, 07d, 07c, 07b, 07, 06o, 06n and 06m.

07l's step 1 is **void**: see "Corrected" below.

## Done this session (worktree `/home/jo/rf/ragflow_go-prc267u0`, branch `prc267/go`)

- **Corrected: U8 is not merged or deployed by itself.** 07l's step 1 ("merge, deploy and smoke U8") contradicts
  PLAN D4 (`PLAN.md:239`, no mixed window) and the U12 row (`PLAN.md:437`, U12 needs U0-U10). U7 deploys with U8
  (`u7_design.md:593`).
  - Neither `u0/revendor` nor `prc267/go` is in `spike/go-qdrant-rc1`.
  - A merge would change 220 live bind-mounted `vision_sidecar/` files under the old binary.
  - Commit `7d7c5a82d` records the deferral in `u8_implementation.md` and moves U8's smoke items into the U12 smoke.
  - U8's live path is UNVERIFIED until U12. U12 uses a fresh build of its head, not `bin-prc267u8`.
- **U9 enumeration done and reviewed.**
  - `u9_enum.md` (`3fca0169e`) was written by a read-only Opus explorer agent. The lead spot-checked four claims.
  - Neon r1 (554 s) said ACCEPT WITH CHANGES: `u9_enum_neon_r1.md`, plus a corrections section at the end of
    `u9_enum.md` (`1001a4d0b`). It is closed after one round.
  - Facts the U9 design must use. Read the enumeration's corrections section first; it wins over the body.
    - **Lock order: D7 is wrong.** D7 has the gate take `knowledgebase` FOR SHARE, then the task row. L18
      (`internal/dao/locktest/locktest.go:23-31`) ranks `ingestion_task` before `knowledgebase`, and two paths
      already lock in that order: admin user delete (`user_delete.go:813` → `:1164`) and fork apply-parser-config
      (`fork_apply_parser_config.go:82` → `:95`). The gate must lock the task row first, then `knowledgebase`.
      User delete refuses only RUNNING or STOPPING, so a reused CREATED or SCHEDULED row can also meet it (INFERRED,
      W4).
    - No path holds a `knowledgebase` row lock while it waits for the tenant lock. This closes u7_design R4's open
      item; three residual sub-items were closed by Neon and not re-verified by the lead.
    - **Retry:** backoff v5.0.3 checks `MaxTries` before it unwraps `PermanentError` (lead-verified, `retry.go`). A
      `Permanent` returned on the last try comes back wrapped, so match it with `errors.Is`. The tree has no
      `backoff.Permanent` today.
    - The stamp already exists: `forkrun.Output.VisionGeneration *int32` (`runner.go:288-292`, set at `:465`).
      `runForkDocument` accepts nil today, so the "no stamp → error" check is new.
    - **Clear sites:** `fork_enrichment.go:30` also clears `pendingEnrichment`, and D7 omits it. The
      completion-failure branch (`ingestion_service.go:981-985`) does not clear `pendingCompileEvents`. Fork tasks
      never stage compile events (`fork_document.go:308-309`).
    - `createEnrichmentRow` inserts the enrichment row before the gate runs. After `markFailed`, `parseOutcome`
      abandons it (`forkrun/enrichment.go:434-443`).
    - U6's explicit-generation purge is only the unexported, whole-document `purgeDocumentAt(int64)`
      (`purge.go:115`). The `Purger` interface (`runner.go:162`) carries no generation, so U9 needs an exported entry.
    - **RC-544:** the gate's record closure gets only `*VisionAttempt`, which has no generation field
      (`sidecar.go:548`). The settings generation is one frame up (`sidecar.go:507`). The DSN still lacks
      `clientFoundRows`.
    - **RC-545:** no per-dataset lock serialises two saves. The tenant lock covers both route passes only on the vision
      path. The `forkvg_*` keys exist, but the route takes none of them.
- **Neon runs (lab since 2026-12-07): 2 units / 4 runs.** One of those runs ended empty because of a missing allow
  rule. The quality note and the allow-rule trap are in `reference_agy_neon_headless_review.md`.

## Waiting on the operator

- Relay of the RC-545 amendment to prod (unchanged from 07l).

## Next (lab)

1. **Write `u9_design.md`** from PLAN D7 and the U9 rows (`PLAN.md:433`, `:470`), corrected by the enumeration. It must
   take up:
   - the task-first lock order;
   - `errors.Is` for the permanent mismatch;
   - the extra clear sites;
   - an exported generation purge;
   - RC-544: a design decision with its writer list (§4: V1, V1b, V2, V3);
   - the RC-545 two-failure residual: per-dataset serialisation or an applied-value record. Decide it, or record it
     with reasons;
   - the EXPLAIN check of the gate's locking reads on lab MySQL (`feedback_locking_read_design_checks`).

   Per the Fable budget this design may run on Fable. Review the plan (Neon), then implement (implementer agent,
   worktree `ragflow_go-prc267u0`), then run the diff review, adding one astra pass because this is lock and state
   code.
2. Then U10, then U12 → U11b → U11. U11's records include Q6, the A-B-A residual and U8's deferred smoke items.
3. **Pending from prod:** a commit for each of RC-535, RC-534's rename half, RC-543 and RC-545. When one arrives, set
   that entry's production status.

## Open risks carried

- Everything in 07l's "Open risks carried".
- The gate's lock order is not yet designed. Implementing D7 as written would invert L18.
