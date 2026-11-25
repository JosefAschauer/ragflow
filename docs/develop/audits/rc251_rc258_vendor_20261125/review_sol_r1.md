Reviewer: codex gpt-6.2-sol (profile: default)

# Review r1 (TIER regular) — lab/rc251-rc258-vendor 3c3e07efb..e73b8271d

Codex output: /tmp/ragflow-go-codex-review-rc251.out (EXIT 0). Every finding was rechecked against the code by the
Claude wrapper. Tree was unchanged after the run: HEAD e73b8271d, no tracked modifications.

## Impact checked
- forkRefusals: codegraph callers = forkTurn (internal/service/chat_fork.go:163) only. forkTurn's only caller is
  ChatSessionService.ChatCompletions (internal/service/chat_session.go:1274).
- pyTruthy: codegraph callers = forkBoolFlag (:507), forkRefusals (:339..405), forkAttachments (:476,478). The diff
  does not change pyTruthy.
- Body decode: forkTurn -> decodeNumbers (UseNumber, chat_fork.go:151, 550-554). The handler predecode
  (internal/handler/chat_session.go:177) and entity.JSONMap.Scan (internal/entity/base.go:150) use float64.
- Python: reasoning_enabled (vendor dialog_service.py:1258) gates async_chat DeepResearcher (:1576), the follow-up
  retry (:1908) and rag_agent (:5439). run_turn (vision_sidecar/canonical_answer.py:625) sends stream turns to
  async_chat and non-stream turns to rag_agent.
- Other routes: the OpenAI-compatible path (openai_chat.go:608) and the bot path (bot_completion.go:434) set
  kwargs["reasoning"] only for the native pipeline. That pipeline refuses fork datasets through forkGuard
  (chat_pipeline.go:286-295, bot_completion.go:322-325). resolveReasoningLevel (chat_pipeline.go:5176) is the native
  level-5 contract and fork turns never reach it.
- RC-258 key check: Go's presence loop (chat_fork.go:357) matches refused_client_chat_keys, which also refuses by
  presence (vendor api/utils/chat_request_refusals.py).

## Findings

### F1
- UNIT: vendor update completeness (RC-258 tests)
- VERDICT: Medium, VERIFIED (process/contract, not runtime)
- REASON: the vendored test_rc258_refuse_client_tools.py is in tests_required, but its P1 cells exercise
  chat_api.session_completion. chat_api.py is held at base, which has no refusal, so those cells fail by construction.
  The README says an update is complete only when every tests_required file passes, and the run excludes this file.
- EVIDENCE: tests_required.txt:9 lists the file. It is absent from tests_run.txt and present in
  tests_excluded_api_apps.txt. `grep -c refused_client_chat_keys vendor/api/apps/restful_apis/chat_api.py` = 0.
  The test functions sit at test_rc258...py:132, 144 and 158 (P1 chat_api) and 176, 212 (P2/P4 bot_api, should pass).
  vision_sidecar/README.md:300-310 holds the completeness rule. README:312 says api.apps tests run with
  `forktest.sh --lab-services`; it does not say they are excluded.
- SCOPE: audit record only, no code. Run the file with `--lab-services`, deselect the P1 chat_api cells, and record
  the deselection with its reason (chat_api.py held at base, RC-216/RC-243). Do the same for the other 9 excluded
  api.apps files, or record why each is excluded.

### F2
- UNIT: Go pin coverage (TestForkRefusals reasoning cells)
- VERDICT: Low, coverage gap (not a defect)
- REASON: no cell uses a list or object body value, a numeric prompt_config value (float64 decode path), or a
  json.Number value like `0.0` / `1e21`. Codex and the wrapper both traced these cells, and they agree with the fork.
- EVIDENCE: chat_fork_test.go diff hunk at :555-579
- SCOPE: optional extra cells in chat_fork_test.go only.

## Q answers
- Q1: The vendor set is complete. The fork commit file sets are 41ef6466e = bot_api, chat_api, chat_request_refusals,
  test_rc258 + docs/scripts, and 8985087cc = dialog_service, test_rc251 + docs/scripts. Each code file is vendored or
  held at base with a record. The manifest, RC258_COMMIT/RC251_COMMIT and PER_FILE_COMMITS agree. The dialog_service
  pin moved from RC244 to RC251, and the new external_import_roots entry follows the sibling-test pattern. The sibling
  harnesses the new tests import are sha-equal to the fork at 8985087cc: test_dialog_service_final_answer,
  _nonstream_first_event, api/apps/backward_compat.py, api/utils/api_utils.py. Holding chat_api.py at base is sound
  for runtime. Not mirroring RC-258 in run_turn loses defence in depth only: forkTurn is the only path that carries
  a client body to the sidecar, and Go refuses both keys by presence first. Gap: F1.
- Q2: no BLOCK. Every cell matches the fork's reasoning_enabled:
  - present null/false: off
  - 0, 0.0, -0, "": off
  - " 0 " and "0": off
  - 1e21, "0.0", "00", "false", " ": on
  - non-empty list/object: on (fmt.Sprint never yields "0")
  - empty list/object: off
  - json.Number overflow: truthy (Python int / inf is on)
  - NaN/Infinity: Go rejects the body, so the turn is not served
  - U+001C..U+001F padding: Go refuses where Python is off (stricter direction)
- Q3: no lab code still encodes the old rule. The old "body `"0"` refused" rule survives only in dated audit design
  docs (vision_critical_path_20261018/w2d_design.md:681, historical) and in the register's RC-251 "Lab: open" note
  (production_bug_register.md:4800-4805), which should be updated when the lab closes.

## Deploy note (pre-existing plan, not a finding)
New binary + old sidecar: a served body "0" runs DeepResearcher. Old binary + new sidecar: stricter only. Because
the sidecar is bind-mounted, merging first and then deploying the binary gives the safe order.

## Verdict
SHIP WITH CHANGES (F1: record or run the RC-258 test file before calling the vendor update complete; no code change).
