"""RC-211 + RC-218 (invariant 245): a provider stream is closed by the frame that owns it, on every exit path, and a
consumer's close reaches that frame before the consumer's ``aclose()`` returns.

design_RC211_218.md v2, pins P1-P7 (P8, the agent and provider early exits, is in
``test/unit_test/agent/component/test_stream_close_rc211.py``).

Fake rules (design r1 F4):
- each fake stream has its SDK's own close method only: openai-like ``close``, litellm-like ``aclose``, google-like
  ``aclose`` (an async iterator over a nested generator);
- it never closes itself on exhaustion or on error, so only the owner's explicit close is recorded;
- the test keeps a reference to every fake, and the GC-sensitive pins run with ``gc.disable()``.
"""

import asyncio
import gc
from types import SimpleNamespace

import httpx
import litellm
import openai
import pytest

from api.db.services.llm_service import LLMBundle
from common.llm_call_kind import call_kind_stream, current_call_kind
from rag.advanced_rag.harness.stats import CountingChatModel, LLMUsageStats
from rag.llm import SupportedLiteLLMProvider, chat_model
from rag.llm.chat_model import ERROR_PREFIX, GoogleChat, LiteLLMBase, OpenAI_APIChat, _close_stream

pytestmark = pytest.mark.p1

HISTORY = [{"role": "user", "content": "question"}]
TOOLS = [{"type": "function", "function": {"name": "lookup", "parameters": {"type": "object", "properties": {}}}}]


@pytest.fixture
def no_gc():
    gc.disable()
    yield
    gc.enable()


def _chunk(content="", reasoning=None, finish=None, tool=False):
    tool_calls = None
    if tool:
        tool_calls = [SimpleNamespace(index=0, id="t1", type="function",
                                      function=SimpleNamespace(name="lookup", arguments="{}"))]
    delta = SimpleNamespace(content=content, reasoning_content=reasoning, reasoning=None, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(delta=delta, finish_reason=finish)], usage=None)


class _Recorder:
    """Shared event log and the fakes it created (kept alive on purpose)."""

    def __init__(self):
        self.log, self.streams = [], []

    def closes(self):
        return [e for e in self.log if e.startswith("close")]


class _OpenAIStream:
    """openai ``AsyncStream`` shape: async iteration plus an async ``close()``; no ``aclose``."""

    def __init__(self, rec, n, items, error):
        self.rec, self.n, self.items, self.error = rec, n, items, error
        self.kind_at_close = None

    def __aiter__(self):
        return self._iterate()

    async def _iterate(self):
        for item in self.items:
            await asyncio.sleep(0)
            yield item
        if self.error is not None:
            raise self.error

    async def close(self):
        self.kind_at_close = current_call_kind()
        self.rec.log.append(f"close:{self.n}")


class _LiteStream:
    """litellm ``CustomStreamWrapper`` shape: ``__aiter__`` returns itself, ``aclose()`` only."""

    def __init__(self, rec, n, items, error):
        self.rec, self.n, self._it = rec, n, iter(items)
        self.error = error

    def __aiter__(self):
        return self

    async def __anext__(self):
        await asyncio.sleep(0)
        try:
            return next(self._it)
        except StopIteration:
            if self.error is not None:
                error, self.error = self.error, None
                raise error from None
            raise StopAsyncIteration from None

    async def aclose(self):
        self.rec.log.append(f"close:{self.n}")


class _GoogleStream(_LiteStream):
    """google-genai shape: an async iterator over SDK-internal generators; ``aclose()`` only (design r1 F1)."""


class _Provider:
    """Scripted replies, one per stream request: ``(items, error)`` or ``("raise", error)`` (creation fails)."""

    def __init__(self, rec, cls, *replies):
        self.rec, self.cls, self.replies = rec, cls, list(replies)

    async def create(self, **_kwargs):
        n = len([e for e in self.rec.log if e.startswith("create")]) + 1
        self.rec.log.append(f"create:{n}")
        items, error = self.replies.pop(0)
        if items == "raise":
            raise error
        stream = self.cls(self.rec, n, items, error)
        self.rec.streams.append(stream)
        return stream


def _sdk_connection_error():
    return openai.APIConnectionError(request=httpx.Request("POST", "https://example.test/v1"))


def _lite_connection_error():
    return litellm.APIConnectionError(message="peer reset", llm_provider="openai", model="m")


class _Session:
    async def tool_call_async(self, name, args):
        return "tool result"


