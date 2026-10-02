import numpy as np
import requests

from rag.llm import embedding_model
from rag.llm import huggingface_retrieval_runtime
from rag.llm import vision_retrieval_model
from rag.llm.embedding_model import HuggingFaceEmbed
from rag.llm.embedding_model import OpenAI_APIEmbed
from rag.llm.vision_rerank_model import HuggingFaceVisionRerank
from rag.llm.vision_rerank_model import RemoteVisionRerank
from rag.llm.vision_retrieval_model import HuggingFaceVisionRetrieval
from rag.llm.vision_retrieval_model import RemoteVisionRetrieval
from rag.utils.base64_image import test_image


class _FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"http {self.status_code}")

    def json(self):
        return self._payload


def _token_matrix(rows=2, dims=128):
    matrix = np.zeros((rows, dims), dtype=np.float32)
    for row in range(rows):
        matrix[row, row % dims] = 1.0
    return matrix.tolist()


def test_remote_vision_retrieval_uses_token_embed_and_jina_prompt(monkeypatch):
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append((url, json))
        if json.get("input"):
            return _FakeResponse(
                {
                    "data": [{"data": _token_matrix()}],
                    "usage": {"total_tokens": 7},
                }
            )
        return _FakeResponse(
            {
                "data": [{"data": _token_matrix()}],
                "usage": {"total_tokens": 11},
            }
        )

    monkeypatch.setattr(vision_retrieval_model.requests, "post", fake_post)

    model = RemoteVisionRetrieval(
        key="secret",
        model_name="jinaai/jina-embeddings-v4-vllm-retrieval",
        base_url="http://vision.example/v1",
    )

    query_embedding, query_tokens = model.encode_visual_query("find the balance sheet")
    page_embeddings, page_tokens = model.encode_visual_pages([test_image])

    assert calls[0][0] == "http://vision.example/v1/pooling"
    assert calls[0][1]["task"] == "token_embed"
    assert calls[0][1]["input"] == "Query: find the balance sheet"

    assert calls[1][0] == "http://vision.example/v1/pooling"
    assert calls[1][1]["task"] == "token_embed"
    content = calls[1][1]["messages"][0]["content"]
    assert content[0]["type"] == "image_url"
    assert content[1] == {"type": "text", "text": "Describe the image."}

    assert query_embedding.shape == (2, 128)
    assert page_embeddings[0].shape == (2, 128)
    assert query_tokens == 7
    assert page_tokens == 11


def test_openai_api_embed_uses_jina_retrieval_pooling_for_passages_and_queries(monkeypatch):
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append((url, json, timeout))
        return _FakeResponse(
            {
                "data": [{"data": [[3.0, 4.0], [0.0, 0.0]]}],
                "usage": {"total_tokens": 9},
            }
        )

    monkeypatch.setattr(embedding_model.requests, "post", fake_post)

    model = OpenAI_APIEmbed(
        key="secret",
        model_name="shared-runtime-alias",
        base_url="http://embed.example/v1",
        profile="jina_v4_retrieval",
    )

    page_embeddings, page_tokens = model.encode(["balance sheet page"])
    query_embedding, query_tokens = model.encode_queries("find liabilities")

    assert calls[0][0] == "http://embed.example/v1/pooling"
    assert calls[0][1]["task"] == "token_embed"
    assert calls[0][1]["input"] == ["Passage: balance sheet page"]
    assert calls[1][1]["task"] == "token_embed"
    assert calls[1][1]["input"] == ["Query: find liabilities"]
    np.testing.assert_allclose(page_embeddings, np.array([[0.6, 0.8]], dtype=np.float32))
    np.testing.assert_allclose(query_embedding, np.array([0.6, 0.8], dtype=np.float32))
    assert page_tokens == 9
    assert query_tokens == 9


def test_huggingface_embed_preserves_legacy_embed_contract_without_profile(monkeypatch):
    calls = []

    class _EmbedResponse:
        status_code = 200
        text = "ok"

        def json(self):
            return [[0.1, 0.2]]

    def fake_post(url, json, headers, timeout=None):
        calls.append((url, json))
        return _EmbedResponse()

    monkeypatch.setattr(embedding_model.requests, "post", fake_post)

    model = HuggingFaceEmbed(
        key="secret",
        model_name="BAAI/bge-m3",
        base_url="http://tei.example",
    )

    embeddings, _ = model.encode(["hello"])
    query_embedding, _ = model.encode_queries("hello")

    assert calls[0] == ("http://tei.example/embed", {"inputs": ["hello"]})
    assert calls[1] == ("http://tei.example/embed", {"inputs": "hello"})
    np.testing.assert_allclose(embeddings, np.array([[0.1, 0.2]], dtype=np.float32))
    np.testing.assert_allclose(query_embedding, np.array([0.1, 0.2], dtype=np.float32))


