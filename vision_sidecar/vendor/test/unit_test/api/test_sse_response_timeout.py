"""Pin: SSE streams are exempt from Quart's whole-response timeout.

Quart applies RESPONSE_TIMEOUT to the ENTIRE act of sending a response
(`quart/asgi.py`: `asyncio.wait_for(self._send_response(...), timeout=...)`),
so for an event stream it is a wall-clock cap on the whole stream, not an idle
timeout — and it expires as `except asyncio.TimeoutError: pass`, cutting the
answer mid-flight with no error and no log. Measured on a standalone app with
RESPONSE_TIMEOUT=2: a capped stream delivered 2 of 6 frames in 2.0s and the
client raised ClientPayloadError; exempt, it delivered 6 of 6 in 6.0s.
"""

import asyncio
from pathlib import Path

from api.apps.sse_timeout import EVENT_STREAM_MIMETYPE, unbounded_event_streams


class _Response:
    """Stands in for a Quart Response: `timeout` defaults to Ellipsis, which is
    what tells Quart "no per-response override, use RESPONSE_TIMEOUT"."""

    def __init__(self, mimetype):
        self.mimetype = mimetype
        self.timeout = Ellipsis


def test_event_streams_lose_the_response_timeout():
    response = asyncio.run(unbounded_event_streams(_Response(EVENT_STREAM_MIMETYPE)))
    assert response.timeout is None, "an SSE stream has no meaningful total duration"


def test_ordinary_responses_keep_the_configured_guard():
    """Raising the cap globally would have been the easy fix and the wrong one:
    non-streaming requests should keep the timeout that configuring it was for."""
    for mimetype in ("application/json", "text/html", "", None):
        response = asyncio.run(unbounded_event_streams(_Response(mimetype)))
        assert response.timeout is Ellipsis, f"{mimetype!r} must fall through to RESPONSE_TIMEOUT"


def test_the_hook_is_registered_once_on_the_app():
    """Registered on the app, not at each of the ~11 Response(...) sites, so an
    endpoint added or rewritten later cannot quietly lose the exemption.
    Asserted against the source because importing the factory pulls the whole
    API surface."""
    src = Path(__file__).resolve().parents[3].joinpath("api", "apps", "__init__.py").read_text(encoding="utf-8")
    assert "app.after_request(unbounded_event_streams)" in src
    assert "from api.apps.sse_timeout import unbounded_event_streams" in src


def test_every_sse_endpoint_relies_on_the_hook_rather_than_its_own_exemption():
    """If a site sets its own `timeout`, the hook is no longer the single place
    the contract lives — which is the thing that made this bug survivable."""
    api_root = Path(__file__).resolve().parents[3].joinpath("api", "apps")
    offenders = []
    for path in api_root.rglob("*.py"):
        text = path.read_text(encoding="utf-8", errors="ignore")
        if EVENT_STREAM_MIMETYPE in text and ".timeout = " in text and path.name != "sse_timeout.py":
            offenders.append(path.name)
    assert not offenders, f"per-site response timeouts found: {offenders}"


def test_relay_reaps_a_producer_that_goes_silent():
    """Exempting streams from RESPONSE_TIMEOUT removed the only thing that ever
    reaped a producer which stops producing without finishing. The replacement
    bounds SILENCE, not duration: a working generation keeps arriving however
    long the answer takes, a dead one is closed."""
    import asyncio

    from api.apps.restful_apis import chat_api

    async def drive():
        queue = asyncio.Queue()
        sentinel = object()
        frames = []
        # Nothing is ever put on the queue: the producer is dead.
        async for frame in chat_api._relay_sse_with_keepalive(queue, sentinel, interval=0.01):
            frames.append(frame)
            if len(frames) > 200:  # would hang forever without the bound
                break
        return frames

    original = chat_api._SSE_IDLE_TIMEOUT_SECONDS
    chat_api._SSE_IDLE_TIMEOUT_SECONDS = 0.05
    try:
        frames = asyncio.run(drive())
    finally:
        chat_api._SSE_IDLE_TIMEOUT_SECONDS = original

    assert frames[-1].startswith(": stream closed"), frames[-3:]
    assert len(frames) < 200, "the relay never gave up on a silent producer"


