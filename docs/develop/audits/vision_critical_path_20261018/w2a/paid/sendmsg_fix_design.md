# Audit hook: admit `socket.sendmsg` on a connected socket whose peer is admitted (2026-10-20, v2 after review r1)

Found by W2a step 1 run 1 (`step1_findings.md`). Operator: fix, then retry step 1 under D15.

## Hard facts (verified this session)

- `canonical_bootstrap.audit` (`vision_sidecar/canonical_bootstrap.py:154-176`) is the audit hook `isolate()` (`:229`)
  installs in every sidecar mode: index/canonical/plan (`canonical.py:382, 393, 419`), admit (`canonical_admit.py:156`),
  validate, query (`canonical_query.py:713`), answer. CodeGraph callers of `audit`: `isolate` and
  `test_canonical.py:356`. `vision_sidecar/` is bind-mounted live into the api and the ingestor.
- Today `socket.sendmsg` / `socket.sendto` pass only with an address argument that is a connect-admitted `(IP, port)`
  (`:171-173`); `sendmsg` on a connected socket carries address `None` and is denied (`:170`: "nothing admitted uses
  it"). Pinned: `test_canonical_index.py:233-270` (`test_audit_hook_decides_datagram_and_name_lookup_events`), cells
  `denied(event, s, None)` on an unconnected UDP socket, before and after admission.
- Step 1 evidence: asyncio's `_SelectorSocketTransport._write_sendmsg` (`selector_events.py:1094`, Python 3.12+) calls
  `sock.sendmsg(buffers)` on the connected TCP socket to `openrouter.ai` (forwarder 172.31.250.10:443, admitted by
  `allow_endpoint`), raising `SideEffectDenied` 56 times (18 requests + 38 SDK retries); no request was sent. The step-0 stub (plain HTTP, loopback)
  never reached that path.
- `socket.send`, `sendall`, `recv` and `getpeername` raise no audit event (CPython `socketmodule.c` audits connect,
  bind, sendto, sendmsg, getaddrinfo, gethostbyname/addr, getnameinfo, `__new__`). A connected socket can only be
  connected to a connect-admitted address, so it can already `send` there freely.

## Change

In `audit`, for `socket.sendmsg` with address `None`: read the peer with the unbound C method
`socket.socket.getpeername(args[0])` (a subclass override is never consulted); admit the event when the peer is a tuple
of at least two items whose `(_host, _port)` is in `_CONNECT_ALLOW`. `OSError` (unconnected, closed or reset socket),
`TypeError` (not a socket) and a non-tuple peer (AF_UNIX: a str) deny as today. `sendto` and addressed
`sendmsg` are unchanged. The comment at `:169-170` is rewritten to say so.

Why it is safe: the decision rests on the socket's *current* peer, not on how it got connected (a socket connected
before `isolate()`, or obtained by `dup`/`fromfd`, is judged by the same peer check). It admits nothing a socket
connected to that peer cannot already do with `send`, which raises no audit event; an unconnected or non-admitted
peer stays denied. A connection reset during a buffered write (ENOTCONN from `getpeername`) is denied by the hook;
asyncio's `_write_sendmsg` catches it like any write error (`selector_events.py:1108` on 3.12), so the SDK sees an
`APIConnectionError` and retries within the caps, as it would for the reset itself. The only visible difference is the
log: an ERROR "Fatal write error on socket transport" instead of a debug-level `OSError`. It widens only, so it can fail no writer; no mode loses a capability.

## Pins (shape × path, one per cell; each mutation-checked)

| Shape | Expected |
|---|---|
| unconnected UDP / TCP socket, address `None` | denied (existing cell kept) |
| TCP socket connected to an admitted local listener, address `None` | admitted |
| TCP socket connected to a local listener, peer then removed from `_CONNECT_ALLOW` | denied |
| connected AF_UNIX socketpair, address `None` | denied |
| non-socket `args[0]` | denied |
| addressed sendmsg / sendto cells | unchanged |
| connected UDP to an admitted / then non-admitted peer | admitted / denied |
| IPv6 `::1` peer admitted / removed | admitted / denied |
| closed socket; reset socket (RST, ENOTCONN) | denied |
| subclass overriding `getpeername` to an admitted peer, unconnected | denied |
| real path: spy hook + the hook installed, asyncio transport write larger than the buffers to an admitted local server that reads late | all bytes arrive, a `sendmsg(None)` event seen, `_write_ready` is `_write_sendmsg` (skip without `_HAS_SENDMSG`) |
| real client stack: `AsyncOpenAI` → httpx → anyio, a 6 MB request body to a loopback server that reads late, under the hook | a `ChatCompletion` back and a `sendmsg(None)` event seen (the free reproduction of step 1's trigger) |
| connect to a non-admitted server under the hook | denied (unchanged) |

Verification: host tests (named files only: `test_canonical.py test_canonical_index.py` + the answer trio), pyright,
vendor verify; merge with no ingestion RUNNING; lab suite subset in the lab image; retrieval smoke on the three
datasets and the api/ingestor log scan (live mount); free step-0 re-run; then step 1.

## Review r1 → v2 (`review_sendmsg_r1.md`, ACCEPT WITH CHANGES; every finding verified)

| # | Change |
|---|---|
| 1 | the real-path pin asserts a `sendmsg(None)` event and `_write_sendmsg` via a spy hook; skips without `_HAS_SENDMSG` |
| 2 | free cell on the real openai/httpx/anyio stack with a 6 MB body under the hook |
| 3 | unbound `socket.socket.getpeername`, `(OSError, TypeError)`, tuple of ≥ 2 |
| 4 | connected UDP, IPv6, closed socket cells |
| 5 | safety argument rests on the current peer |
| 6 | a reset during a buffered write is denied by the hook (pinned at the hook); asyncio turns it into a connection error, retried within the caps (corrected after impl review r1 #3) |
| 7 | 56 denials, not 112 |
| 8 | asyncio's `except BaseException` swallows hook denials in transport callbacks (pre-existing; `step1_findings.md`) |

## Implementation review r1 (`review_sendmsg_impl_r1.md`, ACCEPT WITH CHANGES; hook logic clean) → fixed

| # | Change |
|---|---|
| 1 | a printed skip becomes `skipTest`; the IPv6, asyncio and openai cells assert their success output |
| 2 | the asyncio cell joins the server thread instead of sleeping |
| 3 | reset wording corrected (§Change and r1 #6) |
| 4 | `review_sendmsg_r1.md` committed with this branch |
