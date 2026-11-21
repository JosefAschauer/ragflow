# Lab handover 2026-11-21 (c) → next lab session

Supersedes `handover_20261121b_lab_next.md` (its State section still holds: lab services, rollbacks, evidence tools,
Go test and dataset notes). Read both, then the top ledger entry of `docs/develop/go_migration_execution.md`. This
session is the only writer of the production bug register.

## Since (b)

- **RC-229 fixed and deployed in the lab web** (`audits/rc229_srcset_20261121/`, merge `7a704da19`). Web now runs
  `dist-7a704da19` (rollback `dist-4c098ae45`). sol r1 SHIP. Prod has the same schema; the fix and pin were sent to
  the prod session.
- Prod answered sol F1 of RC-209: prod has no per-event cap (OpenAI route sends `answer_tail` as its own delta; nginx
  `proxy_buffering off`), so F1 stays a lab-side note. Unverified there: rf-chat's SSE reader line limit.
- RC-232b and RC-236 wait on the operator (one invariant-162 RFC or F3); prod will message.
- Harness note: the `web_upstream_small_20261119` replays (`classname_replay.mjs`, `data_img_replay.mjs`) crash on
  the `./remark-display-math` relative import; `rc229_srcset_20261121/srcset_replay.mjs` and
  `rc226_display_math_20261119/pipeline_replay.mjs` carry the sibling-inlining loader to copy.

## Next units

1. RC-232b, RC-236: wait for prod/operator.
2. Register items open in the lab:
   - RC-230 (with prod; needs a design);
   - RC-231 (ask prod whether it translates zh first);
   - RC-233 (Auto view; needs a design covering web and API).

Worktrees that can be removed:
- `ragflow_go-rc229` (merged; it holds a `web/node_modules` symlink, so remove the symlink first);
- `ragflow_go-rc209`, `-g9`, `-u3gaps`, `-u2text`.
