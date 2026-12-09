# Review brief: WP17 U4 enumeration (TIER: regular, gpt-6.2-sol, read-only)

## Hard facts (lead-verified this session)
- Repository: `/home/jo/rf/ragflow_go` (docs). Code under review lives in the worktree
  `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, HEAD `4d904b8ed` (the v1.1.0 merge commit, not pushed).
  Read code **there**, not in the main checkout (the main checkout is the pre-merge lab tree).
- `internal/permission` in the worktree is byte-identical to upstream tag `v1.1.0` (`43ee1ef65`).
- CodeGraph: the worktree has its own `.codegraph/` index (`codegraph explore|callers|impact` with
  `--path /home/jo/rf/ragflow_go-wp17` or run from that directory). Use it for callers and blast radius.
- Step 1 (M3 at the tag) ran: `inputs/u4/step1_m3_at_tag.md`. Logs under
  `/home/jo/rf/ragflow-go-lab/build-wp17/u4-work/step1/`.
- The rulings you review against are fixed (do not re-litigate them): PLAN
  `docs/develop/audits/wp17_merge_plan_v110_20261207/PLAN.md` §1 row D8 (line 74), §7 row U4 (line 333), §8
  "RV review r1" (lines 502-640).
- Lab data facts (U1, 2026-12-07): no dataset/chat/search/connector whose creator is not the tenant owner; no
  `api_token` row with `user_id <> tenant_id`; every dataset-owning tenant has its self membership row.
- Neither you nor the lead may edit files in the worktree. You write only your findings file.

## Your task
Review `docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u4/enum_u4.md` (the enumeration, before any code)
against the worktree code and the PLAN rulings. Questions, in priority order:
1. **Completeness:** is any production caller of the fork join rule (`AccessibleE`, `Accessible`, `IsJoinedTenant`,
   `GetJoinedTenantIDsByUserID`, `DBStore.Accessible`, `DBStore.JoinedTenant`) missing from §2, including callbacks
   and method values (interface `route.Store`, `forkquery.Registry` via `route.Delegations`)?
2. **Identity per site:** is the "arg in the user slot" and "ctx identity today" column right for each row, in
   particular C2 (Recheck), C5 (embedding check entrants) and C3/C4 (tenant-to-tenant)?
3. **Error table (§3):** does any row change an answer the PLAN does not rule on? Is an error row reachable from a
   product path in a way that turns a former denial into a 500 the PLAN did not accept?
4. **C3/C4 mapping (§4):** `CheckResource(Model, Use)` vs `CheckTenant(provider.TenantID, TenantMember)` under the
   tenant-id identity. Which matches the tag's own lookup of another tenant's model? Cite the tag's code.
5. **RV-1 placement (§5):** does the table match PLAN §8 RV-1 (a)-(e), including the order (a)1 → (a)2 → (a)3 and the
   placement after every refusal at `route.go:504-677`?
6. **Pins (§6):** is a cell missing for any row of §2-§5? Is any proposed mutant unable to turn its pin red?

## Rules
- Impact first: run `codegraph callers` / `impact` for each symbol §2 names before judging completeness. Add an
  "Impact checked" section listing the commands and what they returned.
- Verify every claim against code with file:line. No finding without evidence.
- Report each finding in this shape: UNIT (enum section), VERDICT (BLOCKER / CHANGE / NIT), REASON, EVIDENCE
  (file:line or command output), SCOPE (what a fix may touch).
- Write findings incrementally to `docs/develop/audits/wp17_merge_plan_v110_20261207/review_u4enum_sol_r1.md`. End
  with an overall verdict: ACCEPT / ACCEPT-WITH-CHANGES / REVISE.
