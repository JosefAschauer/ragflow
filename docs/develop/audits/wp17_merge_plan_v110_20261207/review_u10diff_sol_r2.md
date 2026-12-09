# U10 diff review, round 2 of 2 (fix round `4d14c88db` on `2a4def0a6`)

Reviewer: codex gpt-6.2-sol (profile: default). Binary: Codex app v0.175.0
(`~/.codex/packages/app-server-daemon/releases/0.175.0-*/bin/codex`), run with `-s read-only`, exit 0. Afterwards
`git status --short` showed only the untracked `.codegraph/` and `.serena/`, and `.serena/project.yml` md5 was
`d6814b433ff906ebda80e2aa1a5791a7` (unchanged). The reviewing agent re-checked Codex's two findings (F1, F2) against the
code. F3 and F4 are the agent's own. Citations the agent did not open are marked "per Codex".

Scope: `git -C /home/jo/rf/ragflow_go-wp17 show 4d14c88db` (5 files, 158+/9-). Read-only.

## Impact checked

| Symbol | Tool | Callers / readers |
|---|---|---|
| `connectionClass` | codegraph callers (0 indexed callers), read | only in `Client.send`: `connector.go:188` (Do error, after the `timeout` check) and `:197` (body read) |
| `StatusError.Error` | codegraph callers | no direct calls (reached via `error`). Typed `.Status` readers in chunkstore.go, vision.go, docengine.go are unchanged (per Codex). |
| `Client.send` | codegraph callers | `request` connector.go:153 (43 callers, codegraph count), `targets` chunkstore_search.go:211, `ListCollections` vision.go:49, `Ping` docengine.go:71, tests |
| `RequestError` | codegraph callers | sole constructor `send` (connector.go:180) |
| Syncer reach | codegraph callers, read | `PruneRunner.Run` (prune_runner.go:95) -> `SyncPruneService.DeleteStale` -> `DeleteDocument` -> `deleteDocEngineData` (document_crud.go:615, `%w` at :632; callers `deleteDocumentFull` :406, `RemoveDocumentKeepFile` :481) -> `DeleteChunks` (fails at its `GET .../exists`) -> `send`. `task_worker.go:196-197` passes the error to `maxTaskRetries`, `taskErrorClass` (-> `isTransientSyncError`, transient_error.go:61-85, untouched) and `syncTaskErrorMessage` (task_worker.go:271-276, `err.Error()` persisted to the sync log; that text now carries only the fixed tokens and the stdlib status text) |
| Other text matchers | literal grep, ruled out by reach | `common.IsTransientError` (callers `genJSON`, compiler `Chat`: LLM), `embedder.go:isRetryableErr` (Embed), `extractor.go:isRetryableLLMError` (LLM), `handler/memory.go:207/259/383` (case-sensitive `"not found"`; StatusText gives `"Not Found"`, so no change even if reached), `dify_retrieval_handler.go:364` (`not_found`, read), `knowledge_compiler_wiring.go:1202` `isMissingVectorFieldMappingError` (body per Codex), `pipeline.go:456` `formatComponentFailure` (per Codex), infinity/opengauss/oceanbase/vastbase (other engines), `clawhub.go:600` (CLI). No decision changes. |

## Findings

Index: F1 Medium, F2 Low, F3 Low, F4 Low.

