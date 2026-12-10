# Handover 2026-12-10o (lab session): M1 done; M2 runs next

This handover supersedes 10n. Every item in 10l's "Carried (binding)" section still holds:
- the RC-579 rollback;
- the `--migrate` rule for templates;
- `wp17run.sh` for builds;
- the UNVERIFIED single-process test;
- next free register number **RC-637**;
- the smoke helpers;
- the unrelated findings.

- **Main checkout:** `spike/go-qdrant-rc1`. The tip is this file's commit. `.serena/project.yml` md5 is
  `26876eb1f0c84ef9a0595b7e492d5eee`.
- **`AGENTS.md`** is modified and belongs to the operator. Leave it unstaged.
- **The lab app is unchanged** (binary `68370bfe…`). Nothing was deployed or written in the lab.

## Done this session (audit `audits/vision_measure_20261210/`, full detail in `record.md`)

- **Freeze** `2068594e40`:
  - `freeze_inputs.py` and `sample_pages.py`;
  - `inputs/queries_*.json`: 83 questions. The design census was corrected to 16 captured questions and 15 doc ids;
  - `kb_rows.json` and `documents.json`.
- **All 83 embeddings** are in `res/emb/`.
- **The harness** (`harness.py` and `run_harness.sh`) has the subcommands `preflight`, `encode`, `run [--only DS]
  [--qid …] [--out f]` and `summarize [--runs f] [--out f]`.
- **Preflight PASS** after the review fixes (`res/preflight.json`).
- **Review:** sol came back ACCEPT WITH FIXES. #1, #2, #3 and #6 are folded and verified.
- **Smoke:** `res/smoke_runs.jsonl` and `res/smoke_summary.json` (cap-05, lead-psy-01, tcm-007).
- **Ledger checkpoint** added.

## Next, in order

1. **M2:**
   - Run `cd docs/develop/audits/vision_measure_20261210 && ./run_harness.sh run`. It writes `res/runs.jsonl`,
     resumes by qid, and processes 83 questions serially. TCM (c) takes about 5-10 s, so the run takes minutes.
   - Then run `./run_harness.sh summarize`, which writes `res/summary.json`.
   - Before any number counts, confirm that `res/preflight.json` is from today and passed. Re-run the preflight if
     the lab changed: a deploy, a re-index, or new relation or `mom_id` rows.
2. **M3** `report.md`:
   - C1-C3 with denominators and exclusions. Include the failed calls.
   - The Q-C exclusions in `queries_captured.json`. Fused@20 equals the vision set by construction.
   - `page_sparse` is unknown. The remaining risks of design r2 apply.
   - Update the goal doc's "where the lab stands" and add a ledger checkpoint.
   - The report goes through codex-code-reviewer, TIER regular.
3. **Operator item, still open:** the corner gold set (design "Operator item").
4. After M3: U7-U9 per decision B.
