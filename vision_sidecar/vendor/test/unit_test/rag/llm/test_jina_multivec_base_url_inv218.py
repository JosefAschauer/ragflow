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

"""Invariant 218 (RC-50): ``JinaMultiVecEmbed`` posts to the configured endpoint.

It used to overwrite every ``base_url`` with the public Jina API, so a ``Jina``
model with a local endpoint would send document text to api.jina.ai.
"""

from unittest.mock import MagicMock, patch

import pytest

from rag.llm.embedding_model import JinaMultiVecEmbed

PUBLIC = "https://api.jina.ai/v1/embeddings"


def _post_url(base_url):
    if base_url is _DEFAULT:
        model = JinaMultiVecEmbed("k", "jina-embeddings-v3")
    else:
        model = JinaMultiVecEmbed("k", "jina-embeddings-v3", base_url=base_url)
    response = MagicMock(status_code=200)
    response.json.return_value = {"data": [{"embedding": [0.1, 0.2]}], "usage": {"total_tokens": 2}}
    with patch("rag.llm.embedding_model.requests.post", return_value=response) as post:
        model.encode(["hello"])
    assert post.call_count == 1
    return post.call_args.args[0]


_DEFAULT = object()


@pytest.mark.parametrize(
    "base_url, expected",
    [
        ("http://local:8080/v1/embeddings", "http://local:8080/v1/embeddings"),
        ("  http://local:8080/v1/embeddings  ", "http://local:8080/v1/embeddings"),
        ("http://local:8080/v1", "http://local:8080/v1/embeddings"),
        ("http://local:8080/v1/", "http://local:8080/v1/embeddings"),
        # A bare host and the rerank/score endpoints of the same provider instance (JinaRerank's rule).
        ("http://local:8080", "http://local:8080/v1/embeddings"),
        ("http://local:8080/", "http://local:8080/v1/embeddings"),
        ("https://api.jina.ai", PUBLIC),
        ("http://local:8080/v1/rerank", "http://local:8080/v1/embeddings"),
        ("http://local:8080/v1/score", "http://local:8080/v1/embeddings"),
        # Only the path decides; the host and the query are kept.
        ("http://embeddings:8080/v1", "http://embeddings:8080/v1/embeddings"),
        ("https://embeddings.internal", "https://embeddings.internal/v1/embeddings"),
        ("http://local:8080/v1?x=1", "http://local:8080/v1/embeddings?x=1"),
        ("", PUBLIC),
        (None, PUBLIC),
        ("   ", PUBLIC),
        (_DEFAULT, PUBLIC),
    ],
)
def test_encode_posts_to_the_configured_endpoint(base_url, expected):
    assert _post_url(base_url) == expected


def test_jina_factory_resolves_to_this_class():
    # TenantLLMService.model_instance builds EmbeddingModel[llm_factory](key, name, base_url=api_base).
    from rag.llm import EmbeddingModel

    assert EmbeddingModel["Jina"] is JinaMultiVecEmbed
