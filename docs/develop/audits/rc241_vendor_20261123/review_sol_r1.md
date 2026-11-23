# RC-241 vendor review, round 1 (commit 6e4170b57)

Status: DONE. Reviewer: codex gpt-6.2-sol (profile: default), exit 0, raw output in session scratchpad codex_rc241_sol_r1.out. Verdict SHIP.

## Reviewer-side verification (in-session)
- 4 vendored blobs sha256 == `git -C /home/jo/rf/ragflow_p1 show c6a22f151:<path>`; equal to manifest.json and PER_FILE_COMMITS hashes.
- async_chat (dialog_service.py:1257) binds `toggle_state = load_toggle_state(dialog)` at :1332, before the new read at :2274.
- VisionToggleState is `@dataclass(frozen=True)`; only explicit construction outside the loader is keyword-based (test_dialog_service_prompt_sanitization.py:790); test_rc209_answer_tail.py:54 uses dataclasses.replace on the real state. New field has a default: no break.
- Lab non-vendor refs to the key: web schema z.boolean() (chat-llm-setting-schema.ts:32, default false :54), docker/config_go/tcm-models.staged.json:140 (false). No Go reader in internal/.
- Go chat create/update (internal/service/chat.go:1126 validateChatLLMSetting) validates numeric fields only; the key is passed through unvalidated. Not a lab writer of ints; only an external API caller could store 1.
- forktest before/after: identical 7 FAILED set; passed 1701 -> 1722 (+21 = 7 + 14 new parametrised cells).

## Impact checked (Codex, CodeGraph CLI impact/callers/callees succeeded)
- VisionToggleState: built only by load_toggle_state; keyword construction at test_dialog_service_prompt_sanitization.py:790; dataclasses.replace at test_rc209_answer_tail.py:53. Compatible (new field defaulted).
- load_toggle_state: sole runtime caller async_chat (dialog_service.py:1332).
- _coerce_bool: sole caller load_toggle_state; body unchanged; new call vision_toggles.py:129.
- async_chat: vendored chat/OpenAI APIs, conversation service, channel handler, rag_agent, tests; lab canonical_answer.py:645 passes the stored dialog through and reads no attribution key. Coerced value feeds dialog_service.py:2917, :3415, :3619, :3695, :3987, :4237.

## Findings
| UNIT | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|
| Q1 vendor set + closure | PASS | 4 blobs fork-equal at c6a22f151; manifest + PER_FILE_COMMITS hashes agree; imports unchanged; new pins use existing helpers and the existing prompt flag | sha256 check (this review); vendor_tool verify 1370; test_vendor.py:321-331; vision_grounded_answer.md:129 | none |
| Q2 lab callers | PASS | no lab-owned path reads the key raw or constructs the state positionally | grep internal/, web/src, vision_sidecar/*.py, harness; canonical_answer.py:645 | none |
| Q3 non-bool writers | PASS (note) | no checked-in lab writer/seed/default stores a non-bool; Go create/PUT/PATCH pass a client JSON number through (validateChatLLMSetting chat.go:1126 checks numeric fields only), which now resolves to False by the fork's deliberate contract | chat.go:605, :1006, :1126; schema.ts:32; tcm-models.staged.json:140; sdk ragflow.py:163 | none (fork-intended) |

## Side note
- An untracked `.serena/` directory appeared in the worktree during the Codex run (Serena MCP project init); not part of the commit.
