# Handover 2026-12-09r (lab session): U10 done, RC-611 closed; next is U12

Supersedes 09q.

## Items still open from earlier handovers
- **RC-603** is open. Settle it at U14, or at the next unit that writes `runTask`'s completion tail.
- **Web jest:** the `node_modules` symlink is missing in the wp17 worktree (see 09l).
- **`AGENTS.md`** in the main checkout is modified and is not ours. Leave it unstaged.
- **09o "Carried (binding)":** still binding: the U13 preflight queries, the RV-2 MySQL cell at U14, the F2 option
  and the U14 L29 items. Read them there.

## Status
- **Next free register number: RC-614.** RC-611 is closed this session (lab, not deployed: it ships with U13).
- **Reviewers:**
  - Codex sol works; the binary on disk is v0.175.0.
  - Neon is out until about 2026-12-12 23:00Z.
- **Lab md5 at session end:**
  - main `.serena/project.yml` 26876eb1f0c84ef9a0595b7e492d5eee;
  - wp17 d6814b433ff906ebda80e2aa1a5791a7.
- **Subagent report files:** the harness refuses report-file writes by implementer subagents. The lead records the
  report (`inputs/u10/impl_report.md`).

## Done this session
- **U10 DONE** on `wp17/merge-v110` (worktree `/home/jo/rf/ragflow_go-wp17`, not pushed):
  - `2a4def0a6`: the D6 source fix in `internal/engine/qdrant`, with pins Q1-Q9;
  - `4d14c88db`: the diff r1 fix;
  - `de0b38110`: L17 wording.
  - The full unit tier is 189 ok / 0 FAIL, `build --go` rc 0, and the `--api`/`--ingestor` help works. The tagged
    tiers were not run.
- **Diff r1 F1 was fail state (a), found in review.** The upstream syncer classifier `isTransientSyncError` matches
  transport text ("connection refused/reset"). It was restored by errno-derived tokens and `http.StatusText`, with
  syncer pins and a three-tree control. Amendment §10.
- **Diff r2 approved with changes; the cap is reached.** The records are fixed (§11). **Operator item: merge with
  these gaps, or continue?**
  - F1: a non-2xx whose body alone said timeout/temporary gets 3 syncer attempts instead of 4. Qdrant's codes are
    unverified.
  - F3: a 307 without Location is transient.
  - F4 is binding on the next unit that touches `connectionClass`: Q10 has no "reset text without errno" cell.
- **S1 C2 check:** the lab router is NOT S1's only DB-text producer. Upstream wraps at
  `service/document/document_artifact.go:72, :120, :158` reach it too. Nothing was added to the D6/C2 operator item.
- **Records:**
  - `inputs/u10/brief_u10_implementer.md`, `impl_report.md`, amendment §10-§11;
  - `review_u10diff_sol_r1.md`, `_r2.md`;
  - the PLAN U10 row; the register RC-611 close.
- **Brief lesson (for the next unit's impact step):** sweep for the stdlib texts that a cause carries (transport
  errno texts), not only for the unit's own format strings and call forms. That gap let F1 through.

## Next, in order
1. **U12** (title boosts ^2; the reindex is approved). Read the PLAN §7 U12 row first.
2. Then U14 (it includes the L108 D6 note check and the RC-603 settle), U13a, U13 (the deploy; the 09o preflight),
   U15.