### F1 (Medium): §10's body-word row is only partly restored
- UNIT: U10, §10 matrix (last row) and `connector.go:55`.
- VERDICT: the claim overstates the coverage; the code itself stands.
- REASON: the status-text token restores the body-word row only for codes whose standard text contains a classifier literal: 408 (new), 429 and 504 (already covered), and 307 (see F3). Take a non-2xx whose code is outside 307/408/429/500/502/503/504, standard codes included (400, 403, 409, 501, ...), with `timeout`/`temporary`/`too many requests` only in the body. It is now `non_transient` with 3 attempts. `b065f0417` printed the body and gave `transient` with 4. Q11's 599 fixture with body `sentinel temporary timeout` is a concrete case. Two records understate this. The §10 sentence "The status-text token covers whichever code Qdrant uses" is wrong. The open-risk line in `impl_report.md` ("a non-standard code with a timeout body is not transient") covers only part of it.
- EVIDENCE: `connector.go:55-59`; `transient_error.go:74-85`; `git show b065f0417:internal/engine/qdrant/connector.go:48` (`HTTP %d: %s` with the body); `send_errors_test.go:201-206`; go1.27.4 `net/http/status.go` (only 307/408/429/504 contain a literal).
- SCOPE: §10 and the impl_report open-risk line only. Name the codes covered and record body-only classification as a remaining gap. Any added retry mapping belongs in the lab client and needs evidence for the specific status. The classifier stays untouched. Qdrant's real status-to-code mapping is unverified (no source locally).
- STATUS: VERIFIED.

### F2 (Low): L17 overstates the non-2xx rule and leaves out two classes
- UNIT: U10, `docs/develop/go_lab_rebase_prompt.md:882-884` (L17).
- VERDICT: reword L17.
- REASON: "A non-2xx answer is `*StatusError`" is unconditional, but `send` reads the body and checks its size before the status. A non-2xx whose body read fails becomes `*RequestError` (`response read[: connection ...]`). An oversized one becomes the plain oversize error. Also, "A transport, read or reply-decoding failure is `*RequestError`" leaves out the envelope classes `status not ok` and `operation not completed`, both `*RequestError` with a nil cause.
- EVIDENCE: `connector.go:195-204` (order: read, size check, status); `connector.go:211-213` and `:226-234`.
- SCOPE: L17 wording only. Say a non-2xx becomes `*StatusError` once its body is read within the limit, and name the envelope classes (or say "every other failure after the request is sent").
- STATUS: VERIFIED.

### F3 (Low): a 307 without Location now counts as transient
- UNIT: U10, `connector.go:55` together with `transient_error.go:79`.
- VERDICT: record it as accepted. No code change unless the lead wants the suffix limited to 4xx/5xx.
- REASON: `http.StatusText(307)` is `Temporary Redirect`. net/http returns a 3xx without `Location` as a response, not as an error, so `send` builds `*StatusError` "HTTP 307 Temporary Redirect", which matches `temporary`. The result is transient with 4 attempts. In `b065f0417` this depended on the body. The effect is one extra retry, and Qdrant has no known 307 reply. No other status phrase hits a classifier literal.
- EVIDENCE: go1.27.4 `net/http/status.go:123-124`; `net/http/client.go:655-660`; `transient_error.go:79`.
- SCOPE: a record entry in §10, or an optional one-line guard in `StatusError.Error`.
- STATUS: VERIFIED.

### F4 (Low): no pin stops the reset token from being read off the text
- UNIT: U10, `send_errors_test.go:168-189` (Q10).
- VERDICT: add one test cell (optional).
- REASON: only the refused token has a "text without errno" cell. A mutant that takes the reset token from the text (`strings.Contains(cause.Error(), "connection reset")`) survives Q10 and the syncer pin. R4 mutates only the refused branch.
- EVIDENCE: `mutants_r1/R4_refused_from_text/connector.go:67` (refused only); the Q10 cells at `send_errors_test.go:174-183`.
- SCOPE: one Q10 cell, `errors.New("read tcp 192.0.2.7:6333: connection reset by peer")`, expecting `transport` with no token.
- STATUS: VERIFIED.

## Verified clean

