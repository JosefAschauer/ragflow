# Review: Q1-d2 review fixes (`24f7e70af`)

Reviewer: codex gpt-6.1-sol (profile: default). Read-only `codex exec -s read-only`, exit 0, four findings, verdict
SHIP WITH FIXES, log `/tmp/ragflow-go-codex-review-q1d2fix-85e652c2.out` (no `apply_patch`). The tree changes that
appeared during the run (`internal/server/config/{doc_engine_config,fork_sidecar_config,fork_sidecar_config_test}.go`,
mtime 19:08, and commit `a3389710d`) are the caller's concurrent Q1-d3 work. Codex's sandbox was read-only and its log
holds no `apply_patch`. `git diff 24f7e70af HEAD -- internal/forkquery vision_sidecar/testdata` is empty, so the
reviewed code is unchanged at HEAD. Claude checked every claim against the code, re-ran the CPython 3.13.11 probes,
re-rated Codex #1 and #2 (Medium -> Low) and added findings 5 and 6. Codex #1-#4 are findings 1, 4, 2 and 3.

Scope: `git show 24f7e70af`: `internal/forkquery/worker/{process.go,process_linux.go,process_other.go,pool.go,pool_test.go}`,
`internal/forkquery/route/{route.go,frame.go,answers.go,decode.go,route_test.go}`, `vision_sidecar/harness/gen_form_goldens.py`,
`vision_sidecar/testdata/q1_form_goldens.json`, `go.mod`. Checked against `review_q1d2.md` findings 1-10,
`vision_sidecar/QUERY.md` ("Process" `:17-22`, result table, `:115`), `vision_sidecar/canonical_query.py`
(`read_start` `:124-156`, `read_request` `:270-286`, `Worker.handle` `:609-640`), `vision_sidecar/canonical_index.py:68-74`
(`_model_endpoint`), `internal/forkquery/route/models.go` (`buildConfig`), Go 1.27.1 `os/exec_unix.go` and
`os/pidfd_linux.go`, and the lab's CPython 3.13.11 `urllib.parse` and werkzeug `parse_options_header`.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | `internal/forkquery/worker/process.go:120-129` with `process_other.go:16` | The fallback branch sets `reaped = true` before the blocking `cmd.Wait()`. On every non-Linux build `waitExited` returns false immediately, so from spawn onward `kill()` only closes stdin. A worker that is computing, or that never becomes ready, is not killed by the deadline, the start-up budget, the memory bound or `stop`'s grace. `exchange` blocks until the worker finishes on its own, and `Pool.Stop` can block on a slot that is waiting for that lease. Before this commit, non-Linux `kill` called `Process.Kill`. On Linux the branch cannot run: `waitid(P_PID)` on an unreaped child of this process fails only with ECHILD or EINVAL, and nothing else in the module reaps children (no `Wait4`, `SIGCHLD` or `signal.Ignore` outside tests, checked with grep). The lab runs Linux containers only, so the lab is not affected. | In the fallback, set `reaped` after `cmd.Wait()` returns. `os.Process.Kill` is safe against pid reuse after `Wait` (statusDone), so the non-Linux `killGroup` needs no guard. Fix the comment "The leader cannot be left unreaped". | VERIFIED (code; not executed on non-Linux). Codex: Medium — FIXED: the fallback reaps first and marks `reaped` after `Wait` (os.Process signals a reaped child safely). Not testable on the Linux builder; code path only. |
| 2 | Low | `internal/forkquery/route/models.go:145` (`buildConfig`), with `route.go:702-751` | Finding 8 is only partly reachable. `buildConfig` still applies `url.Parse(apiBase)` and refuses `model_config` before `modelEndpoint` runs. Go 1.27.1 probe: `" http://h:80"` ("first path segment … colon"), `"http://h\t:80"`, `"http://h:80/v1\n"` and `"\x00http://h"` ("invalid control character") all fail there. CPython 3.13.11 `_model_endpoint` returns `('h', 80)` for each of them. Of finding 8's four inputs, only port 0 now reaches the corrected code. `TestModelEndpoint` pins the helper, not the route path. This is still an over-refusal, and it is named, so nothing leaks. | Replace the `url.Parse` gate in `buildConfig` with `modelEndpoint`'s `ok`, so one parser decides. Pin through the resolver, for example a stored `base_url` of `" http://h:80"` that is served. Caveat: `url.Parse` currently also refuses a non-ASCII userinfo (`"http://u＠x@h"`). Without it, Go admits that value and the worker's `urlsplit` raises (NFKC check, probed), so the worker answers `boundary: request_invalid`. That is still a named refusal and the worker stays. | VERIFIED (code + Go and 3.13 probes). Codex: Low — FIXED: `buildConfig` uses `modelEndpoint` as its only check. `TestModelEndpointAllowList` (" http://vision-host\t:9000" served); mutation caught. |
| 3 | Low | `internal/forkquery/route/route.go:734` | `len(portText) > 5` refuses zero-padded ports that Python admits. 3.13.11 probe: `http://h:000080` gives `('h', 80)` and `http://h:0000000` gives `('h', 80)` (`.port` is `int()` after `isdigit() and isascii()`, range 0-65535). Go refuses both with `model_endpoint`. `http://h:000080` passes `buildConfig`'s `url.Parse`, so this is reachable. | Accumulate the digits with an overflow cap, for example stop when `port > 65535`, instead of capping the text length. Add both inputs to `TestModelEndpoint`. | VERIFIED (code + probes, Go copy of `modelEndpoint` and 3.13). Codex: Low — FIXED: zero-padded ports read as Python does; past 65535 refused while reading. `TestModelEndpoint` (`:000080`, `:0000000`, `:0065536`); mutation caught. |
| 4 | Low | `internal/forkquery/worker/pool.go:243-252`; `route/frame.go:44-52` | The pool checks only `type` and `request_id`. An answer with a matching envelope and a malformed body passes the pool and goes back with its lease, so the worker stays in service. Examples: `"ok":"true"`, an unknown field, or trailing bytes inside the frame. `PoolWorker.Retrieve` then fails it as `ErrMalformedResult` (`worker_result`) and has no way to end that worker. QUERY.md `:17-20` says the parent replaces the worker on "a protocol error". The worker stays frame-synchronised (one frame written, one read), so the stale-frame cascade of the original finding 3 does not recur. Finding 3 is fixed as specified: fatal frame, wrong id, undecodable JSON and extra frame. This is the remaining part. `route.go:640` repeats the pool's envelope check, which is harmless. | Let the adapter report a malformed body back to the pool. For example, `Call` takes a validator `func([]byte) error` that runs before the lease returns and kills on failure. Or move the strict `WorkerResult` decode into the pool. Pin with a fake that answers `"ok":"true"`, then assert a new pid. | VERIFIED (code). Codex: Medium — FIXED: `worker.Config.CheckAnswer` (wired to `route.CheckResult`, the strict decoder `PoolWorker` uses) ends the worker on a malformed result. `TestCheckAnswerEndsTheWorker`; mutation caught. |
| 5 | Low | `internal/forkquery/worker/process.go:221-226`, `:253-257`; record `review_q1d2.md:23` and the commit message | The join `<-watched` fixes interleaving 2(a), not just defence in depth, and no test pins it. `end()` calls `p.kill()` after it wins the compare-and-swap. Without the join, this sequence is possible: the watchdog's CAS wins as the answer arrives, `call` sees `callKilled` and returns, and the lease goes back. `serve` then still sees `alive()` and lends the worker to request B, and the watchdog's `kill()` kills B's worker, which is 2(a) again. Without the join, `cause` is also read without synchronisation, so `call` can return `(nil, nil)` (the pool then reports `ErrProtocol`). The current code is correct. The gaps are that the surviving mutation (dropping `<-watched`) is the unpinned half of finding 2, and that the record says the compare-and-swap "already prevents a late kill". | Make the `callKilled` case call `p.kill()` itself (idempotent), so `dead` is set before the lease returns whatever the join does. Pin with a seam between the CAS and `kill` in `end` (or assert `!alive()` synchronously after a deadline failure). Correct the finding-2 note in `review_q1d2.md`. | VERIFIED (code; mutation reasoning, not run) — FIXED: the killed branch calls `kill()` itself; review_q1d2.md's finding-2 note corrected (the wait is part of the fix: it orders the lease return after the watchdog and makes `cause` race-free). |
| 6 | Low | `internal/forkquery/worker/pool_test.go:239` (`{"fatal", …, ErrProtocol}`), with `process.go:136-140` | Possible flake. The fake writes the fatal frame and exits at once. The reaper waits for the exit, kills the group, waits for stderr EOF, then calls `cmd.Wait()`, which closes the stdout read end. If the test goroutine has not yet issued its `read` when the close lands (it is runnable but starved under `-race`/`-count` load), `readFrame` fails, and `exchange` returns `ErrCrashed` instead of the frame, so the test's strict `ErrProtocol` fails. At the route both classes are `worker`, so production is unaffected. A worker that answers and then dies at once can lose its answer the same way, but the pre-fix code closed the pipe even earlier. | Accept `ErrCrashed` or `ErrProtocol` for the `fatal` case. Or make the fake sleep briefly after the frame and test the frame check separately from the exit. | SUSPECTED (interleaving reasoned; `-race -count=3` passed here) — FIXED: the `fatal` case accepts `ErrProtocol` or `ErrCrashed`. |

