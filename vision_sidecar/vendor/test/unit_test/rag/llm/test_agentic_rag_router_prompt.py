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
"""Pin invariant 202 (d): the agentic RAG router prompt lives in rag/prompts/agentic_rag_router.md.

Operator contract: prompt text lives in rag/prompts/*.md, never built in Python. The move is byte-identical: the
golden strings below are the text `RAGTools.sys_prompt` built inline before the move. Outside the advanced_rag test
directory, whose conftest replaces modules in sys.modules."""

import pytest

from rag.advanced_rag.agentic_rag import RAGTools

_BODY = (
    "You are a smart agent. For any question that needs "
    "evidence from the knowledge bases or the web, call the `rag` tool "
    "with a self-contained question — it runs the full search-and-answer "
    "pipeline and returns a cited answer.\n"
    "After the `rag` tool returns, do not call `rag` again for the same "
    "user question. Use the returned cited answer as the final answer "
    "unless the user explicitly asks a new question.\n"
    "CRITICAL — preserve the full multi-hop structure when phrasing the "
    "`rag` question. A question that compares two or more DISTINCT "
    'targets or needs an arithmetic result across them ("how much taller '
    'is X than Y", "how many days after A\'s death did B die", "which of '
    'these was discovered last") MUST keep every target and relation in '
    "the question you pass to `rag`. Never rewrite a comparison into a "
    "single-entity question — dropping the second entity (e.g. the "
    'purchaser in "how many days after his death did the man who '
    'purchased it in 1933 die") makes the pipeline answer only the first '
    "part. Pass the complete comparison.\n"
)
_SUMMARIZE = (
    "- Call `summarize_document` ONLY when the user explicitly asks to summarise a specific document ('summarise the "
    "security audit', 'tldr the onboarding guide'). It needs a document ID.\n"
)
_TAIL = "Do not invent facts and do not fabricate document IDs."


class _Model:
    max_length = 8192

    def clone(self):
        return self


def _tools(unstructured: bool, system_prompt: str = ""):
    tools = RAGTools([], _Model())
    tools.has_unstructured = lambda: unstructured
    tools.system_prompt = system_prompt
    return tools


@pytest.mark.parametrize("unstructured", [True, False], ids=["with-summarize", "without-summarize"])
def test_the_router_prompt_renders_byte_identically(unstructured):
    expected = _BODY + (_SUMMARIZE if unstructured else "") + _TAIL
    assert _tools(unstructured).sys_prompt() == expected


def test_the_dialog_system_prompt_still_comes_first():
    assert _tools(False, "Be brief.").sys_prompt() == "Be brief.\n\n" + _BODY + _TAIL


def test_the_text_is_not_built_in_python():
    import inspect

    from rag.advanced_rag import agentic_rag

    assert "You are a smart agent" not in inspect.getsource(agentic_rag)
