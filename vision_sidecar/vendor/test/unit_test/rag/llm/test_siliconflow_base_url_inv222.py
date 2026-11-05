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

"""Invariant 222 (RC-64): ``SILICONFLOWEmbed`` and its subclasses post to the configured endpoint.

The endpoint used to be decided by the substring ``"/embeddings"`` anywhere in the URL, so a host named
``embeddings`` kept ``/v1`` (404), and ``urljoin`` dropped the last path segment before a query. A blank
NovitaAI/GiteeAI value fell through to the SiliconFlow default and sent that provider's key to SiliconFlow.
"""

from unittest.mock import MagicMock, patch

import pytest

from rag.llm.embedding_model import GiteeEmbed, NovitaEmbed, SILICONFLOWEmbed

PUBLIC = "https://api.siliconflow.cn/v1/embeddings"
_DEFAULT = object()


def _post_url(cls, base_url):
    model = cls("k", "some-model") if base_url is _DEFAULT else cls("k", "some-model", base_url=base_url)
    response = MagicMock(status_code=200)
    response.json.return_value = {"data": [{"embedding": [0.1, 0.2]}], "usage": {"total_tokens": 2}}
    with patch("rag.llm.embedding_model.requests.post", return_value=response) as post:
        model.encode(["hello"])
    assert post.call_count == 1
    return post.call_args.args[0]


@pytest.mark.parametrize(
    "base_url, expected",
    [
        # Unchanged from the old rule.
        ("https://api.siliconflow.cn/v1", PUBLIC),
        ("https://api.siliconflow.cn/v1/", PUBLIC),
        ("  https://api.siliconflow.cn/v1  ", PUBLIC),
        ("http://local:8080/v1/embeddings", "http://local:8080/v1/embeddings"),
        ("http://local:8080", "http://local:8080/embeddings"),
        ("http://local:8080/", "http://local:8080/embeddings"),
        ("", PUBLIC),
        (None, PUBLIC),
        ("   ", PUBLIC),
        (_DEFAULT, PUBLIC),
        # Only the path decides; the host and the query are kept.
        ("http://embeddings:8080/v1", "http://embeddings:8080/v1/embeddings"),
        ("http://local:8080/embeddings-proxy/v1", "http://local:8080/embeddings-proxy/v1/embeddings"),
        ("http://local:8080/embeddings/v1", "http://local:8080/embeddings/v1/embeddings"),  # only the LAST segment
        ("http://local:8080/v1/embeddings?x=1", "http://local:8080/v1/embeddings?x=1"),
        ("http://local:8080/v1?x=1", "http://local:8080/v1/embeddings?x=1"),
        ("http://local:8080/v1/embeddings/", "http://local:8080/v1/embeddings"),
    ],
)
def test_siliconflow_posts_to_the_configured_endpoint(base_url, expected):
    assert _post_url(SILICONFLOWEmbed, base_url) == expected


@pytest.mark.parametrize(
    "cls, default",
    [(NovitaEmbed, "https://api.novita.ai/v3/openai/embeddings"), (GiteeEmbed, "https://ai.gitee.com/v1/embeddings")],
)
@pytest.mark.parametrize("blank", [_DEFAULT, None, "", "   "])
def test_subclass_blank_url_uses_its_own_default(cls, default, blank):
    assert _post_url(cls, blank) == default


def test_subclass_configured_url_follows_the_path_rule():
    assert _post_url(NovitaEmbed, "http://embeddings:8080/v3/openai") == "http://embeddings:8080/v3/openai/embeddings"


def test_factories_resolve_to_these_classes():
    # TenantLLMService.model_instance builds EmbeddingModel[llm_factory](key, name, base_url=api_base).
    from rag.llm import EmbeddingModel

    assert EmbeddingModel["SILICONFLOW"] is SILICONFLOWEmbed
    assert EmbeddingModel["NovitaAI"] is NovitaEmbed
    assert EmbeddingModel["GiteeAI"] is GiteeEmbed
