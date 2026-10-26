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
"""Pin invariant 194 (RC-26 follow-up, D-A2): the terminal ``rag`` tool returns the research answer unchanged.

``rag`` is always terminal (``rag_agent`` sets ``terminal_tools = {"rag"}``; the tool loops default to it), so no
model ever reads its return value: a short-circuit hands it to the user. The ``[Research status]`` hint it used to
append for the outer model therefore reached the user as part of the answer, and with an empty research answer the
hint alone counted as a non-empty terminal answer. The verdict is logged instead.
"""

import logging

import pytest

from rag.advanced_rag.agentic_rag import RAGTools


class _FakeChatModel:
    max_length = 8192

    def clone(self):
        return self


def _research(answer, verdict):
    async def fake_run_agentic_rag(tools, messages):
        tools._rag_verdict = verdict
        if answer:
            yield answer

    return fake_run_agentic_rag


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["INSUFFICIENT", "USEFUL_BUT_INCOMPLETE", "CONFLICTING", "UNANSWERABLE"])
async def test_an_insufficient_verdict_leaves_the_answer_unchanged(monkeypatch, status):
    verdict = {"status": status, "missing_claims": ["a gap"], "feedback": "more needed"}
    monkeypatch.setattr("rag.advanced_rag.agentic_rag_graph.run_agentic_rag", _research("the answer [ID:1]", verdict))
    tools = RAGTools([], _FakeChatModel())
    # Twice: the second insufficient round used to switch to the "STOP calling rag" variant.
    assert await tools.rag("q one") == "the answer [ID:1]"
    assert await tools.rag("q two") == "the answer [ID:1]"


@pytest.mark.asyncio
async def test_an_empty_answer_stays_empty_so_the_tool_loop_falls_through(monkeypatch):
    monkeypatch.setattr("rag.advanced_rag.agentic_rag_graph.run_agentic_rag",
                        _research("", {"status": "INSUFFICIENT", "missing_claims": []}))
    assert await RAGTools([], _FakeChatModel()).rag("q") == ""


@pytest.mark.asyncio
async def test_the_verdict_is_logged(monkeypatch, caplog):
    monkeypatch.setattr("rag.advanced_rag.agentic_rag_graph.run_agentic_rag",
                        _research("x", {"status": "INSUFFICIENT", "missing_claims": ["a gap"]}))
    with caplog.at_level(logging.INFO):
        await RAGTools([], _FakeChatModel()).rag("q")
    assert any("INSUFFICIENT" in r.getMessage() and "a gap" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_a_sufficient_verdict_logs_nothing_extra(monkeypatch, caplog):
    monkeypatch.setattr("rag.advanced_rag.agentic_rag_graph.run_agentic_rag",
                        _research("x", {"status": "SUFFICIENT"}))
    with caplog.at_level(logging.INFO):
        assert await RAGTools([], _FakeChatModel()).rag("q") == "x"
    assert not any("research verdict" in r.getMessage() for r in caplog.records)
