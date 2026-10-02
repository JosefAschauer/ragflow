#
#  Copyright 2025 The InfiniFlow Authors. All Rights Reserved.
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

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from rag.flow.compiler.compiler import Compiler


@pytest.mark.asyncio
async def test_pipeline_tree_template_preserves_canonical_raptor_knobs():
    compiler = object.__new__(Compiler)
    compiler._canvas = SimpleNamespace(task_id="task-1")
    compiler.callback = MagicMock()
    embedding_model = MagicMock()
    embedding_model.encode.return_value = ([[0.1, 0.2]], 2)
    raptor_cfg = {
        "clustering_threshold": 0.42,
        "threshold": 0.1,
        "clustering_method": "ahc",
        "tree_builder": "raptor",
        "max_token": 333,
        "max_cluster": 17,
    }

    with patch(
        "rag.svr.task_executor_refactor.raptor_service.RaptorService.build_doc_tree",
        new=AsyncMock(return_value=None),
    ) as build_doc_tree:
        await compiler._compile_tree_templates(
            [("template-1", {"raptor": raptor_cfg})],
            {"template-1": MagicMock()},
            embedding_model,
            [{"id": "chunk-1", "text": "source text"}],
            "tenant-1",
            "kb-1",
            "doc-1",
            "example.pdf",
            # Upstream #19156: tree templates run through the doc's LLM pool.
            MagicMock(wrap=lambda mdl, **_kw: mdl),
        )

    kwargs = build_doc_tree.await_args.kwargs
    assert kwargs["raptor_config"]["clustering_threshold"] == 0.42
    assert "threshold" not in kwargs["raptor_config"]
    assert kwargs["raptor_config"]["max_token"] == 333
    assert kwargs["raptor_config"]["max_cluster"] == 17
    assert kwargs["tree_builder"] == "raptor"
    assert kwargs["clustering_method"] == "ahc"
