# Lab handover 2026-12-04 (s) → next lab session

Supersedes `handover_20261204r_lab_next.md`. Its open items carry forward, except the smoke, which is done.

## Done since (r)
- **T3a paid cloud smoke: PASS**, run once per `p_parsers_20261202/t3_smoke/RUNBOOK.md`. Record:
  `t3_smoke/README.md`. Commit `36399293a`, plus the follow-up commit carrying this handover.
  - COMPLETED in 120 s with 3 chunks. Stub requests: 0. Both `table` points carry real VLM descriptions.
  - OpenRouter usage delta: **$0.00081053**, for 2 figures. One `ingestion_task` row, started once.
  - **M7 is closed.**
  - R is complete:
    - `image_model: stub`, conf md5 `e94f2487` in all three containers;
    - the forwarder and its 2 networks are removed, and the 7 standing forwarders are Up;
    - probes after removal: 0 unexpected;
    - retrieval smoke: 3 × 200 with 30 chunks; logs: 0 hits;
    - throwaway state is cleaned up, and the oracle user stays.
  - The L28 Gate T3a amendment is in `go_lab_rebase_prompt.md` after the Gate T paragraph. The ledger checkpoint
    was added.
  - The register gained RC-389 lab evidence: the page-2 figure is described as a black crop, so **the re-vendor must
    precede Phase 8**. It also gained prod's RC-445 evidence note (code read only). The tally is unchanged (no new
    RC).
- The prod session's notice about `reference_agy_neon_headless_review.md` (plan-mode counter-evidence; the Neon
  comparison was not blind, so the next comparison launches sol and Neon in the same turn with a byte-identical
  brief) was acked.
- **The operator has not yet been told about the smoke result.** Tell them first, together with item 1.

## Next (lab)
1. **Build the Phase 8 cost estimate and ask Q-C with it** (`t3_enum/ENUMERATION.md` Q-C: keep the 19 chat
   documents out until T3b). Do not scale the smoke's ~$0.0004 per call: that is qwen on 2 synthetic charts, while
   mimo serves 7,915 of the 7,960 documents. Spend nothing. Method (advisor, 2026-12-04):
   1. Read what already exists: `../ENUMERATION.md` "Not computed" and `:299-301`, and T3-10 and T3-18 in
      `t3_enum/ENUMERATION.md`. Was a figure count ever taken or deferred?
   2. Count **figures**, not documents, per tenant.
      - Use a bounded, read-only, counts-only probe of production's stored figure points (`timeout`, memory
        `feedback_bounded_prod_probes`).
      - `doc_type_kwd: table` alone mixes figures and real tables. Calibrate the filter on a known case: the T1
        fixture has 2 figures and 0 tables, and you also need one document with a real table.
      - The count is a floor: chunks stored before RC-389 lost merged or dropped charts.
   3. Price `xiaomi/mimo-v2.6-pro` on OpenRouter, with the date. Check whether there is a per-image price and
      whether reasoning tokens are billed as output.
   4. Give tokens per call as a low/high bracket, tagging every input as measured, read, counted or assumed.
   5. Sanity ceiling: if `t3_probe/output.txt` shows the lab key is production's image key, the key's lifetime
      `usage` ($91.70 credits; BYOK is separate) bounds past spend. State the caveats.
   6. Put the scope switches in rows:
      - active (7,771) vs all (7,960);
      - Q-C yes vs no (the 19 documents are paid twice if included);
      - up to 3 attempts per figure;
      - enrichment and chat at $0 (capped lane and stub).
   7. Precondition: the RC-389 re-vendor (waiting on RC-417) comes before Phase 8.
   8. Propose the control from `T3A_DESIGN.md` 3.2 step 4: stop after the first document or batch, read `/key`,
      recalibrate, then continue.
   - This needs no plan review (it is a read-only estimate). The operator approves Phase 8 separately.
2. **Reviews:** the next code or diff review goes to agy Neon (operator trial), with sol in the same turn and a
   byte-identical brief.
3. Still waiting:
   - the re-vendor (RC-417);
   - the operator's decisions on the P-PARSERS text-layer unit, the RC-430/432 unit, the oracle user and the
     migrator question.

Facts for item 1:
- Usage read: `GET https://openrouter.ai/api/v1/key` with the bearer from `/home/jo/rf/config_go/secrets/image-model-api-key`
  through `curl -H @<(printf …)`. Record only the usage and limit fields.
- RTK rewrites `grep -c` and `git diff`. Use `rtk proxy` for evidence counts.

Foreign: the 4-line `AGENTS.md` change from another session, never staged.