def _base(rec, *replies, tools=False, max_rounds=2, model_name="m", cls=OpenAI_APIChat):
    if cls is GoogleChat:
        model = GoogleChat.__new__(GoogleChat)
        model.model_name, model.max_retries, model.base_delay, model.max_rounds = model_name, 1, 0, max_rounds
        model.is_tools, model.tools = False, []
        model.last_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    else:
        model = cls("k", model_name, "https://example.test/v1", max_retries=1, retry_interval=0)
    provider = _Provider(rec, _OpenAIStream, *replies)
    model.async_client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=provider.create)))
    if tools:
        model.bind_tools(_Session(), TOOLS)
        model.max_rounds = max_rounds
    return model


def _google(rec, *replies):
    model = _base(rec, cls=GoogleChat, model_name="gemini-x")
    provider = _Provider(rec, _GoogleStream, *replies)
    model.client = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content_stream=provider.create)))
    return model


def _lite(monkeypatch, rec, *replies, max_rounds=2):
    provider = _Provider(rec, _LiteStream, *replies)
    monkeypatch.setattr(chat_model.litellm, "acompletion", provider.create)
    model = LiteLLMBase.__new__(LiteLLMBase)
    model.model_name, model.provider = "m", SupportedLiteLLMProvider.OpenAI
    model.api_key, model.base_url = "k", "https://example.test/v1"
    model.max_retries, model.base_delay, model.max_rounds, model.timeout = 1, 0, max_rounds, 1
    model.tools, model.toolcall_session, model.is_tools = TOOLS, _Session(), True
    model.last_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    return model


def _bundle(mdl, *, tools=False):
    bundle = LLMBundle.__new__(LLMBundle)
    bundle.mdl, bundle.is_tools, bundle.langfuse, bundle.verbose_tool_use = mdl, tools, None, True
    bundle.model_config, bundle.trace_context = {"llm_name": "m"}, None
    bundle._reset_last_usage = lambda: None
    bundle._report_usage = lambda _tokens: {}
    return bundle


def _google_chunk(text):
    return SimpleNamespace(text=text)


def _plain(model):
    return model.async_chat_streamly("", list(HISTORY), {})


def _tools(model):
    return model.async_chat_streamly_with_tools("", list(HISTORY), {})


BOOM = ValueError("boom")  # GENERIC: never retried, so the envelope ends the stream


async def _until_envelope(stream, rec):
    """Consume until the error envelope; return the close events recorded at that moment."""
    async for item in stream:
        if isinstance(item, str) and item.startswith(ERROR_PREFIX):
            return list(rec.closes())
    raise AssertionError("no error envelope")


# ---- P1: an error in the owner's body after output: closed before the envelope reaches the consumer ----------------

OWNERS_ERROR = {
    "O3 Base tools round": lambda rec, mp: _tools(_base(rec, ([_chunk("partial ")], BOOM), tools=True)),
    "O4 Base tools fallback": lambda rec, mp: _tools(_base(rec, ([_chunk(tool=True)], None),
                                                           ([_chunk("partial ")], BOOM), tools=True, max_rounds=0)),
    "O6 Google": lambda rec, mp: _plain(_google(rec, ([_google_chunk("partial ")], BOOM))),
    "O7 LiteLLM": lambda rec, mp: _plain(_lite(mp, rec, ([_chunk("partial ")], BOOM))),
    "O8 LiteLLM tools round": lambda rec, mp: _tools(_lite(mp, rec, ([_chunk("partial ")], BOOM))),
    "O9 LiteLLM tools fallback": lambda rec, mp: _tools(_lite(mp, rec, ([_chunk(tool=True)], None),
                                                              ([_chunk("partial ")], BOOM), max_rounds=0)),
}


@pytest.mark.parametrize("owner", list(OWNERS_ERROR))
async def test_p1_error_after_output_closes_before_the_envelope(owner, monkeypatch, no_gc):
    rec = _Recorder()
    closes = await _until_envelope(OWNERS_ERROR[owner](rec, monkeypatch), rec)
    created = len([e for e in rec.log if e.startswith("create")])
    assert sorted(closes) == [f"close:{n}" for n in range(1, created + 1)]


# ---- P2: exhaustion and a consumer close: closed exactly once ---------------------------------------------------

