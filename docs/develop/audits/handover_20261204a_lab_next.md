# Lab handover 2026-12-04 (a) → next lab session

Supersedes `handover_20261203a_lab_next.md`.

## Runtime
- **Binary:** api, ingestor and admin run Go `2da35f01aa34ffd2` (P-PARSERS T2), unchanged. Containers recreated
  2026-12-04 09:43Z for the RC-344 manifest change.
- **Sidecar:** main `spike/go-qdrant-rc1` (merge `dc630a3e3` and later docs), live-mounted. `manifest.json` md5
  `d900b1e4`.
- **Web:** `dist-6e07737a9` (rollback `dist-da41bb363`). **Chat stub:** T2's U6 matcher, unchanged.
- **Working rule (operator, 2026-12-04, both sessions; memory `feedback_ask_fable_before_operator.md`):**
  - Sequence planned lab steps with the advisor and do them, including merging and redeploying a reviewed unit. Do
    not ask the operator.
  - The operator's OK is still needed for production changes, pushes, paid runs and backfills.

## Done since 2026-12-03 (a)
- Module loop on the deployed checkout: 44/45 OK (the `test_q1e_window` docker exception).
- **T2 oracle (U8) done:** `p_parsers_20261202/oracle_t2/README.md`.
  - O1, O2 and O4 EQUAL; O3 and O4b EQUAL except the fork's own list order (RC-410).
  - Five script bites bite; two code-edit bites were not run.
- **RC-344 lab sidecar twin deployed and DONE:** `p_parsers_20261202/rc344_deploy/README.md`.
- **Register:**
  - RC-408 moved C → B, with the fork rule `e167b23bc`.
  - New: RC-409 (C) and RC-410 (C); prod is enumerating RC-410.

## Next (lab)
1. **RC-408 port (class B, P-PARSERS).**
   - Read the fork rule in the register's RC-408 entry ("Fork FIXED in source 2026-12-04") and prod's record
     `ragflow_p1/docs/develop/audits/prodbug_round4_20261025/rc408_design_plan_20261204.md` (cells 1-26, 10d).
   - Port it to Go `mergeTwoBoxes` (`internal/deepdoc/parser/pdf/layout/layout.go`, only the separator write) and to
     the sidecar `_chars_text` line join (`vendor/deepdoc/parser/pdf_parser.py:888`, a vendored lab change: manifest,
     `test_vendor.py`, rebase prompt).
   - The fork's decision cells are the pins on both sides, with mutants for each rule half: left uses 286 with its
     skip, right uses the first character with no skip, Hangul keeps the space.
   - Flow: impact analysis → implementer in `/home/jo/rf/ragflow_go-p-parsers` (new branch from main) → sol review →
     merge, recreate, smoke.
2. **Oracle user:** delete `t1-oracle@lab.invalid` (tenant `108f0799…`; no datasets, models or defaults left). This
   needs the admin login.
3. **RC-389 re-vendor** from prod `43ec98994` before Phase 8, then re-run the T1 fixture. `pdf_parser.py` is a lab-changed
   file (RC-128/285/329/344), so fork `a05090c0f` (RC-344) and `e167b23bc` (RC-408) reach it only by a hand merge
   against the lab change. How they meet the lab's `_chars_text` was not checked.
4. **T3:** cloud egress for parse, Q4 (go-live chat endpoints), D8's cloud-key gap; its compose diff gets one astra
   pass.
5. **Phase 8:** show the operator the cost estimate before the paid re-describe run.
6. **Then:** RC-369 follow-up, the parser branches in census order, T-OCR (RC-383), RC-68, RC-409's lab reach check.

## Notes
- The T2 oracle scripts (`oracle_t2/scripts/`) are reusable. `env.sh` holds the scratchpad path, so re-point it.
  `t2_lab.py delete-datasets` sends every id in its state file, and one already-deleted id makes it delete nothing:
  prune the state first (`runs/t2-state.json` records the run).
- Two old host `__pycache__` directories (cpython-310, October) sit in `vision_sidecar/` and `vision_sidecar/harness/`,
  outside `vendor/`. They are harmless to the 3.13 lab runtime but are bytecode in the live mount; whether to remove
  them was not decided.
- `build-u2adm/bin-p-parsers-t2-final` can be removed (reproducibility copy of T2).
