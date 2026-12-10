# Handover 2026-12-10q (lab session): stage-1 comparison design accepted; next is S1

This handover supersedes 10p. Every item in 10l's "Carried (binding)" section still holds:
- the RC-579 rollback;
- the `--migrate` rule for templates;
- `wp17run.sh` for builds;
- the UNVERIFIED single-process test;
- the smoke helpers;
- the unrelated findings.

The next free register number is still **RC-638**. Nothing was registered this session.

- **Main checkout:** `spike/go-qdrant-rc1`. The tip is this file's commit. `.serena/project.yml` md5 is
  `26876eb1f0c84ef9a0595b7e492d5eee`.
- **`AGENTS.md`** is modified and belongs to the operator. Leave it unstaged.
- **The lab app is unchanged** (binary `68370bfe…`). Nothing was deployed or written. This session only read
  qdrant-go: a few scroll POSTs to 172.20.0.2:6333 and one collection GET.

## Done this session (audit `audits/vision_measure_20261210/`)

- **`design_stage1.md`, now r2.**
  - It is the offline stage-1 comparison on the stored vectors, as M3's report "Next" asked.
  - Review: codex-code-reviewer, sol, `review_design_stage1_sol.md`.
    - Round 1: REVISE, F1-F8 folded in r1, `fe91fb56dc`.
    - Round 2: ACCEPT WITH FIXES, R2-1..R2-8 folded in r2, `c83d6e70a0`.
  - The two-round cap is reached. The r2 text is binding on S1, and there is no third round.
- **New hard facts:**
  - `vision_dense` holds up to **32 pooled rows per point** (`pool_multivector_rows`,
    `vision_retrieval_model.py:782-803`), not one vector.
    - Pages are pooled at about 23 tokens to a row.
    - TCM regions are pooled at about 2 tokens to a row.
    - A point with 32 tokens or fewer is stored unpooled.
    - So the M3 report's "sharper row-mean vector" wording is wrong. Correct it when the stage-1 report is written,
      not before.
- **U0** (from M2 rows): stage-1 survival of (c) points.

  | | page points | region points |
  |---|---|---|
  | TCM | 2/292 | 133/308 |
  | music | 55/393 | 109/267 |
  | Psychology | 136/218 | 169/182 |

## Next, in order

1. **S1 per `design_stage1.md` r2.** Write `stage1cmp.py` in the audit directory.
   - It imports the harness helpers and starts with `run_harness.sh`'s container flags, with an explicit
     `HARNESS_TIMEOUT`.
   - Preflight: G1, G4 and G5; D1 from vectors retrieved by id on all three datasets.
   - The music scan in full: G2 and G3, starting at 100 points per batch.
   - A 2,000-point TCM pilot.
   - Code review: codex-code-reviewer, TIER regular, before the run.
   - Points that are easy to miss:
     - storage ids are uuid5 of the payload id (`qdrant_conn.py:204-216`);
     - G3 fetches the band by doubling the limit;
     - G4's input is M2's `s1_ids`, and the design names the allowed differences at rank 20;
     - G5 calls `_toolkit_gaussian_pool` directly and requires no WARNING.
2. S2 (one scan per dataset, with a checkpoint and status markers), then S3 (report, goal doc, ledger).
3. **Operator item, still open:** the corner gold set. It is the only route to C4, and the only way to weigh
   E24's cost to region survival.
4. After that, U7-U9 per decision B.

## Open caveats (carried from M3)

- `page_sparse` is unknown.
- The fused `positions` two-page span (`page_num` N, `positions` [N, N+1]) is unchecked: a true span, or an
  off-by-one page base.
- TCM C3 has n=3. tcm-007 is not comparable to 0.5.
- Prod's W2-X4 cutover is waiting on the operator (prod's matter).
