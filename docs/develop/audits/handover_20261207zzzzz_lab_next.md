# Lab handover 2026-12-07zzzzz → next lab session

This file supersedes `handover_20261207zzzz_lab_next.md`. The following stay binding in full:
- 07w's binding line and the process notes of 07w, 07x, 07y, 07z, 07zz, 07zzz and 07zzzz;
- 07w "Next" item 4 (D5 `REPORT.md`) and every D5 list that 07w, 07y, 07z, 07zz, 07zzz and 07zzzz added to it.

This file replaces 07zzzz "Done" and "Next". **R-del is closed: 115/115 keys classed, no new `yes`.**

## Done this session (WP17 step 1; `audits/upstream_delta_v110_20261207/`)

The DESIGN entry is "The 37 in-place keys, classed (07zzzz)". It sits under "07w item 3", after the "Open, binding on
D5" list.

- **All 37 open in-place keys are classed, and `d3_rdel_check.py` exits 0** (115 keys, 115 classed).
  - Two classes are new:
    - `in-place-edit`: rewritten in place, and the job stays in CE.
    - `r1-yes`: `5e5589ddb` U4, the model_type bit collision.
  - The three keys already `yes` kept their basis:
    - `0976cf30e` U5 is `rdel-yes`;
    - `530fbd88c` U3 is `r3-yes`;
    - `5e5589ddb` U4 is `r1-yes`.
- **Counts are unchanged at 26 `yes`**: P-DEPLOY 6, P-PARSERS 8, P-RFCHAT 16, P-SYNC 2, P-XLANG 2. All five packages
  are still **WAIT/ADOPT**. `merged.tsv` and `d3_sites.tsv` are unchanged.
- **Pairings.** `d3_rdel_inplace_pairs.tsv` holds 290 hunks for the five large shas: `085dc5e88`, `60d466f44`,
  `d913e2dab`, `2c15dfcda` and `c556a5909`.
  - It has a permission column and a stub-body column, and it takes the place of extending
    `d3_rdel_permlines.tsv`.
  - The lead verified every permission row, every "none" row and every nil or refusing stub. DESIGN lists which rows
    are explorer-only.
  - All 270 cited `file:line` exist at the tag. One explorer path, stale after a rename, was fixed by the lead.
- **The `0976cf30e` must-keep is complete.** Only DeleteDocumentGraph loses its dataset check (`datasetOwner`, 18 →
  17 call sites). Its other new hooks are filters that allow everything in CE.
- **Checks.** Gate steps 1-7 all exit 0. Three mutation controls each exit 1:
  - drop the `60d466f44` U3 line;
  - `r1-yes` → `relocation`;
  - `0976cf30e` U5 `rdel-yes` → `new-hook`.
- **Commits:** `f5f04e231`, plus the close-review commit that carries this file.

## Next (lab)

1. **Tree-level difference for the commits outside the key set** (07zzzz Next 2, unchanged).
   - Find what is present at `db1cd5929` and HEAD but absent from the tag's non-test, non-stub tree: routes,
     top-level functions, and case-label and list literals per file.
   - Attribute each hit with `git log -S`, then apply the three-item test.
   - **Four positive controls:** `dps`, the Timeline kind, `StartHeartbeat`, and the new one, `6a449a876`'s
     canvas-scoped dataset list (`ListDatasets` `canvasID` and the `CheckDependency` entry branch).
     - The lab web still sends `canvas_id` (`web/src/hooks/use-knowledge-request.ts:1008`,
       `web/src/services/knowledge-service.ts:356`).
     - Apply the three-item test to `6a449a876` (all four rows are `no` now).
   - Do not use a per-sha `v100_present` count.
2. **07w item 4, D5 `REPORT.md`.** The 07zzzz D5 list stays, plus the 07zzzz DESIGN additions:
   - **`60d466f44` U5: `CheckDocumentAccess` goes from OR to AND.** A document's creator without dataset access loses
     the document.
     - The permission resources drop `status = valid`.
     - The search list drops the `owner_id` alias.
   - **`60d466f44` U2: the connector list narrows** from tenant-wide to per-user (`access_user_id`).
   - **`60d466f44` U3: the resource owner moves from tenant to user.**
   - **`2205244c4` U4: UpdateMemory** needs CheckFeature memory write plus Manage or Owner.
   - **`085dc5e88`: error bodies carry wrapped internal causes.** This reverses v1.0.0's no-leak sentinels.
   - **Ruling by precedent for Neon to confirm:** access-semantics changes go to D5, not R-del `yes`. The OR→AND
     change has no replacement for the creator-without-dataset path.

   Then one Neon round, then WP17 step 2 (astra on the merge plan).

## Process notes

- **Advisor: 2 calls** (start, close).
  - Start:
    - read all of `rdel_classes.tsv` first;
    - the three already-`yes` keys need their own basis (r1 needed a new class);
    - triage by code;
    - explorers give pairings, not verdicts;
    - watch DAO scope predicates and stub bodies.
  - Close:
    - the commit claimed more lead verification than was done;
    - read the model_factory owner path (cleared);
    - fix the OR→AND wording;
    - pair `0976cf30e`'s other lines;
    - add `6a449a876` as a positive control.
- **Explorers: three, run in parallel** (explorer agent).
  - None of their pairings changed a class.
  - One cited path was stale: a pre-rename path, caught by the mechanical existence check. Keep that check for any
    explorer pairing file.
- **RTK:** `/usr/bin/git`, `/usr/bin/grep` and Python for evidence. This is still not written to
  `feedback_shell_wait_traps.md`.
- `AGENTS.md` in the working tree is not ours, so stage named paths only.
- **Register sweep.** This is audit work only.
  - All the findings are upstream changes at the tag, and lab HEAD keeps the v1.0.0 behaviour, so nothing goes to the
    register.
  - No prod relay arrived.
