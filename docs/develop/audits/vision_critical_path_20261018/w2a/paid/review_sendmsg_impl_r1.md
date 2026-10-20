# Review r1: audit hook admits connected sendmsg (impl, cb9e636b5)

Reviewer: codex gpt-6-astra (profile: default), findings verified and supplemented in-model (TIER: complex).
Scope: `git -C /home/jo/rf/ragflow_go-audit-sendmsg diff HEAD~1` (canonical_bootstrap.py, test_canonical_index.py,
sendmsg_fix_design.md, step1_findings.md).

## Impact checked

- `audit` (canonical_bootstrap.py:167): installed only by `isolate()` (:313) for every mode in `BUDGETS` and
  `LONG_LIVED_MODES` (canonical, index, plan, query, validate, admit, answer). Codex: CodeGraph impact/callers/callees;
  confirmed by literal grep for `addaudithook` (only :313 outside tests). Serena: not usable on the Python tree
  (Go-only), so callback reach rests on CodeGraph plus the single install site.
- `_connected_peer` (:154): one caller, the new rule at :189. Reads only `args[0]` of `socket.sendmsg` events.
- `_CONNECT_ALLOW` (:71) writers: `allow_endpoint` (:111), reached directly and via `allow_database` (:119, answer mode
  only); tests write it directly (test_canonical_index.py, test_canonical_answer.py:147 temporary replacement). Readers:
  connect/connect_ex (:173), addressed sendto/sendmsg (:186), the new rule (:189).
- `_host`/`_port` (:86/:93): unchanged; reused by the new rule.
- The change only widens (an extra `return` before the deny), so it can fail no writer; the only new failure mode is
  an `audit` exception, and `_connected_peer` catches `OSError`/`TypeError` and guards the tuple shape.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | vision_sidecar/test_canonical_index.py:353-356, 377-379, 453-460, 421, 501 | The skip paths print "skip" and exit 0; the parent reports PASS, not SKIP. `test_an_ipv6_peer` does not check its output at all. In the lab-image suite (`--network none`, Python 3.13.11) a missing `::1`, a missing `_HAS_SENDMSG` or a missing `openai` would turn three design cells into green no-ops, indistinguishable from coverage. | In the parent, `if out.startswith("skip"): self.skipTest(out)`; for the IPv6 test also assert `"ok" in out`. | VERIFIED (code). Lab image has openai 2.41.0 and `::1` in the running api container; `::1` under `--network none` not checked. |
| 2 | Low | vision_sidecar/test_canonical_index.py:415-417 | After `drain()` returns, up to the client's send buffer (loopback autotuning, MBs) is still in flight to a 4 KB receive window; the test then waits a fixed `time.sleep(0.5)` before `assert received == [TOTAL]`. On a loaded host or CI box the server thread may still be reading: `received == []`, a false failure. Measured on the host: 1.07 s for the whole test (both 0.5 s sleeps included), 3 out of 3 green, so the margin is real but the wait is unbounded by design. | Keep the thread handle and `thread.join(timeout=30)` before the assert. | VERIFIED (code + timing) |
| 3 | Low | docs/.../w2a/paid/sendmsg_fix_design.md:34-36 and :69 | The design says a reset during a buffered write "now surfaces as `SideEffectDenied` instead of `ConnectionResetError`; in a W2a paid run that fails the turn as a boundary event ... (documented, pinned)". asyncio's `_write_sendmsg` catches `BaseException` (selector_events.py:1108 on 3.12) and `_fatal_error` (:882-894) turns either exception into a connection loss, so the SDK sees `APIConnectionError` both before and after, and retries up to the caps (the very behaviour step1_findings.md's new section records). The pin (test_canonical_index.py:322) only calls `b.audit` directly. The real differences are smaller: the exception class inside the transport, and logging. An `OSError` logs at debug level only in loop debug mode, but `SideEffectDenied` goes to `call_exception_handler`, an ERROR log "Fatal write error on socket transport" with the exception. | Replace the sentence: the SDK outcome is unchanged (connection error, retry within the caps); a reset now logs at ERROR via the loop's exception handler. Drop "pinned" for the turn-level claim, or say "hook-level denial pinned". | VERIFIED |
| 4 | Low | docs/.../w2a/paid/sendmsg_fix_design.md:60 (section header) | The design cites `review_sendmsg_r1.md` "same dir", but the file is not committed on lab/audit-sendmsg. It sits untracked only in the main checkout. After the merge the reference dangles. | Commit review_sendmsg_r1.md with this branch (and this file). | VERIFIED (`ls` of the paid/ dir in the worktree; main checkout git status) |

