# U3 diff review, round 2 (the cap): sol on the fix diff only (brief, lead, 2026-12-09)

TIER: regular (gpt-6.2-sol). This is round 2 of the U3 diff review and the review cap: no round 3. Any finding still
open after it goes to the operator.

## Hard facts (lead-verified this session)
- **Worktree** `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, HEAD `72032afa8`, MERGE_HEAD `43ee1ef65`, merge
  uncommitted. The worktree files and the index are T4 `4578af07d64c7c17c610e2e4dc94dcfe2bb32252`
  (`git diff --quiet` rc 0, `git write-tree` == T4; snapshot `refs/wp17/u3-end-code-3` = `11afe29b2`).
- **Strictly read-only.** Never run a git command that writes the index or refs: no checkout, reset, restore, stash,
  add, merge, commit, read-tree or update-ref. Edits outside the conflict hunks live only in the index; one wrong
  command loses them.
- **Scope:** `git diff 3e38ece76 4578af07d` only (T3 → T4; 20 files, 874+/136-), saved as
  `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/review/r2_fix.diff`. Round 1 (sol S1-S4 plus one astra pass) covered
  the whole merge (`git show --remerge-diff refs/wp17/u3-end`); do not re-review it.
- **What the diff implements:** the reviewed plan `inputs/u3/u3_fix_plan.md` r2, whose §3a binding records override
  §2-§3 where they differ (sol r2 ACCEPT-WITH-FIXES). Units F1-F7 and D. The lead's dispositions of round 1 are in
  `inputs/u3/u3_diff_review_dispositions.md`. Implementer report with the mutant table:
  `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/fix/report.md`; its last section is the lead check.
- **Constraint the plan set (binding):** S2-F1 (F5), S3-C2 (F3) and S1-F3 (F6) add no lock, no query and no reorder.
  A fix that needs more needs the operator's OK for a second astra pass.
- **Outside the reviewed plan, added by the lead check:** the RC-602 hunk in
  `internal/ingestion/service/fork_done_gate_test.go` (`lifecycleSpy.waitFailed`, a 5 s poll). `TestMismatchFailsTheTaskOnce`
  read an async lifecycle event without waiting (pre-existing at HEAD `:274`). Proved by a delay overlay on
  `emitLifecycleEventAsync`: red before, green after.
- **Outside the D sections of the plan:** D re-anchored citations in L24 (`ingestion_service.go:1777`, `:1801-1816`,
  `ingestion_task_service.go:1753`), L48 (`dao/file.go:664-689`, `:622-637`) and L107 (`MarkCompletedIfGeneration` at
  `ingestion_task_service.go:763`; this one was already stale at T3).
- **CodeGraph and Serena index the main checkout `/home/jo/rf/ragflow_go` (pre-merge), not the worktree.** Run the
  `codegraph` CLI there (callers, callees, impact), then re-read every symbol at the worktree. Grep is for literals.
- **Gates on T4 (Phase B round 3, logs in `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/end/r3/`):** all of Phase B passes (`inputs/u3/u3_end_b.md`
  "Round 3"). In summary: build rc 0 (LLD 20.1.8); full unit tier rc 0 (189 ok), with anchored `--- PASS` for every
  unit-tier pin of the fix report and for `TestMismatchFailsTheTaskOnce`; tagged compile clean; the MySQL tier's
  red/skip set equals round 2's (environmental reds only, RC-583), and the four F3 gate MySQL tests and the two F5
  dedup MySQL pins PASS; help/compose cells clean; web jest red set == the 32 known, S4-1 suite 14/14; the
  sidecar-backed RV-4 tests PASS. A3 on T4: 63 new dropped rows, all lab lines this diff rewrote (lead overrides,
  `inputs/u3/a3/newrows_check.tsv`), 0 unexplained. So "the tests pass" is established; the review's value is
  whether the code and pins are right.
- **The register is not in scope** (the lead's, main checkout).

## Questions (priority order)
1. **F3**: does every caller of `MarkCompletedIfGeneration` take the new `(string, error)` result? Is `terminalRunStatus`
   the same mapping `settleToTerminal` used before (COMPLETED → Done, STOPPED → Cancel, FAILED → Fail; STOPPING still
   handled in `settleToTerminal`)? Is `persisted` set on every success path, and `""` on every error? Is the
   transaction body unchanged apart from the two assignments?
2. **F6**: does `syncSkipOwnsRow` match R5 (equal hash, or a NULL hash at the read location)? Is the unlock done on
   every return path of `ensureSyncDocumentPostWrite`? What happens when the re-read errors (the `err == nil &&`
   guard)? Is it the same as before the change?
3. **F5**: the typed selects (`dao/file.go`), the merge guard (`file_object.go`) and the typed skills pick
   (`file_folder.go`). Do they add a query or a lock? Does any caller of `MergeDuplicateFolders` rely on a non-folder
   keep?
4. **F1, F2, F4**: does the code match the plan's output line?
5. **Pins**: does each pin assert the behaviour its unit names? Would the mutant in the report's table survive a
   plausible real regression the pin misses? Read the test, not only the table.
6. **RC-602**: is `waitFailed` bounded? Can it pass without the event (a false green)? Is the poll race-free under
   `-race`?
7. **D**: do the L24, L48, L107 and L108 citations point at the named code at T4? Does the L32/L36/L49 text say what
   the code does?

## Report
Write findings to `docs/develop/audits/wp17_merge_plan_v110_20261207/review_u3diff_fix_sol_r2.md` in the main checkout,
incrementally, as they are found.
- Start with "## Impact checked": symbol, tool, callers found. If CodeGraph is not initialised, say so on the first
  line.
- Each finding: UNIT (F1-F7, D, RC-602) | severity Critical/High/Medium/Low | REASON (one sentence) | EVIDENCE
  (path:line at T4, plus the T3 line) | SCOPE (what a fix may touch) | VERIFIED or SUSPECTED.
- Then one answer per question 1-7.
- End with a verdict: ACCEPT, ACCEPT-WITH-FIXES or REVISE.

Report real defects only. No style nits, no compile or lint findings.
