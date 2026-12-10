# Handover 2026-12-10r (lab session): S1 done, every gate passes; next is S2

This handover supersedes 10q. Every item in 10l's "Carried (binding)" section still holds:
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
- **The lab app is unchanged** (binary `68370bfe…`). Nothing was deployed or written. qdrant-go was only read,
  through the read-only transport, which refused nothing.

## Done this session (audit `audits/vision_measure_20261210/`)

- **S1 is complete.** See `record_stage1.md`; the data is in `res/s1cmp_preflight.json` and `res/s1cmp_d1.jsonl`.
  - **Code:** `stage1cmp.py` and `run_stage1.sh`.
    - Review: sol, `review_s1_stage1cmp_sol.md`, ACCEPT WITH FIXES. F1-F9 were folded in `0a5870c031`.
    - The selftest runs 29 checks.
  - **Amendment A1 to design r2:** TCM `points_count` is 272,075. The r2 figure was the page + region sum; TCM also
    holds 1,602 group points, which the filter excludes.
  - **Gates:** G1, G4, G5, G2 (music, TCM pilot, D1 points) and G3 (music, plus D1 t≤1) all pass.
  - **D1 (descriptive):** the gap grows with tokens per row in every readable bin, which is what H predicts.
    Caveat: the gap is an absolute sum over query rows, so S3 must normalise it or read it per question.
  - **Sizing:**
    - batch **70**: at batch 100 music peaked at 2.34 GB, against a base of 1.39 GB;
    - TCM full late scan projected at **32 min**, so TCM E24 is available.

## Next, in order

1. **S2 code.** Extend `stage1cmp.py`, which needs a review before the run (codex-code-reviewer, TIER regular).
   - **Scan:** add candidate scoring to `_scan`: R32 (already there), E24 (re-pool non-page points with
     rows = min(32, ceil(n/24)); pages keep their stored rows) and G32 (`pool.g32`). Keep per question a top 2048
     with ids, scope, page and token counts. Note that `_scan` today keeps the full score matrix; at TCM size that
     is about 30 × 268k float64 per candidate, which fits.
   - **Index:** build the (`doc_id`, `page_num_int`) → Qdrant id index that P needs. The scroll payload already has
     both fields.
   - **G3:** runs at the scan's end. This is new for Psychology and TCM.
   - **Checkpoint and markers:** write `res/s1cmp_<dataset>_scan.json`. Status markers already exist.
   - **Server phase** (a separate subcommand that reads the checkpoint):
     - stage 2 (`HasId` plus the filter, limit 20, re-check) for E24 and G32 at 128;
     - D rungs 256/512/1024/2048 and at P's size (server prefetch);
     - P, a page-only stage 1 (`must_not vision_scope_kwd=region`) followed by its pages' points;
     - output to `res/s1cmp_<dataset>.jsonl`.
     - A failed call is excluded per question and counted.
   - **Selftest:** add cases for the new comparators. G4's shape is the model for stage 2.
   - **Counts:** add counts by scope (page, region, group) to `counts()` (amendment A1 says S2 records them).
   - **Carried from S1:**
     - The design asks for a token recount under the live filter. Psychology has none yet, and TCM's is from the
       pilot only; both come from the S2 scans.
     - Psychology is 46 % pages against music's 29 %, so at batch 70 its peak may go past the 2 GB target. That is
       neither the 6 GB cap nor a failure; record it.
   - **Launcher:**
     - The timeout path is verified (exit 124, the exit record written, no container left behind).
     - Exit 137 is ambiguous under `-k`. Compare end − start with `timeout_s`.
2. **Run S2** at batch 70, one container call per dataset with an explicit `HARNESS_TIMEOUT`:
   - TCM: about 32 min plus the server phase, so set 3 h;
   - follow the OOM rule from design S2.
3. **S3:** `report_stage1.md`, using the design's decision rule. Also:
   - correct M3's "sharper row-mean vector" sentence;
   - update the goal doc;
   - add a ledger checkpoint.
4. **Operator item, still open:** the corner gold set (C4, and the cost of E24's region survival).
5. U7-U9 per decision B.

## Open caveats (carried)

- `page_sparse` is unknown.
- The fused `positions` two-page span is unchecked.
- TCM C3 has n=3.
- Prod's W2-X4 cutover is waiting on the operator.
