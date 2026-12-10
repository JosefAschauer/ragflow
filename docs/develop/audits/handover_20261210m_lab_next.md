# Handover 2026-12-10m (lab session): first vision-goal measurement, design r1 committed; M0 next

Supersedes 10l. This file stands alone. Every 10l "Carried (binding)" item still holds, among them:
- the RC-579 rollback;
- the `--migrate` rule for templates;
- `wp17run.sh` for builds;
- the UNVERIFIED single-process test;
- next free register number **RC-637**;
- the smoke helpers;
- the unrelated findings list.

Read 10l's "Carried" section for those details.

- **Main checkout:** `spike/go-qdrant-rc1`, tip = this file's commit.
  - Design commit: `e76b93a99`.
  - `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`.
- **`AGENTS.md` is modified and belongs to the operator; leave it unstaged.**
- **The lab app is unchanged since 10l.** The api, ingestor and admin run binary `68370bfe…`; nothing was deployed.

## Done this session

- Design `audits/vision_measure_20261210/design.md` r1. It is the first measurement against `vision_rag_goal.md`
  under decision B: variants (a) pooled only, (b) the live cascade, (c) exhaustive MaxSim.
  - Claims: C1 stage-1 fidelity and C2 need no labels; C3 is a control on captured labels; C4, the corner gold set,
    needs the operator.
- Sol r1 returned REVISE (`review_design_sol_r1.md`, F1-F9). All nine findings are folded. **r1 was not
  re-reviewed.** Round 2 is still available under the cap; M0's enumeration review covers the F2, F3 and F5 facts,
  so spend it there.
- Ledger checkpoint "first `vision_rag_goal.md` measurement, design r1".
- **Census facts** are in the design's "Hard facts". Labels come from prod `/ragflow_data/evaluation/
  eval_citation_feedback.jsonl`, read-only, under `timeout`.

## Next, in order

1. **M0, the enumeration** (`inputs/m0_enum.md`), its own deliverable, reviewed before any harness code. Its scope is
   the design's M0 row:
   - the effective collections, doc scope, condition and threshold on the eval route;
   - the optional lanes with their per-dataset values: `page_sparse`, visual-graph neighbours, the chat-only rerank;
   - the encoder entry point (`vision_bundle.encode_visual_query`, `search.py:606`);
   - the forkeval evaluation job's parameters (`EvalTopK` default 10, `fork_sidecar_config.go:167`) and how to start
     it;
   - where the worker's INFO "Vision vision candidate" lines land (`search.py:701-705`). If they cannot be collected,
     M1 stops.
2. M1 harness, M2 runs and M3 report, per the design (audit-local Python in the lab app image, with the api's
   networks; qdrant-go only at `172.20.0.2`).
3. **Operator item, ask in parallel:** the corner gold set (design "Operator item").
4. After M3: U7-U9 per decision B.

## Notes

- 10l said "the s36 relay reply was delivered, not yet read". It was not in this session's queue
  (`ReadNotifications` empty). If it matters, look in MemPalace or ask the prod session.
- A background notification for the old RC-579 diff review arrived. That review is already recorded
  (`rc579_agent_seed_20261210/review_diff_r1.md`).
