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
"""Invariant 194 (round 3, S1 C3): an agent component request that asks for `[ID:n]` markers (the prompt
carries `citation_prompt`) sends no presence/frequency penalties, by invariant 191's rule; a request that does
not cite keeps the node's values. One INFO line per component run names the removed values."""

import logging
from types import SimpleNamespace

import pytest

from agent.component import agent_with_tools as agent_module
from agent.component import categorize as categorize_module
from agent.component import llm as llm_module
from agent.component.agent_with_tools import Agent, AgentParam
from agent.component.categorize import Categorize, CategorizeParam
from agent.component.llm import LLM, LLMParam

pytestmark = pytest.mark.p1

_PENALTY_KEYS = ("presence_penalty", "frequency_penalty")
_CHUNKS = {"ck-0": {"chunk_id": "ck-0", "content_with_weight": "Yin is the receptive principle.", "doc_id": "d-0",
                    "docnm_kwd": "doc.pdf"}}


class _Recorder:
    def __init__(self, answer="Yin is receptive [ID:0]."):
        self.answer = answer
        self.max_length = 8192
        self.gen_confs = []

    async def async_chat(self, system, history, gen_conf, **_kwargs):
        self.gen_confs.append(dict(gen_conf))
        return self.answer

    async def async_chat_streamly_delta(self, system, history, gen_conf, **_kwargs):
        self.gen_confs.append(dict(gen_conf))
        yield self.answer


def _canvas(chunks, *, message_downstream=False, history=()):
    return SimpleNamespace(
        globals={},
        task_id="task",
        get_tenant_id=lambda: "tenant",
        get_reference=lambda: {"chunks": dict(chunks), "doc_aggs": {}},
        get_history=lambda _n: [dict(m) for m in history],
        get_component=lambda _cid: {"downstream": ["message-1"] if message_downstream else []},
        get_component_obj=lambda _cid: SimpleNamespace(component_name="Message"),
        is_canceled=lambda: False,
        get_variable_value=lambda _key: "What is yin?",
    )


def _param(cls, *, cite=True, penalties=True):
    param = cls()
    param.sys_prompt = "Answer the question."
    param.prompts = [{"role": "user", "content": "What is yin?"}]
    param.cite = cite
    param.temperature = 0.2
    param.temperatureEnabled = True
    if penalties:
        param.presence_penalty = 0.4
        param.frequency_penalty = 0.7
        param.presencePenaltyEnabled = True
        param.frequencyPenaltyEnabled = True
    return param


def _component(cls, param, canvas, monkeypatch, *, cpn_id="llm-1"):
    monkeypatch.setattr(llm_module, "resolve_model_type", lambda _tenant, _llm_id: ["chat"])
    monkeypatch.setattr(llm_module, "resolve_model_config", lambda _tenant, _type, _llm_id: {})
    cpn = cls.__new__(cls)
    cpn._canvas = canvas
    cpn._id = cpn_id
    cpn._param = param
    cpn._unrunnable = ""
    cpn._unrunnable_error = ""
    cpn.chat_mdl = _Recorder()
    cpn.imgs = []
    if cls is Agent:
        cpn.tools = {"lookup_0": object()}
        cpn.tool_meta = []
        cpn.toolcall_session = None
        cpn.callback = lambda *_args, **_kwargs: None
    return cpn


def _penalties(gen_conf):
    return {k: gen_conf[k] for k in _PENALTY_KEYS if k in gen_conf}


def _penalty_lines(caplog):
    return [r.getMessage() for r in caplog.records if "are not applied to answers that cite" in r.getMessage()]


async def _run_llm(cpn):
    await cpn._invoke_async()
    content = cpn.output("content")
    if callable(content):  # the streaming path hands the Message node a partial
        return "".join([piece async for piece in content()])
    return content


# ---- A / B / C: the LLM component ----

@pytest.mark.asyncio
async def test_a_cited_non_stream_llm_request_sends_no_penalties(monkeypatch, caplog):
    cpn = _component(LLM, _param(LLMParam), _canvas(_CHUNKS), monkeypatch)
    with caplog.at_level(logging.INFO):
        answer = await _run_llm(cpn)
    assert answer == "Yin is receptive [ID:0]."
    assert [_penalties(c) for c in cpn.chat_mdl.gen_confs] == [{}]
    assert cpn.chat_mdl.gen_confs[0]["temperature"] == 0.2
    assert _penalty_lines(caplog) == [
        "Removed presence_penalty=0.4, frequency_penalty=0.7: presence/frequency penalties are not applied to answers "
        "that cite or to grounding: they suppress repeated citation markers and distort verbatim extraction"
    ]


@pytest.mark.asyncio
async def test_b_cited_streaming_llm_request_sends_no_penalties(monkeypatch):
    cpn = _component(LLM, _param(LLMParam), _canvas(_CHUNKS, message_downstream=True), monkeypatch)
    answer = await _run_llm(cpn)
    assert answer == "Yin is receptive [ID:0]."
    assert [_penalties(c) for c in cpn.chat_mdl.gen_confs] == [{}]


@pytest.mark.asyncio
async def test_c_cited_structured_llm_request_sends_no_penalties(monkeypatch):
    cpn = _component(LLM, _param(LLMParam), _canvas(_CHUNKS), monkeypatch)
    cpn._param.outputs["structured"] = {"properties": {"principle": {"type": "string"}}}
    cpn.chat_mdl.answer = '{"principle": "yin [ID:0]"}'
    await cpn._invoke_async()
    assert cpn.output("structured") == {"principle": "yin [ID:0]"}
    assert [_penalties(c) for c in cpn.chat_mdl.gen_confs] == [{}]


