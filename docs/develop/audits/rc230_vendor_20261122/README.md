# RC-230 lab port: vendor fork `ef1a26db7` (invariant 253), 2026-11-22

Register RC-230 "Lab". Prod committed U1-U3 in fork `ef1a26db7` (prod message, 2026-11-22). D-1 is (a), so
`openai_api.py` and `llm_service.py` are unchanged. Branch `lab/rc230-vendor` in the worktree
`/home/jo/rf/ragflow_go-rc230`.

## Unit

- `vendor_tool.py update --commit ef1a26db7` with 3 paths (`update_ef1a26db7.json`):
  - updated: `api/db/services/dialog_service.py`, `api/db/services/vision_toggles.py`;
  - new: `test/unit_test/api/db/services/test_rc230_revision_stream.py` (14 pins);
  - closure: introduced 0, resolved 0, residue unchanged;
  - `tests_required`: 83 files.
- Between their previous vendored commits (`606afdaa5`, `22bb64331`) and `ef1a26db7`, the fork diff of the two
  files contains only `ef1a26db7`. All 3 vendored blobs are sha256-equal to `git show ef1a26db7:<path>`.
- `test_vendor.py`: new `RC230_COMMIT`. `PER_FILE_COMMITS` moves `dialog_service.py` from `RC232A_COMMIT` and adds 2
  entries.
- Lab reach:
  - U1-U3 run on the lab's fork chat route, chat REST session completions (register RC-230, "Lab review r1").
  - `answer_revision_enabled` is API-only. The lab web has no control for it; the key is pinned in
    `chat-settings-save.test.tsx:148, :278`. The r1 review brief said the web exposes it, which was wrong; none of
    the review's conclusions rest on it.
  - No lab Go or web code reads `answer_revision_enabled` or `revised_answer`.
  - No lab-owned sidecar code constructs `VisionToggleState` or reads the changed lines.
- Failure state: if any check below fails, nothing is merged; if the recreate or verify fails, the merge is reverted
  and the services are recreated on the previous tree.

## Evidence

| Check | Result | File |
|---|---|---|
| `vendor_tool.py verify` | verified, 1369 files | — |
| `vendor_tool.py provenance --source ragflow_p1` | 1369 checked; 3 files at `ef1a26db7` | `provenance.txt` |
| Host pytest `test_canonical.py test_vendor.py` | 104 passed, 8 skipped | `host_pytest.txt` |
| `forktest.sh`, before (main checkout; 75 files) | 7 failed, 1620 passed | `forktest_before.txt` |
| `forktest.sh`, after (worktree; 76 files) | 7 failed, 1634 passed; failure set identical | `forktest_after.txt`, `forktest_*.failed` |
| The 8 `tests_required` files that import `api.apps`, with `--lab-services`, before and after | none can run in either run | `forktest_services_*.txt`, `forktest_sse_timeout_*.txt`, `services_collection_errors.txt` |
| Sidecar lab-runtime suite (`rc144_lab_port_20261118/run_sidecar_wt.sh`, worktree) | 41 modules, counts identical to RC-232a's per module; only `test_q1e_window` fails (19, pre-existing) | `sidecar_suite/` |
| pyright (lab config), worktree | 6 errors, 10 warnings; the same errors as RC-232a's worktree baseline (unresolved imports in untouched files) | `pyright.txt` |

Notes on the rows:

- **forktest file lists.** Both runs are `tests_required` minus the 8 files that import `api.apps`, plus
  `test_openai_stream_no_duplicate.py`, which prod named as a moved test. The before run also omits the new pin file.
- **forktest after.** The extra 14 passes are `test_rc230_revision_stream.py` (14 collected, 14 passed). These moved
  tests all collected and passed:
  - `test_dialog_service_final_answer.py` (90);
  - `test_evidence_unit_stage2_inv231.py` (39);
  - `test_rc209_answer_tail.py` (6);
  - `test_rc232a_quote_off_grounded.py` (29);
  - `test_openai_stream_no_duplicate.py` (13).
