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
"""Invariant 173 (PB-1): one image the Qwen2-VL processor refuses must not fail
the whole multimodal rerank. vLLM's jina-reranker-m0 answers 400 for the whole
/score batch when one image has max(h, w) / min(h, w) > 200, and retrieval then
falls back to RRF order for every candidate.

Also RC-2 and RC-3: an image that fails to encode or to load must be logged at
WARNING, never dropped silently. No network: the store and /score are stubbed."""

import asyncio
import logging
from types import SimpleNamespace
from unittest import mock

import pytest

import common.settings  # noqa: F401  (resolves the settings/redis import cycle first)
from api.db.services import llm_service
from common import settings
from rag.llm import rerank_model
from rag.nlp import search

LOCAL = "http://127.0.0.1:8002"


class Img:
    """A size-only image stand-in: what the contract reads (`size`) and what retrieval does with it (`close`)."""

    def __init__(self, width, height):
        self.size = (width, height)
        self.closed = False

    def close(self):
        self.closed = True


class StubM0:
    """A multimodal reranker whose image contract is the real JinaRerank's (vLLM path); scores by text."""

    def __init__(self, scores=None, fail=False):
        self.jina = rerank_model.JinaRerank("", "jina-reranker-m0", LOCAL)
        self.scores = scores or {}
        self.fail = fail
        self.payloads = None
        self.model_name = "jina-reranker-m0"

    def supports_multimodal(self):
        return True

    def image_refusal(self, image):
        return self.jina.image_refusal(image)

    def score_multimodal(self, query, payloads):
        self.payloads = [dict(p) for p in payloads]
        if self.fail:
            raise RuntimeError("stub /score failure")
        return [self.scores.get(p["text"], 0.1) for p in payloads], 3


def candidate(name, text, image_id=None, score=0.5):
    chunk = {"chunk_id": name, "content_with_weight": text}
    if image_id:
        chunk["img_id"] = image_id
    return {"name": name, "score": score, "ranked_chunk": chunk}


def rerank(candidates, images, model, window=None):
    dealer = object.__new__(search.Dealer)

    def load(image_id, get):
        image = images.get(image_id)
        if isinstance(image, Exception):
            raise image
        return image

    with mock.patch.object(search, "id2image", load), \
            mock.patch.object(settings, "STORAGE_IMPL", SimpleNamespace(get=lambda **kw: None)):
        return asyncio.run(dealer._rerank_candidates_post_fusion(candidates, "question", model, rerank_window=window))


def test_refused_images_with_text_are_scored_text_only_in_their_slots():
    images = {"i-ok": Img(100, 100), "i-tall": Img(1, 213), "i-wide": Img(213, 1)}
    model = StubM0(scores={"beta": 0.9, "alpha": 0.5, "gamma": 0.3, "delta": 0.2})
    cands = [candidate("A", "alpha", "i-ok", 0.9), candidate("B", "beta", "i-tall", 0.8),
             candidate("C", "gamma", "i-wide", 0.7), candidate("D", "delta", None, 0.6)]
    out = rerank(cands, images, model)
    assert [p["text"] for p in model.payloads] == ["alpha", "beta", "gamma", "delta"]
    assert [p["image"] is not None for p in model.payloads] == [True, False, False, False]
    assert model.payloads[0]["image"] is images["i-ok"]
    assert [c["name"] for c in out] == ["B", "A", "C", "D"]
    assert out[0]["rerank_score"] == 0.9


def test_the_contract_is_the_smart_resize_aspect_bound():
    jina = rerank_model.JinaRerank("", "jina-reranker-m0", LOCAL)
    for size in ((1, 200), (200, 1), (23, 411), (1, 1), (28, 5600), (2, 400)):
        assert jina.image_refusal(Img(*size)) is None, size
    for size in ((1, 201), (201, 1), (1, 213), (2, 401), (28, 5601)):
        assert "> 200" in jina.image_refusal(Img(*size)), size
    assert "zero-sized" in jina.image_refusal(Img(0, 5))
    assert rerank_model.QWEN2_VL_SMART_RESIZE_MAX_ASPECT_RATIO == 200


def test_each_refusal_is_logged_and_counted(caplog):
    images = {"i-tall": Img(1, 213), "i-wide": Img(266, 1), "i-ok": Img(50, 60)}
    cands = [candidate("A", "alpha", "i-tall"), candidate("B", "", "i-wide"), candidate("C", "gamma", "i-ok")]
    with caplog.at_level(logging.INFO):
        rerank(cands, images, StubM0())
    warnings = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert len([w for w in warnings if "refused by the Qwen2-VL smart_resize contract" in w]) == 2
    assert any("i-tall" in w and "213.0 > 200" in w for w in warnings), warnings
    assert any("i-wide" in w and "266.0 > 200" in w for w in warnings), warnings
    summary = [r.getMessage() for r in caplog.records if "Post-fusion cross-encoder rerank:" in r.getMessage()]
    assert len(summary) == 1
    assert "images_refused=2 refused_unscored=1" in summary[0]


def test_a_failing_reranker_still_falls_back_to_rrf_order(caplog):
    cands = [candidate("A", "alpha", None, 0.9), candidate("B", "beta", None, 0.8)]
    with caplog.at_level(logging.WARNING):
        out = rerank(cands, {}, StubM0(fail=True))
    assert [c["name"] for c in out] == ["A", "B"]
    assert any("falling back to RRF order" in r.getMessage() for r in caplog.records)


