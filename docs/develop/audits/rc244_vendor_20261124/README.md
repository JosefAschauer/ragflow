# RC-244 lab port: vendor fork `395392803` (invariant 259), 2026-11-24

Register RC-244 "Lab". Prod fixed it in fork `395392803` (prod message 2026-11-24) and deployed it at 08:03:49Z
(prod deploy record `08abd154f`). Branch `lab/rc244-vendor` in the worktree
`/home/jo/rf/ragflow_go-rc244`.

## Unit

- `vendor_tool.py update --source /home/jo/rf/ragflow_p1 --commit 395392803` with the commit's 6 code and test paths
  (`update_395392803.json`):
  - updated: `common/misc_utils.py`, `api/db/services/dialog_service.py`, `rag/graphrag/general/index.py`,
    `test/unit_test/api/db/services/test_dialog_service_rag_agent_messages.py`,
    `test/unit_test/common/test_misc_utils.py`, `test/unit_test/rag/graphrag/test_lock_lease.py`;
  - closure: introduced 0, resolved 0, residue unchanged (11); `tests_required`: 265 files.
- Before the update each of the six vendored blobs was sha256-equal to `git show 395392803^:<path>` (not lab-changed),
  so the update is exactly the commit's diff; after it each is sha256-equal to `git show 395392803:<path>`.
- Not vendored: the commit's three docs and `scripts/verify_vision_rebase.sh` (not allowlisted).
- `test_vendor.py`: new `RC244_COMMIT`; `PER_FILE_COMMITS` moves `dialog_service.py` (from `RC242_COMMIT`) and adds the
  other five files.
