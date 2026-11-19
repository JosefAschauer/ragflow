# RC-210/212 + RC-211/218 lab port — vendor fork `1d2360ebc` (invariants 243, 245), 2026-11-19

Register RC-211 "Lab follow-up" (prod deployed 2026-11-19, record `9d4ee29b7`). `chat_model.py` at `1d2360ebc` also
carries RC-210/212 (`4fba706e6`, invariant 243), so this unit closes the lab side of RC-210, RC-211, RC-212 and RC-218.
Design: `design.md`. Rebase prompt L76 (L71 amended).

Branch `lab/rc211-vendor` in the worktree `/home/jo/rf/ragflow_go-rc211` (the main checkout's `vision_sidecar` is
bind-mounted live).

## Unit

- `vendor_tool.py update --commit 1d2360ebc` with the 8 code files and 3 pin files: updated 8, new 3; closure
  introduced 0, resolved 0, residue unchanged (`update_1d2360ebc.json`); `tests_required` 192 files.
- `test_vendor.py`: `RC211_COMMIT`; `PER_FILE_COMMITS` moves `chat_model.py`, `llm_service.py`, `dialog_service.py`
  from `RC144_COMMIT` and adds 8 entries (5 code files from the base, 3 pin files).
- Line pins: `llm_service.py` gained one import line, so the q1e usage lines move +1
  (`harness/q1e_prod_retrieval.py`, `test_q1e_prod.py`, the reason text in `harness/q1e_driver.py`).
- Failure state: any check below failing, or a recreate/verify failure → nothing merged, or the merge reverted and the
  services recreated on the previous tree.

## Evidence

| Check | Result | File |
|---|---|---|
| `vendor_tool.py verify` | verified, 1365 files | — |
| `vendor_tool.py provenance --source ragflow_p1` | 1365 checked; 11 files at `1d2360ebc` | `provenance.txt` |
| Host pytest `test_canonical.py test_vendor.py` | 104 passed, 8 skipped | `host_pytest.txt` |
| `forktest.sh` on `tests_required` minus 11 files that fail collection on `api.apps` config, before (main checkout, without the 3 new pin files; 178 files) | 26 failed, 3150 passed, 1 skipped | `forktest_before.txt` |
| The same, after (worktree; 181 files) | 26 failed, 3219 passed, 1 skipped: +69 = 35 + 6 + 28 new pins; failure set identical | `forktest_after.txt` |
| The 11 with `forktest.sh --lab-services` (10 of them; the 11th was found after) | collection fails in both trees (`api/apps/__init__.py` route import), identical before/after | `forktest_labsvc_*.txt`, `collection_needs_services.txt` |
| Sidecar lab-runtime suite (`run_sidecar_wt.sh`, 41 modules, worktree) | 40 OK; `test_q1e_window` 19 failures, the same 19 as the RC-144 run (pre-existing); per-module counts equal RC-144's except `test_vendor` 58 (RC-214/216 additions) | `sidecar_suite/`, `sidecar_suite_summary.txt` |
| pyright (lab config), worktree | 6 errors, all in files this change does not touch (worktree-only unresolved imports, `probe.py` `_body`), as in RC-224; rerun in the main checkout after the merge | `pyright.txt` |

The 26 failures before and after are in files this change does not touch (structure merger, text sparse, metadata
write path, settings prodbug fixes, structure rows): pre-existing.

## Reviews

Codex was unusable on both accounts (workspace spend cap; work-account token refresh failed), so both passes are the
reviewer agent's in-model fallback, not gpt-6.1-sol / gpt-6-astra.

- Diff + design (`review_sol_diff.md`): SHIP WITH FIXES. Manifest, `PER_FILE_COMMITS` and line pins consistent with
  the fork bytes; no missed closure. F1 (the w2a harness does cancel: `wait_for` turn deadline), F2 (the RC-210 pin
  file also carries `16c045cda`, an ancestor), F3 (30, not 31, files stay at `488e7379c`): all wording, folded.
- Seam (`review_astra_seam.md`): SHIP. No change to `TurnTasks.unclean` / `drain` outcomes: on the only drained route
  (non-stream `rag_agent … break`) no changed generator is alive; `_close_stream`'s cancel re-raise turns a swallowed
  timeout cancel into the same `TimeoutError` as before. Gap noted: the `test_a19b_*` pins drive a scripted fake, not
  the vendored close chain.

## Deploy (2026-11-19 16:53Z)

- Preflight: 0 active `ingestion_task` rows; `task` rows only the 3 idle `visual_graph_due` markers.
- Merge `d04d36fdf` into the main checkout, then at once `docker compose -f docker/compose.go-app.yml up -d
  --force-recreate api ingestor admin`.
- In each container `vendor_tool.py verify` → verified; `/sidecar/manifest.json` sha256 equals the repo's
  (`b1ee36b9c754…`); 0 restarts.
- Retrieval smoke 3/3 (Psychology, TCM, music: code 0, 30 chunks each; `deploy/retrieval_smoke.txt`).
- Stub end-to-end turns (`rc144_lab_port_20261118/e2e/e2e_rc144.py … after`, nothing paid; `deploy/e2e/`): all six
  cases (E1–E3, plain and stream) equal to the RC-144 run: status 200, the repetition notice on E1 only, the same
  answer lengths, the same stub request shapes, 0 stub misses.
- Logs since the recreate (raw, not RTK-summarised; `deploy/logs_*.txt`, passwords redacted by the app): 0
  `byte drift|traceback|panic`, 0 error lines in api, ingestor, admin. pyright (main checkout) 0/0
  (`deploy/pyright_main.txt`).
- Not verified live: a consumer close mid-stream, a mid-stream retry, the LiteLLM, Google and tool-stream owners, and
  the agent/provider early exits. The stub path does not reach them; the vendored pins and production's mutants cover
  them.
