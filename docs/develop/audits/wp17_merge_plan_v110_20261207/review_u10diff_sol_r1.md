# U10 diff review r1 (sol tier): commit 2a4def0a6 on wp17/merge-v110

Reviewer: codex gpt-6.2-sol (profile: default). Every finding below was checked against the worktree by the reviewing agent.
Codex raw output: /tmp/ragflow-go-codex-review-u10.out (EXIT=0, final report at the end). Codex verdict: REVISE.
Reviewing-agent verdict: APPROVE WITH CHANGES (F1 needs a lead ruling; F2-F5 are Low).
Codex left the tree alone: `git status --short` shows only `.codegraph/` and `.serena/`. `.serena/project.yml` md5 is
d6814b433ff906ebda80e2aa1a5791a7, unchanged.

## Impact checked

| Symbol | Tool | Callers, readers, writers |
|---|---|---|
| `Client.send` | codegraph callers (`--file connector.go`) | `request`, `Ping`, `ListCollections`, `targets` + tests (incl. tagged `chunkstore_integration_test.go:63` u7itStore); the 43 callers of `request` are all in `internal/engine/qdrant` |
| `StatusError` | codegraph node/callers + grep for the literal | one construction (connector.go:185); seven `.Status` readers (chunkstore.go:91,164,229,443; vision.go:244,339; docengine.go:543); no reader of `Body`, `Path` or `Method`, inside or outside the package |
| `RequestError` | codegraph + grep | constructed only by `fail` in `send`; no reader of `.Class` outside the package. The other `RequestError` names in the tree (cometapi, cli) are unrelated |
| `logFailure` | codegraph callers | `send` :160 (via `fail`), :184 |
| `ChunkStore.UpdateChunks` | codegraph callers/impact | `forkQdrantRouter.UpdateChunks` via the chunk-store interface, plus tests |
| Type matchers on engine errors | read | `forkrun/enrich_failure.go:72`, `dao/retry.go:105` use errors.As(net.Error) / errors.Is. They still reach `*url.Error` through `RequestError.Unwrap` |
| Text matchers on engine errors | grep (literals) + codegraph/grep reach | **`syncer/transient_error.go:74-84` (upstream at v1.1.0) is reached (F1).** Out of reach: `agentic_rag/agent.go:259` (LLM errors only), `skill_indexer.go:402` (Qdrant `DeleteDocument` returns `unsupported`), `pregel/retry.go:138` (`RetryPredicates`/`RetryPolicyPresets` have no non-test user outside the pregel retry files) |
| Serena | not used | method values: none relevant (send/logFailure are not passed as values) |

## Findings

### F1: Medium, VERIFIED. connector.go:169 and :178; behaviour change the impact step missed (not a literal §7 "Qdrant text" stop)
- UNIT: U10. VERDICT: needs a change or a recorded ruling.
- REASON: the upstream syncer classifier `isTransientSyncError` (internal/syncer/transient_error.go:61-85, present at
  v1.1.0) falls back to matching the lowercased error text. Two of its literals used to match this client's raw errors
  and no longer do. Both errnos are neither `Timeout()` nor `Temporary()` in go1.27.4:
  `syscall.Errno.Temporary` is EINTR/EMFILE/ENFILE/timeout (syscall_unix.go:134-136), and `net.OpError.Temporary`
  treats ECONNRESET as temporary only for `Op == "accept"` (net/net.go:552-565). So the text was their only transient path.
  Losing it moves them from `transient` (4 attempts) to `non_transient` (3 attempts) (transient_error.go:28,33), and
  the persisted `sync_logs.error_class` changes with it.
  | Literal (transient_error.go:74-84) | Before | After | Why |
  |---|---|---|---|
  | `connection refused` | matched (dial error text) | **lost**: text is `...: transport` | ECONNREFUSED is not Temporary |
  | `connection reset` | matched (Do or ReadAll error text) | **lost**: `...: transport` / `...: response read` | ECONNRESET is Temporary only on accept |
  | `timeout` | matched | kept | class text `timeout`, and `Timeout()` through Unwrap |
  | `unexpected eof` | matched | kept | `errors.Is(io.ErrUnexpectedEOF)` through Unwrap (:65) |
  | `temporary` | matched (DNS) | kept | `*net.DNSError.Temporary()` through Unwrap |
  | `http 429/500/502/503/504` | matched | kept | StatusError text keeps `HTTP <n>` |
  | `too many requests` | from a body only | lost only if it sat in a body, and `http 429` still matches | — |
