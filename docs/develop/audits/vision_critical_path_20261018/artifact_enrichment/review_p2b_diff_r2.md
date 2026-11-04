# P2b diff review r2 (7055cd01c..ecaf33a4a), in progress
Reviewer: codex gpt-6.1-sol (profile: default) + reviewer verification and mutant runs

## Impact checked
- codegraph callers _load_region_vision_units: build_vision_points (task_executor.py:1408) + 3 vendored tests.
- codegraph callers run_vision_sidecar: do_handle_task (:3379), tests. CodeGraph misses the lab attribute call
  `executor.run_vision_sidecar` (canonical_index.py:816), found by grep (only lab call site).
- record_failure_message: canonical.progress (:342), ProgressRecorder.progress (:426). Lab -1 emitters (grep
  progress_cb(-1 etc. in vision_sidecar/*.py): only canonical_index.py:823 (the guarded wrapper).
- TOC thread: _build_toc / run_toc_from_text / gen_toc_from_text call the callback only with msg= (no prog) -> never negative.

## Q1 F1 guard (verified)
- Entry state: recorder.check() (canonical_index.py:799) raises SideEffectDenied if failed, so failed=False entering the
  vision try; between them only install_vision_adapters runs. TOC thread: _build_toc (task_handler.py:1294) calls
  progress_cb(msg=...) only; run_toc_from_text -> gen_toc_from_text calls callback(msg="") only (generator.py:1977).
  No lab file emits -1 except canonical_index.py:823. So `failed` can only become True inside run_vision_sidecar.
- Exits of run_vision_sidecar: normal return (no wrapper); except Exception (task_executor.py:1804) emits -1 first,
  so the guard skips the wrapper; if cleanup_partial_document_index then raises, failed is True and the fork's text
  stays (code = cleanup error; message = original error) - acceptable; TaskCanceledException (Exception subclass,
  common/exceptions.py:17) handler emits no -1 -> guard true -> wrapper text "Vision indexing failed: Task has been
  canceled." as before; insert-error path emits -1 then raises Exception -> handler emits the count-bearing text last.
  BaseException (SideEffectDenied) bypasses both handlers, as before.

## Q2 pin inversion (verified)
- record_failure_message last-wins is unchanged and now pinned on ProgressRecorder directly. Only lab re-emitter after a
  fork -1 is canonical_index.py:823; canonical.progress raises on first -1 (first == last). No other path weakened.
- Production keeps both texts (update_progress appends progress_msg; outer handler task_executor.py:3551 appends
  "[Exception]: ..."); the lab's single-message document now keeps the richer one.

## Findings
| # | Sev | File:Line | Issue | Status |
|---|---|---|---|---|
| 1 | Low | vision_sidecar/CANONICAL.md:214 | Contract still says the wrapper's `Vision indexing failed: <error>` "comes last, after any text the fork's vision chain reported"; after F1 it is emitted only when the step reported no -1. Diff did not update the contract. | VERIFIED (regression of this round, doc only) |

## Q3 F2 (verified)
- task_executor.py:878-883: candidates set and report.update(counts) before the loop; :895-899 increments inside
  `if image is None:` (int += bool stays int, region_skips_valid's `type is int` holds); :929-932 WARNING after the loop
  reads report. Only production caller: build_vision_points (:1409) with run_vision_sidecar's own report.
- Pin test_p10_a_later_failure_in_the_region_loop_keeps_the_earlier_skips checks both the fork failure text and the
  direct report; without-text counting stays covered by the all-skipped pins. Adequate.

## Q4 mutants (run by reviewer, lab image, scratch copies r2mut/{base,f1,f2})
- base: lab P2bLabTests+FailureMessageTests 17 OK; vendored -k "p10_a_later or p10a or p10f_all" 3 passed.
- F1 guard removed: FAILED (failures=2): test_p10f_lab_the_failure_text_keeps_the_skip_count_after_a_later_failure
  ('Vision indexing failed: encoder down' != '...1 of 2 region images skipped...; encoder down') and
  test_the_vision_steps_own_negative_message_is_kept.
- F2 counters after the loop: 1 failed, 2 passed: test_p10_a_later_failure_... ['Vision indexing failed: storage down'].

## Codex gpt-6.1-sol (default profile, exit 0, output codex_p2b_diff_r2.out)
Same single finding (CANONICAL.md:214, P3/Low, VERIFIED); F1/F2/pin inversion judged correct; verdict SHIP WITH FIXES (docs only).
Tree untouched afterwards (git status: only untracked .codegraph/ .serena/).

## Verdict: SHIP WITH FIXES (one doc line, CANONICAL.md:214)
Remaining risk:
- CANONICAL.md:214 stale contract text - regression from this P2b fix round (doc only).
- After the fork handler's -1, a raise from cleanup_partial_document_index gives a failure code naming the cleanup
  error while the message names the original error - pre-existing interaction, now visible; acceptable, not a defect.
- TaskCanceledException in the vision step still produces "Vision indexing failed: Task has been canceled." with the
  runtime_failure code - pre-existing, unchanged.
