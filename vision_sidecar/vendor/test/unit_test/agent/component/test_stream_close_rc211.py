"""RC-211 (invariant 245), design_RC211_218.md v2 pin P8: a frame that leaves an LLM stream loop early (a cancel, an
error delta, a provider check's first good chunk) closes the model stream before its own return completes.

The fake model stream records its close in its ``finally``; the pins run with ``gc.disable()`` and check right after
the consumer finished, so only an explicit close (not the asyncgen finalizer a few loop ticks later) satisfies them.
"""

import asyncio
import gc
from functools import partial
from types import SimpleNamespace

import pytest

from agent.component import agent_with_tools as agent_module
from agent.component import llm as llm_module
from agent.component.agent_with_tools import Agent, AgentParam
from agent.component.llm import LLM, LLMParam
from agent.component.message import Message

pytestmark = pytest.mark.p1


@pytest.fixture
def no_gc():
    gc.disable()
    yield
    gc.enable()


class _Model:
    """A chat model whose delta streams record their close; ``script`` lists each stream's deltas."""

    def __init__(self, *script):
        self.script = list(script)
        self.max_length = 8192
        self.closed = []

    async def async_chat(self, system, history, gen_conf=None, **_kwargs):
        return history[-1]["content"]

    def async_chat_streamly_delta(self, system, history, gen_conf, **_kwargs):
        deltas, n = self.script.pop(0), len(self.closed)
        self.closed.append(False)

        async def _gen():
            try:
                for delta in deltas:
                    await asyncio.sleep(0)
                    yield delta
            finally:
                self.closed[n] = True

        return _gen()


class _Cancel:
    def __init__(self, after):
        self.after, self.seen = after, 0

    def __call__(self):
        return self.seen >= self.after


def _canvas(cancel, chunks=None):
    return SimpleNamespace(
        globals={}, task_id="task", get_tenant_id=lambda: "tenant",
        get_reference=lambda: {"chunks": dict(chunks or {}), "doc_aggs": {}},
        get_history=lambda _n: [], get_component=lambda _cid: {"downstream": []},
        get_component_obj=lambda _cid: SimpleNamespace(component_name="Message", error=lambda: None),
        is_canceled=cancel, get_variable_value=lambda _key: "q",
    )


def _param(cls, *, cite=False):
    param = cls()
    param.sys_prompt = "Answer."
    param.prompts = [{"role": "user", "content": "q"}]
    param.cite = cite
    return param


def _component(cls, param, canvas, model, monkeypatch):
    monkeypatch.setattr(llm_module, "resolve_model_type", lambda _tenant, _llm_id: ["chat"])
    monkeypatch.setattr(llm_module, "resolve_model_config", lambda _tenant, _type, _llm_id: {})
    cpn = cls.__new__(cls)
    cpn._canvas, cpn._id, cpn._param = canvas, "cpn-1", param
    cpn._unrunnable, cpn._unrunnable_error = "", ""
    cpn.chat_mdl, cpn.imgs = model, []
    cpn.callback = lambda *_args, **_kwargs: None
    if cls is Agent:
        cpn.tools, cpn.tool_meta, cpn.toolcall_session = {}, [], None
    return cpn


async def _drain(stream, cancel=None):
    out = []
    async for item in stream:
        out.append(item)
        if cancel is not None:
            cancel.seen += 1
    return out


MSG = [{"role": "system", "content": "Answer."}, {"role": "user", "content": "q"}]


async def test_p8_llm_cancel_return_closes_the_model_stream(monkeypatch, no_gc):
    cancel, model = _Cancel(after=1), _Model(["one ", "two ", "three"])
    cpn = _component(LLM, _param(LLMParam), _canvas(cancel), model, monkeypatch)
    out = await _drain(cpn._stream_output_async("Answer.", list(MSG[1:])), cancel)
    assert out == ["one "] and model.closed == [True]


async def test_p8_llm_error_delta_return_closes_the_model_stream(monkeypatch, no_gc):
    model = _Model(["one ", "**ERROR**: provider gone", "never"])
    cpn = _component(LLM, _param(LLMParam), _canvas(lambda: False), model, monkeypatch)
    await _drain(cpn._stream_output_async("Answer.", list(MSG[1:])))
    assert model.closed == [True]