## Review q1d2 findings 1-10: fixed?

| Q1-d2 finding | Fixed | Evidence | Pinned by |
|---|---|---|---|
| 1 stderr reader spin | Yes on Linux. `readStderr` (`process.go:146-168`) uses `ReadSlice` over a 4 KiB reader. `ErrBufferFull` marks the line as skipped and continues; the tail up to `\n` is dropped and the next line is read normally. Any other error returns after a final partial line has been matched (a partial last line at EOF is still recognised). The reaper waits for `stderrDone` (bounded 2 s) before `cmd.Wait()`, so the last `canonical-query: <code>` line is kept. If a grandchild that left the group holds stderr open, `Wait` closes the pipe after 2 s and the reader returns on the closed-file error, so it does not spin. Non-Linux: finding 1 above. | `TestNoGoroutineLeak` (10 crashes, back to baseline after `Stop`); the "continue on error" mutation would spin on EOF and is caught |
| 2 watchdog not joined | Yes. One CAS (`callRunning` -> `callAnswered`/`callKilled`) settles the call. `cause` is written before `close(watched)` and read after `<-watched` (happens-before, no race). An answer that settled first is never killed by a late `ctx.Done()`: the watchdog's `end` loses the CAS. The unpinned half is finding 5. | `TestDeadlineAfterTheAnswerSettled` (deterministic, `afterAnswer` is nil in production and read only on the caller's goroutine); `TestDeadlineRacingTheAnswer` (probabilistic, see Tests) |
| 3 answer not checked | Yes as specified (fatal, other type, wrong `request_id`, undecodable JSON, extra frame: kill, then `ErrProtocol`, before the lease returns, `pool.go:247-253`). A request frame without `request_id` is refused before a worker is taken. Remaining part: finding 4. | `TestFailuresReplaceTheWorker` (fatal, wrong id), `TestExtraFrameEndsTheWorker` (the next request fails `ErrProtocol`, then a new pid) |
| 4 ended context takes a worker | Yes. `ctx.Err()` is checked after the lease is taken, and the lease is handed back unused (`pool.go:237-241`). A context that ends after that check is a real deadline during the call. | `TestEndedContextLeavesTheWorker` (50 cancelled calls, same pid; before the fix about half of them would have taken the lease) |
| 5 RSS after the answer | Yes. `call` returns `ErrMemory` after `kill` (`process.go:261-264`). `overMemory` reads `/proc` only while `alive()`. A pid reused between `alive()` and the read could at worst give a spurious `ErrMemory`, whose `kill` is suppressed by `reaped`, so it is harmless. | `TestMemoryAfterTheAnswer` (RSS ticker set to 1 h) |
| 6 `More()` misses `}`/`]` | Yes. After `Decode`, `decoder.Token()` must return `io.EOF` (`frame.go:50-52`). For a top-level `}` or `]`, `Token` returns a syntax error, and for `" {}"` it returns a delimiter. | `TestPoolWorker` "trailing brace", "trailing bracket", "trailing data" (route tests not re-run here, see Tests) |
| 7 lone quote | Yes. `val[1:max(1, len(val)-1)]` gives `""` for a lone `"`, as werkzeug's `pv[1:-1]` does. The check runs after RFC 2231 decoding, as in werkzeug 3.1.8 (source read in the lab image: "At this point the value cannot be empty or a single quote" is followed by `if pv[0] == pv[-1] == '"'`). | Goldens `a*=utf-8''%22`, `a=""`, `a*=utf-8''%22%22`, boundary `*=utf-8''%22` (Codex ran the sidecar golden tests: passed) |
| 8 `api_base` over-refusal | Partly. `modelEndpoint` agrees with 3.13.11 on all 19 `TestModelEndpoint` inputs (re-probed: 0 mismatches). The allow-list comparison now matches the worker (`read_start` keeps hosts as given; `read_request` compares `(hostname.lower(), port or 80)` tuples, `canonical_query.py:285`). Gaps: whitespace and control inputs are still refused upstream (finding 2), and zero-padded ports are refused (finding 3). | `TestModelEndpoint`, `TestModelEndpointAllowList` ("allow list host not lowercase" now refused) |
| 9 failure class dropped | Yes. `worker_deadline` and `worker_memory` have their own failure codes; other errors stay `worker`. Every worker error is logged with `request_id` and the error text. The error text holds only the class, `ctx.Err()`, frame sizes and the grammar-bound stderr code (`stderrCode`). No request content or credential is logged. The only remaining source of value text is `json.Marshal(frame)`'s error for an invalid `json.Number`/`RawMessage`, which the route's own validation precludes. A gateway refusal takes precedence and is not logged, which is expected. | `TestPoolWorker` "deadline", "memory", "crash" |
| 10 signal after reap | Yes on Linux. `waitExited` blocks in `waitid(P_PID, WEXITED\|WNOWAIT)` (EINTR retried) and leaves the leader a zombie, so its pid and process group id cannot be reused. The reaper then kills the group under `p.mu`, sets `reaped`, and calls `cmd.Wait`. `kill()` signals only under `p.mu` while `!reaped`. Go 1.27.1 `Process.Wait` -> `pidfdWait` -> `waitid(P_PIDFD, WEXITED)` reaps the WNOWAIT-left zombie (and the non-pidfd `pidWait` uses the same `blockUntilWaitable`), so no other reaper runs. The memory check reads `/proc` only for a live worker. Non-Linux: finding 1. | Code path; `TestDeadlineKillsTheProcessGroup` still passes |

