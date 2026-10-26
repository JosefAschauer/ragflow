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
"""Invariant 194 (round 3, S1 C4): one terminal-tool rule for every tool loop, Base and LiteLLMBase, streaming
and not. A terminal tool's non-empty result is the answer and ends the loop after one provider call; an empty
result is fed back as a tool message for another model round. `rag` is terminal by default."""

import json
from types import SimpleNamespace

import httpx
import pytest
from openai import AsyncOpenAI

from rag.llm import chat_model
from rag.llm.chat_model import Base, LiteLLMBase

pytestmark = pytest.mark.p1

_ENVELOPE = {"id": "gen-1", "object": "chat.completion", "created": 1760950000, "model": "m",
             "usage": {"prompt_tokens": 40, "completion_tokens": 2, "total_tokens": 42}}
_RAG_SCHEMA = [{"type": "function", "function": {"name": "rag", "parameters": {"type": "object", "properties": {}}}},
               {"type": "function", "function": {"name": "lookup", "parameters": {"type": "object", "properties": {}}}}]


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    async def _sleep(_seconds):
        return None
    monkeypatch.setattr(chat_model.asyncio, "sleep", _sleep)


def _ok(content):
    return {**_ENVELOPE, "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                                      "finish_reason": "stop"}]}


def _tool_call(name):
    return {**_ENVELOPE, "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
        "role": "assistant", "content": None,
        "tool_calls": [{"id": "c1", "type": "function", "function": {"name": name, "arguments": "{}"}}]}}]}


def _provider(tool_name, after_tool="model answer"):
    """Calls `tool_name` until the conversation carries a tool result, then answers in text."""
    def reply(messages):
        if any(m.get("role") == "tool" for m in messages):
            return _ok(after_tool)
        return _tool_call(tool_name)
    return reply


class _Session:
    def __init__(self, result):
        self.result = result
        self.runs = []

    async def tool_call_async(self, name, args):
        self.runs.append(name)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def _bind(model, result, terminal=("rag",)):
    session = _Session(result)
    model.bind_tools(session, _RAG_SCHEMA)
    model.max_rounds = 3
    if terminal is not None:
        model.terminal_tools = set(terminal)
    return session


# ---- non-stream harnesses (the real SDK over a mock transport; litellm.acompletion patched) ----

def _base(reply):
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(200, json=reply(json.loads(request.content)["messages"]))

    model = Base("k", "m", "https://example.test/v1", max_retries=1)
    model.async_client = AsyncOpenAI(api_key="k", base_url="https://example.test/v1", max_retries=0,
                                     http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle)))
    return model, calls


def _litellm(reply, monkeypatch):
    import litellm

    calls = []

    async def _acompletion(**kwargs):
        calls.append(kwargs)
        return litellm.ModelResponse(**reply(kwargs["messages"]))

    monkeypatch.setattr(chat_model.litellm, "acompletion", _acompletion)
    return LiteLLMBase("k", "m", provider="OpenAI", max_retries=1), calls


async def _tools(model):
    return await model.async_chat_with_tools("s", [{"role": "user", "content": "q"}], {})


@pytest.mark.asyncio
async def test_litellm_non_stream_returns_the_terminal_result_after_one_call(monkeypatch):
    model, calls = _litellm(_provider("rag"), monkeypatch)
    session = _bind(model, "cited [ID:0]")
    text, tokens = await _tools(model)
    assert text == "cited [ID:0]" and session.runs == ["rag"] and len(calls) == 1
    assert tokens == 42 and model.last_usage["total_tokens"] == 42  # round-1 usage only


@pytest.mark.asyncio
async def test_litellm_non_stream_rag_is_terminal_by_default(monkeypatch):
    model, calls = _litellm(_provider("rag"), monkeypatch)
    _bind(model, "cited", terminal=None)
    assert (await _tools(model))[0] == "cited" and len(calls) == 1


@pytest.mark.asyncio
async def test_litellm_non_stream_empty_terminal_result_gets_another_round(monkeypatch):
    model, calls = _litellm(_provider("rag"), monkeypatch)
    session = _bind(model, "   ")
    text, _ = await _tools(model)
    assert text.endswith("model answer") and session.runs == ["rag"] and len(calls) == 2
    assert calls[1]["messages"][-1]["role"] == "tool"


