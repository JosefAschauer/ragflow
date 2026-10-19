"""F-Q-19 (production bug register PB-1): one image the Qwen2-VL processor refuses must not fail the whole multimodal
rerank (q1e3_prodbug_fix_plan.md §1.3-§1.5, v3 V2-1).

The vendored modules load in the lab runtime only, lazily inside each test (a load failure fails the test that needed
it). No network: `requests.post` and the image store are replaced; images are synthetic PIL images or size-only
stand-ins that record `close()`."""
import asyncio
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()
LOCAL = "http://127.0.0.1:8002"
_FORK = None


def fork():
    global _FORK
    if _FORK is None:
        cwd = os.getcwd()
        sys.path.insert(0, str(HERE))
        import canonical_bootstrap as b
        b.write_inert_config()
        b.load_query_modules()
        os.chdir(cwd)
        from rag.llm import rerank_model
        from rag.nlp import search
        from api.db.services import llm_service
        from common import settings
        _FORK = SimpleNamespace(rerank_model=rerank_model, search=search, llm_service=llm_service, settings=settings)
    return _FORK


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
        self.jina = fork().rerank_model.JinaRerank("", "jina-reranker-m0", LOCAL)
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
    f = fork()
    dealer = object.__new__(f.search.Dealer)
    with mock.patch.object(f.search, "id2image", lambda image_id, get: images.get(image_id)), \
            mock.patch.object(f.settings, "STORAGE_IMPL", SimpleNamespace(get=lambda **kw: None)):
        return asyncio.run(dealer._rerank_candidates_post_fusion(candidates, "question", model, rerank_window=window))


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class RerankRefusalTests(unittest.TestCase):
    def test_t1_refused_images_with_text_are_scored_text_only_in_their_slots(self):
        images = {"i-ok": Img(100, 100), "i-tall": Img(1, 213), "i-wide": Img(213, 1)}
        model = StubM0(scores={"beta": 0.9, "alpha": 0.5, "gamma": 0.3, "delta": 0.2})
        cands = [candidate("A", "alpha", "i-ok", 0.9), candidate("B", "beta", "i-tall", 0.8),
                 candidate("C", "gamma", "i-wide", 0.7), candidate("D", "delta", None, 0.6)]
        out = rerank(cands, images, model)
        self.assertEqual([p["text"] for p in model.payloads], ["alpha", "beta", "gamma", "delta"])
        self.assertEqual([p["image"] is not None for p in model.payloads], [True, False, False, False])
        self.assertIs(model.payloads[0]["image"], images["i-ok"])
        self.assertEqual([c["name"] for c in out], ["B", "A", "C", "D"])
        self.assertEqual(out[0]["rerank_score"], 0.9)

    def test_t2_the_contract_is_the_smart_resize_aspect_bound(self):
        jina = fork().rerank_model.JinaRerank("", "jina-reranker-m0", LOCAL)
        for size in ((1, 200), (200, 1), (23, 411), (1, 1), (28, 5600), (2, 400)):
            self.assertIsNone(jina.image_refusal(Img(*size)), size)
        for size in ((1, 201), (201, 1), (1, 213), (2, 401), (28, 5601)):
            self.assertIn("> 200", jina.image_refusal(Img(*size)), size)
        self.assertIn("zero-sized", jina.image_refusal(Img(0, 5)))
        self.assertEqual(fork().rerank_model.QWEN2_VL_SMART_RESIZE_MAX_ASPECT_RATIO, 200)

    def test_t3_each_refusal_is_logged_and_counted(self):
        images = {"i-tall": Img(1, 213), "i-wide": Img(266, 1), "i-ok": Img(50, 60)}
        cands = [candidate("A", "alpha", "i-tall"), candidate("B", "", "i-wide"), candidate("C", "gamma", "i-ok")]
        with self.assertLogs(level="INFO") as logs:
            rerank(cands, images, StubM0())
        warnings = [r.getMessage() for r in logs.records if r.levelname == "WARNING"]
        self.assertEqual(len([w for w in warnings if "refused by the Qwen2-VL smart_resize contract" in w]), 2)
        self.assertTrue(any("i-tall" in w and "213.0 > 200" in w for w in warnings), warnings)
        self.assertTrue(any("i-wide" in w and "266.0 > 200" in w for w in warnings), warnings)
        summary = [r.getMessage() for r in logs.records if "Post-fusion cross-encoder rerank:" in r.getMessage()]
        self.assertEqual(len(summary), 1)
        self.assertIn("images_refused=2 refused_unscored=1", summary[0])

    def test_t4_a_failing_reranker_still_falls_back_to_rrf_order(self):
        cands = [candidate("A", "alpha", None, 0.9), candidate("B", "beta", None, 0.8)]
        with self.assertLogs(level="WARNING") as logs:
            out = rerank(cands, {}, StubM0(fail=True))
        self.assertEqual([c["name"] for c in out], ["A", "B"])
        self.assertTrue(any("falling back to RRF order" in r.getMessage() for r in logs.records))

    def test_t5_a_score_400_still_raises_once(self):
        f = fork()
        jina = f.rerank_model.JinaRerank("", "jina-reranker-m0", LOCAL)
        response = mock.Mock(status_code=400, text="Failed to apply Qwen2VLProcessor")
        response.raise_for_status.side_effect = f.rerank_model.requests.HTTPError("400", response=response)
        with mock.patch.object(f.rerank_model.requests, "post", return_value=response) as post:
            with self.assertRaises(f.rerank_model.requests.HTTPError):
                jina.score_multimodal("q", [{"text": "a", "image": None}, {"text": "b", "image": None}])
        self.assertEqual(post.call_count, 1)

    def test_t6_a_refused_candidate_without_text_takes_the_no_payload_branch(self):
        images = {"i-ok": Img(80, 80), "i-bad": Img(1, 266)}
        model = StubM0(scores={"beta": 0.9, "alpha": 0.4})
        # to_rerank: A (scored), E (refused, no text), B (scored), F (no text, no image); tail: T
        cands = [candidate("A", "alpha", "i-ok", 0.9), candidate("E", "", "i-bad", 0.8),
                 candidate("B", "beta", None, 0.7), candidate("F", "", None, 0.6), candidate("T", "tail", None, 0.1)]
        out = rerank(cands, images, model, window=4)
        self.assertEqual([p["text"] for p in model.payloads], ["alpha", "beta"])
        self.assertFalse(any(p["text"] == "" for p in model.payloads))
        # Unscored candidates sort to the end of the reranked block in RRF order, ahead of the RRF tail.
        self.assertEqual([c["name"] for c in out], ["B", "A", "E", "F", "T"])
        self.assertNotIn("blended_score", out[2])

    def test_t7_a_refused_image_is_closed_and_never_passed_on(self):
        images = {"i-bad": Img(300, 1), "i-ok": Img(10, 10)}
        model = StubM0()
        rerank([candidate("A", "alpha", "i-bad"), candidate("B", "beta", "i-ok")], images, model)
        self.assertIsNone(model.payloads[0]["image"])
        self.assertTrue(images["i-bad"].closed)
        self.assertIs(model.payloads[1]["image"], images["i-ok"])

    def test_t8_the_contract_applies_to_the_vllm_path_only(self):
        f = fork()
        hosted = f.rerank_model.JinaRerank("", "jina-reranker-m0", "https://api.jina.ai/v1/rerank")
        self.assertIsNone(hosted.image_refusal(Img(1, 213)))
        text_only = f.rerank_model.JinaRerank("", "jina-reranker-v2-base-multilingual", LOCAL)
        self.assertIsNone(text_only.image_refusal(Img(1, 213)))
        bundle = object.__new__(f.llm_service.LLMBundle)
        bundle.mdl = SimpleNamespace()
        self.assertIsNone(bundle.image_refusal(Img(1, 213)))
        bundle.mdl = f.rerank_model.JinaRerank("", "jina-reranker-m0", LOCAL)
        self.assertIn("> 200", bundle.image_refusal(Img(1, 213)))

    def test_t9_a_failing_refusal_check_withholds_the_image(self):
        # Fork 462a10720 (re-vendored 2026-10-19): an image the contract cannot judge is not sent, so it can never
        # turn the whole /score batch into a 400. The candidate is scored text-only; the image is closed and counted.
        class Broken(StubM0):
            def image_refusal(self, image):
                if image.size == (7, 7):
                    raise ValueError("no size")
                return super().image_refusal(image)
        images = {"i-odd": Img(7, 7), "i-ok": Img(10, 10)}
        model = Broken()
        with self.assertLogs(level="INFO") as logs:
            rerank([candidate("A", "alpha", "i-odd"), candidate("B", "beta", "i-ok")], images, model)
        self.assertEqual([p["text"] for p in model.payloads], ["alpha", "beta"])
        self.assertIsNone(model.payloads[0]["image"])
        self.assertTrue(images["i-odd"].closed)
        self.assertIs(model.payloads[1]["image"], images["i-ok"])
        warnings = [r.getMessage() for r in logs.records if r.levelname == "WARNING"]
        self.assertTrue(any("i-odd" in w and "refusal check failed: no size" in w for w in warnings), warnings)
        summary = [r.getMessage() for r in logs.records if "Post-fusion cross-encoder rerank:" in r.getMessage()]
        self.assertEqual(len(summary), 1)
        self.assertIn("images_refused=1", summary[0])

    def test_t10_an_image_that_cannot_be_loaded_is_logged_at_warning(self):
        # RC-3 (fork 462a10720, re-vendored 2026-10-19): a failing id2image and one that answers None are both
        # visible at WARNING; the candidate goes text-only.
        class Store(dict):
            def get(self, key, default=None):
                if key == "i-err":
                    raise OSError("object store down")
                return super().get(key, default)
        images = Store({"i-ok": Img(10, 10)})
        model = StubM0()
        with self.assertLogs(level="WARNING") as logs:
            rerank([candidate("A", "alpha", "i-err"), candidate("B", "beta", "i-gone"), candidate("C", "gamma", "i-ok")],
                   images, model)
        self.assertEqual([p["image"] is not None for p in model.payloads], [False, False, True])
        warnings = [r.getMessage() for r in logs.records if r.levelname == "WARNING"]
        self.assertTrue(any("image load failed for i-err (object store down)" in w for w in warnings), warnings)
        self.assertTrue(any("image i-gone could not be loaded" in w for w in warnings), warnings)
        self.assertFalse(any("i-ok" in w for w in warnings), warnings)


if __name__ == "__main__":
    unittest.main()
