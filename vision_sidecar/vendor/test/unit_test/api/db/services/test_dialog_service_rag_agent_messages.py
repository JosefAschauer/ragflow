#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#
"""
Regression tests for rag_agent() forwarding message bookkeeping keys to the LLM.

Stored and client-supplied messages carry keys the chat schema does not define
(`id`, `created_at`, and `conversationId` from the web client). rag_agent() used
to deepcopy the message list wholesale, so providers that validate message
properties strictly, such as Groq, rejected the request.
"""

import asyncio
import sys
import types
import warnings
from types import SimpleNamespace

import pytest

warnings.filterwarnings(
    "ignore",
    message="pkg_resources is deprecated as an API.*",
    category=UserWarning,
)


def _install_cv2_stub_if_unavailable():
    try:
        import cv2  # noqa: F401

        return
    except Exception:
        pass
    stub = types.ModuleType("cv2")
    stub.INTER_LINEAR = 1
    stub.INTER_CUBIC = 2
    stub.BORDER_CONSTANT = 0
    stub.BORDER_REPLICATE = 1
    stub.COLOR_BGR2RGB = 0
    stub.COLOR_BGR2GRAY = 1
    stub.COLOR_GRAY2BGR = 2
    stub.IMREAD_IGNORE_ORIENTATION = 128
    stub.IMREAD_COLOR = 1
    stub.RETR_LIST = 1
    stub.CHAIN_APPROX_SIMPLE = 2

    def _module_getattr(name):
        if name.isupper():
            return 0
        raise RuntimeError(f"cv2.{name} is unavailable in this test environment")

    stub.__getattr__ = _module_getattr
    sys.modules["cv2"] = stub


_install_cv2_stub_if_unavailable()

from api.db.services import dialog_service  # noqa: E402


_DIALOG = SimpleNamespace(
    id="dialog-1",
    tenant_id="tenant-1",
    kb_ids=["kb-1"],
    llm_id="gpt-4o@OpenAI",
    llm_setting={"temperature": 0.1},
    prompt_config={"reasoning": 1},
    meta_data_filter=None,
    similarity_threshold=0.2,
    vector_similarity_weight=0.3,
    top_n=6,
    rerank_candidates_count=64,
    top_k=1024,
)

_KB = SimpleNamespace(id="kb-1", tenant_id="tenant-1")


class _RecordingChatModel:
    """Records the message list rag_agent() hands to the provider."""

    def __init__(self):
        self.is_tools = True
        self.model_config = {"model_type": "chat", "llm_factory": "OpenAI"}
        self.mdl = None
        self.sent_messages = None
        self.gen_conf = None

    def bind_tools(self, toolcall_session, tools):
        pass

    async def async_chat(self, system_prompt, messages, gen_conf, **_kwargs):
        self.sent_messages = messages
        self.gen_conf = dict(gen_conf)
        return "RAGFlow is a RAG engine."


class _StubRAGTools:
    def __init__(self, *_args, **_kwargs):
        self.kbinfos = {"chunks": [], "doc_aggs": []}
        self.tools = []

    def sys_prompt(self):
        return "You are a helpful assistant."


def _drive_rag_agent(monkeypatch, messages, dialog=_DIALOG):
    chat_mdl = _RecordingChatModel()
    monkeypatch.setattr(dialog_service, "get_models", lambda _dialog, **_kw: ([_KB], None, None, chat_mdl, None, None))
    monkeypatch.setattr(dialog_service, "RAGTools", _StubRAGTools)
    monkeypatch.setattr(dialog_service, "tts", lambda _mdl, _text: None)

    async def _run():
        return [ev async for ev in dialog_service.rag_agent(dialog, messages, False, reasoning="2")]

    events = asyncio.run(_run())
    assert events, "rag_agent must yield an answer event"
    return chat_mdl


@pytest.mark.p2
def test_rag_agent_falls_back_to_retrieval_when_model_has_no_tools(monkeypatch):
    """Reasoning must not bypass KB retrieval for models without tool support."""

    class _NoToolsChatModel(_RecordingChatModel):
        def __init__(self):
            super().__init__()
            self.is_tools = False

    chat_mdl = _NoToolsChatModel()
    fallback_calls = []

    async def _fallback(_dialog, _messages, stream=True, **_kwargs):
        fallback_calls.append((stream, _kwargs))
        yield {"answer": "retrieved answer", "reference": {"chunks": [{"doc_id": "doc-1"}]}}

    monkeypatch.setattr(dialog_service, "get_models", lambda _dialog, **_kw: ([_KB], None, None, chat_mdl, None, None))
    monkeypatch.setattr(dialog_service, "async_chat", _fallback)

    async def _run():
        return [
            event
            async for event in dialog_service.rag_agent(
                _DIALOG,
                [{"role": "user", "content": "What is RAGFlow?"}],
                False,
                reasoning="2",
                doc_ids=["doc-1"],
            )
        ]

    events = asyncio.run(_run())

    assert fallback_calls == [(False, {"reasoning": "2", "doc_ids": "doc-1"})]
    assert events[0]["answer"] == "retrieved answer"