- What changed (fork): `thread_pool_exec` submits to its one-worker executor and awaits the wrapped future with
  `asyncio.wait`; on cancel it cancels an unstarted item, drains the running worker on the loop (absorbing further
  cancels, logging a late exception) and re-raises the original `CancelledError`. The loop is no longer frozen; the
  cancelled task is still held until its worker ends (D-1). New `cancel_and_wait(task)` at S1
  (`_RenewingLockLease.__aexit__`) and S2 (the `rag_agent` stream branch's `finally`).
- Lab reach (code read, confirmed by the review):
  - `thread_pool_exec`: every vendored caller on the sidecar's turn loop; the only lab-owned caller is
    `canonical_answer.py:598` (`DialogService.get_by_id`, never cancelled by the lab).
  - The sidecar never cancels a turn; `drain` (`canonical_answer.py:997`) gathers with `return_exceptions=True` and
    `TurnTasks.unclean` (`:978-994`) skips cancelled tasks, so a cancelled worker that now settles later is still
    clean. `Frames.alive` returns once `draining` closed the stream (`:875-899`), so a draining worker cannot emit a
    frame after `draining`.
  - S2 is not on the lab path: the changed `finally` (`dialog_service.py:5733`) is inside `rag_agent`'s `if stream:`
    branch (`:5588`); the lab calls `rag_agent` only with `stream=False` (`canonical_answer.py:694`), stream turns call
    `async_chat` (`:651`, `:685`).
  - S1 is reached only by a graphrag task in the lab ingestor (GraphRAG builds are refused, WP2).
  - Go needs no change.
- Failure state: if any check below fails, nothing is merged; if the recreate or verify fails, the merge is reverted
  and the services are recreated on the previous tree.

## Evidence

| Check | Result | File |
|---|---|---|
| `vendor_tool.py verify` | verified, 1372 files | — |
| `vendor_tool.py provenance --source ragflow_p1` | 1372 checked; 6 files at `395392803` | `provenance.txt` |
| Host pytest `test_canonical.py test_vendor.py` | 104 passed, 8 skipped (baseline) | `host_pytest.txt` |
| `forktest.sh`, before (main checkout; 253 files) | 61 failed, 4406 passed | `forktest_before.txt` |
| `forktest.sh`, after (worktree; 253 files) | 61 failed, 4422 passed; failure set identical (+16 = prod's new pins) | `forktest_after.txt` |
| Sidecar lab-runtime suite (`rc144_lab_port_20261118/run_sidecar_wt.sh`, worktree) | 41 modules; per-module test counts and results identical to RC-243's run; only `test_q1e_window` fails (19, pre-existing) | `sidecar_suite/`, `sidecar_suite_run.txt` |
| pyright (lab config), worktree | 6 errors, 10 warnings; identical to RC-243's run (modulo line numbers) | `pyright.txt` |

Notes:

- **forktest file list** (`tests_run.txt`): `tests_required` minus the 12 files that import `api.apps` at module level
  (`tests_excluded_api_apps.txt`; RC-142 class, they cannot collect in this harness).
- **The 61 failures** are pre-existing and environmental (the RC-216/RC-230 class: store, lock and docker-file
  fixtures the lab harness does not provide); the set is identical before and after.
- **The +16** are the pin files' new tests, all passing after: `test_misc_utils.py` 51 → 65,
  `test_lock_lease.py` 6 → 7, `test_dialog_service_rag_agent_messages.py` 11 → 12 collected.
- **Sidecar suite**: the first invocation hit the outer `timeout 2400` after 10 modules (per-module timings equal to
  RC-243's); the remaining modules ran in a second invocation, appended to `sidecar_suite_run.txt`.
- The after run needs `LAB_RUNTIME=/home/jo/rf/ragflow_go/.runtime/vision` (a worktree has no `.runtime`).

## Review

sol r1 (`review_sol_r1.md`, Codex gpt-6.2-sol): SHIP, no findings. Q1 (vendored set complete and fork-equal; manifest
and `PER_FILE_COMMITS` consistent), Q2 (no lab code depends on the old behaviour; drain/unclean/`Frames` hold) and Q3
(no lab caller needs a change) PASS. It corrected the brief's claim that S2 is on the lab path (see above). Impact
checked with the `codegraph` CLI on the worktree.

## Deploy

2026-11-24 09:02Z.

- Preflight at 09:02:16Z (`deploy/preflight.txt`): 0 active `ingestion_task` rows (COMPLETED 142, FAILED 14, STOPPED
  4). `task` rows below 1: 31 `artifact_enrichment` (progress -1, failed by design) and the 3 idle `visual_graph_due`
  markers.
- Merge `0d854a3c9` into the main checkout (09:02:21Z), then at once api, ingestor and admin recreated with
  `docker compose -p ragflow-go-app -f docker/compose.go-app.yml up -d --no-deps --pull never --force-recreate`
  (started by 09:02:31Z). No Go change, so no binary build: the binary stays `fd2165c3`.
- In each container (`deploy/containers.txt`): binary `fd2165c3`, `/sidecar/manifest.json` sha256 equal to the repo's
  (`b0867dacaea346b0`), `/sidecar/vendor/common/misc_utils.py` `afb84789…` (the fork's `395392803` blob),
  `vendor_tool.py verify` → verified, 1372 files, 0 restarts.
- Stub turns (`rc250_dialog_snapshot_20261123/e2e_rc250.py`, chat `966f337e`, nothing paid; `e2e_after/`): stream and
  non-stream, http 200, 5 stub requests each; api `fork answer turn` outcome `final`, no refusals, `retire` false.
- Retrieval smoke 3/3 (Psychology, music, TCM): http 200, code 0, 30 chunks each (`deploy/retrieval_smoke.txt`).
- Logs since the recreate (`deploy/logs_*.txt`): api 69, ingestor 53, admin 41 lines; 0 `byte drift|traceback|panic`,
  0 error lines.
- Rollback: revert the merge and recreate the three services the same way.

## Gaps

- G1: the RC-244 cancel paths are verified by prod's pins (16, 14/14 mutants killed) and by the lab forktest run of
  the same pins; no live cancelled-worker turn in the lab (the lab has no cancel source on its turn loop besides the
  vendored `wait_for` and gather-then-cancel sites).
