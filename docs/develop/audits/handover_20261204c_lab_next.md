# Lab handover 2026-12-04 (c) → next lab session

Supersedes `handover_20261204b_lab_next.md`.

## Runtime (unchanged since (b))
- **Binary:** api, ingestor and admin run Go `20682f601fa5d373` (RC-408). Rollback:
  `/home/jo/rf/ragflow-go-lab/backups/ragflow_server.pre-rc408-20261204T105507Z` (`2da35f01`, T2).
- **Sidecar:** main `spike/go-qdrant-rc1`, live-mounted, code at merge `a481822de` (later commits are docs only).
  `manifest.json` md5 `3fd4c018`.
- **Web:** `dist-6e07737a9`. **Chat stub:** T2's U6 matcher.
- **Working rules (operator, 2026-12-04, both sessions):**
  - Sequence planned lab steps with the advisor and carry them out, merge and redeploy included.
  - Production changes, pushes, paid runs and backfills still need the operator's OK.
  - At a natural break, write and commit the handover, then call `mcp__auto-handoff__handoff`.

## Done since (b)
- **RC-408 post-merge module loop: complete.** 47 modules, 46 OK; `test_q1e_window` is the known host-docker
  exception. Table in `p_parsers_20261202/rc408_lab/README.md`.
- **RC-408 runtime check:** recorded in the same README under "Runtime check", script `rc408_lab/runtime_check.py`,
  evidence in `rc408_lab/runtime/`.
  - Go writer (upstream kind): PASS on all 13 wraps.
  - Fork side: NOT verified. See RC-417 below.
- **RC-410/414/415 lab reach re-check** (register `82895c9f9`):
  - RC-410 moved C → A: vision page points reach the lab through the fork index path. The call path is in the
    entry.
  - RC-414: C. It shows only once RC-410's D1 lands.
  - RC-415: D, with a reopen trigger.
  - New RC-416 (C, provisional): the Go chunk edit neither resyncs vision points nor refuses vision documents,
    contrary to the ledger's "refused by name".
  - Prod was told (SendMessage).
  - Prod's RC-410 U1-U5 (ragflow_p1 `5166002f3`, invariant 298, not live) is recorded in the entry with its
    open-choice list.
- **New:** RC-417 (UNSETTLED) and RC-418 (C, provisional), commit `4f21cd6aa`. Neither is relayed to prod yet.
  RC-418 is lab-only. Tell prod about RC-417 once it has a class.

## Next (lab)
0. **RC-417 control (first, blocks RC-344/RC-408 status).**
   - Symptom: a fork-profile DeepDOC parse of `rc408_lab/runtime/rc408_wraps.pdf` stored one chunk holding only part
     of the Han paragraph (lines shuffled, last glyphs missing, no Latin or Thai). The positions read like a 90° turn.
   - Run the vendored parse of the fixture offline with an existing harness (the T2 oracle, or what
     `test_pdf_text_layer` drives) on the live tree, against a worktree at `dc630a3e3^` (before RC-344) and one at
     `fe590f30e` (RC-344 only).
   - Old tree clean: a regression. RC-344/RC-408 reopen and the rollback question returns (advisor first).
   - Same output: pre-existing. Ask prod for a read-only probe of the fixture (fork vs lab-only), then class it.
   - Look first at the rotation branch (the lab vendors the pre-`43ec98994` rotated-table re-OCR, RC-389 W3). Dump
     the layout labels and whether the text came from OCR.
   - Do not swap the fixture before the cause is named.
1. **RC-410 lab fix (class A).** Re-vendor prod `5166002f3`'s `rag/svr/task_executor_refactor/chunk_service.py`,
   `rag/svr/task_executor.py`, `rag/utils/vision_rag.py`, `rag/utils/sections.py` and
   `test/unit_test/rag/svr/test_rc410_chunk_order.py`.
   - Check first whether those files are lab-changed (manifest, `vendor_tool.py`).
   - Manifest change, recreate api/ingestor/admin; check no ingestion task is running before touching
     `vision_sidecar/`.
   - It may share one re-vendor pass with RC-389 (item 4); land both before go-live ingest and Phase 8.
   - The gateway admits source ids by membership, so no Go change is expected.
2. **RC-411 enumeration (B, provisional).** It now folds in RC-418:
   - Thai marks lost on the Go text layer. Discriminator: the mark count of `GetPageChars` against
     `GetDedupePageChars` on the fixture.
   - The census of affected scripts.
3. **Oracle user:** delete `t1-oracle@lab.invalid` (needs the admin login; ask the operator once, or leave it).
4. **RC-389 re-vendor** from prod `43ec98994` (`deepdoc`, `rag/nlp`, `rag/app`) before Phase 8, then re-run the T1
   fixture.
5. **T3:** cloud egress for parse, Q4 and D8's cloud-key gap (compose diff: one astra pass).
6. **Phase 8:** show the operator the cost estimate before the paid re-describe run.
7. **Then:** RC-369 follow-up, the parser branches in census order, T-OCR (RC-383), RC-68, RC-409's lab reach
   check, RC-412 in the next `layout.go` merge unit, and RC-416 if the operator puts chunk editing in go-live scope.

## Notes
- Fork-profile chunks: read them back through `/retrieval`, because the Go chunk list refuses fork datasets (memory
  `reference_lab_dataset_kind_upstream.md`, updated).
- Lab image Python: run scripts as root through `sh -c 'python3 …'`; reportlab lives in root's site, and `-I` hides
  it.
- `build-u2adm/bin-p-parsers-t2-final` and `bin-p-parsers-t2` can be removed (keep `bin-p-parsers-rc408`).
- Two old host `__pycache__` directories (cpython-310) in `vision_sidecar/` and `vision_sidecar/harness/`: still
  undecided.
- This session used one Python replace on the register for two line-number corrections; the rule is Edit or Write.
