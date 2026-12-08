# Handover 2026-12-08n (lab session): WP17 U3 layer 7 rounds 1-2b staged; next is round 2c, then C46 web

## State
- **The merge is still uncommitted** in `/home/jo/rf/ragflow_go-wp17` (branch `wp17/merge-v110`, HEAD `72032afa8`,
  `MERGE_HEAD` `43ee1ef65`). Working tree == index == tree `b19816d79`.
- **Current snapshot: `refs/wp17/u3-l7r2b` = `446714245`** (tree `b19816d79`). Earlier layer-7 snapshots:
  `u3-l7r2a` = `2e68808b8` (tree `2abd5a6f4`), `u3-l7a` = `a37eb0f5e` (tree `d2e4d21b2`, lock only). Layer 6:
  `u3-l6r4` = `4b03a468e`.
- **Index danger and the snapshot recipe:** as in 08m (never `merge --abort`/`reset`/`checkout`/`restore`/`stash`/
  `add -A`; recover with `git read-tree <snapshot>`; snapshot = `git commit-tree <tree> -p 72032afa8 -p 43ee1ef65`
  + `git update-ref refs/wp17/<name> <sha> ""`).
- **`web/node_modules` in the worktree is a lead symlink** to `/home/jo/rf/ragflow-go-lab/web/deps-e0aeecf4/node_modules`
  (gitignored). Remove it at layer end (before the merge commit).
- **Layer 7 work dir:** `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l7/`:
  - the briefs `brief_r1.md`, `brief_r2a.md`, `brief_r2b.md`, `brief_r2c.md` (2c is written, **not yet run**);
  - `lead/` (baselines, controls, `notes.md`, gate logs `jest_r2b.log`, `tsc_r2b.log`, `go_golden_r2b.log`);
  - `r1/`, `r2a/`, `r2b/` (implementer logs; `r2b/mut/run_mutant.sh` + `mutate.cjs` are the web scratch-copy mutant
    runner).
- **Web gates (lead-verified on `b19816d79`):**
  - jest: red set ⊆ `inputs/u3/web_known_red_tag_v110.txt` (32 tag-stale tests).
  - tsc: the lines not in HEAD ∪ tag (controls `lead/control/tsc_{head,tag}.norm`) are only the tag's own remark
    TS2322 (5 lines, Q-4).
  - The Go golden `TestModelTypeHumanReadableGolden` passes.
- **Record:** `inputs/u3/report_layer7_r1.md` (rounds 1, 2a and 2b, every lead ruling Q-1..Q-12, 2a-1..3).

## Next, in order
1. **Round 2c**: launch a fresh `implementer` on `l7/brief_r2c.md`. Before launching, check its start values against
   `git write-tree` (`b19816d79`) and `refs/wp17/u3-l7r2b`. Then re-run the lead gate (full jest, tsc set, the Go
   golden) and snapshot.
   - **The jest gate is suite›test level:** the full red set's `● suite › test` lines ⊆ `web_known_red_tag_v110.txt`.
     A suite-name match is not enough. The lead's 2b re-run compared suite names only; the implementer's test-level
     diff was empty and the counts match (32), so 2b stands. 08m's "tsc (baseline 66)" is superseded by the tsc set
     gate.
   - 2c's brief carries the Go gates for 2b's new Go files: buildguard and the `internal/entity` compile at all four
     tag sets.
2. **Layer-7 code review (Neon, regular tier).** Diff `d2e4d21b2..<2c tree>` (production web: create dialog, slider,
   `use-llm-request`, fork-profile renames, locale keys; and the new Go golden test). Run it after 2c and before C46,
   the same as layer 6's r1/r2 (cap two rounds). If it is deferred to the U3 diff review instead, record that as a gap.
3. **C46 web (D1 wiki history), a design sub-round.** The enumeration is in the record ("C46 web").
   - The lead designs the seating. The options are the `@/ee` overlay seam at `llm-wiki-view.tsx:22`, or a direct
     import of a lab component with the ee-stub left byte-identical (the heartbeat precedent). Weigh both against
     `web/AGENTS.md` "Enterprise Overlays".
   - The port base is `753c8f94e^` (it carries `canEdit` and the version number). The port follows the tag's hook →
     service → `next-request` layering and a query-key factory.
   - Advisor first, then a review of the design (Neon), then an implementer with pins and mutants.
4. **The rest of U3**, as in 08m "Next" item 2. Layer 7 is done except C46 web, the layer-end `vite build` (in 2c) and
   the symlink removal. Additions to the U3-end checks:
   - one browser smoke on the lab web of the VLM picker, the fork settings headings, and the single Save in the
     upstream create dialog (jest mocks the select);
   - the chat save body now carries `vlm` where HEAD saved `vision`. Grep the Go code and the vendored sidecar for
     readers of a saved chat `model_type` that compare against `'vision'`, unless the U1 "`vlm` consumers" item
     already covers that path.
5. **The diff review**, as in 08m "Next" item 3.

## Done this session
- Layer 7 rounds 1, 2a and 2b (see the ledger checkpoint).
- Register: RC-569..572 from prod's R3 plan relay (`9cdaddb01`), acked by prod.

## Binding carried forward
- Everything in 08m "Binding carried forward".
- **Open with prod:**
  - RC-572 is to be marked fixed when prod sends the R3 LIVE notice. That notice also brings invariant 321 and a
    Go-twin question.
  - RC-484 P9 still awaits prod's facts.
- **Implementer discipline:**
  - Mutants only in scratch copies. Round 2a broke this once; the file was verified byte-identical.
  - A context-spent implementer is replaced by a fresh one, briefed from the saved briefs and records.
- **U3 DONE must state:** the web suite went from 237/237 green (HEAD) to 32 known-red tag-stale tests (operator
  gap); the 32 are listed in `web_known_red_tag_v110.txt` and go to U14.
