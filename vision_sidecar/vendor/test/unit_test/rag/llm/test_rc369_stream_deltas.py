"""RC-369 (invariant 294): the think-stream parser treats every chunk as a delta, and the four CV streaming
producers (cv ``Base``, ``Zhipu4V``, ``OllamaCV``, ``GeminiCV``) never repeat text they already yielded: an error
tail is the text not yet yielded plus the error. RC-384 (folded in): a cv ``Base`` stop chunk with content and
``usage=None`` delivers its text.

Record: docs/develop/audits/prodbug_round4_20261025/rc369_design_plan_20261202.md (cells C1-C9, C9').
Change pins fail on the tree before RC-369; hold pins keep today's visible result.
"""

from types import SimpleNamespace

import pytest

import rag.nlp
from agent.component.agent_with_tools import Agent, AgentParam
from agent.component.llm import LLM, LLMParam
from api.db.services.dialog_service import _stream_with_think_delta
from api.db.services.llm_service import LLMBundle
from rag.llm import cv_model
from test.unit_test.agent.component.test_stream_close_rc211 import MSG, _canvas, _component, _param

pytestmark = pytest.mark.p1

BOOM = RuntimeError("boom")
TAIL = "\n**ERROR**: boom"


async def _aiter(items):
    for item in items:
        if isinstance(item, BaseException):
            raise item
        yield item


def _iter(items):
    for item in items:
        if isinstance(item, BaseException):
            raise item
        yield item


async def _parse(stream):
    """The streamed events joined (text and ``<think>``/``</think>`` markers, so a section error shows) and the final
    ``state.full_text``."""
    text, state = [], None
    async for _kind, value, st in _stream_with_think_delta(stream, min_tokens=0):
        state = st
        text.append(value)
    return "".join(text), state.full_text


async def _raw(stream):
    return [item async for item in stream]


# --- producers with stubbed clients (plain objects: hasattr on a Mock is always true) ---


def _oa_chunk(text, finish=None, usage=None):
    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=text), finish_reason=finish)], usage=usage)


def _oa_client(items):
    async def create(**_kwargs):
        return _aiter(items)

    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def _cv_base(items):
    mdl = cv_model.GptV4.__new__(cv_model.GptV4)
    mdl.model_name, mdl.extra_body = "m", None
    mdl._form_history = lambda *_a: []
    mdl.async_client = _oa_client(items)
    return mdl


def _zhipu(items):
    mdl = cv_model.Zhipu4V.__new__(cv_model.Zhipu4V)
    mdl.model_name = "m"
    mdl._form_history = lambda *_a: []
    mdl._clean_conf = lambda _conf: {}
    mdl.async_client = _oa_client(items)
    return mdl


def _ollama(texts_then_error):
    msgs = [x if isinstance(x, BaseException) else {"done": False, "message": {"content": x}} for x in texts_then_error]
    mdl = cv_model.OllamaCV.__new__(cv_model.OllamaCV)
    mdl.model_name, mdl.keep_alive = "m", -1
    mdl._form_history = lambda *_a: []
    mdl._clean_conf = lambda _conf: {}
    mdl.client = SimpleNamespace(chat=lambda **_kwargs: _iter(msgs))
    return mdl


def _gemini(texts_then_error):
    chunks = [x if isinstance(x, BaseException) else SimpleNamespace(text=x) for x in texts_then_error]

    async def generate_content_stream(**_kwargs):
        return _aiter(chunks)

    mdl = cv_model.GeminiCV.__new__(cv_model.GeminiCV)
    mdl.model_name = "m"
    mdl._form_history = lambda *_a: []
    mdl.client = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content_stream=generate_content_stream)))
    return mdl


def _bundle(mdl):
    bundle = LLMBundle.__new__(LLMBundle)
    bundle.mdl, bundle.is_tools, bundle.langfuse, bundle.verbose_tool_use = mdl, False, None, True
    bundle.model_config, bundle.trace_context = {"llm_name": "m"}, None
    bundle.max_length = 8192
    bundle._reset_last_usage = lambda: None
    bundle._report_usage = lambda _tokens: {}
    return bundle


def _delta(mdl):
    return _bundle(mdl).async_chat_streamly_delta("", [{"role": "user", "content": "q"}], {})


def _stream(mdl):
    return mdl.async_chat_streamly("", [{"role": "user", "content": "q"}], {})


C6_OA = [_oa_chunk("Hel"), _oa_chunk("lo"), BOOM]
C6_PRODUCERS = {
    "cv-base": lambda: _cv_base(C6_OA),
    "zhipu4v": lambda: _zhipu(C6_OA),
    "ollama": lambda: _ollama(["Hel", "lo", BOOM]),
    "gemini": lambda: _gemini(["Hel", "lo", BOOM]),
}