- EVIDENCE (reach): ragflow_server.go:592 runs `engine.InitDocEngine` on the shared server path. backends_default.go:73-76
  builds `qdrant.NewClient` when the doc engine is `qdrant` (the lab's setting). The syncer then goes
  syncer.go:60-61 (`NewSyncPruneService(documentservice.NewDocumentService())`, `docEngine: engine.Get()`,
  document.go:66) → `DeleteStale` (sync_prune_service.go:62-67, returns the error unchanged) → `DeleteDocument`
  (document_crud.go:237-238) → `deleteDocumentFull` (:406, returned unchanged) → `deleteDocEngineData` (:632, `%w`)
  → `docEngine.DeleteChunks` → `send` → task_worker.go:196-197 `maxTaskRetries(err)` / `taskErrorClass(err)`.
  `send` is the package's only HTTP exit (`c.http.Do` at connector.go:163 is the only `.Do(` in non-test code).
- SCOPE: the lab client only (do not edit the upstream classifier). The fix amends the §2.1 class list, so it is a
  lead ruling:
  (a) Errno-derived fixed classes. `connection refused` when `errors.Is(err, syscall.ECONNREFUSED)`, and
  `connection reset` when `errors.Is(err, syscall.ECONNRESET)`, on both the transport path and the response-read path.
  The class strings are lab constants with no host. Add one pin per errno and path, ideally through
  `isTransientSyncError`.
  (b) Accept and record the retry budget drop from 4 to 3 attempts for these two errnos in the syncer.

### F2: Low, VERIFIED. connector.go:172-182
- UNIT: U10. VERDICT: diagnostic gap; conforms to the design.
- EVIDENCE: connector.go:173-174 and :180-181 return without calling logFailure; every other failure return goes through `fail` or :184.
- REASON: the oversize return (:180-181) and the byte-limit return (:173-174) log nothing. An oversized non-2xx answer,
  such as a large 500 page, therefore leaves no status and no body prefix in the log. The design keeps both returns
  plain and does not ask for a log there, but §2.1 says "once per failure".
- SCOPE: optional. Add `logFailure(method, path, resp.StatusCode, "", nil, nil)` before the oversize return, or record the gap.

### F3: Low (informational), VERIFIED. connector.go:84-99, :159-161
- UNIT: U10. VERDICT: not a defect.
- EVIDENCE: logFailure adds `status` only when status != 0 (:86-88); `fail` passes 0; :184 passes class "".
- REASON: response-side RequestErrors (invalid response, status not ok, operation not completed) do not log the HTTP
  status (200). StatusError logs carry no `class`; the implementer recorded that deviation. Q8 does not pin either.
  No diagnostic is lost (2xx is implied), so this is not a defect.
- SCOPE: none required.

### F4: Low, SUSPECTED flake. send_errors_test.go:72-79 (Q1)
- UNIT: U10 pins. VERDICT: theoretical flake.
- EVIDENCE: `srv.Close()` at :75 runs before `c.send` at :81 on the same loopback port.
- REASON: the test closes the httptest listener and then dials its port. If any listener binds that port in between,
  the test gets an HTTP answer instead of a refused dial. The window is tiny and the runner is `--network none`
  (loopback only, one package process). No flaky run was observed.
- SCOPE: optional. Inject the dial error through a transport, as Q2 does.

### F5: Low, VERIFIED. docs/develop/go_lab_rebase_prompt.md:881-883 (L17); :4886-4890 (L108)
- UNIT: U10 docs. VERDICT: wording fix.
- EVIDENCE: the hunks sit under `## L17` (heading :834) and `## L108` (heading :4861). L17 contradicts connector.go:180-181.
- REASON: L17 says "every other failure after the request is sent is `*RequestError`". The oversize return
  (connector.go:181) comes after the send and stays a plain lab-constant error (design §3 row :118). L108 is accurate:
  the payload-batch status is logged, not returned. It does not name the plain-return exceptions, which is acceptable
  in a summary.
- SCOPE: L17 wording, e.g. "... is `*RequestError` with a fixed class (the byte-limit errors stay lab constants)".

## Verified clean

- Q1 (§2.1/§3): every return after `Do` is `fail(...)` (RequestError) or StatusError without Body. Path is the
  operation path before `?` with no base prefix (connector.go:140, :161, :185). The four plain returns (:147, :153,
  :174, :181) are untouched. The order Do → ReadAll → size → status → envelope is unchanged.
  chunkstore_update.go:267-268 is redacted, and the value is logged through logText. No returned text carries
  server, host or address text. `*url.Error`, `*net.OpError` and json errors reach only `Err` and the log.
- Q2 (log): one log per RequestError (`fail`) and one per StatusError (:184). Nothing logs twice inside the client.
  404/409 log at Debug, everything else at Warn. Body and cause go through logText(4096). common.Warn and
  common.Debug are nil-safe (internal/common/logger.go:305-317). The paths that log nothing are listed in F2.
- Q3 (pins): each pin asserts what §6 states. The implementer's mutant summary
  (/home/jo/rf/ragflow-go-lab/build-wp17/u10-work/mutants_summary.txt) shows every named mutant at rc=1 on its pin
  (M1a-M9). By reading, every listed mutant bites. Q3's cleanup order is LIFO, so the handler is released before
  `srv.Close`. The package has no `t.Parallel` and its production code starts no goroutines, so the
  global-logger swap is safe. The rewrite of getchunk_missing_test.go:74-79 keeps the `errors.As` 500 check and adds
  the `boom` absence check. vision_quantization_test.go:162 checks class and cause (M1a_vision is red).
- Q5 (callers): nothing outside the package reads `Body`, `Path` or `Class`. No assertion anywhere expects the old
  text, tagged tiers included (grep). The one reached text-dependent consumer is the syncer classifier (F1).

## Tests touched
send_errors_test.go (new; Q1-Q8), getchunk_missing_test.go (G2 rewritten), vision_quantization_test.go:162 (rewritten).
The reviewer re-ran none of them. Tagged tiers were not run by anyone.

## Verdict
APPROVE WITH CHANGES. F1 is a bounded behaviour change: the syncer retry budget drops from 4 to 3 for ECONNREFUSED
and ECONNRESET. It amends the §2.1 class list, so the lead rules: errno-derived fixed classes, or accept and record. F5 is a one-line doc fix. F2 and F4 are optional, and F3 is informational.
