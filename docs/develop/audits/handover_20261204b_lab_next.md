# Lab handover 2026-12-04 (b) → next lab session

Supersedes `handover_20261204a_lab_next.md`.

## Runtime
- **Binary:** api, ingestor and admin run Go `20682f601fa5d373` (RC-408), deployed 10:55Z. Rollback:
  `/home/jo/rf/ragflow-go-lab/backups/ragflow_server.pre-rc408-20261204T105507Z` (`2da35f01`, T2).
- **Sidecar:** main `spike/go-qdrant-rc1` (merge `a481822de` and later docs), live-mounted. `manifest.json` md5
  `3fd4c018`.
- **Web:** `dist-6e07737a9` (rollback `dist-da41bb363`). **Chat stub:** T2's U6 matcher, unchanged.
- **Working rules (operator, 2026-12-04, both sessions):**
  - Sequence planned lab steps with the advisor and carry them out, merge and redeploy included. Production
    changes, pushes, paid runs and backfills still need the operator's OK (memory
    `feedback_ask_fable_before_operator.md`).
  - At a natural break, write and commit the handover, then call `mcp__auto-handoff__handoff` yourself (memory
    `feedback_remind_new_session.md`).

## Done since 2026-12-04 (a)
- **RC-408 lab port deployed and DONE:** `p_parsers_20261202/rc408_lab/README.md`.
- **Prod:** RC-344 and RC-408 have been live in `ragflow_test` since 10:50:17Z (relayed; prod audit `be561dac2`).
- **Register:**
  - New: RC-411 (B, provisional), RC-412 (C) and RC-413 (C).
  - RC-302 has a lab note.
  - Prod was told about the RC-408 correction and RC-411. It has not been told about RC-408 DONE, RC-412 or
    RC-413; these are lab-only, so a note is enough.

## Next (lab)
0. **Finish the RC-408 post-merge module table.** The full 47-module loop on main `a481822de` started 10:56Z and
   was 18/47 (all OK) at the commit. Its results land in
   `/tmp/claude-1000/s/652049359054/scratchpad/modloop/summary.txt` (a final `DONE` line marks the end; logs beside
   it). Add the rest to `p_parsers_20261202/rc408_lab/README.md` "Post-merge modules". `test_q1e_window` is the known
   docker exception. If the scratchpad was cleared, re-run the loop from `vision_sidecar/README.md`.
1. **RC-408 runtime check (open):** parse one small PDF with CJK, Thai and Latin wrapped lines on two throwaway
   datasets, one fork-profile (sidecar writers) and one with `?dataset_kind=upstream` (Go writer), then read back
   the chunk text. Use only stub or no-LLM parse settings. Record the result in `rc408_lab/README.md`.
2. **RC-411 enumeration (B, provisional):** how often an OCR detect box spans more than one line on lab PDFs, plus
   the writer list and the interplay with RC-343 `SameLineSpaces`/`Dehyphenate`. The result decides whether it stays
   B or moves to C.
2b. **RC-410 lab reach (re-check due):** prod's step 1 (ragflow_p1 `922deb1fb`) found that the `docs` completion
   order reaches vision page points (`_build_vision_units`, `vision_page_text`, `source_chunk_ids_kwd`): 26 of 39
   multi-source page points on prod are out of order. Establish by call path which code builds the lab's page points
   from the `docs` list. If the lab reaches it, the class moves from C to A or B. Prod's design is decided (ragflow_p1
   `01608c113`: D1 index write, D1b `vision_page_order`, D3 rebuild script, invariant 298); the lab fix mirrors it.
   The same check settles RC-414 (pages without ordinals keep emit order) and RC-415 (an empty SPLADE leaves a
   stale sparse vector; check the lab's Qdrant write path).
3. **Oracle user:** delete `t1-oracle@lab.invalid` (tenant `108f0799…`). This needs the admin login, which no
   record names. Ask the operator for it once, or leave the user in place.
4. **RC-389 re-vendor** from prod `43ec98994` before Phase 8, then re-run the T1 fixture. `pdf_parser.py` is
   lab-changed (RC-128/285/329/344/408). The fork's `e167b23bc` hunks are now byte-identical in the lab, and the
   fork's pytest `test_rc408_wrap_separator.py` arrives with the re-vendor.
5. **T3:** cloud egress for parse, Q4 (go-live chat endpoints) and D8's cloud-key gap. Its compose diff gets one
   astra pass.
6. **Phase 8:** show the operator the cost estimate before the paid re-describe run.
7. **Then:** the RC-369 follow-up, the parser branches in census order, T-OCR (RC-383), RC-68, RC-409's lab reach
   check, and RC-412 folded into the next `layout.go` merge unit.

## Notes
- The README module loop takes `/sidecar` from the main checkout. A worktree run must add
  `-v "$PWD/vision_sidecar:/sidecar:ro"` (stated in the README since RC-408).
- The worktree `/home/jo/rf/ragflow_go-p-parsers` sits on `p-parsers/rc408`, which is merged. Branch the next unit
  from main.
- `build-u2adm/bin-p-parsers-t2-final` and `bin-p-parsers-t2` can be removed. Keep `bin-p-parsers-rc408`, the
  deployed binary.
- Two old host `__pycache__` directories (cpython-310) sit in `vision_sidecar/` and `vision_sidecar/harness/`.
  Whether to remove them is still undecided.
