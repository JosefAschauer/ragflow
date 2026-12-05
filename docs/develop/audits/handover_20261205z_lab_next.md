# Lab handover 2026-12-05 (z) → next lab session

Supersedes `handover_20261205y_lab_next.md`. Its open items carry forward unless settled below.

## Done this session (docs and register only; no vendor, Go or manifest change, no deploy)

- **P-RC267 Go enumeration:** `audits/prc267_go_enum_20261205/ENUMERATION.md`.
  - Pins: lab `377b42f6f`, prod `55f918263`.
  - It supersedes `rc267_step4_lab_enum_20261201/README.md`, whose prod pin came before RC-357's code and whose
    lines had gone stale.
  - Commits: `32eb918b8` (r1), `47af314fa` (r2), `9bf8787dd` (r3), `db2f16985` (r3b).
- **Review: sol r1 REVISE (F1-F9), then sol r2 REVISE (R2-1..6). The cap is reached.**
  - Every r2 finding was a text correction, verified against code and applied in r3, which nobody reviewed.
  - r3b adds four post-cap author corrections from the advisor.
  - **The operator may object** to closing on an r2 REVISE with the fixes applied unreviewed. The other option is to
    record the gaps instead (section 11 lists them).
- **Gaps binding on the P-RC267 plan (§11):**
  - Codex-only claims, not re-read:
    - R2-1d: answer mode's bulk generation read;
    - R2-1e: the probe's pure frames and enrich dry-run bypass the reads;
    - R2-4: the visual graph is not a vision-collection writer.
  - E3 is open: where Go settles a fork document's `run` to DONE was not located. Prod's DONE gate compares the
    stamps of ingestion tasks.
  - §6: the register's RC-267 lock-closure note of 11-26 was not re-verified against the writers that run outside
    the tenant lock.
  - The plan re-verifies the §3 and §4 rows it builds on before writing code.
- **Key facts for the plan** (enumeration §§3, 7, 10):
  - R2 as defined in `revendor_enum_20261205` §3 breaks **every** vision mode unless the Go request slots and the
    sidecar adapters land with it or before it:
    - index and enrich raise on the missing task stamp;
    - enrich, plan, vg and query are refused on the dataset reads;
    - answer, query and probe are refused by `KbRow`.
  - Query has two carriers: `FrameKB` and the registered `forkquery.Dataset`.
  - The plan-mode stamp has no return path to Go.
  - The golden's `owns` rows bind the delete's list-and-drop, not the admission gates. The golden is an R2-held file,
    so the plan must pick a route for it.
  - Go has no counterpart of RC-357's D1, C, D3 or D2a; it PATCHes before the commit.
  - The generation carrier is still open: the `knowledgebase`/`task` columns as in prod, or `fork_dataset_profile`.
    Go `--migrate` is the only schema applier, and prod has no index on the columns.
  - Task-row writers: G1-G7 plus `rearmRow`. G3/G4 are reached from `--api`, `--admin`, `--ingestor` and `--syncer`.
  - The lab-data tool:
    - import fails once prod's `knowledgebase` has the column;
    - export silently ships stale gen-0 data for a bumped dataset.
- **Register (`eb3f6080e`):**
  - **RC-479** registered: lab Go, class C, the vision-collection writers outside the tenant index lock (the
    dataset/user delete drop with no lock when there are no documents; purge, toggles, importer). It is the lock
    dimension of RC-335's Go twin.
  - Reach notes added: RC-332 and RC-333 reach (B); RC-342 does not reach; RC-338/339 have no lab analogue;
    RC-376 W4 traced; RC-377 re-read.
  - No relay to prod is needed: RC-479 is lab-only. **Next free number: RC-480.**

## Next (lab)

1. **P-RC267 Go plan** (the next design unit). Its inputs are enumeration §10 and the §11 binding gaps.
   - Impact analysis comes first.
   - The plan goes to sol for review; strong review only for a narrow cross-boundary diff later.
   - It decides:
     - the carrier;
     - the slot per mode;
     - the cutover relative to R2 (before or with it);
     - the golden route;
     - the RC-357 shape in Go;
     - the delete list-and-drop and the DONE-gate site;
     - the lab-data tool changes;
     - whether to take RC-377 and RC-479.
2. **R1:** still blocked on prod's RC-417 source commit (prod plan r3 `d9228a528` awaits the operator). Unchanged
   from the y-handover.
3. **Phase 8 paid run** after R1 is deployed: needs the operator's own OK (Q-E).
4. **Reviews:** the next **code or diff** review goes to agy Neon, with sol in the same turn and a byte-identical brief
   (re-read `reference_agy_neon_headless_review.md` first). This unit was document-only, so it used sol alone.

## Facts and caveats

- The register's state tally table is still stale (last updated at RC-444/445). It has not been recounted.
- The foreign 4-line `AGENTS.md` change from another session is still unstaged and untouched.
- The tracer agents' scratch outputs (`codex_prc267_r{1,2}.out`) are in the session scratchpad and will not be kept.
  The findings files in the enumeration directory are the record.