# --- parser fed directly ---


@pytest.mark.parametrize(
    "cell, chunks, visible, full",
    [
        # change pins
        ("C1", ["The", "There"], "TheThere", "TheThere"),
        ("C2", ["1", "1"], "11", "11"),
        # hold pins
        ("C3", ["Hel", "lo ", "world"], "Hello world", "Hello world"),
        ("C4", ["<think>", "a", "</think>", "The", "There"], "<think>a</think>TheThere", "<think>a</think>TheThere"),
        ("C8", [TAIL], TAIL, TAIL),
    ],
)
async def test_parser_treats_every_chunk_as_a_delta(cell, chunks, visible, full):
    assert await _parse(_aiter(chunks)) == (visible, full), cell


# --- producer contract: raw chunks never repeat yielded text (change pins) ---


@pytest.mark.parametrize("producer", list(C6_PRODUCERS))
async def test_c6_producer_error_tail_carries_only_the_error(producer):
    assert await _raw(_stream(C6_PRODUCERS[producer]())) == ["Hel", "lo", TAIL, 0]


# --- producer through the bundle and the parser ---


@pytest.mark.parametrize("producer", ["cv-base", "zhipu4v", "ollama"])
async def test_c6_visible_answer_has_no_repeated_delta(producer):
    assert await _parse(_delta(C6_PRODUCERS[producer]())) == ("Hello" + TAIL, "Hello" + TAIL)


async def test_c5_gemini_visible_answer_holds():
    assert await _parse(_delta(C6_PRODUCERS["gemini"]())) == ("Hello" + TAIL, "Hello" + TAIL)


async def test_c7_cv_base_one_delta_then_error_holds():
    assert await _parse(_delta(_cv_base([_oa_chunk("Hello"), BOOM]))) == ("Hello" + TAIL, "Hello" + TAIL)


async def test_c9_rc384_stop_chunk_without_usage_delivers_its_text():
    items = [_oa_chunk("Hel"), _oa_chunk("lo", finish="stop", usage=None)]
    assert await _raw(_stream(_cv_base(items))) == ["Hel", "lo", 0]
    assert await _parse(_delta(_cv_base(items))) == ("Hello", "Hello")


async def test_c9_stop_chunk_with_usage_counts_its_tokens():
    items = [_oa_chunk("Hel"), _oa_chunk("lo", finish="stop", usage=SimpleNamespace(total_tokens=7))]
    assert await _raw(_stream(_cv_base(items))) == ["Hel", "lo", 7]


def _raise(*_a, **_k):
    raise BOOM


async def test_c9p_cv_base_raise_before_the_yield_keeps_the_pending_delta(monkeypatch):
    monkeypatch.setattr(cv_model, "is_english", _raise)
    items = [_oa_chunk("Hel"), _oa_chunk("lo", finish="length")]
    assert await _raw(_stream(_cv_base(items))) == ["Hel", "lo" + TAIL, 0]
    assert await _parse(_delta(_cv_base(items))) == ("Hello" + TAIL, "Hello" + TAIL)


async def test_c9p_zhipu4v_raise_before_the_yield_keeps_the_pending_delta(monkeypatch):
    monkeypatch.setattr(rag.nlp, "is_chinese", _raise)  # imported inside Zhipu4V.async_chat_streamly
    items = [_oa_chunk("Hel"), _oa_chunk("lo", finish="length")]
    assert await _raw(_stream(_zhipu(items))) == ["Hel", "lo" + TAIL, 0]


# --- cumulative wrapper (GraphRAG extractor, Langfuse output) ---


async def test_cumulative_wrapper_does_not_double_the_last_delta():
    stream = _bundle(_cv_base(C6_OA)).async_chat_streamly("", [{"role": "user", "content": "q"}], {})
    assert (await _raw(stream))[-1] == "Hello" + TAIL


# --- agent paths: the stored error is the error text alone ---


async def test_agent_with_tools_error_output_is_the_error_alone(monkeypatch):
    cpn = _component(Agent, _param(AgentParam), _canvas(lambda: False), _bundle(_cv_base(C6_OA)), monkeypatch)
    out = [piece async for piece in cpn.stream_output_with_tools_async("Answer.", list(MSG[1:]))]
    assert out == ["Hel", "lo", TAIL]
    assert cpn.output("_ERROR") == TAIL and cpn.output("content") == TAIL


async def test_llm_stream_error_output_is_the_error_alone(monkeypatch):
    cpn = _component(LLM, _param(LLMParam), _canvas(lambda: False), _bundle(_cv_base(C6_OA)), monkeypatch)
    out = [piece async for piece in cpn._stream_output_async("Answer.", list(MSG[1:]))]
    assert out == ["Hel", "lo"]
    assert cpn.output("_ERROR") == TAIL
