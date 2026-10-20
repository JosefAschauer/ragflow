# W2a step 1, run 1 (2026-10-20 17:31-17:33 UTC, main `fa2fad5b5`): FAIL, stopped by the caps

Run: `docker compose -f docker/compose.w2a-paid.yml run --rm paid` (sinusitis_a, stream). Evidence: `step1/paid_*.txt`
(key scan clean: no key fragment, no `sk-or-v1-` token).

## What happened

- Preflight passed: egress probes 341/341 in their wanted state (the paid route reachable), `rerank_before` 200.
- Retrieval, section walk and evidence selection ran as in step 0; grounding started (25 batches, 6 parallel).
- Every grounding request failed while being written: 56 `SideEffectDenied("side_effect_denied")` from
  `canonical_bootstrap.audit` (`:174-176`) inside asyncio's `_SelectorSocketTransport._write_sendmsg`
  (`selector_events.py:1094`, `sock.sendmsg`), 38 SDK retries (`OpenAI_APICV` keeps the SDK's 2 retries), 18
  chat-completions records, all `APIConnectionError` with no HTTP status, 0 response ids, 0 tokens.
- The 61st HTTP attempt to `openrouter.ai:443` raised `paid_call_cap` (64 attempts counted); the turn stopped at
  85.9 s, `rerank_after` skipped. `step1_gate: FAIL`. No turn after it.

## Cause (verified in code)

`canonical_bootstrap.audit` denies `socket.sendmsg` whose address argument is not an admitted `(IP, port)`; on a
connected socket the event carries address `None`, which the comment at `:170` says "nothing admitted uses it". The
paid path does: httpx → anyio → asyncio's selector transport writes TLS records with `sendmsg` when several buffers
are queued. Step 0's loopback stub was plain HTTP and never reached it. Plain `socket.send` on the same connected
socket raises no audit event, so the denial protects nothing that `connect`'s check does not already: the socket
could only connect to an admitted address.

## Spend

Each attempt opened a TCP + TLS connection through the forwarder to openrouter.ai and failed writing the HTTP
request (the request record could not be sent), so no completion was requested: 0 response ids, 0 usage. Whether
OpenRouter recorded anything is visible only in its activity log (operator).

## Impact beyond W2a

Answer mode in the api (W2b) will run the same hook with the same https chat endpoint, so it would fail the same
way. Other modes: the ingestor's TOC/chat-stub path and the query workers talk plain HTTP to local endpoints (no
observed failure); any https endpoint under `isolate()` with queued writes is exposed.

## Proposed fix (needs design review: a guard in every sidecar mode)

Admit `socket.sendmsg` with address `None` when the socket's peer (`args[0].getpeername()`) is in `_CONNECT_ALLOW`;
keep denying unconnected or non-admitted peers. Pins: connected admitted peer → allowed; connected non-admitted peer
→ denied; unconnected → denied; addressed sendmsg unchanged; a real TLS write under `isolate()` against a local TLS
server (the cell step 0 missed). Then the free step-0 re-run, then step 1 again.

## Pre-existing finding (review_sendmsg_r1.md #8)

asyncio's selector transport catches `BaseException` around its write (`selector_events.py:1100` on 3.13.11, `:1108`
on 3.12) and turns the hook's `SideEffectDenied` into a connection error, so the SDK retried; the attempt cap, not
the hook, stopped the turn. `test_canonical.py:356` ("denials are not swallowed by exception handlers") therefore does
not hold for asyncio transport callbacks. Lab-only (the sidecar hook); not a production defect. The W2a caps bound
it; recorded here rather than in the production bug register.
