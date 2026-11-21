# RC-209 + RC-232a lab port — vendor fork `606afdaa5` (invariants 250, 251), 2026-11-21

Register RC-209 "Lab" and RC-232a "Lab" (prod deployed 2026-11-20). Design: `design.md`. Rebase prompt L79 (L71 and
L76 amended). Branch `lab/rc209-232a-vendor` in the worktree `/home/jo/rf/ragflow_go-rc209`.

## Unit

- `vendor_tool.py update --commit 606afdaa5` with 11 paths: updated 8, new 3; closure introduced 0, resolved 0,
  residue unchanged (`update_606afdaa5.json`); `tests_required` 173 files.
- `test_vendor.py`: `RC232A_COMMIT`; `PER_FILE_COMMITS` moves `dialog_service.py` (from `RC211_COMMIT`),
  `answer_faithfulness.py`, `generator.py`, `test_dialog_service_final_answer.py` (from `RC144_COMMIT`) and adds 7
  entries (11 at `RC232A_COMMIT`).
- No lab line pins move (design "Hard facts").
- Lab reach: RC-232a is live on the fork chat route (`quote` from the client body or `prompt_config.quote`). RC-209's
  `openai_api.py` hunk is not on a lab runtime path (Go owns the OpenAI route and refuses fork chats); its
  `dialog_service.py` half adds `answer_tail` to a streaming final, which Go relays opaquely.
- Failure state: any check below failing, or a recreate/verify failure → nothing merged, or the merge reverted and the
  services recreated on the previous tree.

## Evidence

| Check | Result | File |
|---|---|---|
| `vendor_tool.py verify` | verified, 1368 files | — |
| `vendor_tool.py provenance --source ragflow_p1` | 1368 checked; 11 files at `606afdaa5`, 10 at `1d2360ebc` | `provenance.txt` |
| Host pytest `test_canonical.py test_vendor.py` | 104 passed, 8 skipped | `host_pytest.txt` |
| `forktest.sh` on `tests_required` minus the 11 that fail collection without services, before (main checkout, without the 2 new pin files; 162 files) | 24 failed, 3068 passed | `forktest_before.txt` |
| The same, after (worktree; 164 files) | 24 failed, 3111 passed: +43 = 8 new cells in `test_openai_stream_no_duplicate.py` (5 → 13) + 6 + 29 new pins; failure set identical | `forktest_after.txt`, `forktest_*.failed` |
| Sidecar lab-runtime suite (`run_sidecar_wt.sh`, worktree) | 41 modules, test counts identical to RC-211's per module; only `test_q1e_window` fails (19, pre-existing, as in RC-211); `test_vendor` 58 OK (skipped 4) | `sidecar_suite/`, `sidecar_suite_summary.txt` |
| pyright (lab config), worktree | 6 errors, 10 warnings, identical to RC-211's worktree run (worktree-only unresolved imports in untouched files); main checkout after the merge: 0 errors, 0 warnings (`deploy/pyright_main.txt`) | `pyright.txt` |

The 24 failures before and after are in files this change does not touch: pre-existing.

## Review

- sol r1 (`review_sol_r1.md`, Codex gpt-6.2-sol): SHIP WITH FIXES; the reviewer agent's own verdict SHIP. Vendored set
  complete (all 11 by sha256 against the fork; no missed closure); lab-reach claims (a)-(c) and "no lab code depends on
  the changed behaviour or lines" confirmed.
  - F1 (Low, recorded, not fixed): `answer_tail` repeats notice text already in `answer`, so a streaming final within a
    few hundred bytes of `MAX_EVENT` (16 MiB, `canonical_answer.py:897`) now exceeds it and ends as a boundary. The
    same cap already cuts any final of that size; a fix would be lab code at the transport boundary for a
    sub-kilobyte shift. Recorded in L79.
  - Pre-existing, noted: `harness/w2a_step0.py:86` `GAP_MESSAGES` "Grounding gaps (ungrounded batches dropped)" matches
    no log line of the vendored `dialog_service.py` (before or after), so that harness gap check never fires. Harness
    only, closed measurement; not a prod defect.

