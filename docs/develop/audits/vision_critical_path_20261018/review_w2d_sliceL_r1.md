# Review W2d slice L r1 (e15acb154, parent 0321f94a3)

Reviewer: codex gpt-6.1-sol (profile: default); raw output /tmp/claude-1000/-home-jo-rf-ragflow-go/1a34df31-7f8c-4660-895d-68bf28f95279/scratchpad/codex_sliceL_r1.out (exit 0, tree untouched). Every finding re-verified in-model against the code; one finding added by the in-model pass (Codex missed it).

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | go_lab_rebase_prompt.md:1684 (L30 pins) | `TestChatCompletions*RefusesForkChatByName` matches no test: W2d deleted TestChatCompletionsStreamRefusesForkChatByName and ...NonStream... (chat_fork_test.go diff). Pins must exist. | Replace with `TestChatCompletionsUnservedForkChatRefusesBeforeAnyWrite`; add `TestChannelMessageRefusesForkChatBeforeTheSession` | VERIFIED (in-model; Codex missed) |
| 2 | Low | go_lab_rebase_prompt.md:2250 | Outcome code written `gateway_refused`; code is `gateway_refusal` (route/answers.go:229, forkanswer.FailGateway). `gateway_refused` is the index sidecar's text. | `gateway_refusal` | VERIFIED |
| 3 | Low | go_lab_rebase_prompt.md:2235 | Refusal list names `meta_data_filter` auto/semi-auto; emitted code is `meta_data_filter_auto` (answers.go:167, chat_fork.go:342). | `meta_data_filter_auto` (method auto or semi_auto) | VERIFIED |
| 4 | Low | go_lab_rebase_prompt.md:1626-1628, :2229-2231 | Text says "without answer workers → ErrForkChat"; forkRoute (chat_fork.go:109-120) checks unserved → spelling → mixed → no workers, so with workers 0 a misspelled or mixed dialog on the served route gets `lab refused dataset_id_spelling` / `fork_profile`, not ErrForkChat. | State the order: unserved entry → ErrForkChat; then dataset_id_spelling, fork_profile; then no workers → ErrForkChat | VERIFIED |
| 5 | Low | rfc_go_vision_seam.md:31 | "a revoked membership takes effect on the next turn" reads as a per-turn dataset-membership check; Go rechecks only chat/session Run permission (chat_session.go ~1236-1260); forkRoute and Registry.build do no user-dataset authorization. Matches the fork (dataset access checked at dialog save, chat_api.py:679), so not a regression, but the RFC sentence above it still says "after current user and dataset authorization". | Say: the next turn's chat permission check applies; dataset bindings are authorized when the dialog is saved, as in the fork | VERIFIED (code), Codex rated Medium; downgraded: parity with fork |

## Verified clean
All 38 named L37 pins exist; anchors (Start, AnswerFrame, DecodeTerminal, LabError, Service, Pool.Stream, process.stream, forkRoute, forkRefusals, forkTurn, forkRelay, forkPersist, startForkKeepalive, startForkAnswer) exist; config keys/defaults (queue 2, 120 s, 900 s, 3456 MiB, db_max_connections 4, answer needs query) match fork_sidecar_config.go; ErrForkChat text; 16/64 MiB bounds; keepalive 15 s stop+join; send bounds; outcome order (disconnect → refusal → err+stream deadline → pool map; nil-err terminal served); persist via UpdateByID on final and stream error/generate, failed save → worker_result; rerank_fallback marker; compose chat-stub + answer-db-password; allow_database; refusals in ChatbotCompletion/HandleIncomingMessage before writes; OpenAI via AsyncChat backstop; mutant counts A 28 (24+4), B 56 (48+8), C 46 (33+11+2); B dev 9 and C devs 1/2/9 reflected; C dev 6 superseded by r1 #3 and docs match the current code. No "Gate Q2"/"served from" left in go_lab_rebase_prompt.md.

## Verdict
SHIP WITH FIXES (text-only).
