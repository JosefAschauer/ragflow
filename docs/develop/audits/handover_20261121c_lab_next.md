# Lab handover 2026-11-21 (c) → next lab session

Supersedes `handover_20261121b_lab_next.md` (its State section still holds: lab services, rollbacks, evidence tools,
Go test and dataset notes). Read both, then the top ledger entry of `docs/develop/go_migration_execution.md`. This
session is the only writer of the production bug register.

## Since (b)

- Prod answered sol F1 of RC-209: prod has no per-event cap (OpenAI route sends `answer_tail` as its own delta; nginx
  `proxy_buffering off`), so F1 stays a lab-side note. Unverified there: rf-chat's SSE reader line limit.
- RC-232b and RC-236 wait on the operator (one invariant-162 RFC or F3); prod will message.

## In flight: RC-229 (web, `<source srcset>` keeps any URL scheme)

- Worktree `/home/jo/rf/ragflow_go-rc229`, branch `lab/rc229-srcset`, commit `f04f51d8e` (not merged).
  `web/node_modules` there is a symlink to `/home/jo/rf/ragflow-go-lab/web/deps-dd5208c0/node_modules` (git-ignored).
- Fix: `MarkdownSanitizeSchema.attributes.source: []` (`web/src/constants/markdown-rehype-plugins.ts`); pin in
  `constants/__tests__/markdown-sanitize-schema.test.ts` (4/4; mutant without the fix fails it).
- Evidence in `docs/develop/audits/rc229_srcset_20261121/`: `srcset_replay.mjs` (real pipeline) `before.out` BAD=5
  → `after.out` BAD=0; only legit change is the picture case falling back to its `<img>`. Full Jest 231/231 suites,
  1784 tests (`jest_full_summary.txt`); tsc 61 pre-existing, 0 in touched files (`tsc.txt`); oxfmt clean; RC-192
  XSS replay (`rc226_display_math_20261119/pipeline_replay.mjs`) `XSS_SURVIVORS=0 CODE_TEXT_LOST=0`. The two
  `web_upstream_small_20261119` replays crash on the `./remark-display-math` relative import (harness limit,
  pre-existing; not run).
- Review: sol r1 (TIER regular) was launched; its findings go to
  `docs/develop/audits/rc229_srcset_20261121/review_sol_r1.md` in the worktree. If that file is missing or has no
  verdict, re-run the review (brief: the diff, the hard facts above, questions: completeness incl. any other
  uncovered URL attribute in the effective schema as a separate finding, replay validity, pin meaning under mocks).
- Remaining steps:
  1. Verify each finding and apply in-scope ones; record others in the register.
  2. Write `README.md` in the audit dir (unit, evidence, review, deploy).
  3. Merge into `spike/go-qdrant-rc1`.
  4. Web deploy as in `w6_f2_gap_20261120/u3_record.md`: run `vite build --mode production` from the main checkout,
     with a temporary deps-dd5208c0 `node_modules` link that you remove afterwards. Output to
     `/home/jo/rf/ragflow-go-lab/web/dist-<merge>`.
  5. Re-point `current` (rollback `dist-4c098ae45`) and recreate `ragflow-go-web-web-1`.
  6. Checks: `/` returns 200, the API returns 200, a missing asset returns 404, and the log has 0 errors.
  7. Update the register: set RC-229 lab to deployed. Then send the prod session the fix and the pin.
     Prod's schema is the same.
  8. Add a ledger entry, then commit.

## Next units after RC-229

1. RC-232b, RC-236: wait for prod/operator.
2. Register items open in the lab: RC-230 (with prod, needs a design), RC-231 (ask prod whether it translates zh
   first), RC-233 (Auto view; design needed, web + API).

Worktrees that can be removed: `ragflow_go-rc209`, `-g9`, `-u3gaps`, `-u2text` (all merged or stale).