def test_huggingface_embed_uses_remote_jina_runtime_when_profile_is_explicit(monkeypatch):
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append((url, json, timeout))
        return _FakeResponse(
            {
                "data": [[0.6, 0.8]],
                "usage": {"total_tokens": 12},
            }
        )

    monkeypatch.setattr(huggingface_retrieval_runtime.requests, "post", fake_post)

    model = HuggingFaceEmbed(
        key="secret",
        model_name="jinaai/jina-embeddings-v4",
        base_url="http://hf-runtime.example",
        profile="jina_v4_retrieval",
    )

    embeddings, token_count = model.encode(["balance sheet page"])
    query_embedding, query_tokens = model.encode_queries("find liabilities")

    assert calls[0][0] == "http://hf-runtime.example/embed"
    assert calls[0][1]["mode"] == "passage"
    assert calls[0][1]["inputs"] == ["balance sheet page"]
    assert calls[1][1]["mode"] == "query"
    assert calls[1][1]["inputs"] == ["find liabilities"]
    np.testing.assert_allclose(embeddings, np.array([[0.6, 0.8]], dtype=np.float32))
    np.testing.assert_allclose(query_embedding, np.array([0.6, 0.8], dtype=np.float32))
    assert token_count == 12
    assert query_tokens == 12


def test_huggingface_embed_auto_uses_remote_jina_runtime_when_model_matches(monkeypatch):
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append((url, json))
        return _FakeResponse(
            {
                "data": [[0.6, 0.8]],
                "usage": {"total_tokens": 6},
            }
        )

    monkeypatch.setattr(huggingface_retrieval_runtime.requests, "post", fake_post)

    model = HuggingFaceEmbed(
        key="secret",
        model_name="jinaai/jina-embeddings-v4",
        base_url="http://hf-runtime.example",
    )

    model.encode(["balance sheet page"])

    assert calls[0][0] == "http://hf-runtime.example/embed"
    assert calls[0][1]["mode"] == "passage"


def test_remote_vision_retrieval_explicit_profile_supports_alias_model_name(monkeypatch):
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append((url, json))
        return _FakeResponse(
            {
                "data": [{"data": _token_matrix()}],
                "usage": {"total_tokens": 4},
            }
        )

    monkeypatch.setattr(vision_retrieval_model.requests, "post", fake_post)

    model = RemoteVisionRetrieval(
        key="secret",
        model_name="shared-runtime-alias",
        base_url="http://vision.example/v1",
        profile="jina_v4_retrieval",
    )

    query_embedding, query_tokens = model.encode_visual_query("find the balance sheet")

    assert calls[0][0] == "http://vision.example/v1/pooling"
    assert calls[0][1]["input"] == "Query: find the balance sheet"
    assert query_embedding.shape == (2, 128)
    assert query_tokens == 4


def test_huggingface_vision_retrieval_uses_remote_runtime_when_profile_is_explicit(monkeypatch):
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append((url, json))
        return _FakeResponse(
            {
                "data": [{"data": _token_matrix()}],
                "usage": {"total_tokens": 5},
            }
        )

    monkeypatch.setattr(huggingface_retrieval_runtime.requests, "post", fake_post)

    model = HuggingFaceVisionRetrieval(
        key="secret",
        model_name="jinaai/jina-embeddings-v4",
        base_url="http://hf-runtime.example",
        profile="jina_v4_retrieval",
    )

    query_embedding, query_tokens = model.encode_visual_query("find the balance sheet")
    page_embeddings, page_tokens = model.encode_visual_pages([test_image])

    assert calls[0][0] == "http://hf-runtime.example/pooling"
    assert calls[0][1]["input"] == "Query: find the balance sheet"
    assert calls[1][0] == "http://hf-runtime.example/pooling"
    assert query_embedding.shape == (2, 128)
    assert page_embeddings[0].shape == (2, 128)
    assert query_tokens == 5
    assert page_tokens == 5


def test_huggingface_vision_retrieval_auto_uses_remote_runtime_for_jina_when_base_url_is_present(monkeypatch):
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append((url, json))
        return _FakeResponse(
            {
                "data": [{"data": _token_matrix()}],
                "usage": {"total_tokens": 5},
            }
        )

    monkeypatch.setattr(huggingface_retrieval_runtime.requests, "post", fake_post)

    model = HuggingFaceVisionRetrieval(
        key="secret",
        model_name="jinaai/jina-embeddings-v4",
        base_url="http://hf-runtime.example",
    )

    model.encode_visual_query("find the balance sheet")

    assert calls[0][0] == "http://hf-runtime.example/pooling"


def test_remote_jina_vllm_vision_retrieval_rejects_non_late_interaction_dimensions(monkeypatch):
    def fake_post(url, headers, json, timeout):
        return _FakeResponse(
            {
                "data": [{"data": _token_matrix(dims=2048)}],
                "usage": {"total_tokens": 5},
            }
        )

    monkeypatch.setattr(vision_retrieval_model.requests, "post", fake_post)

    model = RemoteVisionRetrieval(
        key="secret",
        model_name="jinaai/jina-embeddings-v4-vllm-retrieval",
        base_url="http://vision.example",
    )

    ok, reason = model.check_available()

    assert ok is False
    assert "128-d late-interaction multivectors" in reason
    assert "2048" in reason