No defect found in the admit rule itself.

## Verified clean

- `_connected_peer`: `socket.socket.getpeername` resolves to the C `_socket.socket.getpeername` (socket.py does not
  override it), so a Python subclass override is never consulted. Non-sockets raise `TypeError`, and unconnected,
  closed or reset sockets raise `OSError` (ENOTCONN/EBADF). All of these give None and are denied.
- Peer shapes: AF_INET `(str, int)`, AF_INET6 4-tuple → `(host, port)` via `peer[:2]`. AF_UNIX gives str/bytes and
  is denied. Other families that return tuples (AF_PACKET `(ifname, proto, ...)`, AF_NETLINK/AF_VSOCK ints,
  AF_BLUETOOTH bdaddr) cannot equal a getaddrinfo IP string in `_CONNECT_ALLOW`. Raw/packet sockets also need
  capabilities the lab drops. A peer that is an IPv4-mapped IPv6 address is not normalized: the result is a false deny,
  which is safe, and it is consistent with connect (:173). `isolate` sets `socket.has_ipv6 = False`.
- Admit scope matches the design: only `socket.sendmsg` with address `None`; `sendto` and addressed `sendmsg`
  are unchanged (:186-188); the deny set (:191-193) is unchanged. A connected UDP socket to an admitted (IP, port) was
  already reachable via addressed `sendto`, so nothing new is admitted. Re-pointing a connected socket needs an
  audited `connect`, so there is no meaningful TOCTOU.
- `getpeername` raises no audit event, so the hook does not recurse.
- Pins bite: the direct cells (test_the_peer_decides, reset, IPv6) cover every row of the design table. The real-path
  asyncio test asserts all bytes arrived AND a `sendmsg(None)` event was seen. The spy runs before `b.audit`, so it
  records denied events too, but a denial cannot pass because asyncio's fatal-error path would leave
  `received != [TOTAL]`. The `_write_ready` name only shows the transport's configuration (set in `__init__`,
  selector_events.py:944); the spy event is what proves the path ran. In the openai test the warm-up runs before the
  spy is installed, `max_retries=0`, and a denial fails the request, so it is not vacuous.
- Timing on the host (3 runs): whole class 3.3 s; openai 1.67 s, asyncio 1.07 s, reset 0.25 s. The 4 KB receive
  window caused no delayed-ACK stall. The reset test blocks in `recv` until the RST, so its 0.2 s sleep is not
  load-bearing. `SO_RCVBUF`/`SO_LINGER` need no capability (`--cap-drop ALL` is fine).
- Doc numbers: 56 = 18 records + 38 retries (step1_findings.md:10-12). The `:174-176` and `:169-170` line references
  point at the pre-change file as of the step-1 run (verified by offset: +13 helper, +2 comment, +2 rule).
  `selector_events.py:1108` on 3.12 is verified on the host; `test_canonical.py:356` is the cited test.
- Codex left no source edits; it created untracked `.serena/` metadata in the worktree (delete or ignore).

## Tests touched

`vision_sidecar/test_canonical_index.py::ConnectedSendmsgTests` (6 tests). Re-run here on host venv 3.12:
`-k ConnectedSendmsg` 6 passed, 3 out of 3. The lab-image run (3.13.11, `--network none`) was not executed by this
review.

## Remaining risk

- Finding 1 means the lab-image suite can go green without running the IPv6, asyncio-sendmsg or openai cells. Until
  skips propagate, confirm those cells ran in the lab run's output.
- No regression in the hook logic was found. Finding 3 is pre-existing behaviour (the asyncio `BaseException`
  catch) that the design misdescribes. It is not introduced by this change.

## Verdict

ACCEPT WITH CHANGES. Fix 1 and 2 (test-only); correct the reset sentence (3) and commit the r1 review (4).
The hook change itself can ship as is.