@pytest.mark.asyncio
async def test_litellm_non_stream_failed_terminal_tool_is_not_an_answer(monkeypatch):
    model, calls = _litellm(_provider("rag"), monkeypatch)
    _bind(model, RuntimeError("store down"))
    text, _ = await _tools(model)
    assert text.endswith("model answer") and len(calls) == 2


@pytest.mark.asyncio
async def test_litellm_non_stream_non_terminal_tool_keeps_looping(monkeypatch):
    model, calls = _litellm(_provider("lookup"), monkeypatch)
    session = _bind(model, "looked up")
    text, _ = await _tools(model)
    assert text.endswith("model answer") and session.runs == ["lookup"] and len(calls) == 2


@pytest.mark.asyncio
async def test_base_non_stream_empty_terminal_result_gets_another_round():
    model, calls = _base(_provider("rag"))
    session = _bind(model, "")
    text, _ = await _tools(model)
    assert text.endswith("model answer") and session.runs == ["rag"] and len(calls) == 2
    model, calls = _base(_provider("rag"))
    _bind(model, "cited")
    assert (await _tools(model))[0] == "cited" and len(calls) == 1


# ---- streaming harnesses ----

def _text_chunk(text):
    return SimpleNamespace(choices=[SimpleNamespace(
        delta=SimpleNamespace(content=text, reasoning_content=None, reasoning=None, tool_calls=None),
        finish_reason="stop")], usage=None)


def _tool_chunk(name):
    call = SimpleNamespace(index=0, id="c1", type="function", function=SimpleNamespace(name=name, arguments="{}"))
    return SimpleNamespace(choices=[SimpleNamespace(
        delta=SimpleNamespace(content=None, reasoning_content=None, reasoning=None, tool_calls=[call]),
        finish_reason="tool_calls")], usage=None)


def _stream_provider(tool_name, after_tool="model answer"):
    def reply(messages):
        if any(m.get("role") == "tool" for m in messages):
            return [_text_chunk(after_tool)]
        return [_tool_chunk(tool_name)]
    return reply


async def _chunks(items):
    for item in items:
        yield item


class _StreamingClient:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs):
        self.calls.append(kwargs)
        return _chunks(self.reply(kwargs["messages"]))


def _base_stream(reply):
    model = Base("k", "m", "https://example.test/v1", max_retries=1)
    model.async_client = _StreamingClient(reply)
    return model, model.async_client.calls


def _litellm_stream(reply, monkeypatch):
    calls = []

    async def _acompletion(**kwargs):
        calls.append(kwargs)
        return _chunks(reply(kwargs["messages"]))

    monkeypatch.setattr(chat_model.litellm, "acompletion", _acompletion)
    return LiteLLMBase("k", "m", provider="OpenAI", max_retries=1), calls


async def _stream_text(model):
    pieces = [p async for p in model.async_chat_streamly_with_tools("s", [{"role": "user", "content": "q"}], {})]
    return "".join(p for p in pieces if isinstance(p, str))


@pytest.mark.asyncio
async def test_base_stream_rag_is_terminal_by_default():
    model, calls = _base_stream(_stream_provider("rag"))
    session = _bind(model, "cited", terminal=None)
    text = await _stream_text(model)
    assert text.endswith("cited") and "model answer" not in text and session.runs == ["rag"] and len(calls) == 1


@pytest.mark.asyncio
async def test_base_stream_empty_terminal_result_gets_another_round():
    model, calls = _base_stream(_stream_provider("rag"))
    session = _bind(model, "")
    text = await _stream_text(model)
    assert text.endswith("model answer") and session.runs == ["rag"] and len(calls) == 2


@pytest.mark.asyncio
async def test_litellm_stream_empty_terminal_result_gets_another_round(monkeypatch):
    model, calls = _litellm_stream(_stream_provider("rag"), monkeypatch)
    session = _bind(model, "")
    text = await _stream_text(model)
    assert text.endswith("model answer") and session.runs == ["rag"] and len(calls) == 2
    model, calls = _litellm_stream(_stream_provider("rag"), monkeypatch)
    _bind(model, "cited")
    text = await _stream_text(model)
    assert text.endswith("cited") and len(calls) == 1
