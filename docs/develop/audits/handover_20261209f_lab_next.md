# Handover 2026-12-09f (lab session): U3-end C1 done (T3, doc-only); next is C2

Supersedes the "Next" section of 09e. The 09a-09e facts and operator decisions still hold:
- The U3 reviewer is sol, plus one astra pass.
- This line is the only lab writer and the only register writer.
- **Next free register number: RC-584.**
- Operator instruction (still binding): finish U3 through the merge commit on `wp17/merge-v110`, and keep the seam tight (09e "Operator instruction").

## Done this session (C1, plan `inputs/u3/u3_end_plan.md` rev 3)
- **Brief:** `inputs/u3/u3_end_c1_brief.md` (`fbf426381`). One opus implementer wrote the text.
- **Text, in the worktree `/home/jo/rf/ragflow_go-wp17`:**
  - `docs/develop/go_lab_rebase_prompt.md`: new **L108 "Upstream v1.1.0 merge decisions"**, plus the U3 parts of the 18 listed sections.
  - `internal/migration/README.md`: the lab hook.
- **Disposition list:** `inputs/u3/u3_end_c1_dispositions.md`.
  - R01-R43: 39 WRITTEN, 2 U14 (R33, R38), 1 U4 (R29), 1 EXCLUDED (R37).
  - Handover extras E-a..E-h: all written.
  - The ruling checks (L42 three owners, L101, L5 stays U14) are done.
- **D3b came back.** PLAN §1 keeps the Go `html4excel` defaults; T2 drops them under the U3 layer-5 lead rulings Q-D3b/Q-D3b-2. **Lead ruling:** those rulings stand. The D3b line was written after its citations were re-read at T2.
- **Reviews:** sol r1 ACCEPT-WITH-FIXES (27 rows, all applied by the implementer) and sol r2 ACCEPT-WITH-FIXES (1 CHANGE + 7 NITs, lead-applied by Edit). The review cap is reached. Files: `review_u3end_c1_sol_r1.md`, `review_u3end_c1_sol_r2.md`. Diffs: `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/end/c1/`.
- **Carry checked:**
  - The two doc paths are **staged by name**.
  - `git write-tree` = **T3 `3e38ece769197c678821e66a28105d976cd41188`**.
  - `git diff --name-only 01ed56d39 T3` gives only those two paths.
  - `git diff --quiet` rc 0; the `??` lines are only under `.codegraph/` and `.serena/`.
- **Protective snapshot (create-only):** `refs/wp17/u3-end-c1` = `e15855643` (tree T3; parents `72032afa8`, `43ee1ef65`). C2's `refs/wp17/u3-end` does not exist yet.
- **Commits:** `fbf426381`, `e8a58790e`, `d915fa41e`, `d59c0e2ee`, `efc6196f1`.

## Facts for the next steps
- **U13 deploy (confirmed at the code):** the merged `docker/entrypoint.sh:45` only runs `exec bin/ragflow_server "$@"`.
  - HEAD's entrypoint ran `--migrate` up front, and `docker/launch_backend_service.sh` is gone.
  - Only `scripts/restart_ingestor.sh:34` still migrates.
  - The deploy needs the explicit one-off `--migrate` (PLAN §6 step 6) before any mode starts.
- **For the U14 list:** stale pre-merge text outside the 18 sections:
  - L27 `:1827`, L30 `:2197`, L39 `:3073`, L57 `:3691-3742`, L41 `SeedSystemSettings` "both modes";
  - the `chunk.go:2602-2603`, `:2707-2708` lock comments;
  - the removed-flag comments in `internal/server/config/environments.go:372-403` and `ingestor_config.go:230,263`.
- **Carried gaps, pre-existing:**
  - No RUNNING-orphan reaper.
  - The chunk image and edit locks are per-process. Whether the lab runs more than one API process is not established.
- Every gate carry is now against T3 for doc paths and T2 for non-doc paths: `git diff --quiet 01ed56d39 T3 -- ':!docs' ':!*.md'` rc 0.

## Next, in order
1. **C2:**
   - Re-check B0's two conditions on the final tree.
   - Create `refs/wp17/u3-end` (create-only; recipe in plan §0) on T3.
   - Write `u3_end_gate_status.md` revision 3, with every row's status and evidence. Rows:
     - Row 3b: "PASS under lead ruling, deviates from the plan criterion" (RC-583). The operator report leads with it.
     - Row 10: C1, from this handover.
     - Row 11: recorded in L108.
2. **U3 diff review:**
   - sol on `--remerge-diff`.
   - One astra pass on the lock and transaction files, with the 09e lock-pin fact.
   - The seam check: `internal/forkquery`, `internal/forksettings` (6 files, +10/−9 against `72032afa8`), and `vision_sidecar/` unchanged.
3. **Remove the `web/node_modules` symlink** in `/home/jo/rf/ragflow_go-wp17/web`, then make the merge commit.

## Not committed here
- `AGENTS.md` in the main checkout was already modified before these sessions; it is not ours.
