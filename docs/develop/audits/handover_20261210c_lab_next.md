# Handover 2026-12-10c (lab session): U14-V done; final SHA for U13a is wp17 `ffdf1d59b`

Supersedes 10b. This file stands alone.
- **PLAN dir:** `docs/develop/audits/wp17_merge_plan_v110_20261207`.
- **wp17 worktree:** `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, tip **`ffdf1d59b`**. Both commits after
  `fde54cfcd` are docs-only (`001eaf238`, `ffdf1d59b`); the code is the same as at `fde54cfcd`.
- **Main checkout:** `spike/go-qdrant-rc1`. Its tip is the commit that holds this handover.

## Done this session (U14-V; record `inputs/u14/u14v_lead.md`)
- **Six engine-delete sites** (L108 "SUSPECTED"): no gap, no register entry. Per site:
  - `writer.go:1150` and `:1967` stop at the gate.
  - The `wiring.go:635` caller stops at a refused `Search`.
  - `writer.go:1979` and `:2006` are refused by key before HTTP.
  - `pipeline_executor.go:967` is unreachable for fork-profile documents.
- **Diff check of every U14-D/U14-F doc hunk:** four read-only agents (`inputs/u14/verify_diff_{a,b,c,d}_fde54cfcd.md`,
  brief `brief_u14v_diffcheck.md`). The lead adjudicated each non-HOLDS row at the code.
  - Fixed in `001eaf238`: L30 (false fork-step column sentence), L41 (`MigrateLegacy` steps), L108 Q-TT, and the L18
    and L108 R09 cites.
  - The L108 "SUSPECTED" line was replaced with the verdict.
- **Post-review U14-D hunks and the `cite_check.py` patch:** re-read; they hold, apart from L30, which is fixed.
- **Review:** sol r1 on `001eaf238` (`inputs/u14/review_u14v_diff_sol_r1.md`), APPROVE WITH CHANGES, 2 Low (wording).
  Both were fixed in `ffdf1d59b`; no round 2.
- **Cite check:** `inputs/u14/cite_check_*_ffdf1d59b.md`. Its rows match the `0e2a67c02` baseline row for row, and step 1
  (non-docs diff after `fde54cfcd`) is empty.
- **Records:** PLAN U14 row DONE with the SHA, and a ledger checkpoint.
- **Checks not re-run:** `build --go`, because no code changed since `3f93dc0a1`, where it was green.

## Next, in order
1. **Gate:** U13a waits for the operator's U10 answer: merge with amendment §11's gaps (F1, F3, F4), or continue. F4
   binds the next unit that touches `connectionClass`.
2. **U13 (deploy of `ffdf1d59b`).** Its DONE names:
   - the RC-617 preflight (`information_schema` first);
   - the RC-619 smoke: re-parse with delete true; a successful opposite-status toggle with no WARN line for the
     document; a delete in a fork dataset whose collection exists;
   - the Save-path runtime proof;
   - L68 `pipeline_replay.mjs`;
   - the R32 red-set gate;
   - updating memory `feedback_rc3_server_start_does_not_migrate.md` (L30).
3. **Then U15.**

## Carried (binding)
- **Next free register number: RC-625.** RC-621 to RC-624 (all D) and the RC-596 and RC-605 updates come from the
  prod relay of 2026-12-10, the RC-596 enumeration r2 FINAL.
- **The sol reviewer's two notes are resolved: neither is a defect** (`inputs/u14/u14v_lead.md` §6).
  - The admin user delete's post-commit `{doc_id}` delete hits documents that are already deleted and purged.
  - Of the five pre-merge compile sites, four are gated, refused or synthetic. `writer.go:1294` serves only deleted
    documents' ids. Whether `processBatch` reaches it for a fork dataset is UNVERIFIED, and harmless either way.
- **RC-624's reach was re-checked by call path:** the guard is `canonical_index.py:601`, which replaces
  `credit_task_chunks`. The class stays D, and prod already has the numbers.
- **Process notes:**
  - The register's `git diff` check and the commit ran as one chained command (`fd3bb2dfd`). The check printed 0
    removed lines before the commit ran.
  - One verifier agent appended to its report file with shell heredocs instead of Edit/Write (`verify_diff_b`).
    That file is a scratch record, not source.
- **Unrelated findings to schedule** (comment-only or re-vendor):
  - the `removeChunkImage` comment's "version cleanup" sentence (`chunk.go:2711-2712`), which has no such caller;
  - the `vision_sidecar/canonical_index.py:928` cite of `task_handler.py:1008-1011`, which now sits at `:1090-1093`.
- **`AGENTS.md` in the main checkout is modified and not ours.** Leave it unstaged. Its hunk adds a "Review
  instructions" section about sabotage patterns. The operator has been told.
- **md5 of `.serena/project.yml`:** main `26876eb1f0c84ef9a0595b7e492d5eee`; wp17 `d6814b433ff906ebda80e2aa1a5791a7`.
- **Before trusting new commits,** run `git var GIT_AUTHOR_IDENT` (expect Josh66) and check that `core.worktree` is unset.
- **Reviewers:** Codex sol works. Neon is out until about 2026-12-12 23:00Z.
- **Tooling:** run wp17 tests and builds only through `PLAN dir/inputs/u3/wp17run.sh test|build`.
- **The 09o items:** the U13 preflight queries and the F2 option.
- **Worktree `ragflow_go-u14t`** may be removed with `git worktree remove`.
