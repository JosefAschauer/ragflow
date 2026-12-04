# Lab handover 2026-12-04 (o) → next lab session

Supersedes `handover_20261204n_lab_next.md`. Its "Re-vendor pass" and "Next (lab)" sections still apply unchanged,
and so do (m)'s "Optional cleanup" and (l)'s "Runtime" and "Open (carried)" sections. No runtime was touched.

## Done since (n): sol review of the RC-433..438 classifications
- Reviewer: codex gpt-6.2-sol (regular tier), with scope `git diff 1814af1a7~1..28d7d9d66`. Verdict: SHIP WITH FIXES.
  All six classes hold. Each cited finding was checked against the source before editing.
- `a9225796a` (register only):
  - RC-435: the flow path also covers the older `task_executor.run_dataflow` (`:2523`, Pipeline at `:2542-2551`,
    called only from `do_handle_task`). No canonical caller reaches it. Index mode builds chunks at
    `canonical_bootstrap.py:687`; `canonical_index.py:923` is TOC only. The Go twin is closed: `structure.go:238-249`,
    `component.go:236-247`, `writer.go:633-645`.
  - RC-436: the Go compensation is conditional (`forkrun/sidecar.go:366-385`).
  - RC-437: now **C, provisional**, because `forktest.sh:149` runs its named files in one pytest process. The RC-261
    test is D. The reviewer's citations `forktest.sh:44-47,141-149` were wrong and were corrected to `:149`.
  - RC-438: `runner.py:555` is the final gather in `run_structure_compile_over_batches`. A Go-twin line was added.
- Review files (scratch, not retained): `/tmp/claude-1000/s/938055992348/scratchpad/review_rc433_438.md`.

## Next (lab)
Unchanged from (n):
- The cloud window waits on the operator's Q-B and Q-D (Q-E for Phase 8).
- The re-vendor waits on RC-417.
- The operator decides the P-PARSERS text-layer unit, the RC-430/432 unit, the oracle user and the migrator question.

Foreign: the 4-line `AGENTS.md` modification from another session, never staged.
