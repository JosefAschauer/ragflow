# Lab handover 2026-12-07w → next lab session

Supersedes `handover_20261207v_lab_next.md`. Binding in full: 07v's binding line (07u's binding list and everything
it carries: 07t binding list; 07s "Waiting on the operator" and "Next" item 1; 07n "Open risks carried"; facts of 07s
back to 07i; binding facts of 07h back to 06m as listed in 07s; 07t "Next" items 4-6: Neon round on the report, then
WP17 step 2 astra; prod pendings RC-535, RC-534 rename half, RC-543, RC-545; the RC-410 A → DONE register item), and
07v "Process notes".

## Done this session (WP17 step 1, D3 part 2 item 1; `audits/upstream_delta_v110_20261207/`)

- **All 40 `replaces` flips adjudicated** (`a1b8db52b`, `6c75f0dd8`). `merge.py` exits 0 (738/738, 143 overrides,
  0 errors). `rescore_diff.py … d3_causes.tsv` exits 0 with 11 flips, each with a cause. All five packages are still
  **WAIT/ADOPT**; the yes counts fell: P-DEPLOY 29→16, P-PARSERS 13→5, P-RFCHAT 20→15, P-SYNC 5→4, P-XLANG 5→2.
  33 rows are `yes` in all.
  - 28 explorer `yes` → `no`. Every lab site they cite is v1.0.0 code the lab carries unchanged (`d3_sites.tsv`
    blame), or the commit restructures post-v1.0.0 upstream code (the startup family on `92e93c40d`'s pre-image).
  - `efa2e4c31` U5 and `a4b05638c` U5 back to `yes` (R3: lab `mergeDocMetadata`; the lab parent-folder lock inside
    the `CreateFolder` transaction). `d6fd68a88` U4 `yes` confirmed (R3: kingpin replaces the `flag.FlagSet` holding
    the lab's eight flags).
  - **New `yes`: `4572889e8` U5** (R3). Dataset versioning rewrites `SetDocumentMetadata`,
    `DeleteDocumentMetadata`, `DeleteDocumentAllMetadata`, `patchDocumentMetadata` and
    `BatchUpdateDocumentMetadatas`, which carry the lab's metadata lock and lease (rebase invariant L6), and routes
    `patchDocumentMetadata` around them. Found while checking `3d9a070f8`; neither blame nor hunk headers showed it.
- **New tools (all re-runnable, run from the repository root with the audit dir as the argument):**
  - `d3_sites.py` → `d3_sites.tsv`: blame per cited site, plus file lines. Keys are the flips, the yes rows and the
    manual keys that set `replaces`.
  - `d3_labconflict.py` → `d3_labconflict.tsv`: per-commit conflict blocks whose ours side holds lab-written lines.
  - `d3_causes.tsv`: `rescore_diff.py` takes it as its 4th argument. It exits 1 on a flip without a cause, on a cause
    that names no listed change, or on a cause outside {lab, upstream, noise, rule, unit}.
- **DESIGN.md "D3 lead adjudication"** gains:
  - the lab-written reading, scoped to R2, R3 and R1 pins;
  - the **R-del test** for v1.0.0 capabilities that leave CE, which reproduces the 12-01 rows `8d301ed26` and
    `c451c648a`;
  - the cause list.

## Next (lab)

1. **Sweep the explorer `no` rows for missed R3** (`4572889e8` showed they exist). Widen the key set of
   `d3_labconflict.py` from the flip, yes and manual keys to every row with a lab-modified unit file (it is a
   one-line change: read keys from `commits_U*.tsv` rather than the `d3_sites.tsv` file lines). Then adjudicate each
   row with `lab_blocks` > 0: R3, or re-seat (pre-image drift and adjacency count as re-seat). Also look for commits
   that route around a lab-modified callee, which this control cannot see: for the lab's invariant-carrying functions
   (metadata lock and lease, the folder locks, the fork guards), `git log -S<callee> db1cd5929..43ee1ef65` on their
   callers. Today `d3_labconflict.tsv` has 96 file lines with lab blocks, over the current key set only.
2. **Items 2 and 3 of 07v together.**
   - Verify the 33 `yes` rows (`d3_sites.tsv` has the blame; INFERRED rows `18a0b0b4f` and `ef2e601d7`).
   - Apply the R-del test to `rdel_candidates.tsv` (68 rows, including the 12-01 overrides). Five keys carry "R-del
     pending" in `d3_manual.jsonl` and hold a provisional `no`: `8f44fe50c` U1, `fc356f03d` U1 and U5, `18a0b0b4f`
     U4 (U5 follows the U4 row).
   - The 20 rows whose overlap changed in `936f03fd6`.
   - Item 2's `085dc5e88` R-del re-check is settled: `no`. The redaction pins are v1.0.0 upstream tests (22a058f56).
     The behaviour change (raw error text to clients) goes into D5.
3. **Item 4 of 07v**, with one addition: the 185 non-`replaces` changes in `rescore_diff.tsv` (112 `lab_conflict`,
   73 `kind`) still lack causes, and DESIGN says each gets one. Extend the `d3_causes.tsv` check to them, or record
   them by rule (for example, every `textual`↔`none` change from the 12-01 U1 explorers is `noise`).
4. **D5 `REPORT.md`** as 07v item 5. Also name:
   - the `085dc5e88` behaviour change;
   - the `4572889e8` L6 write path;
   - the startup family's re-seat count from `d3_labconflict.tsv`.

   Then one Neon round, then WP17 step 2 (astra on the merge plan).

## Process notes

- Advisor: 2 calls. Start: the reading, ordering and causes design. Mid-way: it caught the R1-for-deletes overreach,
  the missing multi-file control, and the wrong `3d9a070f8` evidence, which led to `4572889e8`. Neon: 0.
- **Before each `merge.py` run, assert `git diff --quiet HEAD -- out_*.jsonl`** (07v), then run `d3_overrides.py`,
  `merge.py`, and `rescore_diff.py` with the causes file.
- RTK trap from 07u (summarized `git log` counts) is still not written to `feedback_shell_wait_traps.md`; announce to
  prod when written.
- `AGENTS.md` modified in the working tree is not ours; commits stage named paths only.
- Register sweep: no fork-side defect found (audit work only).