## Verified clean

- **`call` outcomes.** If `exchange` fails while the state is still `callRunning`, `call` kills and returns the error;
  if the watchdog wins in the same instant, `cause` (`ErrDeadline`/`ErrMemory`) is returned instead, and the process
  is dead either way. If the worker exits on its own, the watchdog returns on `p.exited` without settling, and
  `exchange`'s `ErrCrashed` is returned. Every error path of `call` leaves `dead` set before `Pool.Call` returns the
  lease (`end` kills before `close(watched)`, and the other cases kill inline), so `serve`'s `for w.alive()` ends.
- **Locking.** `p.mu` is held only around `killGroup` and the `reaped` flag, never across `waitid` or `Wait`, so
  `kill` from `context.AfterFunc`, the start-up timer, `end` or the pool cannot deadlock with the reaper. `stdin.Close`
  is `closeOnce`, so the concurrent closes from `kill` and `cmd.Wait` are safe.
- **`stop`** now returns at once when the worker has already exited, so a reaped worker gets no `kill`.
- **ErrStopped.** A lease taken while `Stop` runs proceeds. `stop` closes stdin, so the call ends with `ErrCrashed` or
  is answered, and the slot exits after `<-l.back`. `Stop` returns: `TestStopEndsWorkers`.
- **Strict trailing check.** The pool's `frameHead` uses `json.Unmarshal` (case-insensitive keys, last duplicate wins).
  The route's decoder then applies `DisallowUnknownFields` and EOF. The honest worker emits exact keys once, so the two
  never disagree on its output.