- Q1, tokens and leaks: `connectionClass` appends one of two fixed literals, chosen by `errors.Is` on the errno. `StatusError` prints the method, the operation path (base path stripped, pre-existing) and `http.StatusText(code)`. In go1.27.4 that is a switch of literals that returns `""` for unknown codes. The reply's reason phrase is never used. No host, address or server text re-enters `Error()`. The refused, reset (Do and read) and 408 rows are restored. Unexpected EOF, timeout, temporary and `http 429/5xx` keep their earlier routes; `http 500` still matches inside `http 500 internal server error`.
- Q2, other matchers: only the syncer classifier is reached (see Impact checked). Its new hits are 408 (intended) and 307 (F3).
- Q3, pins: Q10 covers both reset phases plus `errors.Is` to the errno, and rejects refused text without an errno. Q11 pins the exact 408/429/599 texts and checks that the body is absent. The syncer pin uses the real `DeleteChunks` and the production `%w` wrapper, and asserts both the class and the budget. The three-tree control is confirmed in the logs: `control_b065f0417.log` 4/4 PASS, `control_2a4def0a6.log` 4/4 `non_transient`, `r1_syncer.log` 4/4 PASS. Each mutant is a single-line diff, and each one bites:
  - R1: Q1 and the syncer refused cell fail.
  - R2: both Q10 reset cells and both syncer reset cells fail.
  - R3: Q11, Q6, GetChunk and the syncer 408 cell fail.
  - R4: the Q10 refused-text cell fails.
- Reset shape in go1.27.4:
  - A real read reset is `*net.OpError{Op:"read", Err: *os.SyscallError{"read", ECONNRESET}}` (`net/fd_posix.go:67-70`, `net/net.go:192`).
  - On the Do path, every wrapper net/http adds unwraps: `transportReadFromServerError` (`transport.go:1105`), `nothingWrittenError` (`:2826`), `"connection broken: %w"` (`:2407`), `"write error: %w"` (`:3098`). The client then wraps the result in `*url.Error`.
  - On the body path, `bodyEOFSignal.condfn` and the readLoop `fn` (`transport.go:2585-2595`, `:3296`) return the error unchanged unless the request was cancelled. `cancelTimerBody.Read` (`client.go:997-1008`) does the same, except when the client timer has fired. Then it replaces the error with `*timeoutError`, which cuts the errno chain, so the class reads `response read` with no token. That error is still `Timeout()` (`transport.go:2954`), so the syncer classes it transient through the `net.Error` branch.
  - The injected chains skip the intermediate wrappers. For `errors.Is` that is equivalent.
  - ECONNRESET is not `Temporary()` (`syscall/syscall_unix.go:134`, `net/net.go:552`), so the token is what makes these errors transient.
- Q4, L17: accurate apart from F2. Correct as written: the tokens, `errors.Is` as their source, the standard status text with no body, the plain oversize and byte-limit returns, the two unchanged pre-request returns, and the pins.

## Tests touched

- `internal/engine/qdrant/send_errors_test.go`: Q1 and Q6 texts updated; Q10 and Q11 new.
- `internal/engine/qdrant/getchunk_missing_test.go`: the 500 text.
- `internal/syncer/qdrant_transient_test.go`: new.

This review did not re-run them. The logs show the full unit tier at 189 ok / 0 FAIL and `build --go` at rc 0.

## Remaining risk (round 2 of 2)

- F1, body-only retry words on codes outside the covered set: a **regression of U10** measured against `b065f0417`/v1.1.0. It was introduced by `2a4def0a6` and partly restored by `4d14c88db`. Codex calls it "pre-existing", which is true only relative to `4d14c88db`. The live Qdrant status mapping is unverified.
- F3, a 307 without Location becomes transient: a **regression introduced by `4d14c88db`**. It is benign (one extra retry), and Qdrant has not been seen to send one.
- F4, a reset token read off the text would not be caught: a **test gap introduced by `4d14c88db`**.
- F2, L17 wording: a **doc inaccuracy introduced by `4d14c88db`**.
- The reset pins inject errno chains instead of a real socket RST. This is a **limit of the new tests in `4d14c88db`**. The stdlib reading above supports the equivalence, with the one `cancelTimerBody` timeout exception noted there.
- From round 1, **pre-existing and recorded**: the closed-port race in the refused cells (r1 F4), and no logging on the oversize and byte-limit returns (r1 F2).

## Verdict

**APPROVE WITH CHANGES.** The code is correct as it stands. Required: reword §10 and the impl_report open-risk line (F1), and reword L17 (F2). Optional: one Q10 cell (F4), and a record note for F3.
