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
"""Invariant 188 (Go-lab register, 2026-10-20): an HTTP 200 reply without an answer is a provider error,
classified by its status code, and error text never becomes content. Design: prodbug_round2_DESIGN.md §12.

The OpenAI-compatible cells go through the real SDK over an httpx mock transport, so they also pin that the
SDK keeps the in-body ``error`` (``model_extra``)."""

import json
import logging
from types import SimpleNamespace

import httpx
import litellm
import pytest
from openai import AsyncOpenAI

from rag.llm import chat_model
from rag.llm.chat_model import LENGTH_NOTIFICATION_EN, Base, LiteLLMBase

pytestmark = pytest.mark.p1

# Timestamps and token counts that contain "500", "401" and "429": they must never decide a classification.
_ENVELOPE = {"id": "gen-1", "object": "chat.completion", "created": 1760950000, "model": "m",
             "usage": {"prompt_tokens": 4012, "completion_tokens": 1, "total_tokens": 429}}


def _ok(content="answer", finish="stop"):
    return {**_ENVELOPE, "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                                      "finish_reason": finish}]}


def _in_body(code, message="Provider returned error", raw=None):
    return {**_ENVELOPE, "error": {"code": code, "message": message, "metadata": {"raw": raw, "provider_name": "P"}}}


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    async def _sleep(_seconds):
        return None
    monkeypatch.setattr(chat_model.asyncio, "sleep", _sleep)


def _base(bodies, max_retries=3):
    """A Base chat model whose HTTP replies are `bodies` in order (the last repeats)."""
    calls = []

    def handle(request):
        calls.append(request)
        if callable(bodies):
            return httpx.Response(200, json=bodies(json.loads(request.content)["messages"]))
        return httpx.Response(200, json=bodies[min(len(calls) - 1, len(bodies) - 1)])

    model = Base("k", "m", "https://example.test/v1", max_retries=max_retries)
    model.async_client = AsyncOpenAI(api_key="k", base_url="https://example.test/v1", max_retries=0,
                                     http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle)))
    return model, calls


async def _chat(model, **kwargs):
    return await model.async_chat("s", [{"role": "user", "content": "q"}], {}, **kwargs)


@pytest.mark.asyncio
async def test_an_in_body_502_is_retried_whatever_its_prose():
    model, calls = _base([_in_body(502, raw="upstream at capacity, KeyError, invalid format"), _ok()])
    assert await _chat(model) == ("answer", 429)
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_an_in_body_400_is_not_retried_and_names_the_provider_error():
    model, calls = _base([_in_body(400, "invalid image", raw="rate limit timeout 503")])
    text, tokens = await _chat(model)
    assert text.startswith("**ERROR**: INVALID_REQUEST - provider returned no choices:") and "invalid image" in text
    assert tokens == 0 and len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("code", [429, 529, 524, 408])
async def test_rate_limit_overload_and_timeout_codes_are_retried(code):
    model, calls = _base([_in_body(code, raw="capacity exceeded"), _ok()])
    assert (await _chat(model))[0] == "answer" and len(calls) == 2


@pytest.mark.asyncio
async def test_a_reply_without_choices_or_error_has_a_fixed_message_and_is_not_retried(caplog):
    caplog.set_level(logging.WARNING)
    model, calls = _base([dict(_ENVELOPE)])
    assert await _chat(model) == ("**ERROR**: GENERIC_ERROR - provider returned no choices", 0)
    assert len(calls) == 1
    assert "no error body" in caplog.text and "1760950000" in caplog.text  # the repr goes to the log only


@pytest.mark.asyncio
async def test_a_choice_without_a_message_is_a_provider_error():
    model, calls = _base([{**_ENVELOPE, "choices": [{"index": 0, "message": None, "finish_reason": "stop"}]}])
    assert (await _chat(model))[0] == "**ERROR**: GENERIC_ERROR - provider returned no choices"
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_an_error_given_as_a_plain_string_is_named():
    model, calls = _base([{**_ENVELOPE, "error": "upstream went away"}])
    text, _ = await _chat(model)
    assert text.startswith("**ERROR**: GENERIC_ERROR - provider returned no choices:") and "upstream went away" in text
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_retries_exhausted_name_the_provider_error():
    model, calls = _base([_in_body(502)], max_retries=2)
    text, _ = await _chat(model)
    assert text.startswith("**ERROR**: MAX_RETRIES_EXCEEDED") and "Provider returned error" in text
    assert len(calls) == 3


