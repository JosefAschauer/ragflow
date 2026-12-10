# Handover 2026-12-10p (lab session): M2 and M3 done; next is the stage-1 comparison design

This handover supersedes 10o. Every item in 10l's "Carried (binding)" section still holds:
- the RC-579 rollback;
- the `--migrate` rule for templates;
- `wp17run.sh` for builds;
- the UNVERIFIED single-process test;
- the smoke helpers;
- the unrelated findings.

**Changed:** the next free register number is now **RC-638**. RC-637 was registered this session.

- **Main checkout:** `spike/go-qdrant-rc1`. The tip is this file's commit. `.serena/project.yml` md5 is
  `26876eb1f0c84ef9a0595b7e492d5eee`.
- **`AGENTS.md`** is modified and belongs to the operator. Leave it unstaged.
- **The lab app is unchanged** (binary `68370bfe…`). Nothing was deployed or written in the lab. The M2 run only
  read.

## Done this session (audit `audits/vision_measure_20261210/`)

- **M2** (`7c72f52fa4`): `res/runs.jsonl` and `res/summary.json`.
  - 83 of 83 questions, with no failed call and no re-check drop.
  - 6 ties among the 166 (a)/(c) lists.
  - Preflight PASS at 18:43Z, run at 18:45Z.
- **Post-hoc supplement** (`supplement.py`, `res/supplement.json`, `f7c118480a`):
  - It runs offline from the M2 rows.
  - It asserts that it reproduces `summary.json`, the stage-1 invariant, and fused = (b) by `page_num`.
  - It computes S1 (lead source-page hit@20), S2 (spreads), S3 (region share), S4 (captured gold found by (c) and
    missed by (b)) and S5 (fused recall under both projections).
- **M3** `report.md` (`aef1b76740`). The review (`review_m3_report_sol.md`, ACCEPT WITH FIXES, #1-#9) is folded in
  `6a5da482c1`.
  - The goal doc's "where the lab stands" has a "First measurement" bullet.
  - There is a ledger checkpoint.
- **Headline:**

  | | TCM | music | Psychology |
  |---|---|---|---|
  | Fidelity@20 (b) vs (c) | 0.33 | 0.31 | 0.81 |
  | stage-1 survival, by point | 0.23 | 0.25 | 0.76 |

  - With exact scans, every (c) top-20 point inside stage 1 stays in (b), so the point loss is stage 1.
  - Music C3 (n=11): (c) 0.43 against (b) 0.13.
  - Hypothesis (S3, untested): the row-mean `vision_dense` favours region crops, while MaxSim favours full pages.
- **Register:** RC-637 (D; prod relay, a prod document SDK route unit test with stale stubs), `0275d680b3`. Prod
  acknowledged it (prod handover `eaf29591ac`).

## Next, in order

1. **A one-page design for an offline stage-1 comparison on stored vectors**, with no re-encode (report "Next"). It
   tests the S3 hypothesis.
   - Candidates to compare against today's row-mean `vision_dense`: a page-only stage 1, toolkit pooling, and a
     deeper `candidate_k` as the control that "depth is the symptom".
   - Score each as Fidelity@20 and survival against (c), plus S1.
   - Reuse the harness's container and read-only transport.
   - CLAUDE.md: the design states the hypothesis and its control, and is reviewed before any code.
   - The harness reads only. Any stage-1 vector that is not stored would have to be computed in memory from
     `vision_late`; no write to qdrant-go without an explicit plan.
2. **Operator item, still open:** the corner gold set (design "Operator item"). It is the only route to C4.
3. After that, U7-U9 per decision B.

## Open caveats carried from M3

- `page_sparse` is unknown.
- A fused chunk's `positions` span two pages (`page_num` N, `positions` [N, N+1]). Whether that is a true span or an
  off-by-one page base is unchecked. It affects only the fused `positions` projection.
- TCM C3 has n=3. tcm-007 is not comparable to 0.5.
- Prod's W2-X4 cutover is waiting on the operator's OK. That is prod's matter, relayed for information.