def test_a_score_400_still_raises_once():
    jina = rerank_model.JinaRerank("", "jina-reranker-m0", LOCAL)
    response = mock.Mock(status_code=400, text="Failed to apply Qwen2VLProcessor")
    response.raise_for_status.side_effect = rerank_model.requests.HTTPError("400", response=response)
    with mock.patch.object(rerank_model.requests, "post", return_value=response) as post:
        with pytest.raises(rerank_model.requests.HTTPError):
            jina.score_multimodal("q", [{"text": "a", "image": None}, {"text": "b", "image": None}])
    assert post.call_count == 1


def test_a_refused_candidate_without_text_takes_the_no_payload_branch():
    images = {"i-ok": Img(80, 80), "i-bad": Img(1, 266)}
    model = StubM0(scores={"beta": 0.9, "alpha": 0.4})
    # to_rerank: A (scored), E (refused, no text), B (scored), F (no text, no image); tail: T
    cands = [candidate("A", "alpha", "i-ok", 0.9), candidate("E", "", "i-bad", 0.8),
             candidate("B", "beta", None, 0.7), candidate("F", "", None, 0.6), candidate("T", "tail", None, 0.1)]
    out = rerank(cands, images, model, window=4)
    assert [p["text"] for p in model.payloads] == ["alpha", "beta"]
    assert not any(p["text"] == "" for p in model.payloads)
    # Unscored candidates sort to the end of the reranked block in RRF order, ahead of the RRF tail.
    assert [c["name"] for c in out] == ["B", "A", "E", "F", "T"]
    assert "blended_score" not in out[2]


def test_a_refused_image_is_closed_and_never_passed_on():
    images = {"i-bad": Img(300, 1), "i-ok": Img(10, 10)}
    model = StubM0()
    rerank([candidate("A", "alpha", "i-bad"), candidate("B", "beta", "i-ok")], images, model)
    assert model.payloads[0]["image"] is None
    assert images["i-bad"].closed
    assert model.payloads[1]["image"] is images["i-ok"]


def test_the_contract_applies_to_the_vllm_path_only():
    hosted = rerank_model.JinaRerank("", "jina-reranker-m0", "https://api.jina.ai/v1/rerank")
    assert hosted.image_refusal(Img(1, 213)) is None
    text_only = rerank_model.JinaRerank("", "jina-reranker-v2-base-multilingual", LOCAL)
    assert text_only.image_refusal(Img(1, 213)) is None
    bundle = object.__new__(llm_service.LLMBundle)
    bundle.mdl = SimpleNamespace()
    assert bundle.image_refusal(Img(1, 213)) is None
    bundle.mdl = rerank_model.JinaRerank("", "jina-reranker-m0", LOCAL)
    assert "> 200" in bundle.image_refusal(Img(1, 213))


@pytest.mark.parametrize("stored", [b"", OSError("no such object")])
def test_rc3_an_image_that_cannot_be_loaded_is_a_warning(caplog, stored):
    # The real id2image: it swallows storage errors and empty objects and answers None.
    def get(bucket, fnm):
        if isinstance(stored, Exception):
            raise stored
        return stored

    model = StubM0()
    dealer = object.__new__(search.Dealer)
    with mock.patch.object(settings, "STORAGE_IMPL", SimpleNamespace(get=get)), caplog.at_level(logging.WARNING):
        asyncio.run(dealer._rerank_candidates_post_fusion([candidate("A", "alpha", "kb1-img1")], "question", model))
    assert model.payloads == [{"text": "alpha", "image": None}]
    assert any("image kb1-img1 could not be loaded" in r.getMessage() and r.levelname == "WARNING"
               for r in caplog.records)


def test_rc3_an_image_loader_that_raises_is_a_warning(caplog):
    # id2image raises only outside its own try (e.g. a non-string image id); that branch warns too.
    model = StubM0()
    with caplog.at_level(logging.WARNING):
        rerank([candidate("A", "alpha", "i-bad")], {"i-bad": AttributeError("no split")}, model)
    assert model.payloads == [{"text": "alpha", "image": None}]
    assert any("image load failed for i-bad" in r.getMessage() and r.levelname == "WARNING" for r in caplog.records)


def test_a_refusal_check_that_raises_drops_the_image(caplog):
    class Raising(StubM0):
        def image_refusal(self, image):
            raise TypeError("odd size")

    images = {"i-odd": Img(10, 10)}
    model = Raising()
    with caplog.at_level(logging.WARNING):
        rerank([candidate("A", "alpha", "i-odd")], images, model)
    assert model.payloads == [{"text": "alpha", "image": None}]
    assert images["i-odd"].closed
    assert any("refusal check failed: odd size" in r.getMessage() for r in caplog.records)


def test_rc2_an_image_encode_failure_is_a_warning(caplog):
    class Broken:
        def save(self, *args, **kwargs):
            raise OSError("cannot write mode P as JPEG")

    with caplog.at_level(logging.WARNING):
        assert rerank_model._encode_image_for_jina(Broken()) is None
    assert any("Rerank image encode failed for Broken" in r.getMessage() and r.levelname == "WARNING"
               for r in caplog.records)