@pytest.mark.p2
def test_rag_agent_drops_bookkeeping_keys_before_the_provider_call(monkeypatch):
    """Groq rejects any message property the chat schema does not define."""
    messages = [
        {"role": "assistant", "content": "Hi! How can I help?", "id": "m-1", "created_at": 1755900000.0},
        {"role": "user", "content": "What is RAGFlow?", "id": "m-2", "conversationId": "conv-1", "doc_ids": ["doc-1"]},
    ]

    chat_mdl = _drive_rag_agent(monkeypatch, messages)

    assert chat_mdl.sent_messages == [
        {"role": "assistant", "content": "Hi! How can I help?"},
        {"role": "user", "content": "What is RAGFlow?"},
    ]


@pytest.mark.p2
def test_rag_agent_keeps_tool_call_protocol_fields(monkeypatch):
    """`tool_calls` and `tool_call_id` belong to the chat schema and pair the two messages together."""
    tool_calls = [{"id": "call_1", "type": "function", "function": {"name": "weather", "arguments": "{}"}}]
    messages = [
        {"role": "user", "content": "Get the weather.", "id": "m-1"},
        {"role": "assistant", "content": None, "tool_calls": tool_calls, "id": "m-2"},
        {"role": "tool", "tool_call_id": "call_1", "content": '{"temp_c": 20}', "id": "m-3"},
        {"role": "user", "content": "Should I take a coat?", "id": "m-4"},
    ]

    chat_mdl = _drive_rag_agent(monkeypatch, messages)

    assert chat_mdl.sent_messages[1] == {"role": "assistant", "content": None, "tool_calls": tool_calls}
    assert chat_mdl.sent_messages[2] == {"role": "tool", "tool_call_id": "call_1", "content": '{"temp_c": 20}'}


@pytest.mark.p2
def test_rag_agent_leaves_the_caller_messages_untouched(monkeypatch):
    """chat_api persists the same dicts after the answer, so the keys must survive the call."""
    messages = [{"role": "user", "content": "What is RAGFlow?", "id": "m-1", "conversationId": "conv-1"}]

    _drive_rag_agent(monkeypatch, messages)

    assert messages[0]["id"] == "m-1"
    assert messages[0]["conversationId"] == "conv-1"


