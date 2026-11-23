# RC-243 lab port: vendor fork `c3b07bc96` (invariant 258), 2026-11-23

Register RC-243 "Lab". Prod fixed it in fork `c3b07bc96` (prod message 2026-11-23, prod handover `2adb088bd`); not
live in prod yet (the `ragflow_test` restart awaits the operator's OK). Branch `lab/rc243-vendor` in the worktree
`/home/jo/rf/ragflow_go-rc243`, commit `f6cfce7be` (change).

## Unit

- `vendor_tool.py update --commit c3b07bc96` with 2 paths (`update_c3b07bc96.json`):
  - updated: `rag/llm/chat_model.py`; new: `test/unit_test/rag/llm/test_rc243_guarded_liveness.py`;
  - closure: introduced 0, resolved 0, residue unchanged; `tests_required`: 46 files.
- Between the vendored `chat_model.py` (`1d2360ebc`) and `c3b07bc96` the fork's only commit on the file is
  `c3b07bc96`; the vendored blob before the update was sha256-equal to the fork's `1d2360ebc` blob (not lab-changed).
  Both vendored blobs are sha256-equal to `git show c3b07bc96:<path>`.
- Not vendored, on purpose:
  - `api/db/services/llm_service.py`, `common/liveness.py`: `c3b07bc96` changes only a comment and a docstring.
  - `api/apps/restful_apis/chat_api.py`: comment-only for RC-243, but at `c3b07bc96` the file also carries
    `c4ac83413`'s `vision_section_panel_max_pages` default, which the lab deliberately holds at base `22bb64331`
    (register, RC-216 "Remaining, by design").
  - Recorded drift: the vendored `common/liveness.py` docstring still says each unit "reports here when it ends".
- `test_vendor.py`: new `RC243_COMMIT`; `PER_FILE_COMMITS` moves `chat_model.py` (from `RC211_COMMIT`) and adds the pin
  file.
- What changed (fork): `report_liveness()` first in the chunk loop of `Base._async_chat_guarded` and of the qwq loop in
  `Base._async_chat`; the non-stream `async_chat_with_tools` of `Base` and `LiteLLMBase` reports after each round reply
  and each tool batch. Progress-driven, no timer.
- Lab reach: the lab's only reporter is `Frames.alive` (`vision_sidecar/canonical_answer.py:875-888`), installed by
  `Frames.reporting` around a stream turn's generation (`:872`). It takes its lock without blocking and writes at most
  one `alive` frame per second (`ALIVE_MIN_INTERVAL`), so a per-chunk report costs one lock attempt and one clock
  read. Go resets its silence clock on `alive` (`internal/service/chat_fork_stream.go:139`, `forkSilence.touch`) and
  counts no frames, so Go needs no change. Without a reporter (non-stream turns, ingestion) `report_liveness` is a
  no-op.
- Failure state: if any check below fails, nothing is merged; if the recreate or verify fails, the merge is reverted
  and the services are recreated on the previous tree.

## Evidence

| Check | Result | File |
|---|---|---|
| `vendor_tool.py verify` | verified, 1372 files | — |
| `vendor_tool.py provenance --source ragflow_p1` | 1372 checked; 2 files at `c3b07bc96` | `provenance.txt` |
| Host pytest `test_canonical.py test_vendor.py` | 104 passed, 8 skipped (baseline) | `host_pytest.txt` |
| `forktest.sh`, before (main checkout; 44 files) | 2 failed, 1110 passed, 1 skipped | `forktest_before.txt` |
| `forktest.sh`, after (worktree; 44 files) | 2 failed, 1110 passed, 1 skipped; failure set identical | `forktest_after.txt` |
| Sidecar lab-runtime suite (`rc144_lab_port_20261118/run_sidecar_wt.sh`, worktree) | 41 modules; test counts identical to RC-241's per module except `test_canonical_answer` 111 → 120 (RC-250's 9 tests, its record's host count is 120); only `test_q1e_window` fails (19, pre-existing) | `sidecar_suite/`, `sidecar_suite_summary.txt` |
| pyright (lab config), worktree | 6 errors, 10 warnings; identical to RC-241's run except a line shift in `w2a_step0.py` (RC-250) | `pyright.txt` |

Notes:

- **forktest file list** (`tests_run.txt`): `tests_required` minus the 2 files that import `api.apps` at module level
  (`tests_excluded_api_apps.txt`: `test_sse_producer_liveness.py` and the new `test_rc243_guarded_liveness.py`; RC-142
  class, they cannot collect in this harness). The 17 `rag/llm` test files in the list exercise the vendored
  `chat_model.py`.
- **The 2 failures** are pre-existing: `test_text_sparse_inv172` ×2 (RC-230's environmental set).
- The after run needs `LAB_RUNTIME=/home/jo/rf/ragflow_go/.runtime/vision` (a worktree has no `.runtime`).

## Review

sol r1 (`review_sol_r1.md`, Codex gpt-6.2-sol): SHIP, no findings. Q1 (vendored set complete and fork-equal; the three
excluded files are comment-only for RC-243; manifest and `PER_FILE_COMMITS` consistent), Q2 (the lab's only reporter
is cheap and throttled per call, safe from worker threads, cannot write after `draining`; no lab or Go test counts
`alive` frames) and Q3 (no reporter → no-op) PASS. Impact checked with the `codegraph` CLI on the worktree.

## Deploy

DEPLOY_SECTION

## Gaps

- G1: the 10 RC-243 pins cannot collect in the lab forktest harness (module-level `api.apps` import, RC-142 class);
  prod ran them on the identical blob (10/10, 12/12 mutants killed).
- G2: no live paced-stream turn. The chat stub writes all stream pieces at once, so the per-chunk `alive` cadence on a
  long guarded answer is not observable in the lab; the lab path is verified by code read and review, not live.
- G3: the lab runs RC-243 ahead of prod's runtime until prod's `ragflow_test` restart (operator OK pending).