OWNERS_OK = {
    "O3 Base tools round": lambda rec, mp: _tools(_base(rec, ([_chunk("a "), _chunk("b", finish="stop")], None),
                                                        tools=True)),
    "O4 Base tools fallback": lambda rec, mp: _tools(_base(rec, ([_chunk(tool=True)], None),
                                                           ([_chunk("a "), _chunk("b")], None), tools=True,
                                                           max_rounds=0)),
    "O6 Google": lambda rec, mp: _plain(_google(rec, ([_google_chunk("a "), _google_chunk("b")], None))),
    "O7 LiteLLM": lambda rec, mp: _plain(_lite(mp, rec, ([_chunk("a "), _chunk("b", finish="stop")], None))),
    "O8 LiteLLM tools round": lambda rec, mp: _tools(_lite(mp, rec, ([_chunk("a "), _chunk("b")], None))),
    "O9 LiteLLM tools fallback": lambda rec, mp: _tools(_lite(mp, rec, ([_chunk(tool=True)], None),
                                                              ([_chunk("a "), _chunk("b")], None), max_rounds=0)),
}


@pytest.mark.parametrize("owner", list(OWNERS_OK))
async def test_p2_exhaustion_closes_each_stream_once(owner, monkeypatch, no_gc):
    rec = _Recorder()
    out = [item async for item in OWNERS_OK[owner](rec, monkeypatch)]
    assert "b" in out
    created = len([e for e in rec.log if e.startswith("create")])
    assert sorted(rec.closes()) == [f"close:{n}" for n in range(1, created + 1)]


@pytest.mark.parametrize("owner", list(OWNERS_OK))
async def test_p2_consumer_close_reaches_the_owner_before_aclose_returns(owner, monkeypatch, no_gc):
    rec = _Recorder()
    stream = OWNERS_OK[owner](rec, monkeypatch)
    async for item in stream:
        if item == "a ":
            break
    await stream.aclose()
    created = len([e for e in rec.log if e.startswith("create")])
    assert sorted(rec.closes()) == [f"close:{n}" for n in range(1, created + 1)]


# ---- P3: retries close the failed attempt first; a failed creation keeps its class ---------------------------------

async def test_p3_base_tools_retry_closes_attempt_one_before_attempt_two(no_gc):
    rec = _Recorder()
    model = _base(rec, ([], _sdk_connection_error()), ([_chunk("clean answer")], None), tools=True)
    out = [item async for item in _tools(model)]
    assert "clean answer" in out
    assert rec.log == ["create:1", "close:1", "create:2", "close:2"]


async def test_p3_litellm_retry_closes_attempt_one_before_attempt_two(monkeypatch, no_gc):
    rec = _Recorder()
    model = _lite(monkeypatch, rec, ([], _lite_connection_error()), ([_chunk("clean answer")], None))
    out = [item async for item in _plain(model)]
    assert "clean answer" in out
    assert rec.log == ["create:1", "close:1", "create:2", "close:2"]


async def test_p3_base_tools_failed_creation_is_retried_and_closes_nothing_twice(no_gc):
    rec = _Recorder()
    model = _base(rec, ("raise", _sdk_connection_error()), ([_chunk("clean answer")], None), tools=True)
    out = [item async for item in _tools(model)]
    assert "clean answer" in out and not any(isinstance(i, str) and i.startswith(ERROR_PREFIX) for i in out)
    assert rec.log == ["create:1", "create:2", "close:2"]


async def test_p3_litellm_failed_creation_is_retried_and_closes_nothing_twice(monkeypatch, no_gc):
    rec = _Recorder()
    model = _lite(monkeypatch, rec, ("raise", _lite_connection_error()), ([_chunk("clean answer")], None))
    out = [item async for item in _plain(model)]
    assert "clean answer" in out and not any(isinstance(i, str) and i.startswith(ERROR_PREFIX) for i in out)
    assert rec.log == ["create:1", "create:2", "close:2"]


# ---- P4: real chains: a consumer close reaches the owner before the consumer's aclose() returns --------------------

TWO = ([_chunk("a "), _chunk("b "), _chunk("c")], None)
LTWO = ([_chunk("a "), _chunk("b "), _chunk("c")], None)


def _delta(bundle):
    return bundle.async_chat_streamly_delta("", list(HISTORY), {})


def _cumulative(bundle):
    return bundle.async_chat_streamly("", list(HISTORY), {})


