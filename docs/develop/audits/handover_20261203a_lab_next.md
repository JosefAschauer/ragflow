# Lab handover 2026-12-03 (a) → next lab session

Supersedes `handover_20261202c_lab_next.md`.

## Runtime
- **Binary:** api, ingestor and admin run Go `2da35f01aa34ffd2` (P-PARSERS T2, merge `ae6482b4a`). The previous
  binary `340d86369ac71faf` (T1) is backed up at
  `ragflow-go-lab/backups/ragflow_server.pre-p-parsers-t2-20261203T220045Z`.
- **Web:** `dist-6e07737a9`. Roll back to `dist-da41bb363`.
- **Chat stub:** recreated with T2's U6 matcher.
- **Sidecar:** at main `spike/go-qdrant-rc1`, live-mounted.
- **Merge policy and register:** unchanged. This session is the only writer of the production bug register.
- **Working rule (operator, 2026-12-03, both sessions):**
  - Judgment calls go to the advisor, not the operator. When a recommendation exists, act on it and report it.
  - Deploys, restarts, prod writes, paid runs and pushes still need the operator's words
    (`feedback_ask_fable_before_operator.md`).

## Since (2026-12-02 c)
- **T2 is done and deployed.** See the top ledger entry and `p_parsers_20261202/deploy_t2/README.md`.
- **T1 open items are settled** (`deploy_t1/README.md`):
  - The API 500 is the known chunk-list refusal on fork datasets (readiness 2d-5).
  - The 31 enrichment rows are lane-capped, so no re-run was due.
- **Register commits:**
  - RC-389, W3, RC-394 and RC-393's second source are fixed and live in prod (prod commit `43ec98994`, live via
    `314883c44`). **The lab re-vendor trigger fired:** re-vendor before Phase 8, then re-run the T1 fixture.
  - RC-405 (C), RC-406 (C), RC-407 (D) and RC-408 (C) are new. The RC-344 reach is corrected and D1 = (a).
  - **RC-344 is fixed in the fork source** (`a05090c0f`, not live). The lab sidecar's own `_chars_text`
    (`vendor/deepdoc/parser/pdf_parser.py:867`) is reached in canonical mode, and a re-vendor does not fix it. It is
    class B, carried by P-PARSERS: port `_UNSPACED_SCRIPT_CHAR` into that guard, with the 23 Go cells and the D1
    decision cells as pins.

## Next (lab)
1. **T2 oracle (U8).** A post-deploy parse with the chat slot live passed (`deploy_t2/README.md`), but there is no
   fork comparison yet.
   - The full lab-image module loop on the deployed checkout has not run either. Run it first (README loop; the
     known exception is `test_q1e_window`).
   - The harness is committed (`oracle_t2/`, `oracle_fitness.py`), but the fixture `oracle_t2/make_t2_pdf.py` is not
     fit. DeepDOC splits pages at sentence ends and detaches a lone `,` into its own box; four probes are in
     `T2_PINS.md` under U8.
   - Next hypothesis: a block with no punctuation at all, clauses joined by words. Probe both forms once, then run
     O1-O4b in stub mode. The MinIO credential read is allowed.
   - After the run, delete the oracle user `t1-oracle@lab.invalid`. That needs the admin login.
   - Open pin gaps: the `chat2` seed branch; `cases.py` phrase matching checked only against templates.
2. **RC-344 (class B, P-PARSERS):**
   - Port the guard into the sidecar's `_chars_text` `:867`, with sidecar pins as above.
   - Mirror the D1 decision pins in Go (`TestLineToTextBoxGapGuardByScript`): no space for A+＆, ＆+A, Ａ+＆, A+－
     and －+A; a space for ，+A. A (b) mutant (wide-punctuation skip or left-only check) must fail them.
   - Assess the CJK-only line join at `:875` together with RC-408 (prod enumerates RC-408 next).
   - Then the RC-389 re-vendor from prod `43ec98994`, before Phase 8, and a re-run of the T1 fixture.
3. **T3:** cloud egress for parse, including Q4 (go-live chat endpoints) and D8's cloud-key gap. Its compose diff gets
   one astra pass.
4. **Phase 8:** show the operator the cost estimate before the paid re-describe run.
5. **Then:** RC-369 follow-up, the parser branches in census order, T-OCR (RC-383), RC-68.
6. **Worktree:** `/home/jo/rf/ragflow_go-p-parsers` (branch `p-parsers/t2`, fully merged). Rebase it on main for the
   next unit. `build-u2adm/bin-p-parsers-t2-final` is a reproducibility copy and can be removed.
