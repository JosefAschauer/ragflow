# Handover 2026-12-10n (lab session): M0 done, design r2 reviewed; M1 next

Supersedes 10m. Every 10l "Carried (binding)" item still holds. Read 10l's "Carried" section for them:
- the RC-579 rollback;
- the `--migrate` rule for templates;
- `wp17run.sh` for builds;
- the UNVERIFIED single-process test;
- next free register number **RC-637**;
- the smoke helpers;
- the unrelated findings list.

- **Main checkout:** `spike/go-qdrant-rc1`, tip = this file's commit.
  - `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`.
- **`AGENTS.md` is modified and belongs to the operator; leave it unstaged.**
- **The lab app is unchanged:** binary `68370bfe…`. Nothing was deployed or written in the lab. Only read-only MySQL
  and qdrant-go reads ran.

## Done this session

- **M0:** `audits/vision_measure_20261210/inputs/m0_enum.md` (`3a1c28a84` plus an addendum). Verdict: the shape
  differs.
  - X1: the worker's INFO lines go to /dev/null, and Go keeps only its grammar lines from stderr.
  - X2: the eval job gives no page list, and the lab eval store is empty.
  - X3: `EvalTopK` is a template value.
- **Design r2** (`design.md`):
  - The F5 reference is R-a: the vendored `Dealer._vision_branch_candidates` in a throwaway app-image container.
    Its substitutions are listed; it uses `sparse_model=None` and proves fixed-input equivalence only.
  - R-b is the live membership check by (doc, page), with no order clause. Zero vision chunks is inconclusive.
  - E-a is the fused entry point: `/retrieval` as the owner, `page_size` 20, `top_k` at the default (1024), threshold
    0, weight 0.3, no rerank.
  - The harness calls the encoder model object, never `LLMBundle`, which writes usage.
- **Review:** sol round 2 (`review_m0_r2_sol.md`), Codex REVISE, Claude reviewer ACCEPT WITH FIXES. F1-F8 are folded;
  the lead checked F1, F5, F6 and F8 in source.
  - **Review cap used:** M1 needs no more design rounds. The remaining risks in design r2 bind M1.
- Ledger checkpoint added.

## Next, in order

1. **M1 harness** per design r2:
   - an audit-local `harness.py` under `audits/vision_measure_20261210/`;
   - frozen `inputs/queries_*.json`. The lead writes about 20 questions per dataset from page content before any
     run; no LLM writes them.
   - It runs in a throwaway lab-app-image container with `--volumes-from` api, the networks `qdrant-go-private` and
     the egress (`compose.go-app.yml:46-51`, `80-82`), and `python3 -B`.
   - Preflight list: the M1 row of the design. R-a construction is the first risk; if it needs a `vision_sidecar/`
     edit, stop and go back to the design.
   - The harness diff goes through the codex-code-reviewer, TIER regular.
2. M2 runs, M3 report.
3. **Operator item, still open:** the corner gold set (design "Operator item"). It does not block M1-M3.
4. After M3: U7-U9 per decision B.
