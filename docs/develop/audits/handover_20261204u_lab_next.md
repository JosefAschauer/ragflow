# Lab handover 2026-12-04 (u) → next lab session

Supersedes `handover_20261204t_lab_next.md`. Its open items carry forward, except those settled below.

## Done since (t)
- **The operator widened the Phase 8 scope to 30 documents: "Just the 23" plus the 7 DeepDOC chat documents**
  (commit `ce76e4f6d`).
  - The list is `p_parsers_20261202/phase8_estimate/scope_23_docs.txt`, renamed to `scope_30_docs.txt`. The 7 ids
    came from a read-only run of `p8_docs_probe.py` in `ragflow_test` (timeout 60): naive, active, unparsed PDFs with
    TOC or extras set, 257 MB in total.
  - The 7 are unparsed in production, so for them Phase 8 is a first parse. Their figure counts are estimates
    (146 / 297 / 2,198). Scope total: about 1,274 figures mid, $1.0 mid, $10.8 high.
  - **Q-C is answered "no".** The 7 are not held back until T3b. If they are parsed before T3b serves their chat
    slot, they index stub TOC/extras content, and the T3b re-parse pays their figures again (mid $0.2, high $7.5).
  - The decision is recorded in `ESTIMATE.md`, `../ENUMERATION.md`, `t3_enum/ENUMERATION.md` (Q-C) and the ledger.
- **Register: RC-453** (D, Low, candidate; commit `6dd4205f9`), relayed by prod. Three unit tests fail only in a
  wide sweep (cross-file pollution); the polluting file is not identified. The ack went to the prod session, with
  the scope FYI.

## Next (lab)
1. **Phase 8 paid run for the 30:** blocked until the RC-389 re-vendor (waiting on RC-417). 281 of the 977
   measured figures span more than one page.
   - Not checked yet: which chat model each of the 7 chat documents needs (production VLLM, which the lab cannot
     reach, or mimo). It decides whether they can get a real TOC/extras before T3b.
   - Also open: whether to run the 7 after T3b or accept the double figure cost. This is the lead's ordering call;
     raise it with the operator together with the paid-run OK.
   - After the re-vendor, ask for the paid run's own OK (Q-E). Recommend a dedicated key with a limit. Read both
     `usage` and `byok_usage` before and after.
2. **Reviews:** the next code or diff review goes to agy Neon, with sol in the same turn and a byte-identical brief.
3. **Still waiting:**
   - RC-442: prod's fix sha (the diff review is running in prod);
   - the re-vendor (RC-417);
   - the operator's decisions on the P-PARSERS text-layer unit, the RC-430/432 unit, the oracle user and the
     migrator question.

Facts: as in (t). Foreign change: the 4-line `AGENTS.md` change from another session, never staged.
