# W2d slice A review r1 (d1f43c69e on 0fda1738e)

Reviewer: codex gpt-6-astra (profile: default), findings verified in-model against source.
Raw Codex output: /tmp/ragflow-go-codex-review-w2dA.out. Tree unchanged after Codex (`git status`: only untracked .codegraph/ .serena/).

## Impact checked
- CodeGraph CLI (Codex) + source reads: Pool.Call -> route.PoolWorker.Retrieve, visioncanonical CallAdmit, forksettings/validate Client.Validate, tests; Pool.Stream -> forkanswer.PoolAnswerer.Stream (via Streamer) + stream_test; Pool.run shared by Call/Stream; process.call -> exchange; process.stream -> relay; watch/settle/stop/killed used by call and stream; stderrGrammar -> spawn/readStderr; Ready.Masked -> spawn, slot log; startForkRetrieval/startForkAnswer -> startServer only; parseForkAnswer -> parseForkSidecarConfig -> ParseDocEngineConfig.
- Method values of Pool.Call/Stream: Serena unavailable to both Codex and this reviewer (no MCP tool exposed); grep `\.(Call|Stream)\b[^(]` over internal/ and cmd/ finds no pool method values (gap: grep, not LSP).

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | internal/forkquery/worker/pool.go:346, process.go:311-313 | A panic in onEvent unwinds through relay/stream/run without w.stop(), without killing the worker and without `l.back <- struct{}{}`; serve() blocks on `<-l.back` forever, the slot is lost and Pool.Stop() hangs in wg.Wait(). | In run: `defer func(){ l.back <- struct{}{} }()` after lease acquisition (or equivalent); in stream: defer a recover-path that kills the process and stops the watchdog, then re-panic. Add a pin: onEvent panics, recover in test, next Stream succeeds on a new pid, Stop returns. | VERIFIED (code read; disclosed by implementer as open risk; no current caller - slice C is the first) |
| 2 | Low | internal/forkanswer/contract.go:155-160 (Terminal.Retire bool), pool.go streamHead.Retire | `"retire": null` passes exactKeys and decodes to false, so CheckTerminal accepts it and the pool does not kill a worker that may be exiting; next request lent to it fails as a crash. canonical_answer.py always writes a bool (Frames.terminal), so not reachable from the current worker. | Reject null/non-bool retire on the raw key (e.g. `*bool` and require non-nil) in DecodeTerminal; pin with `retire: null`. | VERIFIED (Go decodes null into bool as no-op) |

## Verified clean
- Call/call/exchange equivalence after run/watch extraction: admission, request_id check, startup budget, ctx/idle race, dead-lease skip, settle/kill race, cause read after join, post-answer RSS, error mapping - identical to 0fda1738e.
- Stream: retire kill precedes lease return; seq/request-id/kind checks; fatal frame (no request_id) is a protocol error; 16 MiB event vs 64 MiB terminal bound matches MAX_FRAME/MAX_OUTPUT; ctx-end kill; post-terminal RSS; onEvent error kills.
- Decoders vs canonical_answer.py: final/error/refused/boundary key sets, phases {setup,generate}, persist null or {message, reference(null ok)}, rerank_fallback {kind,error}, event {type,request_id,seq,data}; Start frame keys = START_FIELDS, database keys = DATABASE_FIELDS, no password.
- Config: answer needs python/dir and query; db_user stricter than worker identifier; defer order stops answer workers before the retrieval gateway.

## Tests touched
Reviewer run: `go-lab-test.sh -race ./internal/forkquery/worker/... ./internal/forkanswer/... ./internal/server/api/... ./internal/server/config/...` -> all ok (worker 46 s), no DATA RACE. Codex could not run tests (docker socket denied). Mutants not re-run; A-P1, A-P5, A-P7 kill claims confirmed by reasoning.

## Verdict
SHIP WITH FIXES (finding 1 before slice C wires onEvent; finding 2 cheap hardening).
