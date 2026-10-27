# Review ft2 diff, round 1 (2026-10-27)

Reviewer: codex gpt-6.1-sol (profile: default), findings verified and extended in-model.
Scope: `git -C /home/jo/rf/ragflow_go-ft2 diff` (4 files) against main 8300b1e8f. Codex raw output:
/tmp/claude-1000/-home-jo-rf-ragflow-go/e02138fc-a418-4ffa-8d1c-316e6651f82c/scratchpad/codex-ft2-r1.out

## Impact checked
- index() (canonical_index.py): CodeGraph (main checkout; worktree has no index) run_index_mode -> index. Codex.
- _build_toc: vendored task_handler.py byte-identical to fork 9b5b74784 (diff). Sorts into a new list, deep-copies toc_source_row(docs) (:1340-1344).
- Post-snapshot writers of chunk dicts: _apply_document_availability (available_int), _create_mother_chunks (mom_id),
  qdrant_conn.insert (builds new points, no chunk write), vision stamp task_executor.py:1339 (top-level key). No nested in-place write.
- Readers of fork_toc_upserts.json (grep, literal): test_canonical_index_toc.py:669 (regen/compare), toc_test.go:847 (replay).
- Go Gateway.checkUpsert -> checkTOCPoint (toc.go:476-487) via CodeGraph (Codex). Go non-test code writes no source_region_provenance.

## Findings
| # | Sev | File:Line | Issue | Status |
|---|---|---|---|---|
| L1 | Low | canonical_index.py:744, :820; test_canonical_index_toc.py:371 | Stale fork cites next to the fixed one: "1002-1004", "1061-1066"; at 9b5b74784 they are 1007-1011 and 1070-1073. Pre-existing (r35 revendor). | VERIFIED |
| L2 | Low | test_canonical_index_toc.py:795-796 | New comment says the TOC "copies docs[-1]"; fork :1340 copies toc_source_row(docs) (last row with text vectors). Carried from old comment. | VERIFIED |
| L3 | Low | test_canonical_index_toc.py:379 | Comment claims the snapshot is "equal to the embedded chunks" but the unit cell pins only identity and length (unit embed stub writes nothing); content is covered by the lab cells (:626, wire bodies). | VERIFIED |

## Verified clean
Snapshot parity exact (shallow == fork; shallow vs deep unobservable for the TOC payload); fixture: only stamped[2].points[0].payload.source_region_provenance removed, stamped[2] == unstamped[2]; Go comments accurate; follow-up correct (admission remains, pins toc_test.go:341-362/:598-640, one writer).

## Verdict
SHIP WITH FIXES (L1-L2 comment-only; optional).