@pytest.mark.p2
def test_rag_agent_preserves_multimodal_content_parts(monkeypatch):
    """`/chat/completions` accepts content-part arrays, so content must be passed through as-is."""
    content = [{"type": "text", "text": "Describe this image"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]
    messages = [{"role": "user", "content": content, "id": "m-1"}]

    chat_mdl = _drive_rag_agent(monkeypatch, messages)

    assert chat_mdl.sent_messages[0]["content"] == content


@pytest.mark.p2
def test_render_reasoning_system_prompt_substitutes_date_and_knowledge():
    """The reasoning path should honor the dialog system prompt like async_chat does."""
    dialog = SimpleNamespace(kb_ids=["kb-1"])
    prompt_config = {"system": "Role: pirate. Date: {date}. Context: '{knowledge}'."}
    kwargs = {}

    rendered = dialog_service._render_reasoning_system_prompt(dialog, prompt_config, kwargs)

    assert rendered.startswith("Role: pirate. Date: 2")
    assert "Context: ''." in rendered


@pytest.mark.p2
def test_render_reasoning_system_prompt_replaces_optional_missing_parameters():
    """Optional parameters missing from kwargs are blanked out, not left as placeholders."""
    dialog = SimpleNamespace(kb_ids=[])
    prompt_config = {
        "system": "Lang: {language}.",
        "parameters": [{"key": "language", "optional": True}],
    }
    kwargs = {"date": "2026-08-27"}

    rendered = dialog_service._render_reasoning_system_prompt(dialog, prompt_config, kwargs)

    # Missing optional parameters are replaced with a space, matching async_chat.
    assert rendered == "Lang:  ."


@pytest.mark.p2
def test_rc26_non_stream_outer_request_sends_no_penalties(monkeypatch, caplog):
    """A tool model without a terminal short-circuit (LiteLLM) regenerates the cited answer in the outer request
    (w2a/paid/answer_penalty_design.md v2, RC-26); the dialog row itself keeps its values."""
    import logging

    setting = {"temperature": 0.1, "presence_penalty": 0.5, "frequency_penalty": 0.5}
    dialog = SimpleNamespace(**{**vars(_DIALOG), "llm_setting": dict(setting)})
    with caplog.at_level(logging.INFO):
        chat_mdl = _drive_rag_agent(monkeypatch, [{"role": "user", "content": "What is RAGFlow?"}], dialog=dialog)

    assert chat_mdl.gen_conf == {"temperature": 0.1}
    assert dialog.llm_setting == setting
    assert [r.getMessage().split(":", 1)[0] for r in caplog.records
            if "are not applied to answers that cite or to grounding" in r.getMessage()] == [
        "Removed presence_penalty=0.5, frequency_penalty=0.5"]


@pytest.mark.p2
def test_rc26_stream_outer_request_sends_no_penalties(monkeypatch):
    """Round-3 review r1 P1: the streamed outer request may also answer with citations itself, so it is stripped
    like the non-stream one (invariant 191)."""

    class _StreamingChatModel(_RecordingChatModel):
        async def async_chat_streamly_delta(self, system_prompt, messages, gen_conf, **_kwargs):
            self.gen_conf = dict(gen_conf)
            yield "RAGFlow is a RAG engine."

    setting = {"temperature": 0.1, "presence_penalty": 0.5, "frequency_penalty": 0.5}
    dialog = SimpleNamespace(**{**vars(_DIALOG), "llm_setting": dict(setting)})
    chat_mdl = _StreamingChatModel()
    monkeypatch.setattr(dialog_service, "get_models", lambda _dialog, **_kw: ([_KB], None, None, chat_mdl, None, None))
    monkeypatch.setattr(dialog_service, "RAGTools", _StubRAGTools)
    monkeypatch.setattr(dialog_service, "tts", lambda _mdl, _text: None)

    async def _run():
        return [ev async for ev in dialog_service.rag_agent(dialog, [{"role": "user", "content": "q"}], True, reasoning="2")]

    events = asyncio.run(_run())
    assert events
    assert chat_mdl.gen_conf == {"temperature": 0.1}
    assert dialog.llm_setting == setting


class _CapturingRAGTools(_StubRAGTools):
    last = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _CapturingRAGTools.last = self


def _drive_stream_relay(monkeypatch, outer_stream):
    """The outer tool loop as a stream: `outer_stream(tools)` yields the outer model's text and may call the sinks
    the relay installed on the RAGTools instance."""

    class _Model(_RecordingChatModel):
        async def async_chat_streamly_delta(self, system_prompt, messages, gen_conf, **_kwargs):
            async for piece in outer_stream(_CapturingRAGTools.last):
                yield piece

    chat_mdl = _Model()
    monkeypatch.setattr(dialog_service, "get_models", lambda _dialog, **_kw: ([_KB], None, None, chat_mdl, None, None))
    monkeypatch.setattr(dialog_service, "RAGTools", _CapturingRAGTools)
    monkeypatch.setattr(dialog_service, "tts", lambda _mdl, _text: None)

    async def _run():
        return [ev async for ev in dialog_service.rag_agent(_DIALOG, [{"role": "user", "content": "q"}], True, reasoning="2")]

    return asyncio.run(_run())


@pytest.mark.p2
def test_stream_relay_shows_the_inner_answer_once_after_a_terminal_rag_call(monkeypatch):
    async def outer(tools):
        tools.tool_started_sink()
        tools.answer_sink("The research answer.", False)
        yield "The research answer."  # the terminal loop repeats the tool result as text

    events = _drive_stream_relay(monkeypatch, outer)
    answers = [e["answer"] for e in events if not e.get("final") and e.get("answer") == "The research answer."]
    assert answers == ["The research answer."]


@pytest.mark.p2
def test_stream_relay_keeps_the_models_answer_after_an_empty_rag_call(monkeypatch):
    """Review r1 #3: an empty `rag` result gets another model round (invariant 194); its answer is shown."""

    async def outer(tools):
        tools.tool_started_sink()  # rag ran and streamed nothing
        yield "The model's own answer."

    events = _drive_stream_relay(monkeypatch, outer)
    assert any(e.get("answer") == "The model's own answer." and not e.get("final") for e in events)


@pytest.mark.p2
def test_rc244_consumer_cancel_during_the_drive_wait_propagates(monkeypatch):
    """RC-244 P7c (invariant 259): closing the stream cancels the drive task and waits for it. When the drive is
    inside ``thread_pool_exec``, that wait lasts until the worker ends. A cancel aimed at the consumer in that window
    must propagate instead of being swallowed with the drive task's own cancel."""
    import threading

    from common.misc_utils import thread_pool_exec

    worker_started = threading.Event()
    worker_gate = threading.Event()
    state = {}

    def blocked_provider_call():
        worker_started.set()
        state["released_by_sibling"] = worker_gate.wait(5)

    async def outer(_tools):
        await thread_pool_exec(blocked_provider_call)
        yield "unreachable"

    class _Model(_RecordingChatModel):
        async def async_chat_streamly_delta(self, system_prompt, messages, gen_conf, **_kwargs):
            async for piece in outer(_CapturingRAGTools.last):
                yield piece

    chat_mdl = _Model()
    monkeypatch.setattr(dialog_service, "get_models", lambda _dialog, **_kw: ([_KB], None, None, chat_mdl, None, None))
    monkeypatch.setattr(dialog_service, "RAGTools", _CapturingRAGTools)
    monkeypatch.setattr(dialog_service, "tts", lambda _mdl, _text: None)

    async def scenario():
        agen = dialog_service.rag_agent(_DIALOG, [{"role": "user", "content": "q"}], True, reasoning="2")
        closing = asyncio.Event()

        async def consumer():
            first = await agen.__anext__()
            state["first_event"] = first.get("start_to_think")
            assert await asyncio.to_thread(worker_started.wait, 5)
            closing.set()
            await agen.aclose()
            state["consumer_completed"] = True

        task = asyncio.create_task(consumer())
        async with asyncio.timeout(5):
            await closing.wait()
        for _ in range(3):
            await asyncio.sleep(0)  # the consumer is inside the generator's finally, waiting for the drive task
        assert not task.done()
        task.cancel()
        for _ in range(3):
            await asyncio.sleep(0)
        state["held_after_cancel"] = not task.done()  # the consumer waits for the drive task (code review F2)
        worker_gate.set()
        async with asyncio.timeout(10):
            await asyncio.wait({task})
        return task.cancelled()

    assert asyncio.run(scenario()) is True
    assert state["first_event"] is True
    assert state.get("released_by_sibling") is True
    assert state["held_after_cancel"] is True
    assert "consumer_completed" not in state


@pytest.mark.p2
def test_rc265_stream_closed_from_another_task_leaves_no_think_log_sink(monkeypatch):
    """RC-265: the stream's first ``__anext__`` runs in task A and ``aclose()`` in task B. The drive task's in-scope
    progress log still reaches the stream, and afterwards no think-log sink is left in task A's context (before, the
    token reset failed in B's context, the ValueError was swallowed and the sink stayed installed in A's)."""
    import logging

    from rag.advanced_rag import think_log

    logger = logging.getLogger("rag.advanced_rag.rc265_stream_probe")
    previous_level = logger.level
    logger.setLevel(logging.INFO)
    state = {}

    async def outer(_tools):
        logger.info("[Stage] drive progress")
        await asyncio.sleep(60)
        yield "unreachable"

    class _Model(_RecordingChatModel):
        async def async_chat_streamly_delta(self, system_prompt, messages, gen_conf, **_kwargs):
            async for piece in outer(_CapturingRAGTools.last):
                yield piece

    chat_mdl = _Model()
    monkeypatch.setattr(dialog_service, "get_models", lambda _dialog, **_kw: ([_KB], None, None, chat_mdl, None, None))
    monkeypatch.setattr(dialog_service, "RAGTools", _CapturingRAGTools)
    monkeypatch.setattr(dialog_service, "tts", lambda _mdl, _text: None)

    async def scenario():
        agen = dialog_service.rag_agent(_DIALOG, [{"role": "user", "content": "q"}], True, reasoning="2")
        opened = asyncio.Event()
        closed = asyncio.Event()

        async def task_a():
            state["first_event"] = (await agen.__anext__()).get("start_to_think")
            state["log_event"] = (await agen.__anext__())["answer"]
            state["sink_in_a_while_streaming"] = think_log._think_log_sink.get()
            opened.set()
            await closed.wait()
            logger.info("[Stage] consumer after close")
            state["sink_in_a_after_close"] = think_log._think_log_sink.get()

        async def task_b():
            await opened.wait()
            await agen.aclose()
            closed.set()

        async with asyncio.timeout(10):
            await asyncio.gather(asyncio.create_task(task_a()), asyncio.create_task(task_b()))

    try:
        asyncio.run(scenario())
    finally:
        logger.setLevel(previous_level)
    assert state["first_event"] is True
    assert state["log_event"] == "<br>[Stage] drive progress\n"
    assert state["sink_in_a_while_streaming"] is None
    assert state["sink_in_a_after_close"] is None
