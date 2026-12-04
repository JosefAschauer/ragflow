# Lab handover 2026-12-04 (e) → next lab session

Supersedes `handover_20261204d_lab_next.md`. The runtime is unchanged: binary `20682f60`, sidecar code at
`a481822de`, manifest md5 `3fd4c018`, web `dist-6e07737a9`. The working rules and notes in (c) and (d) still apply.

## Done since (d)
- **RC-408 runtime check: CLOSED** (commits `a18eba564`, `98cef2bee`; record `p_parsers_20261202/rc408_lab/runtime2/`,
  README "Runtime check" → "Fork side, fixture 2"; register RC-408 entry, header line, RC-417 note and RC-418 updated).
  - Fixture 2 is a 475 pt column with no paragraph-final punctuation. Its wraps come from pdfplumber (`wraps.json`).
    The RC-417 detector leaves it upright: row_var 22072 > col_var 3286.
  - Offline: the live tree gives 10/10 wraps by invariant 297. The `dc630a3e3^` control puts `" "` at the 6 Han and
    Thai wraps, so the check is not vacuous.
  - Runtime: the fork profile gives 17/17 PASS. The chunk is byte-equal to the offline live parse, and the Thai
    paragraph is verbatim. The upstream kind (Go) gives 16/16.
  - Scope: on this fixture the fork wraps are joined by `_naive_vertical_merge` only (writer 3). The `_chars_text`
    line join (writer 2) is covered by its pins only.
  - RC-418 was seen again: Go keeps 0 of 70 Thai marks, the fork keeps 70 of 70.
  - Sol regular review: SHIP WITH FIXES. F1 (the wrap check now requires exactly one match), F2 (the control stdouts
    are committed) and F3 (the fork tally is 17) are fixed in `98cef2bee`.
  - The live tree was checked afterwards: `vendor_tool verify` true, no new `.pyc`, 0 hits for
    `byte drift|traceback|panic` in the ingestor log from 14:20:15Z.
  - The sidecar's `upright_sideways_raster` INFO line does not reach the ingestor docker log. It cannot be used as
    runtime evidence; use a byte-equal comparison with an offline parse instead.

## Next (lab)
1. Wait for prod's RC-417 fix (prod owns the order: U6, RC-417, RC-420/421, RC-419). Then do one re-vendor pass with
   RC-410 (A) and RC-389. When RC-417 is fixed, trace the vision-frame reach (see the RC-417 entry).
2. The RC-411 enumeration with RC-418 (Go text layer: line breaks inside one detect box, Thai marks dropped).
   Discriminator for RC-418: the mark count of `GetPageChars` against `GetDedupePageChars`. `runtime2/rc408_wraps2.pdf`
   is a ready fixture (70 marks).
3. Register housekeeping (sol F6 from (d)): the full recount gives 434 records against the tally's 400. Not a fix loop.
4. The remaining items of (c), unchanged: the oracle user, T3, Phase 8 (cost estimate first), the later list.

## Notes
- Scratch trees in the session scratchpad (`tree_base`, `ctl/`) are disposable.
- `runtime_check.py` reads `wraps.json` beside any fixture. Fixture 1 (`runtime/`) still uses the built-in table.
