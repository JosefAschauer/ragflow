# Lab handover 2026-12-05 (z2) → next lab session

Supersedes `handover_20261205z_lab_next.md`. Its open items carry forward unless settled below.

## Done this session (docs and register only; no vendor, Go or manifest change, no deploy)

- **P-RC267 Go plan:** `audits/prc267_go_plan_20261205/PLAN.md`, now at r3b (`54f21089c`).
  - Commits: r1 `4ce67ad2d`, r1b `ac53108c1`, r2 `c844211e3`, r3 `c21cb7b16`, r3b `54f21089c`.
  - Four read-only traces sit beside it and close the enumeration's §11 gaps:
    - `trace_e3_done_settle.md`: Go never writes DONE. The status is the newest `ingestion_task` row, and the gate
      site is `completeTask`.
    - `trace_r2_claims.md`: R2-1d, R2-1e and R2-4 are confirmed.
    - `trace_lock_and_prod_bump.md`: prod's bump as built, and lock verdicts per writer.
    - `impact.md`.
- **Review: the cap is reached.**
  - Sol r1 answered REVISE (P1-P11); all eleven were verified and applied in r2.
  - Sol r2 split: Codex answered REVISE (two Highs); the reviewer agent answered SHIP WITH FIXES and lowered R2-2 to
    Medium.
  - **r3 and r3b were not reviewed.** r3 applied R2-1..9; r3b applied the advisor's consistency fixes.
  - The gaps binding on the implementation are in the plan, §7.
- **Register:**
  - `015a2e1c3`:
    - RC-479's trigger fired: the plan takes the delete half, and the entry gains per-writer verdicts;
    - RC-430's lab residual gains a second instance: the enrichment group insert against the lease-free toggles.
      **No RC-480 was registered; the next free number is still RC-480.**
  - `54f21089c`:
    - RC-377's trigger fired (taken in full);
    - RC-267's 11-26 sentence "every writer holds the tenant lock" is marked false;
    - the P-RC267 package line now lists RC-377 and RC-479's delete half.
- **Prod relays (SendMessage):**
  - RC-417 acked;
  - the lab's RC-333 rule sent as a lead, with an open question on counting points that lack `vision_global`.

## The decisions in the plan (the operator should see these before approving)

- **D1: Go bumps the generation, as prod does.** The lab's empty-collection drop, stage-raise drop and sparse wipe
  are deleted. **Behaviour changes:**
  - **S2:** a sparse mode or model change on a dataset with points is now **refused**. Today the lab wipes and allows
    it.
  - **RC-333:** the lab is stricter than prod. A raise to 3 stages is refused whenever the current generation has
    points, including 3→2→3 with no ingest in between.
  - **No Go sweep:** old generations are a storage leak until the dataset delete's list-and-drop.
- **D2: shared columns** `knowledgebase`/`task.vision_generation`, `INT NOT NULL DEFAULT 0`. This is a choice, not
  forced.
- **D3:** the slots per mode.
- **D4: cutover with R2,** on one branch and in one deploy.
  - Deploy order: stop the containers, `--migrate`, swap, start. This matches prod's new memory note
    `feedback_spawn_child_live_cutover.md`.
  - **The rollback is valid only until the first bump.**
- **D5:** the Go test reads the golden from its vendored path.
- **D6:** RC-357 in Go (D1, C, D3), plus RC-376 and RC-377.
- **D7:** delete list-and-drop after the row transaction; the DONE gate in `completeTask`.

## Next (lab)

1. **Operator approval of P-RC267 plan r3b**, with the review state above.
   - The operator chooses: go ahead with the recorded gaps (plan §7), or one more review round (beyond the cap, so
     the operator's call).
   - R2 and the implementer wait on this.
2. **R1:** still blocked.
   - Prod's RC-417 fix is `cbc680fa2` plus `8188b2d27` on `rc417/sideways-detector`, **not yet in prod main**. Prod
     will message the merge commit at its cutover.
   - R1's file list gains `deepdoc/parser/landscape.py` (docstring only), which the re-vendor enumeration predates.
     It also has `page_orientation.py`, `test_sideways_detector_inv316.py` and the fixture
     `fixtures/rc408_wraps.pdf`.
   - `scripts/backfill_vision_frames.py` and its test go to R2.
3. **After approval and R1:**
   - U0 (the R2 vendor pass) runs in `/home/jo/rf/ragflow_go-prc267`, then `codegraph init`.
   - One long-lived implementer takes U1-U10 (`feedback_lead_implementer_pipelining`).
   - The diff review is agy Neon and sol in the same turn with a byte-identical brief
     (`reference_agy_neon_headless_review.md`), then one astra pass on U7, U8 and U9.
4. **Binding on the implementer, not blocking the approval:**
   - check whether the integration tier can cover bump, ingest name and delete list-and-drop at gN ≥ 1 before U12.
     Today U11b, on the live stack, is the first real-service gN run;
   - re-verify every slot row at the prod HEAD actually vendored (U0's exit check).
5. **Phase 8 paid run:** after R1 is deployed, with the operator's own OK. Unchanged.

## Facts and caveats

- The foreign 4-line `AGENTS.md` change from another session is still unstaged and untouched.
- The register's state tally table is still stale (last updated at RC-444/445).
- The reviewers' findings files (`sol_r1_findings.md`, `sol_r2_findings.md`) are committed in the plan directory.
