# Handover 2026-12-08w (lab session): operator decisions A and B; U3 browser smoke with a scripted wiki fixture

Supersedes 08v for "Next" item 1 and adds the operator decisions below. Everything else in 08v holds; read 08v first
(and 08n through it).

## Operator decisions (2026-12-08, binding)
- **One lab session only.** ragflow-go-87 was a stray auto-handoff terminal; the operator closed it. Its 08u/08v work
  is committed. Its only other write is the scratch build
  `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l7/smoke/` (`git archive a8806fc13`, `vite build` rc 0, output in
  `src/web/dist`, not inspected). Reuse it or delete it.
  - Lead check: the worktree is unchanged (write-tree `a8806fc13` == `u3-c46d`, `git diff --quiet` rc 0).
  - Memory: `feedback_cross_session_protocol.md` item 5.
- **A: prod relays get the light treatment.** Record the class plus a one-line reach statement. Do the deep Go-twin
  trace only on go-live routes the prod census uses (PDF and image parsing, vision RAG, artifact enrichment,
  cross-language, WebDAV and Google Drive connectors). Memory: `feedback_fix_all_branch_bugs.md` "Prod relays",
  `feedback_lab_reach_is_call_path.md` "Scope".
- **B: WP17 U7 (DingTalk), U8 (Timeline) and U9 (pipeline preview) move after the first score measurement.** The
  census (`readiness_20261107/prod_usage_census.md`) shows 0 DingTalk connectors (only WebDAV 5 and Google Drive
  1, `:122-130`) and 0 timeline datasets (`:38`, `:148`); preview is not measured. U13 does not depend on them
  (PLAN §7: "no deploy"). Nothing is dropped. The new order after U3: U4, U10, U11, U12, U13 (deploy), U14, U15,
  then the first measurement against `docs/develop/vision_rag_goal.md`, then U7-U9.
  - Record this in PLAN.md §7 and in U14's L-section when the merge commit is written.
- Census note: prod has 0 wiki datasets (`:38`). The C46 smoke below is the last C46 effort before the measurement.

## Next 1: the U3 browser smoke, wiki fixture = option 1 (operator)
- **Fixture:** a throwaway **upstream-kind** lab dataset (`?dataset_kind=upstream`; memory
  `reference_lab_dataset_kind_upstream.md`), compiled to wiki pages with **scripted model responses** (no live or
  paid LLM; memory `feedback_no_live_llm_testing.md`, `reference_lab_stub_answer_turns.md` for the stub).
  - The 3 tcm-copy datasets are fork-kind, and `GET /datasets/<id>/artifacts` refuses them.
  - First step, read-only: find how the lab compile reaches its LLM and whether the stub's script mode can answer
    the compile prompts. If it cannot, stop and report: the fallback (hand-seeded points) needs the operator.
- **The running lab API is the pre-merge binary** (`/system/version` "unknown"). HEAD already serves
  `/datasets/:id/commits` and the artifacts routes C46 uses. Checks on endpoints the merge changed (providers by
  provider_id/instance_id, recent-apps, ingestion progress, admin roles) wait for U13.
- **Serving:** serve the bundle from a throwaway second nginx on 127.0.0.1:13001; do not re-point :13000. The nginx
  confs are identical between wp17 and main.
- **Paint questions** (F-a, Q-1, F2 badge): use a MutationObserver plus a rAF sampler, also under CDP CPU
  throttling.
- **No chat Save of `vlm`** before 08v item 2 (the `'vision'` reader check).
- Delete the throwaway dataset after the smoke (lab data; back up first if anything else lives in it).

Then 08v items 2-6 as written.

## Prod line
- Register this session: RC-572 FIXED; RC-573 (C), RC-574 (D), RC-575 (D), RC-577 (D), RC-578 (D); RC-576 prod
  status. The last commit is `fdfffc3a9`; the next free number is **RC-579**.
- Prod is running the RC-573/574 plan r1 (operator-approved, `afa103fa8`) and plans RC-575 + RC-577 together.