- **Allow-list case (Info, outside this commit).** `read_start` admits an upper-case allow-list host (`HOST` has
  `A-Z`), but the worker compares it with the lowercased hostname, so such an entry never matches, and every request
  to it fails `model_endpoint`. Go now mirrors this exactly. Nothing validates the configured hosts as lower-case;
  that belongs to the `fork_sidecar` config (Q1-d3).

## Tests touched

- `worker/pool_test.go`: fakes `fatal`, `wrong id`, `extra frame`, `grow then answer`; request ids unique per call;
  new `TestExtraFrameEndsTheWorker`, `TestMemoryAfterTheAnswer`, `TestEndedContextLeavesTheWorker`,
  `TestDeadlineRacingTheAnswer`, `TestDeadlineAfterTheAnswerSettled`, `TestNoGoroutineLeak`. All untagged and
  service-free, correct for the unit tier.
- `route/route_test.go`: `TestModelEndpoint` (19 cases, all agree with 3.13.11), `TestPoolWorker` (deadline, memory,
  crash, trailing `}`/`]`), allow-list case flipped.
- Sidecar goldens: three option headers and one body (boundary decoding to `"`).
- Strength:
  - `TestDeadlineRacingTheAnswer` is probabilistic: microsecond deadlines against a fast fake do not guarantee that
    the answer-at-deadline interleaving occurs. Under load it passes vacuously rather than failing.
  - `TestDeadlineAfterTheAnswerSettled` relies on a 100 ms sleep for the watchdog to observe the cancel. Under load it
    can also pass without exercising the path, but it cannot fail falsely.
  - `TestNoGoroutineLeak` measures its baseline while earlier tests' reapers may still be winding down, which can
    mask a small leak but not cause a failure.
