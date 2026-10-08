# Review: Q1-d1 fix-review fixes (`f90486e58`) and Q1-d2 part 1 (`2a7f12873`)

Reviewer: codex gpt-6.1-sol (profile: default). Read-only `codex exec -s read-only`, exit 0, six findings, log
`/tmp/ragflow-go-codex-review-q1d2-85e652c2.out` (no `apply_patch`; the modified `go_migration_execution.md` and the
untracked `q1d3_plan.md` in the tree are the caller's concurrent work, the sandbox was read-only). Claude checked
every claim against the code, reproduced finding 1 with a probe, probed findings 7 and 8 under the lab's CPython
3.13.11 (werkzeug 3.1.8, Quart 0.20.0), re-rated finding 1 (Codex #2, Medium -> High after the probe) and finding 2
(Codex #1, High -> Medium), and added findings 4, 8, 9 and 10. Codex #3-#6 are findings 5, 3, 6 and 7.

Scope: `git show f90486e58` (`internal/forkquery/route/{decode.go,models.go,pyvalue.go,route.go}`, form goldens and
generator) and `git show 2a7f12873` (`internal/forkquery/worker/*`, `internal/forkquery/{gateway.go,registry.go}`,
`internal/forkquery/route/{frame.go,route.go,answers.go}`). Checked against `vision_sidecar/QUERY.md` ("Process",
"Frames", result table), `vision_sidecar/canonical_query.py` (`main`, `read_start`, `read_request`, `Worker.handle`),
`vision_sidecar/canonical_index.py:68-74` (`_model_endpoint`), `gate_q1_plan_v2.md:58-66`, `gate_q1_plan_v2_1.md:20-23`
(R14) and `:62-69` (R8), `review_q1c_fix.md` items 1-2, `q1a/continuation.md` rules 1-3, and the production venv's
`quart/formparser.py`, `quart/wrappers/request.py`, `werkzeug/sansio/multipart.py`, `werkzeug/http.py:440-605`.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | `internal/forkquery/worker/process.go:117-126` (`readStderr`), with `:88-92` (the `cmd.Wait()` goroutine) | The stderr reader treats every scanner error as an overlong line and restarts, but `cmd.Wait()` runs concurrently and closes the `StderrPipe` read end when the worker exits (Go's documented "incorrect to call Wait before all reads from the pipe have completed"). When the close lands before the reader's next `Read`, `Scanner.Err()` is `read \|0: file already closed`, and the loop recreates scanners on the closed file forever: one goroutine spinning a core and allocating 4 KiB per turn, per affected worker death, never collected. Every deadline kill, crash and replacement is a draw. Probe (scratchpad copy of the loop, `sh -c 'echo canonical-query: x >&2; exit 1'` spawned 2000 times with the same concurrent `Wait`): 21 of 2000 readers hit the closed-file error and would spin. The same race can also drop the final `canonical-query: <code>` line, so `code()` logs nothing. | Restart only on `bufio.ErrTooLong`; return on any other error. Better: have the reader own the pipe until EOF and make the reaper wait for it (a `stderrDone` channel closed by `readStderr`, awaited before `cmd.Wait()`); that also keeps the last code line. Pin: a fake worker that writes a code line and exits, repeated, then assert the reader goroutines are gone (`runtime.NumGoroutine` settles, or a done channel per process). | VERIFIED (code + probe) — FIXED: the stderr reader stops on any read error (an overlong line is skipped by the reader itself); a reaper waits for the leader to exit without reaping it (`waitid` WNOWAIT), kills the rest of its group, lets stderr drain (bounded 2 s), then reaps. `TestNoGoroutineLeak` (10 crashes, goroutines back to baseline); mutation (continue on error) caught. |
| 2 | Medium | `internal/forkquery/worker/process.go:168-194`, `pool.go:233-234`, `pool.go:181-189` | The watchdog is not joined: `close(done)` does not wait for it, and it can still kill the process after `call` has returned and the lease went back. Two interleavings: (a) the watchdog has stored `ErrDeadline` but not yet run `p.kill()`; `call` returns `ErrDeadline` without killing, `serve` sees `alive()` and lends the worker to request B, then the watchdog kills B's worker; (b) the answer arrives as `ctx` ends, `close(done)` and `ctx.Done()` are both ready, `call` reads `cause == nil` and returns success, the watchdog picks the `ctx.Done()` case and kills the worker that B may already hold. B fails `ErrCrashed` (route `worker`) and a healthy worker is replaced (about 22 s start-up with the default single worker). No data crosses requests. | Give the watchdog a `stopped` channel it closes on return and wait for it after `close(done)` in `call`; inside the watchdog, prefer `done` (check it before acting on `ctx.Done()`). In `call`, call `p.kill()` whenever `cause` is set, so `dead` is true before the lease returns. Pin with a fake that answers at the deadline, repeated, asserting the next request succeeds. | VERIFIED (code; interleavings not run). Codex: High — FIXED: one compare-and-swap decides answered or killed; `call` waits for the watchdog to end. `TestDeadlineAfterTheAnswerSettled` (deterministic seam `afterAnswer`: the context ends after the answer settled; the worker serves the next request) and `TestDeadlineRacingTheAnswer` (200 rounds, same pid after a served answer). Mutation (kill regardless of the outcome) caught. The wait is part of the fix, not defence in depth (review_q1d2_fix finding 5): it orders the lease return after the watchdog and makes `cause` race-free; removing it survived the tests, and the killed branch now also calls `kill()` itself. |
| 3 | Medium | `internal/forkquery/worker/process.go:190-203`, `pool.go:233-235`; consumer `route/frame.go:44-49`, `route/route.go:617-631` | The pool returns any size-valid frame as the answer and keeps the worker. QUERY.md:19-20 and `:115` require the parent to kill and replace on a `fatal` frame or a protocol error; the pool never looks at the frame. A `{"type":"fatal",…}` answer goes back as a result (the route maps it to `worker_result`, `TestPoolWorker` "fatal frame" pins only that), and the worker, which exits on its own after `fatal`, can be lent to the next request before it is reaped, which then fails `ErrCrashed`. A malformed or wrong-`request_id` answer leaves the worker in service; a worker that wrote one extra frame stays one frame behind forever, so every later request on that slot reads the previous answer and fails `worker_result` until the process dies. The pool never replaces it. | Make the pool check the frame envelope: decode `type` and `request_id` and compare them with the request's `request_id` (the pool can read it from the request frame, or `Call` takes it as an argument); on `fatal`, on any other type, on a `request_id` mismatch or on undecodable JSON, kill the worker and return `ErrProtocol`. Pin each case in `pool_test.go` with fake workers, asserting a new PID afterwards. | VERIFIED (code) — FIXED: the pool checks the answer's `type` and `request_id` against the request; a fatal frame, another request's answer, bad JSON or a stale extra frame kills the worker and fails `ErrProtocol`. `TestFailuresReplaceTheWorker` (fatal, wrong id), `TestExtraFrameEndsTheWorker`. |
| 4 | Medium | `internal/forkquery/worker/pool.go:221-233` | A request whose context has already ended can still take an idle worker and kill it. When `ctx.Done()` and `p.idle` are both ready, `select` picks one at random; if the lease wins, `call` starts, the watchdog sees `ctx.Done()` at once and kills a healthy worker for a request that never ran. Reach: a client that disconnects during the route's database phase (R8 cancels `ctx` before `Retrieve`), or a deadline that ends at the moment a worker frees up. With one worker, every other request then waits for or fails during the replacement's start-up. | After taking a lease, check `ctx.Err()` before `call`; if it has ended, return the lease unused and answer `ErrDeadline`. Pin: call with an already cancelled context against an idle pool many times and assert the worker PID does not change. | VERIFIED (code; Go `select` semantics) — FIXED: a lease taken for an ended context is handed back unused (`ErrDeadline`). `TestEndedContextLeavesTheWorker` (50 calls, same pid after). |
| 5 | Low | `internal/forkquery/worker/process.go:199-203` | A resident size over the bound found after the answer kills the worker but returns the answer as a success. `gate_q1_plan_v2.md:62-64` says that on RSS over the bound the parent kills and replaces the worker "and the request fails named". The ticker path returns `ErrMemory`; this path, the one for a computation that grows and finishes between ticks, does not. The `grow` fake sleeps after allocating, so only the ticker path is tested. | Return `ErrMemory` (after the kill), or record in QUERY.md/the plan that a completed answer is served and only the worker is replaced. Pin with a fake that allocates and answers immediately, with `RSSInterval` longer than the call. | VERIFIED (code vs plan text) — FIXED: a resident size over the bound after the answer fails the request `ErrMemory` and replaces the worker. `TestMemoryAfterTheAnswer` (RSS ticker off). |
| 6 | Low | `internal/forkquery/route/frame.go:46` | `decoder.More()` does not reject trailing data that starts with `]` or `}`: Go's `More` is `c != ']' && c != '}'` after the peek (`encoding/json/stream.go:497-500`, go1.27.1). A result frame followed by `}` or `]` decodes as valid, which contradicts "strict result decoding". The `trailing data` case uses `" {}"`, which `More` does catch. | After `Decode`, require `decoder.Token()` to return `io.EOF` (or check `decoder.InputOffset()` against the trimmed length). Add `golden + "}"` and `golden + "]"` cases. | VERIFIED (code + stdlib source) — FIXED: `decoder.Token()` must return `io.EOF`. `TestPoolWorker` (trailing `}` and `]`). |
| 7 | Low | `internal/forkquery/route/decode.go:282-286` | werkzeug strips quotes whenever `pv[0] == pv[-1] == '"'`, including a value that RFC 2231 decoding turns into a single `"`; the port requires `len(val) >= 2`. Probed under CPython 3.13.11: `parse_options_header("multipart/form-data; boundary*=utf-8''%22")` gives `{'boundary': ''}`, and a body with `--"` delimiters and `name="dataset_ids"` gives an empty form (the fork's "not a valid form payload"). The Go port uses `"` as the boundary and decodes `dataset_ids=x` (the "should be a list" answer). The same applies to `name*=utf-8''%22` (`''` vs `"`). Goldens: no extended parameter decodes to a lone quote. | Strip when `len(val) >= 1 && val[0] == '"' && val[len(val)-1] == '"'`, slicing `val[1:max(1, len(val)-1)]`, so a lone quote becomes `""`. Add `x; a*=utf-8''%22` and the boundary case to `OPTION_HEADERS` and `FIXED`, then regenerate. | VERIFIED (code + 3.13 probe) — FIXED: a lone `"` is both ends (`pv[1:-1]` = ""). Goldens: options `a*=utf-8''%22`, `a=""`, `a*=utf-8''%22%22`; body with `boundary*=utf-8''%22` (empty form). |
| 8 | Low | `internal/forkquery/route/route.go:688-716` (`reachable`) | The allow check refuses `api_base` values the worker admits and resolves (`canonical_index._model_endpoint`, `urlsplit` + `port or 80`). Probed (Go 1.27.1 `url.Parse`; CPython 3.13.11 `urlsplit`): `" http://h:80"` (leading space), `"http://h\t:80"` and `"http://h:80/v1\n"` are parse errors in Go but `('h', 80)` in Python; `"http://h:0"` is refused in Go (port < 1) but `('h', 80)` in Python (`0 or 80`). Each becomes a `model_endpoint` refusal for a request the worker would serve. This is an over-refusal and the refusal is named, so nothing leaks. The doc comment says the check works "as the worker derives it". | Derive the endpoint as `urlsplit` does: strip leading C0 controls and spaces and remove `\t\r\n` before `url.Parse`, and map port 0 to 80. Or record the narrower rule in the refusal reason. Pin with these four inputs. | VERIFIED (code + probes) — FIXED: `modelEndpoint` ports `urlsplit` + `_model_endpoint` (leading C0/space stripped, tab/CR/LF removed, scheme and hostname lowercased, the hostname pattern, ASCII-digit port, 0 → 80); the allow list compared as given (the worker does), so a non-lowercase configured host never matches. `TestModelEndpoint` (19 cases from the 3.13 probe), `TestModelEndpointAllowList`. |
| 9 | Low | `internal/forkquery/route/route.go:617-631`; `worker/pool.go:166-174` | The class of a worker failure is dropped. `ErrDeadline`, `ErrCrashed`, `ErrProtocol`, `ErrMemory`, `ErrStopped` and `ErrStartup` all become `failed(FailWorker)` ("the query worker did not answer") with no log line. The pool logs only the worker's stderr code, which a SIGKILL never writes. An RSS-bound kill, a deadline overrun and a crash cannot be told apart in the answer or the logs (plan v2:64: "the request fails named"). | Log the error class at the mapping (no request content), or map `ErrDeadline` and `ErrMemory` to their own failure codes. | VERIFIED (code) — FIXED: `worker_deadline` and `worker_memory` failures of their own; every worker error is logged with its class. |
| 10 | Low | `internal/forkquery/worker/process.go:148-155` with `pool.go:171`, `process_linux.go:12-16` | `stop` always ends in `kill()`, which signals `-pid` with SIGKILL even after the worker has exited and been reaped (the crash path: `serve` returns on `exited`, then the slot calls `w.stop`). Once the group has no members, its ID is free, and if the PID has been reused as a group leader, the signal kills an unrelated process group. This needs PID reuse, which is unlikely, but nothing excludes it. A second route to the same hazard: in `call`'s watchdog (`process.go:171-187`), when `<-p.exited` and `<-ticker.C` are both ready, `select` may take the tick and read `/proc/<pid>/status` of the reaped PID; if a new process has that PID and a large resident size, `kill()` signals its group. | In `kill`, skip `killGroup` when `exited` is already closed and no group member can remain. Or keep the group alive deliberately and signal it before reaping (or use a pidfd). | VERIFIED (code path); harm needs PID reuse — FIXED: the group is signalled only while the leader is unreaped (under the reaper's lock), so the pid and process group id cannot have been reused; the memory check reads `/proc` only for a live worker. |

## Review q1d1_fix findings: fixed?

Codex reported no defect in the stored-extra classes. Claude checked them:

- `loadsError` (`models.go:99-111`) gives `model_config` for a lone surrogate or nesting past 256 (CPython decodes
  these; the lab refuses them under their own name), and `model_extra` for invalid JSON and the 4300-digit limit. At the
  `providerInstance` site (`:329-343`), only `errBadJSON` falls back to `{}`, so `errIntDigits`, a plain `ValueError`
  that the fork's `except (TypeError, JSONDecodeError)` does not catch, raises. `decodeBody` maps `errIntDigits` to
  BadRequest (`decode.go:47`), as `get_json` does.
- Per-id spelling: `KnowledgebaseByID` with the request's spelling refuses `dataset_id_spelling` only when the database
  finds a row under its collation. A deleted row or a read error is `store` (`route.go:576-586`).

## Verified clean

- **Gateway run generations** (`gateway.go:312-381`, `:417-467`). Interleavings checked: a continuation in flight while
  a first page restarts its chain (its `settleChain` carries the old generation and records nothing); a duplicate
  continuation (`useOffset` deletes the key, so the second is refused); an offset from an earlier run (it is not in the
  new run's set); a consumed last offset (the chain stays while the page is in flight and is deleted on settle); a
  restart of a pending chain (it replaces the run and takes no extra slot). Every exit of `serveChecked` settles:
  a forward error, a non-200 status, an undecodable result and a `checkPoints` refusal all leave `settled` false and
  settle with `""`; a 200 response that passes the check settles once through `remember`, which never refuses. The cap
  counts pending and in-flight chains at admission. No stale offset is admitted, and the sequential honest worker's
  continuation is never refused.
- **Bounded outbound reads.** `serveExists` and `serveObject` run the DB queries and the object read under
  `bounded(r.Context(), e)` (review_q1c_fix item 2 closed). `TestObjectReadEndsAtTheDelegationDeadline` pins it.
- **werkzeug port, beyond finding 7.** Compared line by line with `multipart.py:96-310` and `formparser.py:186-246`:
  - The preamble and boundary patterns match: `[^\S\n\r]` is `[ \t\f\v]` for a bytes pattern, the boundary is ASCII
    only and then `QuoteMeta`'d, and RE2's leftmost-first `Find` agrees with `re.search`.
  - `BLANK_LINE_RE` matches, `headers_end = (start+end)//2` matches, and `DATA_START` always has a leading line break
    because the second half of the blank line stays in the buffer.
  - `_parse_headers`: `bytes.splitlines` splits only on `\r` and `\n`; `bytes.strip` is the same set; strict UTF-8,
    surrogates included, gives an empty form.
  - `Headers[...]` compares lowercased names and takes the first value.
  - `get_part_charset` uses the same allow list.
  - The part and field limits count as Quart's do.
  - A missing `Content-Disposition`, a bad header or a non-ASCII boundary each empty the whole form, as a silent
    `ValueError` does.
  - The `NeedData` exits match Quart, which never calls `receive_data(None)`.
  - `parse_options_header`: `encoding` persists across parts as in Python, the `_continuation_re` `$` cannot meet a
    newline, and the three replaces run in order.
  - `pyUnquote` matches `unquote_to_bytes`' split semantics (`%%41` gives `%A`).
  - A `None` name stored under `""` clashes with a real `name=""` part: probed, Python keeps both
    (`{None: 'NONE', '': 'EMPTY'}`) while Go keeps `NONE` under `""`. No route field reads `""`, and
    `requestFields` (`route.go:280-283`) only tests named parameters, so this is not observable.
- **Chunking (not verified).** The port and the goldens assume Quart hands the whole body to the decoder in one chunk.
  Hypercorn delivers a large body in several chunks; werkzeug ≥ 3.1.4 states that it handles split chunks, but no
  golden exercises a multi-chunk body.
- **`model_endpoint` scope.** `reachable` checks the same three roles the worker checks (embedding, the vision config
  when present, rerank: `canonical_query.py:278-286`). It lowercases the host as Python's `hostname` does, including
  the Kelvin sign, and maps an empty port to 80. `"HTTP://"` is lowercased by both parsers.
- **RSS scope (Info).** `residentBytes` reads the group leader's `VmRSS` only; a child of the worker is outside the bound. The plan (v2:64) binds the bound to the worker, and the only children the ready frame reports are start-up `ldconfig` runs (`executed`), so this describes the bound rather than a defect.
- **Header whitespace.** `pySpace` (`pyvalue.go:500-507`) is `str.isspace()` over the Latin-1 range, `\x1c`-`\x1f`, `\x85` and `\xa0` included, so `pyStrip` and the `lstrip` in `parseOptionsHeader` agree with Python on a `latin1`-converted Content-Type.
- **Pool basics.**
  - The admit capacity is workers plus queue, and `ErrBusy` is returned at once.
  - Queue wait and computation share one context (R14), and the route's `callCtx` deadline is the delegation's.
  - Start-up is uncharged and is killed by the start-up budget or by `Stop` (`context.AfterFunc`).
  - A worker that becomes ready during `Stop` is stopped by `track`.
  - A `Call` waiting during `Stop` gets `ErrStopped`.
  - `Stop` waits for the slots, which wait for in-flight calls. Those calls end at the latest after `StopGrace`, when
    the group is killed.
  - `cmd.Env` is a non-nil copy, so the environment is clean.
  - Frame bounds are enforced: 16 MiB request, 64 MiB result, zero length refused.

## Tests touched

- New: `internal/forkquery/worker/pool_test.go` (the test binary as a fake worker: start frame, failures replace,
  process-group kill on deadline, start-up within the deadline, queue bound, `Stop`, frames). It is untagged and uses
  no external service, which is correct for the unit tier.
- `gateway_test.go`: `TestScrollStaleContinuationRecordsNothing`, `TestObjectReadEndsAtTheDelegationDeadline`; `fakeQdrant` gains a hold.
- `route_test.go`: `TestModelEndpointAllowList`, `TestPoolWorker`; `form_goldens_test.go` reads `q1_form_goldens.json`.
- Gaps, each tied to a finding above:
  - no reader-cleanup check (1);
  - no answer racing the deadline (2);
  - no `fatal`, wrong-`request_id` or extra-frame fake at the pool level (3); the fake's `wrong` mode is a
    wrong-protocol `ready` frame, not a wrong answer;
  - no already-cancelled context (4);
  - no grow-then-answer case (5);
  - no `}`/`]` trailing case (6);
  - no extended parameter decoding to a lone quote (7);
  - no whitespace or port-0 `api_base` (8).
- Tests were not run in this review.

## Verdict

SHIP WITH FIXES. Fix findings 1-4 before Q1-d3 wires the pool into the API server:
- 1 leaks a spinning goroutine on a fraction of worker deaths;
- 2 and 4 kill healthy workers;
- 3 breaks QUERY.md's replace-on-fatal and replace-on-protocol-error rule.

Findings 5-10 are Low and can ride with Q1-d3. The gateway generations and the stored-extra classes are clean. Codex's
verdict was DO NOT SHIP, driven by its finding 1 (here finding 2) rated High. Claude rates it Medium: it is a narrow
interleaving whose effect is one failed request and an extra respawn, with no data crossing requests. The pool is not
wired yet, so nothing reachable is affected today.


## Fix round (Claude, 2026-10-09)

All ten findings fixed. Verification: `builder-test.sh ./internal/forkquery/...` ok; worker package `-race -count=3` and
`-count=5` ok; `test_form_goldens` (sidecar) ok after regeneration; MySQL tier (`unicode_ci`) 237 goldens + collation
pins ok. Mutations: 14 on this round, 13 caught; the survivor (dropping the wait for the watchdog) is recorded at finding 2. `golang.org/x/sys` moved to a direct requirement (`waitid`).
