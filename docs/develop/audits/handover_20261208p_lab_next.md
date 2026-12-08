# Handover 2026-12-08p (lab session): round 2c gated and snapshotted; C46 item 3 ruled; next is the layer-7 Neon review

Supersedes 08o. Read 08n for everything 08o and this file do not replace ("Binding carried forward", the snapshot
recipe, the index danger, the web gates).

## State
- **The merge is still uncommitted** in `/home/jo/rf/ragflow_go-wp17` (HEAD `72032afa8`, MERGE_HEAD `43ee1ef65`).
  Working tree == index == tree `2e9e2e0ae`.
- **Current snapshot: `refs/wp17/u3-l7r2c` = `dd3611c03`** (tree `2e9e2e0ae`). The previous one, `u3-l7r2b` =
  `446714245`, has tree `b19816d79`.
- **Round 2c is done.** The record and lead rulings are in `inputs/u3/report_layer7_r1.md` "Round 2c" (`c11556c4a`).
  - The only staged change is Q-12, which drops the unread `speech2text` group.
  - The G9 W1-W5 mutants and the W6x substitute (accepted) all go red; L75 M1-M13 go red (M13 duplicates M2).
  - The replays come out clean, `vite build` rc 0, and oxfmt and oxlint are clean.
  - The lead re-derived the gate from the logs: the jest red set (suite›test) equals the 32 known-red lines; tsc new
    = the 5 root-A lines; the golden test passes.
- **Session ownership:** lab session ragflow-go-87 took over the WP17 line from ragflow-go-88. -88's subagents are
  blocked by the weekly usage limit until Dec 12, 02:00 UTC, and -88 stays out of `/home/jo/rf/ragflow_go-wp17`.
- **C46 draft** (`inputs/u3/c46_web_design_draft.md`, commits `0ac5a8221` and `4776f74e6`):
  - Item 3 is ruled **(b)**: wiki edit numbering is not carried, and the port excludes `b305b6561`'s 14-line web
    hunk. Prod and HEAD both lack `IWikiCommit.version`, and upstream made the feature ee-only before the tag.
    Session -88 agreed.
  - Go-half check: only `0976cf30e` and `b305b6561` touched the ported files between HEAD and `753c8f94e^`.
    `0976cf30e`'s `canEdit` needs only the ee-stub, which the tree has.
  - Its `handler/file_commit.go` source-read seam (`canReadWikiPage`) is missing from the kept HEAD handler. In CE
    the stub returns `true`, so there is no behaviour change. The lead leans toward carrying it; the design review
    settles it.
  - Still open: item 2 (the basic-page delta list), the `WikiPageCommitDetail` and web-unwrap checks of item 3, and
    the pin table. Re-check the line refs against tree `2e9e2e0ae`.

## Review policy (operator, 2026-12-08; memory `feedback_neon_default_reviewer.md`)
- Neon is the reviewer for everything. A concurrency, lock or retry diff gets a separate, narrow Neon run in place of
  astra. No Codex by default (Codex credits are tight).
- **Web search in Neon briefs is scoped**, not banned. The exact tool-limit line is in
  `reference_agy_neon_headless_review.md`. Audit each run's `search_web` queries from its log and report them in the
  quality report, along with runtime, valid/total findings, unique finds, misses and false claims.
- The no-bash/no-script line is unchanged.

## Next, in order
1. **Layer-7 Neon review** (08n item 2) of `d2e4d21b2..2e9e2e0ae`. It covers the production web (create dialog,
   slider, `use-llm-request`, fork-profile renames, locale keys) and the new Go golden test. Cap: two rounds.
   Brief per `reference_agy_neon_headless_review.md`.
2. **C46:** close the draft's open items, then the Neon design review, then an implementer with pins and mutants.
   The implementer is held until step 1 has run.
3. 08n items 4-5. The U3-end bundle copy must include `docs/references/` (the `@parent/` raw import; round 2c).
   Delete the 2c scratch copies under `l7/r2c/` (about 1.7 GB) at U3 end.

## Done this session (besides the above)
- Updated the Neon policy memory files for both sessions and told the prod session.
- My older U7 work (P-RC267) had already been closed by other sessions (`5b079e042`, `d3d309540`); nothing is
  pending from it.
