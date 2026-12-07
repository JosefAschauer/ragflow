# Handover 2026-12-07 (lab session): WP17 step 2 U1 done; next is the RV review, then U0

## State
- **U1 is done**, committed in `543708f56` and `e1a794099`.
  - Answers: `docs/develop/audits/wp17_merge_plan_v110_20261207/PLAN.md` §8 "U1 answers".
  - Evidence: `inputs/u1/` (four agent reports, the lead's DB checks and verification notes).
  - The advisor's close pass is applied.
- **Four rows go back to review, one at a time, in this order: RV-2, RV-1, RV-3, RV-4.**
  - The §8 table gives each row's proposed ruling and its flip condition.
  - RV-2: the fork route's identity on the `/retrieval` path.
  - RV-1: the per-document read check on that route.
  - RV-3: M3 at both sites; U4's first step is a test run at the tag.
  - RV-4: take the tag's `registry.IsValid`.
- **Trial merge:** still in progress in `/home/jo/rf/ragflow_go-wp17`, uncommitted.
  - **Constraint:** keep it until the RV reviews, and any worktree reads they need, are done. U0 aborts it.
- **Registered this session:** RC-563 (C), the PK-range lock footprint of `ApplyDatasetParserConfig`.
- **Ledger:** checkpoint "WP17 step 2, U1 fact checks done" at the top of `docs/develop/go_migration_execution.md`.

## Next, in order
1. **Neon review of the RV rows** (`feedback_neon_default_reviewer`; brief per `reference_agy_neon_headless_review`).
   - One brief that names only the §8 RV table rows, with a hard-facts block.
   - The lead-verified lines are already cited in the table and in `inputs/u1/u1_lead_db_and_verification.md`.
   - Ask, per row: accept the proposed ruling, or flip it.
   - Apply the verdicts to §1 (D8, plus an L34 note) and to §7 U4.
   - This is a review of new rows; the plan's two-round cap applies per row.
2. **U0**, the pre-merge pins on HEAD (plan §7, §2). Start it with `git merge --abort` in the worktree.
   - P-M2b needs the integration tier; if that tier is unavailable, stop.
   - Branch coordination is decided: nothing lands before U0, and code is frozen on `spike/go-qdrant-rc1` until
     U15.
3. **U2/U3** as in the plan. U3 carries these new items from U1:
   - the user-delete hunk keeps the HEAD lock order;
   - the `vlm` Go emitters and web literals;
   - the stale comment in `infinity/metadata.go`;
   - `markWikiDirty`'s argument count;
   - the deleted stale-search test;
   - the `dropped_lines.py` `splitlines` fix.

## Binding carried forward
- The prod pendings RC-535, RC-534 (rename half), RC-543 and RC-545.
- RC-410: move its A line to DONE in the triage section.
- The U6 rows (plan §8) are U14 post-merge checks.
- RC-68: U14 reads the connectors it names (the runner is clear), then re-triages the register line.
- The L-amendments land in the commit that changes their code.

## Operator items, batched; none blocks the merge commit
- D5, D7 (pipeline-preview exclusion), the U12 reindex, and the §6.5 `--migrate` apply.
- The eight REPORT decisions, ruled as assumptions.

## Process notes
- Use `/usr/bin/git` and `/usr/bin/grep` for evidence.
- `AGENTS.md` in the working tree is not ours: stage named paths only.
- Lab MySQL: `docker exec ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql -ugolab ragflow_go'`.
- Memory: nothing new to write.
