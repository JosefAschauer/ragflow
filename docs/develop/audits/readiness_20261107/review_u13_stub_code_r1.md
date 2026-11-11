Reviewer: codex gpt-6.1-sol (profile: default), verified and extended by the Claude reviewer
Scope: git -C /home/jo/rf/ragflow_go-stub diff 8f1fbe1d1..18ec56c7e (chat_stub.py, test_chat_stub.py)

## Impact checked
- CodeGraph is initialized in the stub worktree. `codegraph callers`:
  - kind_of: answer_for:215, decide:304/317, script_entry:277, render_toc_fixtures.async_chat:53
  - request_hash: do_POST:412, render_toc_fixtures.async_chat:52
  - user_text: adjudication_members:144
  - content_text: user_text:97, kind_of:165
  - messages_of: user_text, message_text, kind_of
  - action_for: decide:325
  - decide, write and Handler have overloaded names; they were resolved by reading the file.
- Grep for literal consumers: test_canonical_enrich.StubServer (:1596-1625), f_h_acceptance (:82-83, :699-724), oracle_run (:391), make_spec, lab_chat_setup, oracle.sh.
- Stream consumers read: ParseSSEStream (base_model.go:419-442) and HandleStreamingResponse (response_handler.go:79-160). Fork consumer read: _async_chat_streamly (vendor chat_model.py:480-545).

## Findings
F1 Low VERIFIED - chat_stub.py:133-137 + :387: SSE line can exceed Go's 1 MiB cap (no-whitespace token = one piece, ensure_ascii 6x for CJK; 180k CJK -> 1,080,172-byte line).
F2 Low VERIFIED (declared deviation) - chat_stub.py:257/:339: lone surrogate -> invalid UTF-8 in bodies.jsonl; strict read_text() raises for the whole file.
F3 Low VERIFIED - chat_stub.py:339: raw U+2028/U+2029/U+0085 in bodies lines; str.splitlines() (test helper test_chat_stub.py:362) splits one record into 3. Fix in write() only, never in canonical_body (hash input, EXPECTED_STUB multiset).
F4 Low VERIFIED - chat_stub.py:262: `in (None, reply)` uses ==, so "reply": false matches index 0, "reply": true matches 1 (probe: status 500, action http500).
F5 Low pre-existing - chat_stub.py:458-460: DELETE closes log/bodies outside LOCK; in-flight write may log the transcript line and then fail on the body line (ValueError).
F6 Low pre-existing - chat_stub.py:297/:171/:181/:305: non-object JSON body crashes decide (AttributeError) after seq++; record-mode batch_chunks/levels_titles/min() still use raw shapes.

## Verified clean
Framing/sequence/envelope, text preservation, selection/precedence, validation, fail-rule reply, body line == canonical, non-stream bytes unchanged, hash unchanged, consumers additive-only, both writes under one LOCK, script-mode malformed shapes do not crash, pyright errors pre-existing.
Lab suite 30/30 OK. Codex left tracked tree untouched.

## Verdict: SHIP WITH FIXES (all Low; F5/F6 to register)
