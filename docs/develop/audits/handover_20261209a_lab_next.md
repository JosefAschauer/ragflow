# Handover 2026-12-09a (lab session): U3-end list re-enumerated; reviewer chosen; next is the enumeration review

Supersedes 08y "Next". 08w (operator decisions), 08n (the snapshot recipe and index danger) and 08m (the U3-end list) still
hold. The 08v and 08y lists of 08v items 2-6, which called themselves the "complete list", were not complete. Use the
records below instead.

## Operator decisions (2026-12-09, binding)
- **U3 diff reviewer:** Codex `gpt-6.2-sol` (regular tier) does the remerge-diff review, and **one `gpt-6-astra` pass**
  covers the lock and transaction files (PLAN §8 "Diff review"). This is a one-off for U3, because Neon is out of quota
  until about 2026-12-12 23:00Z. Neon stays the default afterwards (memory `feedback_neon_default_reviewer.md`).
- **Session ownership is settled.** ragflow-go-88 confirmed by message that it has stopped all lab writes and has
  nothing open; its last commit is `fdfffc3a9`. The operator is closing its terminal. This line is the only lab writer,
  and register writes may resume. The next free number is still **RC-583**.

## Done this session
- **08y item 1, the reach checks: already closed in 08t.** The record is `l7/lead/notes.md` "08n item 4 closed":
  - `chat_api.py:543-547` is unreachable;
  - `dialog_model_vision_capable` is unaffected.
  - Re-checked on the final tree: `git diff --quiet 99d12454f a8806fc13 -- vision_sidecar internal/server
    docker/entrypoint.sh internal/handler/chat*.go` gives rc 0. Only web files and Go test files changed after
    `99d12454f`.
  - 08v and 08y listed it again by mistake. Do not list it again.
- **08y item 2, the U3-end bundle copy: done.** The copy is `build-wp17/u3-work/l7/smoke/`:
  - `tree.txt` = `a8806fc13` = the worktree's `write-tree`, and `git diff --quiet` gives rc 0;
  - `src/docs/references/` is present;
  - `vite_build.log` rc 0;
  - the raw `http_api_reference.md` import is bundled (`dist/chunk/js/index-D9e_nxql.js`).

  `l7/r2c` is now 163 MB of logs, kept as evidence. 08t already deleted the 1.7 GB of mutant trees.
- **Two read-only enumerations**, the first deliverables (not reviewed yet):
  - `wp17_merge_plan_v110_20261207/inputs/u3/u3_end_gate_status.md`: every U3-end gate, with its status on the final
    tree;
  - `wp17_merge_plan_v110_20261207/inputs/u3/u14_lsection_items.md`: 43 items R01-R43 for the merge commit's
    rebase-doc text, plus the unit table for the 16 L-sections. It carries the lead ruling on R43 at the top.
- **R43 refuted (lead-verified):** the wiki-version `!ee` seams are stubs by design, and the lab path is wired. The
  details are at the top of `u14_lsection_items.md`. The runtime proof is part of the U13 post-deploy smoke.

## The real state of U3's end (from `u3_end_gate_status.md`; the explorer's reading, check before relying on it)
- **Done on the final tree:**
  - jest: the red set == the known 32;
  - the tsc set gate.
- **Done on an earlier tree; decide whether each must be re-run:**
  - `build.sh --go`, last run at `l5/r3a`;
  - per-layer package tests;
  - the tagged-tier compile and the MySQL tier (layer 4).
- **Open:**
  - the binary `--help` per mode, `ld.lld` and each compose command, in the app image;
  - the full unit tier (the last full run is `l5/t1_unit.log`);
  - the sidecar-backed RV-4 (b) and layer 4's two fork-validator tests;
  - the C45-init pin;
  - the partial-failure batch status check (needs a lead ruling: the tag has no pin);
  - the bot-history store move citation;
  - `dropped_lines.py`:
    - its record copy still lacks the `splitlines` fix (only `l5/r2/dropped_lines.py:42` has it);
    - it has not been run on the final tree;
    - the 149 clean rows and 21 FILE-GONE rows are unexplained;
  - repo-wide oxfmt and lint (each round ran them on changed files only);
  - all rebase-doc text (none staged);
  - the U3 diff review;
  - the `web/node_modules` symlink.
- **Deferred to U13 (INFERRED; confirm):**
  - the `f1-c` agent-tool retrieval smoke (layer 6 calls it U3-end);
  - the real admin listing api and ingestor.

## Open lead rulings (from `u14_lsection_items.md` §5)
- **Decision B (08w) conflicts with PLAN:342 and PLAN:345.** PLAN has U13 depend on U7 and U8, and U14 depend on U7,
  U8, U10 and U11. Fix the PLAN rows before the L-section says that U13 does not depend on U7-U9.
- **Deferred-refusal row (R31):** PLAN puts it in U14, but its code is in U3.
- **L42 and L101:** the unit is UNKNOWN.
- **Chunk_method vocabulary (§1 "L34"):** a decision ID, with no rebase L-section mapped (R23, R24).
- **The 16-list at PLAN:345 omits L5, L13, L21, L28 and L58,** which the sources say to amend.
- **Line numbers:** cite the rebase doc as the `a8806fc13` blob, never the main checkout's copy (different numbering).

## Next, in order
1. **One review of the two enumerations** (codex-code-reviewer, `TIER: regular`, cap two rounds). The brief:
   - the hard-facts block above;
   - impact checked;
   - the question: is any U3-end gate or merge-commit L-section item missing, misplaced by unit, or wrongly marked done?
2. **Lead rulings** on the open list above. Record them in PLAN §8 (U3) and fix the PLAN dependency rows for decision B.
3. **A U3-end plan in units** (gate runs, pins, the `dropped_lines` rerun with explanations, the rebase-doc text), each
   unit with its failure state. Review it with codex sol (regular).
4. **Execute**, then snapshot (recipe in 08n; stage only named paths, never `add -A`).
5. **The U3 diff review:** sol on `git show --remerge-diff`, and one astra pass on the lock and transaction files
   (crud, user delete, `addFileFromKB`, `ensureKBFolder`, `ingestion_service`, `migration/lock.go`). It carries layer 6's
   Neon r2 gaps and the questions named in 08e and 08f.
6. **Remove the `web/node_modules` symlink last** (fixes from the review need jest). Then make the merge commit.

## Not committed here
- `AGENTS.md` in the main checkout was already modified before these sessions. It is not ours and is left unstaged.