def test_remote_vision_rerank_uses_score_endpoint(monkeypatch):
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append((url, json))
        return _FakeResponse(
            {
                "results": [
                    {"index": 1, "relevance_score": 0.95},
                    {"index": 0, "relevance_score": 0.25},
                ],
                "usage": {"total_tokens": 5},
            }
        )

    monkeypatch.setattr(vision_retrieval_model.requests, "post", fake_post)

    model = RemoteVisionRerank(
        key="secret",
        model_name="jinaai/jina-reranker-m0",
        base_url="http://vision.example/v1",
    )

    scores, used_tokens = model.similarity("find the signed page", [test_image, test_image])

    assert calls[0][0] == "http://vision.example/v1/score"
    assert calls[0][1]["text_1"] == "find the signed page"
    # This generic image-only adapter has a separate payload contract. The Jina M0
    # per-candidate vLLM contract is pinned in test_cross_modal_rerank.py.
    np.testing.assert_allclose(scores, np.array([0.25, 0.95], dtype=np.float32))
    assert used_tokens == 5


def test_remote_vision_rerank_uses_profile_for_score_payload(monkeypatch):
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append((url, json))
        return _FakeResponse(
            {
                "results": [{"index": 0, "relevance_score": 0.95}],
                "usage": {"total_tokens": 6},
            }
        )

    monkeypatch.setattr(vision_retrieval_model.requests, "post", fake_post)

    model = RemoteVisionRerank(
        key="secret",
        model_name="shared-runtime-alias",
        base_url="http://vision.example/v1",
        profile="jina_v4_retrieval",
    )

    scores, used_tokens = model.similarity("find the signed page", [test_image])

    assert calls[0][0] == "http://vision.example/v1/score"
    assert calls[0][1]["text_1"] == "Query: find the signed page"
    assert calls[0][1]["text_2"]["content"][1] == {"type": "text", "text": "Describe the image."}
    np.testing.assert_allclose(scores, np.array([0.95], dtype=np.float32))
    assert used_tokens == 6


def test_huggingface_vision_rerank_prefers_remote_score_and_falls_back_to_maxsim(monkeypatch):
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append((url, json))
        if url.endswith("/score"):
            return _FakeResponse({"detail": "missing"}, status_code=404)
        return _FakeResponse(
            {
                "data": [{"data": _token_matrix()}],
                "usage": {"total_tokens": 3},
            }
        )

    monkeypatch.setattr(huggingface_retrieval_runtime.requests, "post", fake_post)

    model = HuggingFaceVisionRerank(
        key="secret",
        model_name="jinaai/jina-embeddings-v4",
        base_url="http://hf-runtime.example",
        profile="jina_v4_retrieval",
    )

    scores, used_tokens = model.similarity("find the title", [test_image])

    assert calls[0][0] == "http://hf-runtime.example/score"
    assert calls[1][0] == "http://hf-runtime.example/pooling"
    assert calls[2][0] == "http://hf-runtime.example/pooling"
    np.testing.assert_allclose(scores, np.array([2.0], dtype=np.float32))
    assert used_tokens == 6


def test_remote_vision_rerank_falls_back_to_token_embed_when_score_is_unavailable(monkeypatch):
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append((url, json))
        if url.endswith("/score"):
            return _FakeResponse({"detail": "missing"}, status_code=404)
        if json.get("input"):
            return _FakeResponse({"data": [{"data": [[1.0, 0.0], [0.0, 1.0]]}]})
        return _FakeResponse({"data": [{"data": [[1.0, 0.0], [0.0, 1.0]]}]})

    monkeypatch.setattr(vision_retrieval_model.requests, "post", fake_post)

    model = RemoteVisionRerank(
        key="secret",
        model_name="vidore/colqwen2.5-v0.2",
        base_url="http://vision.example",
    )

    scores, used_tokens = model.similarity("find the title", [test_image])

    assert calls[0][0] == "http://vision.example/score"
    assert calls[1][0] == "http://vision.example/pooling"
    assert calls[2][0] == "http://vision.example/pooling"
    np.testing.assert_allclose(scores, np.array([2.0], dtype=np.float32))
    assert used_tokens == 0


def test_openai_api_embed_batches_pooling_requests(monkeypatch):
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append((url, json["input"]))
        return _FakeResponse(
            {
                "data": [{"data": [[1.0, 0.0]]} for _ in json["input"]],
                "usage": {"total_tokens": len(json["input"])},
            }
        )

    monkeypatch.setattr(embedding_model.requests, "post", fake_post)

    model = OpenAI_APIEmbed(
        key="secret",
        model_name="shared-runtime-alias",
        base_url="http://embed.example/v1",
        profile="jina_v4_retrieval",
    )

    embeddings, token_count = model.encode([f"chunk-{index}" for index in range(17)])

    assert [len(batch) for _, batch in calls] == [16, 1]
    assert all(url == "http://embed.example/v1/pooling" for url, _ in calls)
    assert embeddings.shape == (17, 2)
    assert token_count == 17