## Stub end-to-end (`e2e_rc232a.py`, nothing paid)

Chat `966f337e` (TCM, answer and grounding model `lab-chat-stub`, script mode), the grounded Stage-2 route. "Off rule"
is the `citations_off`-only line of `vision_grounded_answer.md` ("Write the answer without citation markers…") in
the Stage-2 request the stub received.

Before (current lab, `e2e_before/`):

| Case | quote | Stage-2 prompt | markers | notice | final `answer_tail` |
|---|---|---|---|---|---|
| Q0 plain / stream | on | cite rules, no off rule | 5 / 5 | — | no |
| Q1 plain / stream | off | cite rules, no off rule | 0 / 0 | — | no |
| L0 stream (loop) | on | cite rules | 5 | yes | no |
| L1 stream (loop) | off | cite rules | 0 | yes | no |

After (deployed lab, `e2e_after/`):

| Case | quote | Stage-2 prompt | markers | notice | final `answer_tail` |
|---|---|---|---|---|---|
| Q0 plain / stream | on | cite rules, no off rule | 5 / 5 | — | no |
| Q1 plain / stream | off | **off rule, no `[ID:` rule** | 0 / 0 | — | no |
| L0 stream (loop) | on | cite rules | 5 | yes | no |
| L1 stream (loop) | off | **off rule, no `[ID:` rule** | 0 | yes | no |

- RC-232a observed live: with `quote:false` the grounded Stage-2 request renders `citations_off`; the quote-on control
  is unchanged. Status 200 everywhere; answer lengths equal to the baseline.
- RC-209 `answer_tail` not observed live, by design of the route: on this chat every stream turn (before and after)
  sends exactly one delta, i.e. the multimodal grounded answer runs on the suppressed-stream path
  (`suppress_stream_for_verifier`, `dialog_service.py` ~4219) and `_finished_answer_events` sends the decorated text
  as a delta, so `decorate_answer` runs without `streaming_final` and sets no tail (line 4161, "other modes send the
  decorated text as a delta"). The tail is set only on the token-stream path (line 4260), which the stub chat does not
  take. Covered by the vendored pins (`test_rc209_answer_tail.py` 6, the 8 new `test_openai_stream_no_duplicate.py`
  cells) in forktest; and the lab's OpenAI route, the consumer of the tail, does not serve fork chats.

## Deploy (2026-11-21 11:44Z)

- Preflight: 0 active `ingestion_task` rows; `task` rows only the 3 idle `visual_graph_due` markers.
- Merge `b20c44085` into the main checkout, then at once `docker compose -f docker/compose.go-app.yml up -d
  --force-recreate api ingestor admin`.
- In each container `vendor_tool.py verify` → verified, 1368 files; `/sidecar/manifest.json` sha256 equals the repo's
  (`260360a7b25e…`); 0 restarts.
- Retrieval smoke 3/3 (`w6_f2_gap_20261120/g9_smoke/smoke_retrieval.sh`: Psychology, music, TCM: http 200, code 0,
  30 chunks each; `deploy/retrieval_smoke.txt`).
- RC-144 stub turns re-run (`rc144_lab_port_20261118/e2e/e2e_rc144.py … after`, nothing paid; `deploy/e2e/`): all six
  cases equal to RC-211's deploy run (status, answer lengths, notice on E1 only, stub requests/hits 5/5 and 2/2, 0
  misses); differences are timestamps and ids only.
- RC-232a stub turns: above (`e2e_after/`).
- Logs since the recreate (raw; `deploy/logs_*.txt`, passwords redacted by the app): 0 `byte drift|traceback|panic`,
  0 error lines in api, ingestor, admin. pyright (main checkout) 0/0.
- Not verified live: RC-209's `answer_tail` (route reason above); a dialog with `prompt_config.quote=false` (the
  client-body `quote:false` drives the same `citations_requested` conjunction).
