# Lab handover 2026-12-07x → next lab session

Supersedes `handover_20261207w_lab_next.md`. Its binding line, its "Next" items 2-4 and its process notes stay binding
in full; this file replaces only "Done" and item 1.

## Done this session (WP17 step 1, D3 part 2 item 1; `audits/upstream_delta_v110_20261207/`)

- **Sweep of the `no` rows** (`915ab3480`).
  - `d3_labconflict.py` now keys on every row of `commits_U*.tsv`, that is every lab-modified unit file of every
    commit (735 file lines). It merges with `--diff3`.
  - The new `d3_labblocks.tsv` has one line per lab block, with `removed` (the base lines the commit drops) and
    `drift` (the block also conflicts against v1.0.0).
  - 98 `no` rows have lab blocks: 65 new, recorded in `d3_sweep.tsv` with class and evidence; 31 with a
    `d3_manual.jsonl` line; 2 caused flips.
  - `d3_sweep_check.py` enforces that coverage and exits 0.
  - The sweep found no new `yes`. Two no-package rows are named for D5: `9e73e0ce7` (R3-shaped, async chunk
    add/edit) and `ceefd3391` (R2-shaped, L7 split).
- **Route-around** (this commit). The explorer's enumeration is in `d3_routearound.md`; the adjudication is in
  DESIGN "Route-around result".
  - Two new `yes` rows, both R3 route-arounds of the L24 run lease, with cause `rule`:
    - `17046f665` U5: startup `recoverStoppingTasks` and `FinalizeStoppingTask`;
    - `6810f0447` U5: `stopDatasetIngestionTasks` force-stops tasks on dataset delete.
  - L30 is covered by the callee guard (`guardFork` in nlp `Search`). The L6, L44 and L48 hits sit on rows that
    are already `yes`.
- **Gates.**
  - `merge.py` exits 0: 738/738, 145 overrides.
  - `rescore_diff.py … d3_causes.tsv` exits 0 with 13 flips, all caused.
  - `d3_sweep_check.py` exits 0 (97 `no` rows with lab blocks: 64 sweep, 31 manual, 2 caused).
- **Counts.** 35 `yes` rows: P-DEPLOY 16, P-PARSERS 5→7, P-RFCHAT 15→16, P-SYNC 4, P-XLANG 2. All five packages are
  still **WAIT/ADOPT**.
- **D5 additions (beyond 07w item 4).**
  - The `6810f0447` lock-order note: a document FOR UPDATE inside the delete transaction, beside the lab's RC-172
    folder locks (L83).
  - The two no-package R2/R3-shaped rows.
  - The route-around result.

## Next (lab)

0. **Item 1's remainder, before item 2.** DESIGN lists it as open in "Route-around result" and "Limit of `removed`".
   - **Route-around for the uncovered guard families** (an explorer with the same brief shape as
     `d3_routearound.md`):
     - engine chunk mutations (L4, L15, L23 purge side); start with `807b1c7c0`'s `removeDroppedChunks` →
       `DeleteChunks` in the ingestion finalizer, and whether it runs for fork-profile documents;
     - L87, `dataset_ids` savers that skip `RefuseMixed`;
     - L31, parser-config writers.

     Rule: a new writer of a primitive that a lab invariant guards counts as a route-around, as with `17046f665`.
   - **L48 attribution.** `rtk proxy git log -L` on `file_folder.go:813` and `document_upload.go:327`, and verify
     `sync_document.go:341` and `dao/file.go:648` and `:706` at the tag. An introducing commit whose row is `no` is a
     candidate.
   - **The 23 adjacency rows of `d3_sweep.tsv`.** Recheck that each is a pure insertion with unstripped lines in
     order, because a wrap or reorder shows `removed` 0. Read any row that fails.

Items 2, 3 and 4 of `handover_20261207w_lab_next.md`, unchanged: the `yes`-row verification and R-del, the causes of
the 185 non-`replaces` changes, then D5 `REPORT.md` → one Neon round → WP17 step 2 (astra on the merge plan).

- **Count change for item 2.** It now verifies 35 `yes` rows, including the two route-around rows (read
  `d3_routearound.md` family 3 for their evidence).

## Process notes

- **Advisor: 2 calls.** The second call, at the close, found the open item-1 remainder (Next 0). It also asked
  for three evidence reads, now cited in DESIGN: `6810f0447` `crud.go:1060`/`:501`; the `17046f665` reroute out of
  `TransitionTaskToRunning`; the L48 attribution, still unsettled. And it asked that `d3_sweep_check.py` require
  `replaces_lab_approach` on a manual line (done; 97 rows, 64 sweep). The first call made four points:
  - list the `-` rows: all 13 are covered, by `yes`, R-del or manual rows, or `33e29d800` whose file the lab
    deleted;
  - no-package rows cannot take an override;
  - drift/adjacency triage with the known R3 rows as control: `d6fd68a88` landed in drift, which is why every
    `removed > 0` block was read;
  - route-around from the invariant list.

  No Neon run.
- **Explorer (route-around)**: one run, about 324k tokens, good quality. It reported HEAD-divergent sites separately
  from upstream additions, as asked.
- 07w's notes stand: check `git diff --quiet HEAD -- out_*.jsonl` before merging; the RTK `git log` trap (still
  unwritten to memory); `AGENTS.md` in the working tree is not ours.
- Register sweep: no fork-side defect found (audit work only).
