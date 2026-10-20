# Audit hook: admit `socket.sendmsg` on a connected socket whose peer is admitted (2026-10-20, v1)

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
  `allow_endpoint`), raising `SideEffectDenied` 112 times; no request was sent. The step-0 stub (plain HTTP, loopback)
  never reached that path.
- `socket.send`, `sendall`, `recv` and `getpeername` raise no audit event (CPython `socketmodule.c` audits connect,
  bind, sendto, sendmsg, getaddrinfo, gethostbyname/addr, getnameinfo, `__new__`). A connected socket can only be
  connected to a connect-admitted address, so it can already `send` there freely.

## Change

In `audit`, for `socket.sendmsg` with address `None`: read the peer with `args[0].getpeername()`; admit the event when
the peer is an `(IP, port[, ...])` tuple whose `(_host, _port)` is in `_CONNECT_ALLOW`. Any failure (`OSError` for an
unconnected socket, a non-socket argument, a non-tuple peer such as AF_UNIX) denies as today. `sendto` and addressed
`sendmsg` are unchanged. The comment at `:169-170` is rewritten to say so.

Why it is safe: it admits nothing a connected admitted socket cannot already do with `send`; an unconnected or
non-admitted peer stays denied. It widens only, so it can fail no writer; no mode loses a capability.

## Pins (shape × path, one per cell; each mutation-checked)

| Shape | Expected |
|---|---|
| unconnected UDP / TCP socket, address `None` | denied (existing cell kept) |
| TCP socket connected to an admitted local listener, address `None` | admitted |
| TCP socket connected to a local listener, peer then removed from `_CONNECT_ALLOW` | denied |
| connected AF_UNIX socketpair, address `None` | denied |
| non-socket `args[0]` | denied |
| addressed sendmsg / sendto cells | unchanged |
| real path: hook installed (`sys.addaudithook`), asyncio transport `writelines` of several buffers to an admitted local TCP server | bytes arrive (the `_write_sendmsg` path that failed in step 1) |
| same, server not admitted | connect denied (unchanged) |

Verification: host tests (named files only: `test_canonical.py test_canonical_index.py` + the answer trio), pyright,
vendor verify; merge with no ingestion RUNNING; lab suite subset in the lab image; retrieval smoke on the three
datasets and the api/ingestor log scan (live mount); free step-0 re-run; then step 1.
