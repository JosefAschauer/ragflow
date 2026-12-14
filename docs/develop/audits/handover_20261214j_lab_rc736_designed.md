# Handover 2026-12-14j (lab session): RC-736 designed and Sol r1 folded; Neon r2 is next

This replaces 14i. Ledger 14j has the facts. Next free register number: **RC-739**, reserved for the U1 keyword
interim; register it when U1 lands. The 12c rules still apply:
- scripted steps;
- `daily_budget.py` at the start, at fan-outs and at breaks;
- Sonnet for coding agents;
- Terra/Sol for round 1 and Neon for round 2.

## State

| Unit | State | Next |
|---|---|---|
| RC-736 design (`audits/rc736_design.md`) | Written; Sol r1 SHIP WITH CHANGES and F1–F11 folded (`audits/rc736_design_review_r1.md`) | **Neon r2** on the folded design: is each fold correct and complete? (Reference: `reference_agy_neon_headless_review.md`.) Scope it to the r1 findings and U2. This is the last round; then record the remaining risk |
| RC-736 implementation | Not started | After r2: worktree `/home/jo/rf/ragflow_go-rc736` (no `isolation: worktree`; run `codegraph init` on it). One Sonnet implementer builds U1 → U2 (step 0 first) → U3 as three commits, with the design's pins and mutation checks. U4 is a separate unit |
| RC-738 (C), RC-737 (A provisional), RC-732/734, X10, X8 follow-up | Unchanged from 14i | — |

## Notes

- The register candidates in the design's last section are not registered yet: `?id=` parity, `sortKnowledgeGraph`
  stability, and the web's use of `display_img_id`. Register them with RC-739 when U1 lands, or earlier if the
  operator asks.
- DONE for U1 needs a handler-level integration test on the real router and qdrant-go, or an operator click.
  Otherwise it is UNVERIFIED. Reading a lab API token is still denied.
- `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md` change stays unstaged.
- `qdrant-go` is at `172.20.0.2:6333` (container IP only).
- These merged worktrees can be removed (as in 14h): `-rc650x1*`, `-rc650x2*`, `-rc650x3` … `-rc650x9`, `-rc731xsw`.