- Gaps:
  - the `<-watched` join (finding 5);
  - malformed-body replacement (4);
  - resolver-level whitespace `api_base` (2);
  - zero-padded ports (3);
  - the non-Linux fallback (1).
- Observed here: `go test -race -count=3 ./internal/forkquery/worker/` ok (63 s); `go vet ./internal/forkquery/...`
  clean; `TestModelEndpoint`'s inputs re-probed in the lab image (CPython 3.13.11).
- Not re-observed here: the route package does not link in this worktree (missing
  `internal/binding/cpp/cmake-build-release/librag_tokenizer_c_api.a`, as in review_q1c_fix). The sidecar form-golden
  tests were run by Codex (passed), not by Claude. "13 of 14 mutations caught" and the MySQL tier are the
  implementer's claims.

## Verdict

**SHIP WITH FIXES** (the fixes meant: correct the finding-2 record in review_q1d2.md and replace the `buildConfig` gate, both to be carried by Q1-d3). Findings 1-4 of review_q1d2, the four that had to be fixed before Q1-d3 wires the pool, are
closed on Linux and pinned (finding 2 apart from the join, see finding 5). Findings 5-10 are fixed as well, finding 8
only partly. All six findings here are Low:
- 2 and 3 are over-refusals with a name;
- 4 is a contract gap with no state desynchronisation;
- 1 affects only non-Linux builds;
- 5 and 6 are test and record gaps.

None blocks Q1-d3 wiring the pool into the API server; they can ride with Q1-d3. Codex: SHIP WITH FIXES (Codex #1 and
#2 rated Medium; Claude rates them Low: the fallback cannot run in the Linux-only lab, and the malformed-body case
keeps the worker in frame sync).


## Fix round (Claude, 2026-10-09)

All six fixed. `builder-test.sh ./internal/forkquery/...` ok; worker `-race -count=3` ok; 3 mutations caught.
