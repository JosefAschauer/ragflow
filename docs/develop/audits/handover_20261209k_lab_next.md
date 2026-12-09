# Handover 2026-12-09k (lab session): U3 fix batch staged and lead-checked; next is freeze 3 and Phase B

Supersedes 09j steps 1-2. 09j step 3 (09g steps 4-6) and 09g's facts and constraints still hold.
- **Next free register number: RC-603.**
- Operator instruction (binding, from 09j): finish U3 through the merge commit on `wp17/merge-v110`, and keep the
  seam tight.

## Done this session
- **Implementer** (brief `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/fix/brief_implementer.md`) ran F1-F7 and D's
  worktree part. All PASS on first cycle. Report with logs and the mutant table:
  `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/fix/report.md`; the "Lead check" section at its end is mine.
- **Lead check:**
  - I read the production diff T3→T4 in full.
  - My own overlay mutants, one or more per production fix (F1-F6), are each red on the pin's `--- FAIL` line
    (`fix/lead/`).
  - The seven-package run first exposed **RC-602**: `TestMismatchFailsTheTaskOnce` read an async lifecycle event
    without waiting (pre-existing, B). I fixed it with `lifecycleSpy.waitFailed`, proved it with a delay-overlay
    control red before and green after, and staged it.
- **T4 = `4578af07d64c7c17c610e2e4dc94dcfe2bb32252`**, staged only. It supersedes the implementer's `e18a2099d`.
  - Worktree state: HEAD `72032afa8`, MERGE_HEAD `43ee1ef65`, merge uncommitted, `git diff --quiet` rc 0.
  - `git diff --stat 3e38ece76 4578af07d`: 20 files, all in the plan's scope.
  - Seven packages pass with rc 0 (`fix/lead/pkgs_t4b.log`).
- **Register** (this commit): RC-592, RC-593, RC-594 and RC-602 are FIXED in the staged tree `4578af07d`.
  - The entry texts are corrected: RC-592 adds the container select, RC-593 says the open item was narrowed rather
    than closed, and RC-594 records the typed skills pick. The rebase-prompt sections are named.
- Snapshot ref for T3 recovery: `refs/wp17/u3-end-c1` (tree `3e38ece76`). T4 has no ref yet: freeze 3 creates it.

## Not verified / carried
- **MySQL tier:** not rerun on T4. The implementer ran it at F3 and F5 on equal code; Phase B reruns it.
- **No binary build or `--help`** yet; that is Phase B.
- **D re-anchored citations outside the plan's sections:** L24, L48 and L107 (L107 was already stale at T3).
  Round 2 should see them in the diff.
- **oxlint warnings** on `web/src/pages/agent/version-history/index.tsx` `:236` and `:180`: these are in the layer-7
  baseline (`u3-work/l7/lead/lint_base.log:220-221`; oxlint rc 0, warnings only). They are not new, so there is no
  entry.
- **Integration and MySQL runs end rc 1** in `fix/logs/f3_mysql.log`, `f5_mysql.log` and `final_itcompile.log`. The
  cause is only the 13 `internal/deepdoc/native` failures (missing testdata), which match the l4 baseline
  `lead_final_tag_integration.log` (same FAIL-line set hash). There are no other FAIL lines.
- **F2's kills** (`L-f2-del`, `f2-delete`) hit the `progress snapshot RUNNING; want FAILED` assertion, not the RC-602
  read.
- **F7 web** (jest, oxfmt, oxlint on S4-1) rests on the implementer's run only (`fix/logs/f7_web_*.log`). A5 at freeze
  3 reruns it.
- **The round-2 brief** must name the RC-602 hunk (`fork_done_gate_test.go`, `lifecycleSpy.waitFailed`) as outside
  the reviewed plan, added by the lead check.
- **At the merge commit**, the register's summary line and the RC-592, RC-593, RC-594 and RC-602 entries swap the
  tree id `4578af07d` for the merge commit id.

## Next, in order (09g steps 4-6, against T4 `4578af07d`)
1. **Freeze 3:** a commit object of T4 as `refs/wp17/u3-end-code-3`, with no branch move. Follow the pattern of
   code-1 and code-2. Then the A3 rerun and A5 (web changed).
2. **Phase B in full on T4.**
3. **Round 2:** sol on `git diff 3e38ece76 4578af07d` only. It is the review cap.
4. **The merge commit.**
