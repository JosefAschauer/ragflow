# Handover R61: P2 + P2b deployed, next P3 (written 2026-11-04)

State: `lab/p2-epub-images` is merged into main (`44fd65cf2`) and deployed since 2026-11-04 19:01 UTC (ledger entry
"P2 (RC-49 EPUB images) + P2b"). The post-deploy live parse passed (`artifact_enrichment/p2b_live/results.md`). The
worktree `/home/jo/rf/ragflow_go-p2epub` and the branch can be removed when convenient.

Operator decisions on the P2b design §6 (2026-11-04): the TCM loss is accepted with an adjacency follow-up; Psychology
gets the flag and a re-parse in P5 step 6; `image_context_size` stays 0.

Next, per `artifact_enrichment/tcm_grouping_plan.md`: P3 (A2 stub on a throwaway), P4 (cloud egress, operator OK, at most
10 paid calls), P5 (TCM switch and re-parse, then step 6 Psychology; operator go).

Open:
- Tell the prod session which files the fork port touches (RC-49 "Lab status 2026-11-04"), and answer its earlier
  re-vendor and RC-35 B question (R54 "Merge gate and after"; not done here).
- New register entries RC-101..RC-106. RC-106 (a literal `\n` delimiter deletes every `n`) needs a check of whether the
  production UI or API can store that value.
- `acceptance/a1_accept.sh` needs the rc3 `api_token.user_id` binding before its next use.