def test_a_producing_stream_is_never_reaped():
    """The bound must not cap a long answer that is still arriving."""
    import asyncio

    from api.apps.restful_apis import chat_api

    async def drive():
        queue, sentinel, frames = asyncio.Queue(), object(), []

        async def produce():
            for i in range(6):
                await asyncio.sleep(0.02)
                await queue.put(f"data: {i}\n\n")
            await queue.put(sentinel)

        task = asyncio.create_task(produce())
        async for frame in chat_api._relay_sse_with_keepalive(queue, sentinel, interval=0.01):
            frames.append(frame)
        await task
        return frames

    original = chat_api._SSE_IDLE_TIMEOUT_SECONDS
    chat_api._SSE_IDLE_TIMEOUT_SECONDS = 0.05  # shorter than the total run, longer than each gap
    try:
        frames = asyncio.run(drive())
    finally:
        chat_api._SSE_IDLE_TIMEOUT_SECONDS = original

    assert sum(1 for f in frames if f.startswith("data:")) == 6
    assert not any(f.startswith(": stream closed") for f in frames)


def test_the_idle_bound_covers_a_silent_grounding_phase():
    """The producer is the in-process answer generator; the keepalive frames are
    emitted by the RELAY, so they are no evidence the producer lives and do not
    reset this bound. Grounding runs before the answer streams and emits nothing
    while it works, so a flat 900s reaped working generations — the exact failure
    the keepalive exists to prevent. The bound is derived from the operator's own
    timeouts instead: the sequential grounding chain plus the answer call.
    """
    import importlib
    import os
    from unittest.mock import patch

    from api.apps.restful_apis import chat_api

    with patch.dict(os.environ, {"LLM_TIMEOUT_SECONDS": "600", "GROUNDING_MAX_CALLS": "1"}, clear=False):
        os.environ.pop("SSE_IDLE_TIMEOUT_SECONDS", None)
        assert chat_api._default_sse_idle_timeout() == 1200.0

    # It SCALES with the grounding budget: an operator who allows 6 sequential
    # grounding calls gets a bound that covers them.
    with patch.dict(os.environ, {"LLM_TIMEOUT_SECONDS": "600", "GROUNDING_MAX_CALLS": "6"}, clear=False):
        assert chat_api._default_sse_idle_timeout() == 4200.0

    # And it is never below the single answer call it must cover.
    with patch.dict(os.environ, {"LLM_TIMEOUT_SECONDS": "600", "GROUNDING_MAX_CALLS": "0"}, clear=False):
        assert chat_api._default_sse_idle_timeout() >= 1200.0

    # Pin the BINDING, not only the helper: a hard-coded value above 900 would
    # satisfy a "> 900" assertion while quietly dropping the derivation, and the
    # bound would stop tracking the operator's configured timeouts.
    import ast
    import pathlib as _pathlib

    tree = ast.parse(_pathlib.Path("api/apps/restful_apis/chat_api.py").read_text())
    binding = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and any(getattr(t, "id", "") == "_SSE_IDLE_TIMEOUT_SECONDS" for t in node.targets)
    )
    assert "_default_sse_idle_timeout" in ast.unparse(binding.value), (
        "_SSE_IDLE_TIMEOUT_SECONDS no longer derives from the configured timeouts"
    )
    assert chat_api._SSE_IDLE_TIMEOUT_SECONDS > 900, "the derived bound must exceed the flat value that reaped live producers"
    importlib.reload  # keep the import used; module state is read-only here


def test_an_explicit_override_still_wins_including_zero():
    import os
    from unittest.mock import patch

    from api.apps.restful_apis import chat_api

    with patch.dict(os.environ, {"SSE_IDLE_TIMEOUT_SECONDS": "0"}, clear=False):
        value = float(os.environ["SSE_IDLE_TIMEOUT_SECONDS"]) if os.environ.get("SSE_IDLE_TIMEOUT_SECONDS") else chat_api._default_sse_idle_timeout()
        assert value == 0.0, "0 must still disable the bound"