- **The 7 failures** are pre-existing and environmental:
  - `test_vision_toggles` ×2 read the fork's `web/`, which is not vendored;
  - `test_settings_prodbug_fixes` ×3;
  - `test_text_sparse_inv172` ×2.
- **The 8 `api.apps` files.** They fail collection in the forktest image with the RC-142 class (`KeyError: 'api.apps'`,
  `NameError: manager`), as in the RC-144 and RC-211 ports. A collection error stops the whole run, so the files
  were also tried alone. `test_sse_response_timeout.py` alone fails the same way, and `test_ingest_prodbug_fixes.py`
  fails with `NameError: manager`. The SSE keepalive, liveness and timeout pins therefore did not run, before or
  after. This is review r1 F3.

## Review

sol r1 (`review_sol_r1.md`, Codex gpt-6.2-sol): SHIP WITH FIXES, with no code change.

- Q1: the vendored set is complete. Every closure file the new pin needs is vendored and fork-equal, and
  `PER_FILE_COMMITS` is consistent with the manifest.
- Q2: no lab-owned path breaks. A suppressed turn emits the shape of invariant 194 (one delta, then the final), and
  U3 changes only the text that TTS speaks.
- Q3: the evidence is consistent with no regression.
- F1 (Low, accepted fork design): with both faithfulness and revision on, a text-only stream turn makes one
  non-stream `LLMBundle.async_chat` call, which reports liveness only once, when it returns. A generation that runs
  past the Go relay's silence bound (`chat_fork_stream.go:181-187`) ends `silent`, and the answer is not saved.
  - This is D-1 (a) behaviour (`design_RC230.md`). The lab side is RC-243's: a producer-side heartbeat reaches the
    lab through the vendor.
  - It is a known lab limit, not fixed here.
- F2 (Low): a strict-replay chat-stub fixture recorded before RC-230, for a text turn with both flags on, would no
  longer match, because the request now carries `stream`. None exists under `harness/`, and revision is off by
  default. Not fixed.
- F3: recorded above. The 8 files cannot run in this harness (RC-142 class).
- Impact-check gap: CodeGraph was not initialized for the worktree, so the reviewer used literal search and read
  the paths.

## Deploy

2026-11-22 12:20Z.

- Preflight: 0 active `ingestion_task` rows (COMPLETED, FAILED and STOPPED only). The only `task` rows between 0
  and 1 are the 3 idle `visual_graph_due` markers.
- Merge `2be75b00c` into the main checkout, then at once
  `docker compose -f docker/compose.go-app.yml up -d --force-recreate api ingestor admin`.
- In each container:
  - `vendor_tool.py verify` → verified, 1369 files;
  - `/sidecar/manifest.json` sha256 equals the repo's (`3b364f71245b…`);
  - 0 restarts.
- Retrieval smoke 3/3 (Psychology, music, TCM): http 200, code 0, 30 chunks each (`deploy/retrieval_smoke.txt`).
- RC-232a stub turns re-run (`rc209_232a_vendor_20261121/e2e_rc232a.py`, nothing paid; `deploy/e2e_rc232a/`). All 6
  cases equal RC-232a's deploy run in status, answer length, markers, notice, tail, delta count and Stage-2 prompt
  rules.
- Logs since the recreate (`deploy/logs_*.txt`): 0 `byte drift|traceback|panic`, 0 error lines in api, ingestor and
  admin.
- Not verified live:
  - U1-U3. No lab dialog enables revision, and the stub chat is multimodal, so it already takes the suppressed
    shape. Covered by the 14 vendored pins.
  - The main checkout carried the vendored files for about 3 minutes before the recreate (11:0xZ, reverted and redone
    in the worktree). Any byte-drift line in that window was lost with the recreated containers' logs. 0 ingestion
    tasks were running then.
