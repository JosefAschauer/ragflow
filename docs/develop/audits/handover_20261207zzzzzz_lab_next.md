# Lab handover 2026-12-07zzzzzz → next lab session

This file supersedes `handover_20261207zzzzz_lab_next.md`. The following stay binding in full:
- 07w's binding line and the process notes of 07w, 07x, 07y, 07z, 07zz, 07zzz, 07zzzz and 07zzzzz;
- 07w "Next" item 4 (D5 `REPORT.md`) and every D5 list that 07w, 07y, 07z, 07zz, 07zzz, 07zzzz and 07zzzzz added to
  it.

This file replaces 07zzzzz "Done" and "Next". **The tree-level difference is closed: no new `yes`; the counts stay
at 26 `yes`, and all five packages are still WAIT/ADOPT.**

## Done this session (WP17 step 1; `audits/upstream_delta_v110_20261207/`)

The DESIGN entry is "Tree-level difference, outside the key set (07zzzzz)". It sits under "07w item 3", after
"Found for Next 2".

- **New scripts:**
  - `d3_treediff.py` writes `d3_treediff.tsv`. It takes about 2.5 minutes and must run from the repository root.
  - `d3_treediff_check.py` gates it with `d3_treediff_classes.tsv`.
- **The check exits 0:** 1,058 hits; 59/59 outside-set, in-package removers classed. Per hit:
  - 480 `rdel-keyed`;
  - 299 `carrier-no-package`;
  - 165 `relocation`;
  - 38 `replacement`;
  - 74 `in-place-edit`;
  - 2 `no-ce-capability`.
- **Controls:**
  - All four positive controls surface: `dps`, `TaskTypeTimeline`, `StartHeartbeat` and `canvas_id`.
  - The negative control `SetInferenceLimit` does not surface.
  - Four mutation controls each exit 1.
  - `d3_rdel_check.py` still exits 0 (115/115).
- **Correction:** the canvas-scoped dataset list is removed by **`2caf41445`**, not `6a449a876`. It is
  `relocation`, the twin of `60d466f44` U4, and it goes to D5.
- **Method:** the lead read 20 removers. One explorer paired the other 39 (100 rows).
  - All 91 cited `path:line` exist at the tag.
  - Explorer-only: the `none` rows' "job stays in CE" reading. Each is a heuristic inside a CE parser or connector.
  - Explorer-inferred: one pairing (`87b3a882d`, `docx_ir.go:48`).

## Next (lab)

1. **07w item 4, D5 `REPORT.md`.** Every earlier D5 list applies (07zzzzz Next 2 included), plus the 07zzzzz DESIGN
   additions:
   - **`2caf41445`: the canvas-scoped dataset list is removed.**
     - The lab web sends `canvas_id`.
     - Lab HEAD has no `access_user_id` on `ListDatasets`.
     - The merge has to take upstream's web path and `60d466f44` together.
   - **`b1366ee70`:** the dataset list body key `total_datasets` changes.
   - **`a44bf489e`:** model-group routes go from `:group_name` to `:group_id`.
   - **`3b0e4d04e`:** API-key management widens from owner to member.
   - **The scan's limits:** non-Go files, and literals outside case labels and lists.

   Then one Neon round, then WP17 step 2 (astra on the merge plan).

## Process notes

- **Advisor: 2 calls** (start, close).
  - Start:
    - settle control 4's attribution first (it was wrong);
    - walk each control through each surface (the Timeline control forced the `decl` surface);
    - follow renames;
    - make the gate exit 1 on unclassed hits;
    - add a negative control and mutation controls.
- **Explorer: one.** It gave pairings, not verdicts, and its pairings changed no class. The mechanical `path:line`
  existence check found 0 stale cites.
- **The extractor is regex/tokenizer Python, not go/parser.** One artifact (`value.bool`) was found by the explorer
  and fixed. Any later rerun must keep the start-of-line test for declaration keywords.
- **RTK:** `/usr/bin/git` and `/usr/bin/grep` for evidence. `AGENTS.md` in the working tree is not ours, so stage
  named paths only.
- **Register sweep.** This is audit work only. All the findings are upstream changes at the tag, and lab HEAD keeps
  the v1.0.0 behaviour, so nothing goes to the register. No prod relay arrived.