CHAINS = {
    # U1 -> _KindScopedStream -> L10 -> L3 -> O1
    "U1-kind-L10-L3-O1": lambda rec, mp: _think(call_kind_stream("answer.final.stream", _delta(_bundle(_base(rec, TWO))))),
    # L10 -> L6 -> L2 -> O7
    "L10-L6-L2-O7": lambda rec, mp: _delta(_bundle(_lite(mp, rec, LTWO))),
    # L9 -> L4 -> L2 -> O3
    "L9-L4-L2-O3": lambda rec, mp: _cumulative(_bundle(_base(rec, TWO, tools=True), tools=True)),
    # L9 -> L7 -> L2 -> O8
    "L9-L7-L2-O8": lambda rec, mp: _cumulative(_bundle(_lite(mp, rec, LTWO), tools=True)),
    # L3 -> L5 (GoogleChat claude branch) -> O1
    "L3-L5-O1": lambda rec, mp: _plain(_base(rec, TWO, cls=GoogleChat, model_name="claude-x")),
    # L11 -> L10 -> L3 -> O1
    "L11-L10-L3-O1": lambda rec, mp: CountingChatModel(_bundle(_base(rec, TWO)), LLMUsageStats())
    .async_chat_streamly_delta("", list(HISTORY), {}),
}


def _think(stream):
    from api.db.services.dialog_service import _stream_with_think_delta

    return _stream_with_think_delta(stream, min_tokens=0)


@pytest.mark.parametrize("chain", list(CHAINS))
async def test_p4_consumer_close_reaches_the_provider_before_aclose_returns(chain, monkeypatch, no_gc):
    rec = _Recorder()
    stream = CHAINS[chain](rec, monkeypatch)
    seen = 0
    async for _ in stream:
        seen += 1
        if seen == 2:
            break
    await stream.aclose()
    assert rec.closes() == ["close:1"]


# ---- P5: the bundle's sentinel break finishes the owner generator, not merely closes the provider (r1 F2) ----------

@pytest.mark.parametrize("method", ["async_chat_streamly_delta", "async_chat_streamly"])
async def test_p5_sentinel_break_finishes_the_owner(method, monkeypatch, no_gc):
    rec = _Recorder()
    model = _lite(monkeypatch, rec, ([_chunk("partial ")], BOOM))
    owners = []
    original = LiteLLMBase._retrying_chat_streamly

    def spy(self, *args, **kwargs):
        owners.append(original(self, *args, **kwargs))
        return owners[-1]

    monkeypatch.setattr(LiteLLMBase, "_retrying_chat_streamly", spy)
    out = [item async for item in getattr(_bundle(model), method)("", list(HISTORY), {})]
    assert any(ERROR_PREFIX in item for item in out)
    assert owners and owners[0].ag_frame is None  # finished, not suspended at the sentinel


# ---- P6: the close runs under the stream's call-kind label (Q4) -----------------------------------------------------

async def test_p6_close_runs_under_the_call_kind_label(no_gc):
    rec = _Recorder()
    stream = _think(call_kind_stream("answer.final.stream", _delta(_bundle(_base(rec, TWO)))))
    async for _ in stream:
        break
    await stream.aclose()
    assert rec.closes() == ["close:1"] and rec.streams[0].kind_at_close == "answer.final.stream"


# ---- P7: _close_stream ----------------------------------------------------------------------------------------------

async def test_p7_close_stream_prefers_aclose_then_close():
    calls = []

    class Both:
        async def aclose(self):
            calls.append("aclose")

        async def close(self):
            calls.append("close")

    class CloseOnly:
        def close(self):
            calls.append("sync-close")

    await _close_stream(Both())
    await _close_stream(CloseOnly())
    await _close_stream(object())
    assert calls == ["aclose", "sync-close"]


async def test_p7_a_failed_close_is_traced_not_raised(monkeypatch):
    traced = []
    monkeypatch.setattr(chat_model, "trace_record", lambda kind, **fields: traced.append(kind))

    class Fails:
        async def aclose(self):
            raise RuntimeError("socket gone")

    await _close_stream(Fails())
    assert traced == ["answer.stream_close_error"]


async def test_p7_a_cancel_swallowed_by_the_sdk_close_is_restored():
    """Astra r1 F1: litellm's aclose runs shielded and catches BaseException, so a cancel that lands during the close is
    consumed. _close_stream must re-raise it, or a cancelled task reports success or retries."""
    closing = asyncio.Event()

    class SwallowsCancel:
        async def aclose(self):
            closing.set()
            try:
                await asyncio.sleep(1)
            except BaseException:
                pass

    task = asyncio.ensure_future(_close_stream(SwallowsCancel()))
    await closing.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_p7_a_cancelled_close_propagates():
    class Cancelled:
        async def aclose(self):
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await _close_stream(Cancelled())
