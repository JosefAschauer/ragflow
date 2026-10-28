# inv-199a diff review r2 (673a520bb..6dd35f836)
Status: codex gpt-6.1-sol running (default profile); own verification in progress.
## Findings (incremental)
(own pass, before codex returned)
Impact (codegraph CLI callers): forkPoolFailure <- forkRelay (chat_fork_stream.go:63, stream + non-stream); DecodeBound <- PoolAnswerer.Stream (contract.go:392); DecodeDraining <- Stream, TestDecodeDrainingKinds; DecodeTerminal <- DecodeDraining, CheckTerminal (pool terminal check), Stream, TestDecodeTerminal. ErrQueueTimeout: only pool.go:347; QueueTimeout set only for the answer pool (server/api/fork_answer.go:72).
- r1#1 RESOLVED: ErrQueueTimeout (bare, pool.go:347) reaches default branch of forkRelay (streamCtx not cancelled at 900 s < 3600 s cap) -> forkPoolFailure -> FailDeadline; matches L11 ("busy/deadline"); table row pins it.
- r1#2 RESOLVED: *float64 + nil check; strictDecode/DisallowUnknownFields unaffected by pointer fields; keepalive nil also refused.
- r1#3 PARTIAL -> R2-1 Low VERIFIED: contract.go:341-348 Encoder with SetEscapeHTML(false) still escapes U+2028/U+2029 inside RawMessage (host probe go1.27.1: raw U+2028 ->  ). Worker encodes with ensure_ascii=False (canonical_query.py:115), so an answer containing U+2028/2029 relayed on the drain-timeout path differs in bytes from the worker's (JSON-equivalent; client sees same string). The comment "The worker's bytes stay as written" overstates. Fix: build the terminal without re-encoding (e.g. splice "type"/"retire" into the original bytes, or decode Terminal from frame then set Type/Retire), or narrow the comment. Whitespace compaction is moot (worker writes compact separators).
- Trailing newline: TrimSuffix correct; harmless either way (strictDecode Token skips whitespace -> EOF).
- r1#4 RESOLVED (doc parenthetical + §6.3 superseded note).
- Worker cell setup-fallback SOUND: RerankFallbackRecorder (canonical_query.py:573) is a root logging.Handler with a shared list (not thread-local), emit runs synchronously in the thread_pool_exec thread before the raise; run_turn resets before get_by_id (canonical_answer.py:530,554) and does not take on the error path, so canonical_answer.py:361 pre-drain take is the only place they reach draining; pins P4 (a final's records are already taken in run_turn at :645/:654).
(codex gpt-6.1-sol default profile returned, exit 0, verdict SHIP, no findings; output /tmp/ragflow-go-codex-review-inv199a-diff-r2-16f899.out)
- Codex agrees on r1#1-#4 resolved and setup-fallback cell sound; it missed R2-1 (U+2028/2029). R2-1 kept: VERIFIED by host probe.
Tree: git status unchanged (only untracked .codegraph/ .serena/), HEAD 6dd35f836.
Verdict: SHIP (R2-1 Low, optional; no regression vs r1 json.Marshal, which escaped these too).
