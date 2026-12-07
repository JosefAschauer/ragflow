# Lab handover 2026-12-07zzzzzz → next lab session

This file supersedes `handover_20261207zzzzz_lab_next.md`. The following stay binding in full:
- 07w's binding line and the process notes of 07w, 07x, 07y, 07z, 07zz, 07zzz, 07zzzz and 07zzzzz;
- 07w "Next" item 4 (D5 `REPORT.md`) and every D5 list that 07w, 07y, 07z, 07zz, 07zzz, 07zzzz and 07zzzzz added to
  it.

This file replaces 07zzzzz "Done" and "Next". **The tree-level difference is closed, amended after the close review.**
There is no new `yes`: the counts stay at 26, and all five packages are still WAIT/ADOPT. One D5 must-decide is new:
`6a449a876`, class `guard-weakened`.

## Done this session (WP17 step 1; `audits/upstream_delta_v110_20261207/`)

The DESIGN entry is "Tree-level difference, outside the key set (07zzzzz, amended after the close review)". It sits
under "07w item 3", after "Found for Next 2".

- **Scripts:**
  - `d3_treediff.py` writes `d3_treediff.tsv`. It takes about 2.5 minutes and runs from the repository root.
  - `d3_treediff_check.py` gates it with `d3_treediff_classes.tsv`. It takes about 5 seconds.
  - Checker rules:
    - an `rdel-keyed` hit in a package file needs a key row or a listed sibling;
    - the caller rule for package-free `func`/`decl` hits;
    - the extension-mapping check.
- **The check exits 0:** 1,058 hits; 61/61 outside-set removers classed. Per hit:
  - 480 `rdel-keyed`;
  - 299 `carrier-no-package` (7 of them caller-ruled);
  - 166 `relocation`;
  - 37 `replacement`;
  - 74 `in-place-edit`;
  - 2 `no-ce-capability`.
- **Controls:**
  - 4 positive controls surface;
  - the negative control does not surface;
  - 7 mutation controls each exit 1, and the unmutated run exits 0;
  - `d3_rdel_check.py` still exits 0 (115/115).
- **Corrections:**
  - The canvas-scoped dataset list is removed by **`2caf41445`**, not `6a449a876`. It is `relocation`: the
    intersection stays, Use becomes Read, and the canvas Run check is dropped.
  - `c7cd6a090` is a relocation to the table-driven `migrateColumnWidths`, not AutoMigrate.
- **Commits:** `965a9ca19` (first close) and the amendment commit that carries this file's final text.

## Next (lab)

1. **07w item 4, D5 `REPORT.md`.** Every earlier D5 list applies, plus the 07zzzzz DESIGN "D5 additions":
   - `2caf41445`: the canvas list and the web `canvas_id`; merge it with `60d466f44`;
   - **`6a449a876` `guard-weakened`:** the `UpdateDataset` permission row locks are dropped. The dataset-row lock
     stays, and the lab's `fork_routes.go:582` depends only on that lock. Keep-or-accept is the operator's call, and
     it is a question for step 2's astra pass;
   - `b1366ee70`: `total_datasets`;
   - `a44bf489e`: `:group_name` → `:group_id`;
   - `3b0e4d04e`: API keys from owner to member; file listing takes an `accessUserID`;
   - `9fb2f318d`: the sidecar `paddleocr_algorithm` (reach not traced);
   - `5e69d088d`: the `nlp` title boosts go from 10/5 to 2/2;
   - the scan's limits.

   Then one Neon round, which confirms the precedent rulings (`2caf41445`, `6a449a876`). Then WP17 step 2 (astra on
   the merge plan).

## Process notes

- **Advisor: 3 calls** (start; close; the `6a449a876` ruling, given in the close call).
  - Start:
    - settle control 4's attribution first (it was wrong);
    - walk each control through each surface (the Timeline control forced the `decl` surface);
    - follow renames;
    - make the gate exit 1 on unclassed hits;
    - add a negative control and mutation controls.
  - Close:
    - extension literals need a mechanical check;
    - `carrier-no-package` needs a caller check (this found `6a449a876`);
    - the `2caf41445` wording;
    - the sha-only R-del join;
    - two lead rows claimed more than was read (`c7cd6a090` was wrong).
  - Ruling: a weakened lock is not `0976cf30e`'s shape when no check stops running. It goes to D5 under its own
    class, after reading the stub hunks and the lab dependence.
- **Explorer: one.** It gave pairings, not verdicts, and its pairings changed no class. The mechanical `path:line`
  existence check found 0 stale cites.
- **The extractor is regex/tokenizer Python, not go/parser.** One artifact (`value.bool`) was found by the explorer
  and fixed. Any later rerun must keep the start-of-line test for declaration keywords.
- **RTK:** `/usr/bin/git` and `/usr/bin/grep` for evidence. `AGENTS.md` in the working tree is not ours, so stage
  named paths only.
- **Register sweep.** This is audit work only. All the findings are upstream changes at the tag, and lab HEAD keeps
  the v1.0.0 behaviour, so nothing goes to the register. No prod relay arrived.
