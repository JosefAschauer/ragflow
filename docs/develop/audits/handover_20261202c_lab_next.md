# Lab handover 2026-12-02 (c) → next lab session

Supersedes `handover_20261202b_lab_next.md`.

## Runtime
- **Binary:** api, ingestor and admin run Go `340d86369ac71faf` (P-PARSERS T1, merge `28ea0b41b`). The previous
  binary `23c090b5` is backed up at `ragflow-go-lab/backups/ragflow_server.pre-p-parsers-t1-20261202T212942Z`.
- **Web:** unchanged, `dist-da41bb363`.
- **Sidecar:** at main `spike/go-qdrant-rc1`, live-mounted.
- **Merge policy:** "merge only on releases" (WP17 at the next GA tag) stands.
- **Register:** this session remains the only writer of the production bug register.

## Since (2026-12-02 b)
- **P-PARSERS T1 is done and deployed.** See the top ledger entry. Records are in `audits/p_parsers_20261202/`:
  - `T1_DESIGN.md`, `review_t1_r1.md` and `review_t1_r2.md`;
  - `review_t1_code_astra.md` and `review_t1_fix_sol.md`;
  - `T1_PINS.md`, `deploy_t1/` and `oracle_t1/`.
- **Oracle:** O1-O3 are EQUAL with the fork. O4 fails in 70 s, without a hang.
- **Operator decisions of 2026-12-02** (ENUMERATION.md, "Operator decisions"):
  - D4: fail by name.
  - Q10 is registered as RC-388.
  - Phase 8 re-describes the figures. Confirm the cost estimate with the operator before that paid run.
  - T3 becomes its own unit right after T2. It carries:
    - D8's cloud-key gap;
    - settling the live config's template source;
    - the `l14_probes.sh` ingestor expect targets.
- **Register:**
  - RC-139 is live in prod.
  - RC-369 is updated from the prod enumeration; RC-384 rides with it (operator).
  - New entries:
    - RC-384, RC-385 and RC-386 (cv streaming, relayed by prod);
    - RC-387 (`decodeExtra`);
    - RC-388 (admit store error becomes a refusal);
    - RC-389 (DeepDOC figure positions on later pages carry page 1's index, so a description gets the wrong context;
      fork defect at parity; trigger: Phase 8 scheduled).
  - All new entries are class C.
- **Worktree:** `/home/jo/rf/ragflow_go-p-parsers` (branch `p-parsers/t1`, fully merged) stays for T2.

- **Open from T1** (`deploy_t1/README.md`):
  - The API 500 at 21:41:23 is unattributed. It came from the oracle's `chunks` call, "no handler error attached".
    Replay it on a fresh throwaway document; register it if it reproduces.
  - The one-off re-run of the 31 failed `artifact_enrichment` rows is not observed. Check what triggers it.
  - Per-figure keying is not verified: the oracle compares as multisets.
  - `TestALargeRunsChildrenAreAdmittedPerChild` is flaky, about 1 in 20 (pre-existing).

## Next (lab)
1. **T2:** a chat model in parse mode for keywords, questions and metadata, narrowing `llm_extras`.
   - Scope: ENUMERATION.md "Proposed units" T2.
   - Reuse T1's patterns: the slot, the verdict field, the class-level adapter, the latch and `ModelEndpoint`.
   - Use the same worktree, after rebasing it on main.
   - Process: design (Fable if hard), then sol design review (2 rounds), then implementer, then one astra pass on the
     code, then deploy and oracle.
   - Watch for the metadata merge rule (`metadata_conflict`) and the import-time `DocMetadataService` binding.
2. **T3:** cloud egress for parse, as decided above. Its compose diff gets one astra pass.
3. **Then:**
   - the parser branches in census order;
   - the named follow-on T-OCR for RC-383;
   - RC-68 (P-SYNC), P-RFCHAT, P-SYNC, P-DEPLOY, P-RC267.
4. **Still open from the triage:** RC-97 (UNSETTLED), RC-328, and the 15 stale register texts.

## Needs the operator
- **Lab MinIO credential read** for `harness/lab_export.py`. The permission classifier refused it, so the T1 oracle
  compared points and vectors but not object bytes (the crops). Allow it, or accept the gap.
- **Throwaway oracle user** `t1-oracle@lab.invalid` (tenant `108f079994f84930bcc669dcbeb3fd7d`, no data, plus an empty
  Qdrant collection). Deleting it needs the admin login.
- **Phase 8 cost confirmation**, before the paid re-describe run.
- **RC-389:** the prod session decides whether to fix it before Phase 8.
- **`c596fb10c` had no reviewer after it** (the review cap was reached). It moved the endpoint rule into
  `visioncanonical`, now used by route, and raised `enrichmentRulesVersion` 2→3. Accept it as recorded, or authorise
  one more sol pass.
- **"Phase 8: I assume yes"** was read as "re-describe the figures". Correct this if you meant something else.

## Waiting on others
- The prod session: the RC-369 design (D-A), with RC-384 folded in.
