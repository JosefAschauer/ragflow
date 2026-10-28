# inv-199a diff review r1 (673a520bb vs 3911a152c)
Status: codex gpt-6-astra running (default profile); own verification in progress.
## Findings (incremental)
(own pass, before codex returned)
- O1 Medium VERIFIED: internal/service/chat_fork_stream.go:302-316 forkPoolFailure has no case for worker.ErrQueueTimeout (pool.go:347) -> falls to FailWorker ("the query worker did not answer"); design L11 (inv199a_design.md:76) expects today's busy/deadline answer. No service-level pin. Fix: map ErrQueueTimeout to FailDeadline (or FailBusy) + pin in TestForkPoolFailure table (chat_fork_stream_test.go:299).
- O2 Low VERIFIED: internal/forkanswer/contract.go:337-344 DecodeDraining re-marshals map[string]json.RawMessage with json.Marshal, which HTML-escapes <,>,& inside RawMessage strings; on a drain timeout the client receives data with <think> etc. instead of the worker's bytes (byte-preserving relay contract broken on that path; JSON-equivalent). Fix: json.Encoder with SetEscapeHTML(false) or keep the raw fields.
- O3 Low VERIFIED: docs/develop/audits/vision_critical_path_20261018/w2d_design.md:355-358,757 still state answer timeout 900 s and the strict key list without queue_timeout/drain_timeout (r1 #4 asked for the §6.3 text update).
(codex gpt-6-astra default profile returned, exit 0, SHIP WITH FIXES; output /tmp/ragflow-go-codex-review-inv199a-diff-r1-16f899.out)
- C1 = O1 (Medium, VERIFIED) queue timeout -> FailWorker.
- C2 Low VERIFIED: internal/forkanswer/contract.go:276-292 DecodeBound accepts "idle_timeout": null (encoding/json leaves float64 at 0; exactKeys only checks presence) -> relay stops the outer cap and extends the delegation 100 years. Fix: decode into *float64 and require non-nil (same for keepalive_interval for clarity). Pin: malformed-frame cell.
- O2 confirmed by host go run: json.Marshal of RawMessage emits <think>a&b.
Tree: worktree status unchanged except untracked .serena/ (appeared during review; tool state, not a source change). HEAD moved to cde80399a (another session, test+doc only); scope stays 673a520bb. Main checkout unchanged.
- C2 re-verified by host go run: DisallowUnknownFields decoder returns <nil>, IdleTimeout 0 for null. keepalive_interval null is rejected by the >0 check.
- L3 (non-stream FailSilent) withdrawn by design am. 15 (inv199a_design.md:134), per r1 #9 / r2 #9: no finding.
- queue_timeout <= timeout not enforced (r1 #4 "?"): harmless (outer cap fires first -> FailDeadline); dropped.
Verdict: SHIP WITH FIXES (O1 required; C2, O2, O3 Low).