@pytest.mark.asyncio
async def test_a_per_request_timeout_keeps_one_attempt():
    model, calls = _base([_in_body(502), _ok()])
    text, _ = await _chat(model, timeout=5)
    assert text.startswith("**ERROR**: MAX_RETRIES_EXCEEDED") and len(calls) == 1


@pytest.mark.asyncio
async def test_empty_content_cut_by_length_stays_empty_and_is_logged(caplog):
    # a bare truncation notice would pass every caller's empty-answer fallback as content (review r2 F1)
    caplog.set_level(logging.WARNING)
    model, _ = _base([_ok(content=None, finish="length")])
    assert await _chat(model) == ("", 429)
    assert "empty answer (finish_reason=length)" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("content", ["", "   ", None])
async def test_empty_content_that_stopped_stays_empty_and_is_logged(content, caplog):
    caplog.set_level(logging.WARNING)
    model, calls = _base([_ok(content=content)])
    assert await _chat(model) == ("", 429)
    assert "empty answer (finish_reason=stop)" in caplog.text and len(calls) == 1


@pytest.mark.asyncio
async def test_empty_content_stopped_by_a_content_filter_is_an_error():
    model, calls = _base([_ok(content=None, finish="content_filter")])
    text, _ = await _chat(model)
    assert text.startswith("**ERROR**: CONTENT_FILTERED") and len(calls) == 1


@pytest.mark.asyncio
async def test_empty_content_that_ended_in_a_choice_error_is_classified_by_its_code():
    errored = {**_ENVELOPE, "choices": [{"index": 0, "message": {"role": "assistant", "content": ""},
                                         "finish_reason": "error", "error": {"code": 502, "message": "midway"}}]}
    model, calls = _base([errored, _ok()])
    assert (await _chat(model))[0] == "answer" and len(calls) == 2
    model, calls = _base([{**errored, "choices": [{**errored["choices"][0], "error": {"code": 400, "message": "bad"}}]}])
    text, _ = await _chat(model)
    assert text.startswith("**ERROR**: INVALID_REQUEST") and "bad" in text and len(calls) == 1


@pytest.mark.asyncio
async def test_a_normal_answer_is_unchanged():
    model, calls = _base([_ok(" answer ")])
    assert await _chat(model) == ("answer", 429)
    model, _ = _base([_ok("partial", finish="length")])
    assert (await _chat(model))[0] == "partial" + LENGTH_NOTIFICATION_EN


