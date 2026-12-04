# Lab handover 2026-12-04 (d) → next lab session

Supersedes `handover_20261204c_lab_next.md`. Runtime is unchanged since (b) and (c): binary `20682f60`, sidecar
code at `a481822de`, manifest md5 `3fd4c018`, web `dist-6e07737a9`. The working rules in (c) still apply.

## Done since (c)
- **RC-417 control: settled, pre-existing** (commits `b8b6c56b4`, `8006904f0`, `32f6df975`; Latin is OCR'd correctly
  and lost by the `table caption` label, Thai is garbled; the live tree was checked afterwards: `vendor_tool verify`
  true, no new `.pyc`, no byte drift in the ingestor log; record `p_parsers_20261202/rc408_lab/rc417_control/README.md`).
  - Comparison: the offline vendored `naive.chunk` on `dc630a3e3^`, `fe590f30e` and the live tree gives the deployed
    chunk byte for byte. RC-344/RC-408 stay closed.
  - Cause: fork `sideways_line_structure` (`rag/utils/page_orientation.py`) calls an upright single narrow column
    sideways (row_var 2872 < col_var 4133). `upright_sideways_raster` turns the page 90°, the page is OCR'd, and the
    text is lost silently. Bypassing only that decision restores all three paragraphs.
  - Register: RC-417 moved UNSETTLED → **A (provisional)**. A low prevalence count from prod would move it to C.
    RC-419 is new (C): a paragraph-final `.`/`。` becomes its own box (`sunrise .`, `。` lost).
- **Prod relay:** RC-417 and RC-419 were sent to "Ragflow Prod fixes" (SendMessage). It asks for a read-only probe:
  the detector on the fixture, prod's parse of the fixture, and a count of the INFO line
  `upright_sideways_raster: … → rotate` in the logs. Answered (see Next, item 1).
- **RC-408 sidecar side, offline differential only** (not runtime):
  - With the bypass, live joins the 3 Han and 3 Thai wraps with `""`, and base puts `" "` there.
  - The fourth Han wrap is `\n` on both trees, because of RC-419.

- **RC-410 is LIVE in prod** (`ragflow_test`, 14:12Z, ragflow_p1 `d7080024a`; register `12c55ff78`). U6, the
  stored-point rebuild, is still open on prod. Prod's fix order after U6: RC-417 (pin on `rc408_wraps.pdf`), then
  RC-420/421, then RC-419. The lab's RC-410 re-vendor (class A) now copies live prod code.

## Next (lab)
0. **RC-408 fork-side runtime check (closes it).**
   - Build a second fixture with a column wide enough that `sideways_line_structure` returns False. Check that
     offline first with `rc417_control/control.py`, which prints `SIDEWAYS`.
   - Run it through `rc408_lab/runtime_check.py` on a fork-profile dataset.
   - Avoid paragraph-final punctuation at a wrap (RC-419), or judge only the wraps it leaves alone.
   - Record the result in `rc408_lab/README.md` "Runtime check".
1. **Prod's answer: DONE** (register `24dcc9b53`; prod record ragflow_p1 `9a0fb6cc1`).
   - RC-417 is confirmed in prod and stays **A**: the detector fires on 5.2% of vision page points, all text-layer
     fires sampled were false positives, and the vision frame is lost for every parser.
   - RC-419 has its prod details.
   - New: RC-420 (a Thai text-layer paragraph is lost) and RC-421 (Latin word spaces are lost). Both are C, seen on
     the prod control path only; the lab keeps both through RC-128.
   - RC numbers were sent to prod. Prod owns the fix order. Wait for prod's RC-417 fix, then re-vendor.
   - RC-417's fix is fork code: prod fixes it, and the lab re-vendors. It can share one re-vendor pass with RC-410
     and RC-389.
   - Vision side of the same decision: with `measure_frames`, the page gets no vision frame (sol r1 F1; path in the
     entry). Lab reach from a canonical mode is not traced. Trace it when RC-417 is fixed.
2. **Review record:** sol r1 found F1-F4 (fixed in `32f6df975`; findings were in the session scratchpad and are
   summarised in that commit message).
   - F5 (a pre-existing wording) was fixed too.
   - F6 is open: a full recount of the register found 434 records against the tally's 400. The B notes leave RC-383
     and RC-411 uncounted, and the counting scope predates this work. It needs a housekeeping pass, not a fix loop.
3. **The remaining items of (c), unchanged:**
   - RC-410 lab re-vendor (A).
   - The RC-411 enumeration with RC-418.
   - The oracle user.
   - The RC-389 re-vendor.
   - T3.
   - Phase 8 (cost estimate first).
   - The later list.

## Notes
- The offline parse harness is `rc417_control/control.py`. Run it in a one-off `ragflow-go-lab-app:local`
  container:
  - `--volumes-from ragflow-go-app-ingestor-1 --network none --user 0:1000 --entrypoint /lab-python/bin/python`,
    with `-B`.
  - For an old tree, add `TREE=/tree` and a `git archive` of `vision_sidecar` mounted read-only at `/tree`.
  - Do not pass `tenant_id`: it triggers a MySQL lookup.
  - The scratch trees in the session scratchpad are disposable.
- The notes in (c) about `/retrieval` for fork chunks, the root `sh -c` for reportlab, the old `bin-p-parsers-t2*`
  dirs and the host `__pycache__` dirs still apply.
