# Handover 2026-12-10t (lab session): S3 done and reviewed; next is the operator's corner gold set

This handover supersedes 10s. Every item in 10l's "Carried (binding)" section still holds:
- the RC-579 rollback;
- the `--migrate` rule for templates;
- `wp17run.sh` for builds;
- the UNVERIFIED single-process test;
- the smoke helpers;
- the unrelated findings.

The next free register number is still **RC-638**.

- **Main checkout:** `spike/go-qdrant-rc1`. The tip is this file's commit. `.serena/project.yml` md5 is
  `26876eb1f0c84ef9a0595b7e492d5eee`.
- **`AGENTS.md`** is modified and belongs to the operator. Leave it unstaged.
- **The lab app is unchanged.** S3 ran offline only; no container and no qdrant-go access.
- **Push size:** `c7bf0d2dfc` adds about 47 MB of JSON. The operator should know before any push.

## Done this session

- **S3:** `audits/vision_measure_20261210/report_stage1.md` and `s3_analysis.py` → `res/s3_summary.json`.
  - Commits: `5593568649` (report), `8934854ddf` (review fold).
  - The script asserts S2's raw means, U0, M2's D128 fidelity, and the S1/C3 known answers before any verdict.
- **Verdicts (design r2's rule):**
  - **E24 helps.** It beats R32 on TCM, music and Psychology.
    - Depth equivalent: beyond D2048 on TCM, D1024 on music, D256 on Psychology.
    - Region cost: Psychology 2-11; TCM even (11-10); music gains (28-1).
  - **G32 hurts.** R32 beats it on all three datasets.
  - **P beats D@P** on TCM and music; neither wins on Psychology. P's TCM set has a median of 1,749 points.
  - **D1** (normalised per query row, read per question) is consistent with H as an association. It shows no causation.
- **Review:** sol, `review_s3_report_sol.md`, ACCEPT WITH FIXES. F1-F7 are folded and no verdict changed.
  - F1: a band of one id is no tie.
  - F2: D1 read (i) is once per question, on readable bins only.
  - F3-F7: wording, rounding and disclosures.
  - There was no second round. The fixes are mechanical and the script re-ran clean.
- **Also updated:**
  - `report.md`'s row-mean sentence is corrected in place, with a dated note;
  - the goal doc's "Where the lab stands" has a stage-1 block;
  - the ledger has a top checkpoint.

## Next, in order

1. **Operator item, open:** the corner gold set (C4). It is the only way to weigh E24's region cost (Psychology,
   TCM regions) and any lost corner detail.
2. **A decision on E24** needs C4 plus a reviewed design for its write path: a re-pool migration of region
   `vision_dense`, or an ingest change. No code has been proposed.
3. **U7-U9 per decision B** (PLAN `audits/wp17_merge_plan_v110_20261207`, U14 row and §8; the 10l handover,
   "Next" item 1). Decision B put the first measurement before U7-U9; that measurement (M2-M3, S1-S3) is now
   complete. So U7-U9 are lab work that can start without the operator, in plan order, beginning with U7. Each unit
   amends its own L-sections in its commit and re-runs the verifier.

## Open caveats (carried)

- `page_sparse` is unknown.
- The fused `positions` two-page span is unchecked.
- TCM C3 has n=3.
- Do not re-run `stage1cmp.py server`: it deletes the committed outputs at start.
- E24 was tested only at 24 tokens per row.