@pytest.mark.asyncio
async def test_the_tools_path_classifies_by_the_in_body_code():
    model, calls = _base([_in_body(400, "bad tool schema")])
    text, _ = await model.async_chat_with_tools("s", [{"role": "user", "content": "q"}], {})
    assert text.startswith("**ERROR**: INVALID_REQUEST") and "bad tool schema" in text
    assert len(calls) == 1  # the old "500 response structure error" retried this one, re-running the tools
    model, calls = _base([_in_body(502), _ok()])
    assert (await model.async_chat_with_tools("s", [{"role": "user", "content": "q"}], {}))[0] == "answer"
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_the_max_rounds_fallback_retries_its_own_call_without_rerunning_the_tools():
    tool_call = {**_ENVELOPE, "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
        "role": "assistant", "content": None,
        "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "lookup", "arguments": "{}"}}]}}]}
    model, calls = _base([tool_call, _in_body(502), _ok("final")])
    runs = []

    class _Session:
        async def tool_call_async(self, name, args):
            runs.append(name)
            return "looked up"

    model.bind_tools(_Session(), [{"type": "function", "function": {"name": "lookup", "parameters": {
        "type": "object", "properties": {}}}}])
    model.max_rounds = 0
    text, _ = await model.async_chat_with_tools("s", [{"role": "user", "content": "q"}], {})
    assert text.endswith("final") and runs == ["lookup"] and len(calls) == 3  # review r2 F2: one tool run


async def _tools(model):
    return await model.async_chat_with_tools("s", [{"role": "user", "content": "q"}], {})


@pytest.mark.asyncio
async def test_the_tools_path_handles_an_empty_answer_like_the_plain_path(caplog):
    # register candidate (inv-188 review r2 F4): content=None raised TypeError, classified GENERIC
    caplog.set_level(logging.WARNING)
    model, calls = _base([_ok(content=None)])
    assert await _tools(model) == ("", 429) and len(calls) == 1
    assert "empty answer (finish_reason=stop)" in caplog.text
    model, _ = _base([_ok(content=None, finish="length")])
    assert (await _tools(model))[0] == ""                                  # no bare truncation notice
    model, calls = _base([_ok(content=None, finish="content_filter")])
    assert (await _tools(model))[0].startswith("**ERROR**: CONTENT_FILTERED") and len(calls) == 1
    errored = {**_ENVELOPE, "choices": [{"index": 0, "message": {"role": "assistant", "content": None},
                                         "finish_reason": "error", "error": {"code": 502, "message": "midway"}}]}
    model, calls = _base([errored, _ok()])
    assert (await _tools(model))[0] == "answer" and len(calls) == 2


@pytest.mark.asyncio
async def test_the_litellm_tools_path_handles_an_empty_answer_like_the_plain_path(monkeypatch, caplog):
    caplog.set_level(logging.WARNING)
    model, calls = _litellm([_model_response(_ok(content=None))], monkeypatch)
    assert (await _tools(model))[0] == "" and "empty answer (finish_reason=stop)" in caplog.text
    model, _ = _litellm([_model_response(_ok(content=None, finish="length"))], monkeypatch)
    assert (await _tools(model))[0] == ""
    model, calls = _litellm([_model_response(_in_body(400, "bad tool schema"))], monkeypatch)
    text, _ = await _tools(model)
    assert text.startswith("**ERROR**: INVALID_REQUEST") and "bad tool schema" in text and len(calls) == 1
    model, calls = _litellm([_model_response(_ok(content=None, finish="content_filter"))], monkeypatch)
    assert (await _tools(model))[0].startswith("**ERROR**: CONTENT_FILTERED") and len(calls) == 1
    model, _ = _litellm([_model_response(_ok("partial", finish="length"))], monkeypatch)
    assert (await _tools(model))[0] == "partial" + LENGTH_NOTIFICATION_EN


_TOOL_CALL = {**_ENVELOPE, "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
    "role": "assistant", "content": None,
    "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "lookup", "arguments": "{}"}}]}}]}
_EMPTY_502 = {**_ENVELOPE, "choices": [{"index": 0, "message": {"role": "assistant", "content": None},
                                        "finish_reason": "error", "error": {"code": 502, "message": "midway"}}]}


def _with_lookup_tool(model):
    runs = []

    class _Session:
        async def tool_call_async(self, name, args):
            runs.append(name)
            return "looked up"

    model.bind_tools(_Session(), [{"type": "function", "function": {"name": "lookup", "parameters": {
        "type": "object", "properties": {}}}}])
    model.max_rounds = 3
    return runs


def _provider(after_tool):
    """Answers like a model: a tool call until the conversation carries the tool's result, then the replies
    of `after_tool` in order (the last repeats). A replay of the conversation therefore calls the tool again."""
    seen = []

    def reply(messages):
        if not any(m.get("role") == "tool" for m in messages):
            return _TOOL_CALL
        seen.append(1)
        return after_tool[min(len(seen) - 1, len(after_tool) - 1)]
    return reply


@pytest.mark.asyncio
async def test_a_failed_round_after_a_tool_ran_is_retried_without_rerunning_the_tool():
    # review of the tools-path follow-up, F1: escaping to the outer loop replayed the conversation, tools included
    model, calls = _base(_provider([_EMPTY_502, _ok("final")]))
    runs = _with_lookup_tool(model)
    text, _ = await _tools(model)
    assert runs == ["lookup"] and len(calls) == 3 and text.endswith("final") and text.count("<tool_call>") == 1
    model, calls = _base(_provider([_EMPTY_502]), max_retries=1)
    runs = _with_lookup_tool(model)
    text, _ = await _tools(model)
    assert runs == ["lookup"] and len(calls) == 3 and text.startswith("**ERROR**: MAX_RETRIES_EXCEEDED")


@pytest.mark.asyncio
async def test_a_failed_litellm_round_after_a_tool_ran_is_retried_without_rerunning_the_tool(monkeypatch):
    provider = _provider([_in_body(502), _ok("final")])
    calls = []

    async def _acompletion(**kwargs):
        calls.append(kwargs)
        return _model_response(provider(kwargs["messages"]))

    monkeypatch.setattr(chat_model.litellm, "acompletion", _acompletion)
    model = LiteLLMBase("k", "m", provider="OpenAI", max_retries=3)
    runs = _with_lookup_tool(model)
    text, _ = await _tools(model)
    assert runs == ["lookup"] and len(calls) == 3 and text.endswith("final")


@pytest.mark.asyncio
async def test_the_tools_path_edge_shapes():
    model, _ = _base([{**_ENVELOPE, "choices": [{"index": 0, "finish_reason": "stop", "message": {
        "role": "assistant", "content": None, "reasoning_content": "thought"}}]}])
    assert (await _tools(model))[0] == "<think>thought</think>"           # was TypeError; the bundle strips it
    model, _ = _base([_ok("   ")])
    assert (await _tools(model))[0] == ""


def test_the_vision_retry_decision_reads_the_status_code_not_the_prose():
    from rag.llm.chat_model import provider_reply_error
    from rag.llm.cv_model import GptV4, _transient_retry_delay

    model = GptV4("k", model_name="m", base_url="http://x/v1", max_retries=3, retry_interval=0.0)

    def reply(code, raw):
        return SimpleNamespace(choices=None, model_extra={"error": {"code": code, "message": "m", "metadata": {"raw": raw}}})

    assert _transient_retry_delay(model, provider_reply_error(reply(400, "rate limit 503")), 0) is None
    assert _transient_retry_delay(model, provider_reply_error(reply(502, "invalid KeyError")), 0) is not None


# ---- LiteLLMBase: litellm builds ModelResponse objects; an absent choices list becomes one empty choice ----

def _litellm(responses, monkeypatch, max_retries=3):
    calls = []

    async def _acompletion(**_kwargs):
        calls.append(_kwargs)
        return responses[min(len(calls) - 1, len(responses) - 1)]

    monkeypatch.setattr(chat_model.litellm, "acompletion", _acompletion)
    model = LiteLLMBase("k", "m", provider="OpenAI", max_retries=max_retries)
    return model, calls


def _model_response(body):
    return litellm.ModelResponse(**body)


@pytest.mark.asyncio
async def test_litellm_normal_and_length_cut_empty_answers(monkeypatch):
    model, _ = _litellm([_model_response(_ok(" answer "))], monkeypatch)
    assert (await _chat(model))[0] == "answer"
    model, _ = _litellm([_model_response(_ok(content=None, finish="length"))], monkeypatch)
    assert (await _chat(model))[0] == ""
    model, _ = _litellm([_model_response(_ok("partial", finish="length"))], monkeypatch)
    assert (await _chat(model))[0] == "partial" + LENGTH_NOTIFICATION_EN


@pytest.mark.asyncio
async def test_litellm_in_body_error_is_a_provider_error(monkeypatch):
    # litellm turns a body without choices into one empty choice; the in-body error survives (review r2 F3)
    model, calls = _litellm([_model_response(_in_body(502)), _model_response(_ok())], monkeypatch)
    assert (await _chat(model))[0] == "answer" and len(calls) == 2
    model, calls = _litellm([_model_response(_in_body(400, "invalid image", raw="rate limit 503"))], monkeypatch)
    text, _ = await _chat(model)
    assert text.startswith("**ERROR**: INVALID_REQUEST") and "invalid image" in text and len(calls) == 1


@pytest.mark.asyncio
async def test_litellm_content_filter_is_an_error(monkeypatch):
    model, calls = _litellm([_model_response(_ok(content=None, finish="content_filter"))], monkeypatch)
    text, _ = await _chat(model)
    assert text.startswith("**ERROR**: CONTENT_FILTERED") and len(calls) == 1


@pytest.mark.asyncio
async def test_litellm_reply_without_choices_is_a_provider_error(monkeypatch):
    model, calls = _litellm([SimpleNamespace(choices=[], usage=None)], monkeypatch)
    assert await _chat(model) == ("**ERROR**: GENERIC_ERROR - provider returned no choices", 0)
    assert len(calls) == 1


# ---- error text is passed on whole, and never becomes content ----

def test_the_bundle_leaves_an_error_reply_whole():
    from api.db.services.llm_service import LLMBundle

    error = '**ERROR**: SERVER_ERROR - provider returned no choices: {"metadata": {"raw": "<think>x</think> y"}}'
    assert LLMBundle._remove_reasoning_content(None, error) == error
    assert LLMBundle._remove_reasoning_content(None, "<think>a</think>b") == "b"


def _verdict():
    from api.db.services.answer_faithfulness import FaithfulnessVerdict

    return FaithfulnessVerdict(passed=False, reason="unsupported", unfaithful_spans=("claim",))


class _Replying:
    def __init__(self, reply):
        self.reply = reply

    async def async_chat(self, *_args, **_kwargs):
        return self.reply


@pytest.mark.asyncio
async def test_an_error_reply_is_neither_a_repair_nor_a_revision():
    from api.db.services.answer_faithfulness import repair_unfaithful_answer, revise_unfaithful_answer

    error = "**ERROR**: SERVER_ERROR - provider returned no choices"
    assert await repair_unfaithful_answer(answer_mdl=_Replying(error), original_answer="a", verdict=_verdict()) is None
    revised = await revise_unfaithful_answer(answer="a", evidence="e", verdict=_verdict(), chat_mdl=_Replying(error),
                                             max_tokens=64)
    assert (revised.revised_answer, revised.revised, revised.reason) == ("a", False, f"revision_error: {error}")
    assert await repair_unfaithful_answer(answer_mdl=_Replying("fixed"), original_answer="a", verdict=_verdict()) == "fixed"
    revised = await revise_unfaithful_answer(answer="a", evidence="e", verdict=_verdict(), chat_mdl=_Replying("fixed"),
                                             max_tokens=64)
    assert (revised.revised_answer, revised.revised) == ("fixed", True)


def test_a_failed_window_is_left_out_of_the_merged_answer():
    from rag.prompts.generator import merge_window_answers

    error = "**ERROR**: SERVER_ERROR - provider returned no choices"
    assert merge_window_answers(["one [ID:1]", error, "two"]) == "one [ID:1]\n\ntwo"
    assert merge_window_answers([error, "**ERROR**: other"]) == error
    assert merge_window_answers(["one", "", "one"]) == "one"


@pytest.mark.asyncio
async def test_an_error_reply_is_not_a_tool_memory():
    from rag.prompts.generator import tool_call_summary

    mdl = _Replying("**ERROR**: SERVER_ERROR - x")
    mdl.max_length = 4096
    assert await tool_call_summary(mdl, "search", {}, "result") == ""
    mdl.reply = "The tool said **ERROR**: not found"
    assert await tool_call_summary(mdl, "search", {}, "result") == "The tool said **ERROR**: not found"


@pytest.mark.asyncio
async def test_an_error_reply_is_not_wiki_page_content(monkeypatch):
    from rag.advanced_rag.knowlege_compile import wiki

    monkeypatch.setattr(wiki, "_knowledge_compile_gen_conf", lambda _mdl, conf: conf)
    mdl = _Replying("**ERROR**: SERVER_ERROR - x")
    mdl.max_length = 4096
    assert await wiki._wiki_chat_text(mdl, "s", "u", 0.1, 5) == ""
    mdl.reply = "Page body"
    assert await wiki._wiki_chat_text(mdl, "s", "u", 0.1, 5) == "Page body"


@pytest.mark.asyncio
async def test_an_error_reply_is_not_a_skill_label():
    import asyncio

    from rag.svr.task_executor_refactor.dataset_skill_generator import label_skill_node_one

    assert await label_skill_node_one("summary", _Replying("**ERROR**: SERVER_ERROR - x"), asyncio.Semaphore(1)) == "cluster"
    assert await label_skill_node_one("summary", _Replying("Herbal Decoctions"), asyncio.Semaphore(1)) == "herbal-decoctions"