@pytest.mark.asyncio
async def test_an_uncited_llm_request_keeps_the_penalties(monkeypatch, caplog):
    for canvas, param in ((_canvas(_CHUNKS), _param(LLMParam, cite=False)), (_canvas({}), _param(LLMParam))):
        cpn = _component(LLM, param, canvas, monkeypatch)
        with caplog.at_level(logging.INFO):
            await _run_llm(cpn)
        assert [_penalties(c) for c in cpn.chat_mdl.gen_confs] == [{"presence_penalty": 0.4, "frequency_penalty": 0.7}]
    assert _penalty_lines(caplog) == []


@pytest.mark.asyncio
async def test_a_cited_request_with_penalties_switched_off_logs_nothing(monkeypatch, caplog):
    cpn = _component(LLM, _param(LLMParam, penalties=False), _canvas(_CHUNKS), monkeypatch)
    with caplog.at_level(logging.INFO):
        await _run_llm(cpn)
    assert [_penalties(c) for c in cpn.chat_mdl.gen_confs] == [{}] and _penalty_lines(caplog) == []


@pytest.mark.asyncio
async def test_generate_async_keeps_the_penalties_by_default(monkeypatch):
    # The ingestion Extractor and the schema reformat call `_generate_async` directly, without a cite decision.
    cpn = _component(LLM, _param(LLMParam), _canvas(_CHUNKS), monkeypatch)
    await cpn._generate_async([{"role": "system", "content": "s"}, {"role": "user", "content": "u"}])
    assert [_penalties(c) for c in cpn.chat_mdl.gen_confs] == [{"presence_penalty": 0.4, "frequency_penalty": 0.7}]


# ---- D / E / F: the Agent component ----

@pytest.mark.asyncio
async def test_d_cited_agent_non_stream_request_sends_no_penalties(monkeypatch):
    cpn = _component(Agent, _param(AgentParam), _canvas(_CHUNKS), monkeypatch, cpn_id="agent-1")
    answer = await cpn._invoke_async()
    assert answer == "Yin is receptive [ID:0]."
    assert [_penalties(c) for c in cpn.chat_mdl.gen_confs] == [{}]


@pytest.mark.asyncio
async def test_e_cited_agent_streaming_request_sends_no_penalties(monkeypatch):
    cpn = _component(Agent, _param(AgentParam), _canvas(_CHUNKS), monkeypatch, cpn_id="agent-1")
    prompt, msg, user_defined_prompt = cpn._prepare_prompt_variables()
    pieces = [p async for p in cpn.stream_output_with_tools_async(prompt, msg, user_defined_prompt)]
    assert "".join(pieces) == "Yin is receptive [ID:0]."
    assert [_penalties(c) for c in cpn.chat_mdl.gen_confs] == [{}]


@pytest.mark.asyncio
async def test_f_long_history_draft_and_citation_rewrite_send_no_penalties(monkeypatch, caplog):
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"turn {i}"} for i in range(7)]
    cpn = _component(Agent, _param(AgentParam), _canvas(_CHUNKS, history=history), monkeypatch, cpn_id="agent-1")

    async def _full_question(**_kwargs):
        return "What is yin?"

    monkeypatch.setattr(agent_module, "full_question", _full_question)
    monkeypatch.setattr(agent_module, "kb_prompt", lambda *_args, **_kwargs: ["Yin is the receptive principle."])
    prompt, msg, user_defined_prompt = cpn._prepare_prompt_variables()
    assert len(msg) >= 7
    with caplog.at_level(logging.INFO):
        pieces = [p async for p in cpn.stream_output_with_tools_async(prompt, msg, user_defined_prompt)]
    assert "".join(pieces) == "Yin is receptive [ID:0]."
    assert [_penalties(c) for c in cpn.chat_mdl.gen_confs] == [{}, {}]  # the draft, then the citation rewrite
    assert len(_penalty_lines(caplog)) == 1


@pytest.mark.asyncio
async def test_an_agent_without_chunks_keeps_the_penalties(monkeypatch):
    cpn = _component(Agent, _param(AgentParam), _canvas({}), monkeypatch, cpn_id="agent-1")
    await cpn._invoke_async()
    assert [_penalties(c) for c in cpn.chat_mdl.gen_confs] == [{"presence_penalty": 0.4, "frequency_penalty": 0.7}]


# ---- the uncited reach ----

@pytest.mark.asyncio
async def test_categorize_keeps_the_penalties(monkeypatch):
    param = _param(CategorizeParam)
    param.category_description = {"yin": {"description": "about yin", "examples": [], "to": ["next"]}}
    param.update_prompt()
    cpn = _component(Categorize, param, _canvas(_CHUNKS), monkeypatch)
    recorder = _Recorder(answer="yin")
    monkeypatch.setattr(categorize_module, "resolve_model_config", lambda _tenant, _type, _llm_id: {})
    monkeypatch.setattr(categorize_module, "LLMBundle", lambda _tenant, _config: recorder)
    await cpn._invoke_async()
    assert cpn.output("category_name") == "yin"
    assert [_penalties(c) for c in recorder.gen_confs] == [{"presence_penalty": 0.4, "frequency_penalty": 0.7}]
