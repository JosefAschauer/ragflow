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
"""The GraphRAG availability probe is a prompt, so it lives in rag/prompts/.

Contract (codex review 2026-08-10): prompts live in `rag/prompts/*.md` and are
rendered through Jinja — never string-built in Python. The probe keeps its
nonce: a cached "OK" must not prove the provider can generate.
"""

import ast
import pathlib

from rag.graphrag.general.index import GRAPHRAG_AVAILABILITY_PROBE_TEMPLATE
from rag.prompts.generator import PROMPT_JINJA_ENV

_INDEX_PY = pathlib.Path("rag/graphrag/general/index.py")


def test_the_probe_prompt_is_not_string_built_in_python():
    tree = ast.parse(_INDEX_PY.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            text = "".join(
                v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str)
            )
            assert "availability probe" not in text, "the probe prompt is string-built in Python again"


def test_the_probe_template_loads_from_the_prompts_directory_and_keeps_the_nonce():
    assert GRAPHRAG_AVAILABILITY_PROBE_TEMPLATE, "template did not load from rag/prompts/"
    rendered = PROMPT_JINJA_ENV.from_string(GRAPHRAG_AVAILABILITY_PROBE_TEMPLATE).render(probe_nonce="123.456")
    assert "123.456" in rendered, "the nonce must survive rendering — it defeats the LLM response cache"
    assert "{{" not in rendered
