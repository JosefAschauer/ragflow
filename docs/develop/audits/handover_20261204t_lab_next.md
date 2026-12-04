# Lab handover 2026-12-04 (t) → next lab session

Supersedes `handover_20261204s_lab_next.md`. Its open items carry forward, except those settled below.

## Done since (s)
- **The operator was told about the T3a smoke PASS.**
- **Phase 8 cost estimate** (`p_parsers_20261202/phase8_estimate/ESTIMATE.md`, commits `cf10fbd21`, `38a9484e3`).
  Read-only; nothing was spent.
  - Production has parsed almost none of the 7,960 gated documents: 7,857 have no chunks (7,353 never started).
  - Only 7 of the 19 chat documents are DeepDOC. The correction is in `t3_enum/ENUMERATION.md` section 2.
  - The image key is production's own key and has no limit. `byok_usage` ($304.15) lies outside `usage`.
- **Operator decision: Phase 8 scope = "Just the 23"** (commit `5996ae0e1`).
  - Phase 8 covers the 23 gated PDFs that production has parsed: 977 figures, about $1 (high $3.3). The list is
    `phase8_estimate/scope_23_docs.txt`.
  - Q-C is moot.
  - The decision is recorded in `ESTIMATE.md`, `../ENUMERATION.md` (operator decisions), `t3_enum/ENUMERATION.md`
    (Q-C) and the ledger.
- **Register:** RC-446 to RC-452 (all D; RC-450 (b) has a Go-twin residual, C, Low), relayed from prod's RC-442
  plan r3. The RC-442 entry records plan r3 (`aad0a28cf`). Commit `4a11b8fd2`. The ack went to the prod session,
  with the RC-452 visual-graph lease note (inferred from code, not measured).
- Prod's memory notice was read: `reference_agy_neon_headless_review.md` now lists the allow-list traps,
  `mcp(codegraph/codegraph_explore)` and the `rtk`-prefixed rules.

## Next (lab)
1. **Phase 8 paid run for the 23:** blocked until the RC-389 re-vendor (waiting on RC-417); 281 of the 977 figures
   span more than one page.
   - After the re-vendor, ask the operator for the paid run's own OK (Q-E). Name a dedicated key with a limit as the
     recommended ceiling (`ESTIMATE.md`, "Precondition and control").
   - Read both `usage` and `byok_usage` before and after.
2. **Reviews:** the next code or diff review goes to agy Neon, with sol in the same turn and a byte-identical brief.
   Apply the allow-list traps from the memory file.
3. Still waiting:
   - the re-vendor (RC-417);
   - the operator's decisions on the P-PARSERS text-layer unit, the RC-430/432 unit, the oracle user and the
     migrator question.

Facts:
- Production Qdrant is `localhost:6333`. The text collection `ragflow_18ae692a…` has 693k points, 404k of which are
  visual-graph relations without a `doc_id`.
- Probes are under `phase8_estimate/p8_*.py`. Each runs under `timeout`. MySQL probes run in `ragflow_test` with a
  READ ONLY session.

Foreign: the 4-line `AGENTS.md` change from another session, never staged.
