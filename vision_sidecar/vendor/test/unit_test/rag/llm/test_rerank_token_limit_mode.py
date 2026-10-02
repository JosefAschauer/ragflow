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
"""Invariant 95 (v0.27.2 integration): rerank input is never silently shortened.

Upstream #19404 added RERANK_TOKEN_LIMIT_MODE with a ``truncate`` default in
``Base.similarity``. The fork defaults to ``passthrough`` so Jina text rerank
(and every other ``Base.similarity`` path) submits the evidence unchanged; an
over-limit input is either the provider's visible error or, with
``raise_error``, an explicit ValueError.
"""

import numpy as np
import pytest

from rag.llm import rerank_model
from rag.llm.rerank_model import JinaRerank


class _Recorder(JinaRerank):
    def __init__(self, max_token):
        super().__init__("key", "jina-reranker-v2-base-multilingual", max_token=max_token)
        self.sent = None

    def _compute_rank(self, query, texts):
        self.sent = list(texts)
        return np.ones(len(texts)), 0


LONG = "evidence " * 3000  # far above the 64-token limit used below


@pytest.mark.p1
def test_default_mode_is_passthrough():
    assert rerank_model.RERANK_TOKEN_LIMIT_MODE == "passthrough"


@pytest.mark.p1
def test_passthrough_sends_jina_text_unshortened(monkeypatch):
    monkeypatch.setattr(rerank_model, "RERANK_TOKEN_LIMIT_MODE", "passthrough")
    mdl = _Recorder(max_token=64)
    mdl.similarity("q", [LONG])
    assert mdl.sent == [LONG]


@pytest.mark.p1
def test_raise_error_mode_refuses_over_limit_input(monkeypatch):
    monkeypatch.setattr(rerank_model, "RERANK_TOKEN_LIMIT_MODE", "raise_error")
    mdl = _Recorder(max_token=64)
    with pytest.raises(ValueError, match="exceeding the configured maximum"):
        mdl.similarity("q", [LONG])
    assert mdl.sent is None