async def test_p8_agent_draft_cancel_return_closes_the_model_stream(monkeypatch, no_gc):
    cancel, model = _Cancel(after=1), _Model(["one ", "two ", "three"])
    cpn = _component(Agent, _param(AgentParam), _canvas(cancel), model, monkeypatch)
    out = await _drain(cpn.stream_output_with_tools_async("Answer.", list(MSG[1:])), cancel)
    assert out == ["one "] and model.closed == [True]


async def test_p8_agent_citation_rewrite_cancel_return_closes_the_model_stream(monkeypatch, no_gc):
    chunks = {"ck-0": {"chunk_id": "ck-0", "content_with_weight": "Yin.", "doc_id": "d-0", "docnm_kwd": "d.pdf"}}
    cancel, model = _Cancel(after=1), _Model(["draft answer here"], ["cited ", "rewrite ", "text"])
    monkeypatch.setattr(agent_module, "kb_prompt", lambda *_args, **_kwargs: ["Yin."])
    cpn = _component(Agent, _param(AgentParam, cite=True), _canvas(cancel, chunks), model, monkeypatch)
    # A long history skips the inline citation prompt, so the draft is rewritten by _gen_citations_async.
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"turn {i}"} for i in range(7)]
    out = await _drain(cpn.stream_output_with_tools_async("Answer.", history), cancel)
    assert out == ["cited "] and model.closed == [True, True]


async def test_p8_message_cancel_return_closes_the_upstream_stream(no_gc):
    closed, cancel = [], _Cancel(after=2)  # the template's empty leading segment is the first item

    async def upstream():
        try:
            for piece in ("one ", "two ", "three"):
                await asyncio.sleep(0)
                yield piece
        finally:
            closed.append(True)

    cpn = Message.__new__(Message)
    cpn._canvas = _canvas(cancel)
    cpn._canvas.get_variable_value = lambda _key: partial(upstream)
    cpn._id, cpn._param = "message-1", SimpleNamespace(output_format=None, auto_play=False)
    cpn.variable_ref_patt = r"\{([^{}]+)\}"
    cpn._iter_template_matches = lambda pattern, text: list(pattern.finditer(text))
    cpn.set_output = lambda *_args, **_kwargs: None
    out = await _drain(cpn._stream("{llm-1@content}"), cancel)
    assert out[-1] == "one " and closed == [True]


def test_p8_provider_check_closes_the_stream_on_the_first_good_chunk(monkeypatch):
    from test.unit_test.api.apps.services.test_provider_api_service import _load_provider_api_service

    service = _load_provider_api_service()
    service.FACTORY_LLM_INFOS = [{"name": "OpenAI", "llm": []}]
    closed = []

    class _Chat:
        def __init__(self, *_args, **_kwargs):
            pass

        async def async_chat(self, *_args, **_kwargs):
            return "hi"

        async def async_chat_streamly(self, *_args, **_kwargs):
            try:
                for piece in ("hello", " there"):
                    await asyncio.sleep(0)
                    yield piece
            finally:
                closed.append(True)

    # Snapshot right after each check returns: loop shutdown (shutdown_asyncgens) would close an abandoned stream later.
    snapshots, run_verification = [], service._run_verification

    async def spy(label, coro, timeout_seconds):
        name = getattr(coro, "__name__", "")
        result = await run_verification(label, coro, timeout_seconds)
        if name == "check_streamly":
            snapshots.append(list(closed))
        return result

    monkeypatch.setattr(service, "_run_verification", spy)
    monkeypatch.setattr(service, "ChatModel", {"OpenAI": _Chat})
    monkeypatch.setattr(service.TenantModelProviderService, "get_by_id", lambda _provider: (False, None))
    gc.disable()
    try:
        asyncio.run(service.verify_api_key("OpenAI", "secret", "http://runtime",
                                           model_info=[{"model_name": "m", "model_type": ["chat"]}]))
        assert snapshots == [[True]]
    finally:
        gc.enable()
