# RC-242 lab port: vendor fork `e71a89ee4` (invariant 257), 2026-11-23

Register RC-242 "Lab". Prod fixed it in fork `e71a89ee4` (prod message, 2026-11-23; record correction `cd5016da2`,
docs only); not live in prod yet (the `ragflow_test` restart awaits the operator's OK). Branch `lab/rc242-vendor` in
the worktree `/home/jo/rf/ragflow_go-rc242`, commit `4446ecdc3` (change).

## Unit

- `vendor_tool.py update --commit e71a89ee4` with 9 paths (`update_e71a89ee4.json`):
  - updated 8: `agent/canvas.py`, `api/db/services/dialog_service.py`, `rag/utils/tts_cache.py`, and the test stubs
    `test_canvas_at_split.py`, `test_canvas_batch_readiness.py`, `test_canvas_session_reset.py`,
    `test_graph_load_missing_path.py`, `test_gaussdb_dialog_sql.py`;
  - new 1: `test/unit_test/api/db/services/test_rc242_tts_sentences.py` (20 pins);
  - closure: introduced 0, resolved 0, residue unchanged; `tests_required`: 93 files.
- For each updated file, the fork's only commit between its previously vendored commit (`22bb64331`, `c6a22f151`,
  `488e7379c`) and `e71a89ee4` is `e71a89ee4`. None is a lab change. All 9 vendored blobs are fork-equal
  (`vendor_tool.py verify`, `provenance`).
- `test_vendor.py`: new `RC242_COMMIT`. `PER_FILE_COMMITS` moves `dialog_service.py` (from `RC241_COMMIT`) and
  `test_gaussdb_dialog_sql.py` (from `RC144_COMMIT`), and adds 7 entries.
