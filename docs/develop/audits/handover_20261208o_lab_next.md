# Handover 2026-12-08o (lab session): round 2c running; C46 web design drafted

Supersedes 08n for "State" and "Next" item 1. Everything else in 08n still holds; read 08n first.

## State
- **The merge is uncommitted** in `/home/jo/rf/ragflow_go-wp17`, as in 08n. Round 2c started from tree `b19816d79`
  (lead-checked: `git write-tree` == `refs/wp17/u3-l7r2b^{tree}`, HEAD `72032afa8`, MERGE_HEAD `43ee1ef65`).
- **Round 2c implementer launched** (background, 2026-12-08) on `l7/brief_r2c.md`. The weekly usage limit may have
  stopped it mid-round. Its logs land in `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l7/r2c/`. Its reply (the
  report) is lost if the session ended first.
- **Resume 2c:**
  1. Run `git write-tree` and `git diff --quiet; echo $?` in the worktree.
  2. If the tree is still `b19816d79`, nothing was staged: relaunch a fresh implementer on `brief_r2c.md`.
  3. If the tree differs, 2c staged part of its work. Brief a fresh implementer to read `l7/r2c/`, report what is
     done, and finish the rest. Never `read-tree` back without looking at the diff first.
- **C46 web design draft:** `wp17_merge_plan_v110_20261207/inputs/u3/c46_web_design_draft.md`. The seating is
  decided (direct import, ee-stub byte-identical, per PLAN §1) and the advisor has been consulted. Open items: the
  wire check (item 3: does the tree's Go emit `version`, and the envelope), the basic-page delta list (item 2), and
  the pin table.

## Next, in order
1. Finish 2c, then the lead gate (full jest suite›test ⊆ known-red, tsc set, oxlint, Go golden), then snapshot
   `refs/wp17/u3-l7r2c`.
2. Layer-7 Neon review (08n item 2).
3. C46: close the draft's open items, Neon design review, implementer with pins and mutants (08n item 3).
4. 08n items 4-5.