- Lab reach: **no lab runtime path.**
  - Chat: the Go fork-chat route refuses TTS (`internal/service/chat_fork.go:351`, `forkanswer.RefuseTTS`, "text-to-speech
    is not served on fork chats"), so the vendored `dialog_service` TTS sites never synthesize in the lab.
  - Agents are Go-owned: `internal/agent/component/message.go:296` sends the whole rendered text to
    `audio.Synthesizer`; `internal/agent/audio/` has no length cut. The vendored `agent/canvas.py` does not run.
  - No lab-owned Python (`vision_sidecar/*.py`, `harness/`) references `tts_cache`, `clean_tts_text`,
    `synthesize_text`, `TTS_SENTENCE_END` or `_tts_async`. The only vendored files that import or stub
    `rag.utils.tts_cache` are the 7 in this update.
  - `##N$$` (prod's empty-after-normalize note): no lab Go code emits it into an answer; the only `##` handling in Go
    is the chunker's position tags.
  - The ten `await _tts_async(...)` sites sit inside `async_chat`, which the lab's answer route runs
    (`canonical_answer.py:645`); with TTS off they are not reached. The RC-241 stub turns are re-run after the deploy
    as a regression check of that route.
- Failure state: if any check below fails, nothing is merged; if the recreate or verify fails, the merge is reverted
  and the services are recreated on the previous tree.

## Evidence

| Check | Result | File |
|---|---|---|
| `vendor_tool.py verify` | verified, 1371 files | — |
| `vendor_tool.py provenance --source ragflow_p1` | 1371 checked; 9 files at `e71a89ee4` | `provenance.txt` |
| Host pytest `test_canonical.py test_vendor.py` | 104 passed, 8 skipped (baseline) | `host_pytest.txt` |
| `forktest.sh`, before (main checkout; 85 files) | 5 failed, 1773 passed | `forktest_before.txt` |
| `forktest.sh`, after (worktree; 86 files) | 5 failed, 1793 passed; failure set identical | `forktest_after.txt`, `forktest_*.failed` |
| Sidecar lab-runtime suite (`rc144_lab_port_20261118/run_sidecar_wt.sh`, worktree) | 41 modules, test counts identical to RC-241's per module; only `test_q1e_window` fails (19, pre-existing) | `sidecar_suite/`, `sidecar_suite_summary.txt` |
| pyright (lab config), worktree | 6 errors, 10 warnings; diagnostics identical to RC-241's worktree run | `pyright.txt` |

Notes:

- **forktest file lists** (`tests_run_before.txt`, `tests_run_after.txt`): `tests_required` minus the 8 files that
  import `api.apps` (RC-230's `tests_run_services.txt`; RC-142 class), plus `test_openai_stream_no_duplicate.py`, as
  in RC-230/241. The before run omits the new pin file.
- **forktest after.** +20 passes = `test_rc242_tts_sentences.py` (20 collected, 20 passed). The stubbed suites all
  collect and pass before and after: `test_canvas_at_split` 6, `test_canvas_batch_readiness` 11,
  `test_canvas_session_reset` 2, `test_graph_load_missing_path` 4, `test_gaussdb_dialog_sql` 36.
- **The 5 failures** are pre-existing and environmental (RC-230's set without `test_vision_toggles`, which is not in
  this `tests_required`): `test_settings_prodbug_fixes` ×3, `test_text_sparse_inv172` ×2.

## Review

sol r1 (`review_sol_r1.md`, Codex gpt-6.2-sol): SHIP. Impact checked with the `codegraph` CLI on the worktree.

- Q1: the vendored set is complete and fork-equal (9 blobs re-hashed); the manifest and `PER_FILE_COMMITS` agree. No
  untouched vendored file imports a changed name; `test_rc230_revision_stream.py` monkeypatches `tts` and calls
  `clean_tts_text`, both still present (fork-equal, unchanged at `e71a89ee4`). Six vendored tests that replace
  `dialog_service.tts` still bite, because `_tts_async` looks the global up at call time.
- Q2: refines "no lab runtime path". The changed generator and `_tts_async` run on the lab answer route
  (`canonical_answer` → `async_chat`). For a Go-served turn `tts_mdl` is None (Go refuses `prompt_config.tts`), so
  `_tts_async` returns None inline, without a thread hop; event order and `audio_binary` (None) are unchanged at all ten
  sites, and `chat_fork_stream.go` relays events without reading `audio_binary`. Exceptions: F1 below, and the
  measurement harness (`harness/w2a_step0.py:950`), which calls `run_turn` without the Go refusal.
- Q3: no interaction with the worker's loop. `canonical_answer.py:1030` uses a plain `asyncio.new_event_loop()` and
  never sets a default executor; `to_thread` copies contextvars.
- F1 (Low, pre-existing, lab only; verified from source, not exercised live): Go refuses TTS on its own dialog
  snapshot (`internal/service/chat_fork.go:351`); the sidecar then re-reads the dialog by id
  (`canonical_answer.py:594`) and `get_models` builds `tts_mdl` from the fresh row (`dialog_service.py:685`). A chat
  update between the two reads lets one turn synthesize. Not fixed here (Go/sidecar boundary, outside this vendor);
  filed as register **RC-250**.

## Deploy

2026-11-23 10:33Z.

- Preflight at 10:33:30Z: 0 active `ingestion_task` rows (COMPLETED 142, FAILED 14, STOPPED 4). `task` rows below 1:
  31 `artifact_enrichment` at progress -1 (failed, not running) and the 3 idle `visual_graph_due` markers.
- Merge `548b47c79` into the main checkout (10:33:36Z), then at once api, ingestor and admin recreated with
  `docker compose -p ragflow-go-app -f docker/compose.go-app.yml up -d --no-deps --pull never --force-recreate`
  (started by 10:33:45Z). No Go change, so no binary build.
- In each container: binary sha256 `11955eef73b0e680` (equal to the host build), `/sidecar/manifest.json` sha256 equal
  to the repo's (`a936171684021883`), `vendor_tool.py verify` → verified, 1371 files, 0 restarts.
- Regression, RC-241 stub turns (`e2e_rc241.py` → `deploy/e2e_rc241_regression/`): B0 `False`, S0 `False`, B1 `True`,
  as after RC-241; all three http 200, api `fork answer turn` outcome `final`; the stored value restored to bool
  `false`. These turns run the changed `async_chat` with `tts_mdl` None.
- Retrieval smoke 3/3 (Psychology, music, TCM): http 200, code 0, 30 chunks each (`deploy/retrieval_smoke.txt`).
- Logs since the recreate (`deploy/logs_*.txt`): api 69, ingestor 53, admin 41 lines; 0 `byte drift|traceback|panic`,
  0 error lines.
- Rollback: revert the merge and recreate the three services the same way.

## Gaps

- G1: the 8 `api.apps` files of `tests_required` cannot run in the forktest harness (RC-142 class), as in RC-230/241.
- G2: the TTS paths themselves are not exercised in the lab (no runtime reach, above); the fork's 20 pins and 11
  mutants (prod record `cd5016da2`) cover them. The lab runs RC-242 ahead of prod's runtime until prod's `ragflow_test`
  restart.
- G3: RC-250 (sol r1 F1) is filed, not fixed.
