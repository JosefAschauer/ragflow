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
"""Regression tests for the post-fusion cross-encoder rerank
(`Dealer._rerank_candidates_post_fusion`).

## SOTA architectural contract pinned here

After unweighted RRF fusion produces a merged candidate pool, a cross-encoder
reranker (`rerank_mdl`) is the calibrated relevance signal that determines
the final order. This is the SOTA cross-modal precision step that replaces
the prior hand-tuned RRF branch weights and Fix A's per-candidate text-only
boost (both removed in the same commit).

These tests pin three properties:

1. **No-op when `rerank_mdl` is None** — candidates retain their RRF order.
2. **Re-sorts by cross-encoder score** when `rerank_mdl` is provided.
3. **Stability under missing text** — candidates without `content_with_weight`
   land at the end without crashing.

The tests bypass the full retrieval pipeline and exercise the helper directly,
so the contract survives unrelated refactors.
"""

import importlib.util
import sys
from pathlib import Path

import pytest

from rag.nlp import search as search_module

# Pre-load rag.llm.rerank_model once at module scope; if the import chain
# fails (known local-venv issue: xgboost/pkg_resources), every test that
# touches the module is skipped uniformly. Catching ANY exception type
# because the failure surface is wide (DeprecationWarning escalated to
# UserWarning by pytest filterwarnings, NameError from the half-loaded
# xgboost/compat, etc.).
try:
    from rag.llm import rerank_model as _rerank_model_module
    _JINA_RERANK = _rerank_model_module.JinaRerank
    _RERANK_MODULE_IMPORT_ERROR: Exception | None = None
except Exception as _exc:  # pragma: no cover - env-specific
    # Fallback for the shared local venv where rag.llm.__init__ can fail before
    # binding rerank_model because optional xgboost/pkg_resources imports are
    # broken. Loading the module file directly still exercises the production
    # code under test without importing rag.llm.__init__.
    try:
        module_path = Path(__file__).resolve().parents[4] / "rag" / "llm" / "rerank_model.py"
        spec = importlib.util.spec_from_file_location("_ragflow_direct_rerank_model", module_path)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot create import spec for {module_path}")
        _rerank_model_module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = _rerank_model_module
        spec.loader.exec_module(_rerank_model_module)
        _JINA_RERANK = _rerank_model_module.JinaRerank
        _RERANK_MODULE_IMPORT_ERROR = None
    except Exception as _direct_exc:  # pragma: no cover - env-specific
        _rerank_model_module = None
        _JINA_RERANK = None
        _RERANK_MODULE_IMPORT_ERROR = _direct_exc


def _require_rerank_model():
    """Skip when the rerank_model import chain is broken locally."""
    if _RERANK_MODULE_IMPORT_ERROR is not None:
        pytest.skip(f"rag.llm.rerank_model import unavailable in this env: {_RERANK_MODULE_IMPORT_ERROR}")


class _FakeQueryer:
    """Stand-in for FulltextQueryer so Dealer.__init__ does not touch Redis."""

    def question(self, *_args, **_kwargs):
        return None, []


@pytest.fixture(autouse=True)
def _bypass_fulltext_queryer(monkeypatch):
    monkeypatch.setattr(search_module.query, "FulltextQueryer", _FakeQueryer)


@pytest.fixture(autouse=True)
def _run_thread_pool_inline(monkeypatch):
    async def _inline_thread_pool_exec(func, *args, **kwargs):
        return func(*args, **kwargs)

    monkeypatch.setattr(search_module, "thread_pool_exec", _inline_thread_pool_exec)


class _NullStore:
    """Minimal doc store stub — never queried in these tests."""


def _candidate(candidate_key: str, content: str, rrf_score: float = 0.01) -> dict:
    """Build a candidate shaped like the post-fusion candidate dicts."""
    return {
        "candidate_key": candidate_key,
        "score": rrf_score,
        "ranked_chunk": {
            "chunk_id": candidate_key,
            "doc_id": "doc-" + candidate_key,
            "content_with_weight": content,
            "similarity": rrf_score,
            "vector_similarity": rrf_score,
            "term_similarity": rrf_score,
        },
    }


class _StubReranker:
    """Cross-encoder stand-in. `scores_by_text` maps doc text to a score so
    tests can assert the rerank produced the expected ordering."""

    def __init__(self, scores_by_text: dict[str, float], model_name: str = "stub"):
        self._scores = scores_by_text
        self.model_name = model_name
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    def similarity(self, query: str, texts):
        self.calls.append((query, tuple(texts)))
        scores = [float(self._scores.get(t, 0.0)) for t in texts]
        return scores, 0


@pytest.mark.asyncio
async def test_no_op_when_rerank_mdl_is_none():
    """Without a configured reranker, candidates pass through unchanged.
    Pins the contract that absence of rerank does not silently reorder."""
    dealer = search_module.Dealer(_NullStore())
    candidates = [
        _candidate("a", "first", rrf_score=0.03),
        _candidate("b", "second", rrf_score=0.02),
        _candidate("c", "third", rrf_score=0.01),
    ]
    out = await dealer._rerank_candidates_post_fusion(candidates, "any query", None)
    assert [c["candidate_key"] for c in out] == ["a", "b", "c"]
    # Scores untouched
    assert [c["score"] for c in out] == [0.03, 0.02, 0.01]


@pytest.mark.asyncio
async def test_reranks_candidates_by_cross_encoder_score():
    """With a reranker, the cross-encoder's relative order dominates the
    final order. F12 (2026-05-22) blends 70% CE + 30% topical RRF, so
    the CE-leader stays on top while topical signal breaks near-ties.
    """
    dealer = search_module.Dealer(_NullStore())
    # RRF says A > B > C; cross-encoder says C > A > B with a clear gap.
    # Blended (α=0.7): c=0.70, a=0.65, b=0.15 → still c, a, b.
    candidates = [
        _candidate("a", "alpha document", rrf_score=0.03),
        _candidate("b", "beta document", rrf_score=0.02),
        _candidate("c", "gamma document", rrf_score=0.01),
    ]
    reranker = _StubReranker({
        "alpha document": 0.5,
        "beta document": 0.1,
        "gamma document": 0.9,
    })
    out = await dealer._rerank_candidates_post_fusion(candidates, "query", reranker)
    assert [c["candidate_key"] for c in out] == ["c", "a", "b"]
    # F12: raw CE score is preserved on `rerank_score`; `score` is the
    # blended value. The original RRF input is preserved in
    # `text_relevance_score` for inspection.
    assert out[0]["rerank_score"] == 0.9
    assert out[0]["text_relevance_score"] == 0.01
    assert "blended_score" in out[0]
    assert out[0]["score"] == out[0]["blended_score"]
    assert out[0]["ranked_chunk"]["similarity"] == out[0]["score"]


@pytest.mark.asyncio
async def test_rerank_call_passes_question_and_doc_texts():
    """Verifies the cross-encoder is called with the right inputs:
    the user question + each candidate's `content_with_weight` text."""
    dealer = search_module.Dealer(_NullStore())
    candidates = [
        _candidate("a", "first doc"),
        _candidate("b", "second doc"),
    ]
    reranker = _StubReranker({"first doc": 0.4, "second doc": 0.6})
    await dealer._rerank_candidates_post_fusion(candidates, "what is X", reranker)
    assert reranker.calls == [("what is X", ("first doc", "second doc"))]


@pytest.mark.asyncio
async def test_candidates_without_text_land_at_end_with_zero_score():
    """A candidate whose `ranked_chunk` has no `content_with_weight` cannot
    be scored by a text reranker. It must not crash; it lands at the end
    with score 0 so downstream consumers still see it (it may have value
    via its non-text payload, e.g. an image_id for the multimodal answer
    pipeline). The multimodal reranker integration coming next will fix
    this by scoring vision candidates by their image."""
    dealer = search_module.Dealer(_NullStore())
    candidates = [
        _candidate("a", "scorable text", rrf_score=0.01),
        {
            # Vision-only candidate with no text
            "candidate_key": "v",
            "score": 0.05,
            "ranked_chunk": {"chunk_id": "v", "doc_id": "doc-v"},
        },
    ]
    reranker = _StubReranker({"scorable text": 0.7})
    out = await dealer._rerank_candidates_post_fusion(candidates, "q", reranker)
    # Text candidate ranked first (real score 0.7); vision-no-text candidate at end (no rerank_score).
    assert [c["candidate_key"] for c in out] == ["a", "v"]
    assert out[0]["rerank_score"] == 0.7
    assert "rerank_score" not in out[1]


@pytest.mark.asyncio
async def test_empty_candidates_returns_empty_unchanged():
    """No candidates → no rerank call, no exception."""
    dealer = search_module.Dealer(_NullStore())
    reranker = _StubReranker({})
    out = await dealer._rerank_candidates_post_fusion([], "q", reranker)
    assert out == []
    assert reranker.calls == []


@pytest.mark.asyncio
async def test_rerank_failure_falls_back_to_rrf_order():
    """If the cross-encoder call raises (provider down, network error, etc.),
    the helper logs a warning and returns candidates in their original RRF
    order — NEVER crashes the retrieval. Production resilience."""
    dealer = search_module.Dealer(_NullStore())

    class _BrokenReranker:
        model_name = "broken"

        def similarity(self, *_args, **_kwargs):
            raise RuntimeError("provider timeout")

    candidates = [
        _candidate("a", "first", rrf_score=0.05),
        _candidate("b", "second", rrf_score=0.03),
    ]
    out = await dealer._rerank_candidates_post_fusion(candidates, "q", _BrokenReranker())
    # Order preserved on failure
    assert [c["candidate_key"] for c in out] == ["a", "b"]
    # Original scores preserved
    assert out[0]["score"] == 0.05
    assert out[1]["score"] == 0.03
    # No rerank_score key was added
    assert "rerank_score" not in out[0]


@pytest.mark.asyncio
async def test_rerank_window_caps_input_and_preserves_rrf_tail():
    """Pins the P0 cross-encoder input cap.

    The post-fusion rerank with the upstream `top_k=1024` default routinely
    sees ~900-1000 fused candidates. Every external reranker HTTP adapter
    (Cohere, Jina hosted, vLLM-served Jina M0 on CPU) times out at that
    scale within the 30s `requests.post` budget. The `rerank_window`
    parameter caps how many top-RRF candidates go to the cross-encoder.
    Candidates past the cap keep RRF order and sort after every reranked
    entry — they are NOT silently dropped, and the contract is "respect
    RRF for the tail, calibrate via cross-encoder for the head".
    """
    dealer = search_module.Dealer(_NullStore())
    # 5 candidates in RRF order a, b, c, d, e. Cross-encoder will only see
    # the first 3 (window=3). The cross-encoder ranks them c > a > b. The
    # final order must be c, a, b, then d, e in RRF order at the tail.
    candidates = [
        _candidate("a", "alpha", rrf_score=0.05),
        _candidate("b", "beta", rrf_score=0.04),
        _candidate("c", "gamma", rrf_score=0.03),
        _candidate("d", "delta", rrf_score=0.02),
        _candidate("e", "epsilon", rrf_score=0.01),
    ]
    reranker = _StubReranker({
        "alpha": 0.5,
        "beta": 0.1,
        "gamma": 0.9,
        # d, e never seen by the reranker.
    })
    out = await dealer._rerank_candidates_post_fusion(
        candidates, "query", reranker, rerank_window=3,
    )
    assert [c["candidate_key"] for c in out] == ["c", "a", "b", "d", "e"]
    # Cross-encoder only saw the first 3 candidates.
    assert reranker.calls == [("query", ("alpha", "beta", "gamma"))]
    # Reranked head has rerank_score; RRF tail does not.
    assert out[0]["rerank_score"] == 0.9
    assert "rerank_score" not in out[3]
    assert "rerank_score" not in out[4]
    # RRF tail keeps its original score so downstream consumers don't see 0.
    assert out[3]["score"] == 0.02
    assert out[4]["score"] == 0.01


@pytest.mark.asyncio
async def test_rerank_window_none_falls_back_to_reranking_all():
    """With `rerank_window=None`, the helper preserves the historical
    'rerank everything' behavior — callers that explicitly want a wide
    window (e.g. test fixtures) opt in by passing None."""
    dealer = search_module.Dealer(_NullStore())
    candidates = [
        _candidate("a", "alpha", rrf_score=0.05),
        _candidate("b", "beta", rrf_score=0.03),
        _candidate("c", "gamma", rrf_score=0.01),
    ]
    reranker = _StubReranker({"alpha": 0.5, "beta": 0.6, "gamma": 0.7})
    out = await dealer._rerank_candidates_post_fusion(
        candidates, "query", reranker, rerank_window=None,
    )
    # All three reranked; final order c > b > a by rerank score.
    assert [c["candidate_key"] for c in out] == ["c", "b", "a"]
    assert reranker.calls == [("query", ("alpha", "beta", "gamma"))]


@pytest.mark.asyncio
async def test_rerank_window_larger_than_pool_reranks_all():
    """When the window is larger than the pool, every candidate is reranked
    and no RRF tail exists."""
    dealer = search_module.Dealer(_NullStore())
    candidates = [
        _candidate("a", "alpha", rrf_score=0.02),
        _candidate("b", "beta", rrf_score=0.01),
    ]
    reranker = _StubReranker({"alpha": 0.4, "beta": 0.6})
    out = await dealer._rerank_candidates_post_fusion(
        candidates, "query", reranker, rerank_window=100,
    )
    assert [c["candidate_key"] for c in out] == ["b", "a"]


@pytest.mark.asyncio
async def test_explicit_rerank_window_500_overrides_default_ceiling():
    """P17 (2026-05-22) + F11 (2026-05-22): no hidden ceiling on the
    rerank window. The previous 200 auto-derive ceiling was removed in
    F11 because it threw away candidates that the operator's `top_n`
    expansion should have brought into the rerank pass. The
    auto-derive is now ``max(page_size * 5, 50)`` with no upper bound;
    explicit `rerank_window` overrides reach the cross-encoder
    unchanged. Locks the contract that operator-controllable top_n is
    the only knob — no hidden corpus-specific caps."""
    dealer = search_module.Dealer(_NullStore())
    candidates = [
        _candidate(f"c{i}", f"doc{i}", rrf_score=1.0 / (i + 1))
        for i in range(10)
    ]
    reranker = _StubReranker({f"doc{i}": 1.0 - i * 0.01 for i in range(10)})
    # Caller passes 500 — must not be silently clamped to 200.
    out = await dealer._rerank_candidates_post_fusion(
        candidates, "query", reranker, rerank_window=500,
    )
    # All 10 candidates were reranked (10 ≤ 500 < ceiling-of-default-path).
    rerank_scored_count = sum(1 for c in out if "rerank_score" in c)
    assert rerank_scored_count == 10


# ---------------------------------------------------------------------------
# F12 (2026-05-22) — hybrid rerank blend (CE + topical RRF).
#
# Production trace: with multimodal cross-encoder rerank ON, text-dense
# topical pages (e.g. herb-formula listings) were getting crushed by the
# CE's preference for visually-rich pages. F12 blends the CE score with
# the pre-rerank RRF score so topical anchoring survives.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_blend_alpha_1_0_recovers_pure_cross_encoder_order():
    """α=1.0 → pure cross-encoder ordering (pre-F12 behavior)."""
    dealer = search_module.Dealer(_NullStore())
    # CE order: c > a > b. RRF order: a > b > c (opposite).
    candidates = [
        _candidate("a", "alpha", rrf_score=0.03),
        _candidate("b", "beta", rrf_score=0.02),
        _candidate("c", "gamma", rrf_score=0.01),
    ]
    reranker = _StubReranker({"alpha": 0.5, "beta": 0.1, "gamma": 0.9})
    out = await dealer._rerank_candidates_post_fusion(
        candidates, "query", reranker, rerank_blend_alpha=1.0,
    )
    # Pure CE wins → c, a, b
    assert [c["candidate_key"] for c in out] == ["c", "a", "b"]


@pytest.mark.asyncio
async def test_blend_alpha_0_0_recovers_pure_rrf_order():
    """α=0.0 → pure topical RRF ordering (no rerank effect)."""
    dealer = search_module.Dealer(_NullStore())
    # CE order: c > a > b. RRF order: a > b > c.
    candidates = [
        _candidate("a", "alpha", rrf_score=0.03),
        _candidate("b", "beta", rrf_score=0.02),
        _candidate("c", "gamma", rrf_score=0.01),
    ]
    reranker = _StubReranker({"alpha": 0.5, "beta": 0.1, "gamma": 0.9})
    out = await dealer._rerank_candidates_post_fusion(
        candidates, "query", reranker, rerank_blend_alpha=0.0,
    )
    # Pure RRF wins → a, b, c (CE entirely ignored)
    assert [c["candidate_key"] for c in out] == ["a", "b", "c"]


@pytest.mark.asyncio
async def test_blend_rescues_topical_text_page_from_visual_crush():
    """The production scenario F12 was designed to fix.

    Setup mirrors the carpal-tunnel-treatment regression:
    - 'visual_diagram' chunk: CE loves it (image-rich), RRF moderate
    - 'herb_formula' chunk: CE hates it (text-dense, no image), RRF strong
    - 'unrelated' chunk: CE moderate, RRF weak (irrelevant noise)

    Pure CE order would crush 'herb_formula'. F12 (α=0.5) brings it back
    above 'unrelated' because RRF carries the topical anchoring."""
    dealer = search_module.Dealer(_NullStore())
    candidates = [
        _candidate("visual", "acupuncture point diagram", rrf_score=0.018),
        _candidate("herb", "herbal formula table for the condition", rrf_score=0.022),
        _candidate("noise", "unrelated muscle anatomy", rrf_score=0.005),
    ]
    # CE crushes the herb page (text-dense, no image salience)
    reranker = _StubReranker({
        "acupuncture point diagram": 0.95,
        "herbal formula table for the condition": 0.10,
        "unrelated muscle anatomy": 0.55,
    })

    # Pure CE (α=1.0): noise jumps above herb because herb has a lousy CE
    pure_ce = await dealer._rerank_candidates_post_fusion(
        [dict(c) for c in candidates], "query", reranker, rerank_blend_alpha=1.0,
    )
    assert [c["candidate_key"] for c in pure_ce] == ["visual", "noise", "herb"], (
        "sanity: pure CE should crush the topical herb page"
    )

    # F12 blend (α=0.5): topical RRF rescues herb above noise
    blended = await dealer._rerank_candidates_post_fusion(
        [dict(c) for c in candidates], "query", reranker, rerank_blend_alpha=0.5,
    )
    herb_rank = next(i for i, c in enumerate(blended) if c["candidate_key"] == "herb")
    noise_rank = next(i for i, c in enumerate(blended) if c["candidate_key"] == "noise")
    assert herb_rank < noise_rank, (
        f"F12 contract: topical RRF must rescue herb above unrelated noise "
        f"when blend pulls in topical signal. Got herb={herb_rank}, noise={noise_rank}"
    )


@pytest.mark.asyncio
async def test_blend_score_is_what_downstream_sees_in_score_field():
    """F12: `candidate["score"]` is the BLENDED value (not the raw CE)
    so downstream sorts / page aggregations / citation flow get the
    fused signal. Raw CE is preserved on `rerank_score` for inspection;
    pre-rerank RRF on `text_relevance_score`."""
    dealer = search_module.Dealer(_NullStore())
    candidates = [
        _candidate("a", "alpha", rrf_score=0.03),
        _candidate("b", "beta", rrf_score=0.01),
    ]
    reranker = _StubReranker({"alpha": 0.4, "beta": 0.8})
    out = await dealer._rerank_candidates_post_fusion(
        candidates, "query", reranker, rerank_blend_alpha=0.6,
    )
    for cand in out:
        assert "rerank_score" in cand
        assert "text_relevance_score" in cand
        assert "blended_score" in cand
        assert cand["score"] == cand["blended_score"]


@pytest.mark.asyncio
async def test_blend_invalid_alpha_clamps_to_valid_range():
    """Defensive: non-numeric or out-of-range α falls back to 0.7 or
    clamps to [0, 1]. Operators passing junk values via dialog setting
    don't crash retrieval."""
    dealer = search_module.Dealer(_NullStore())
    candidates = [
        _candidate("a", "alpha", rrf_score=0.02),
        _candidate("b", "beta", rrf_score=0.01),
    ]
    reranker = _StubReranker({"alpha": 0.5, "beta": 0.6})

    # Junk value → fallback to default (0.7) without crash
    out = await dealer._rerank_candidates_post_fusion(
        candidates, "q", reranker, rerank_blend_alpha="not-a-number",  # type: ignore
    )
    assert len(out) == 2

    # Negative α clamps to 0.0
    out_neg = await dealer._rerank_candidates_post_fusion(
        [dict(c) for c in candidates], "q", reranker, rerank_blend_alpha=-0.5,
    )
    assert len(out_neg) == 2

    # α > 1 clamps to 1.0
    out_hi = await dealer._rerank_candidates_post_fusion(
        [dict(c) for c in candidates], "q", reranker, rerank_blend_alpha=5.0,
    )
    assert len(out_hi) == 2


@pytest.mark.asyncio
async def test_blend_degenerate_when_all_scores_identical():
    """Edge case: if all CE scores or all RRF scores are identical,
    min-max normalization yields zeros for that component. The blend
    doesn't crash and still produces a valid ordering."""
    dealer = search_module.Dealer(_NullStore())
    # All RRF scores identical
    candidates = [
        _candidate("a", "alpha", rrf_score=0.01),
        _candidate("b", "beta", rrf_score=0.01),
    ]
    reranker = _StubReranker({"alpha": 0.3, "beta": 0.7})
    out = await dealer._rerank_candidates_post_fusion(
        candidates, "q", reranker, rerank_blend_alpha=0.5,
    )
    # CE alone determines order when RRF is degenerate
    assert [c["candidate_key"] for c in out] == ["b", "a"]


@pytest.mark.asyncio
async def test_weighted_rrf_defaults_to_unweighted():
    """Pins that the SOTA default for `_weighted_rrf_candidates` is unweighted
    (equal 1/3 per branch). Fix A's eligibility boost is gone; the
    `vision_eligible_doc_ids` parameter no longer exists."""
    dealer = search_module.Dealer(_NullStore())
    # One candidate per branch — both should land at rank 1 in their branch
    # and receive the same RRF contribution (1/3 / (60+1)).
    text_cands = [
        {"candidate_key": "t1", "source": "text",
         "ranked_chunk": {"doc_id": "d1", "id": "t1"}},
    ]
    vision_cands = [
        {"candidate_key": "v1", "source": "vision",
         "payload": {"doc_id": "d3", "page_num_int": 1, "img_id": "img-1"}},
    ]
    # No `vision_rrf_weights` in parser_config → unweighted (1/3 each).
    fused = dealer._weighted_rrf_candidates(
        text_cands, [], vision_cands, parser_config={},
    )
    expected_score_rank1 = (1.0 / 3.0) / 61
    for entry in fused:
        # Each merged entry has exactly one branch contribution at rank 1
        present_branches = [b for b in ("text", "vision", "page_sparse") if entry.get(b)]
        assert len(present_branches) == 1
        assert abs(entry["score"] - expected_score_rank1) < 1e-9, (
            f"unweighted RRF rank-1 score must equal (1/3)/61; got {entry['score']}"
        )


@pytest.mark.asyncio
async def test_weighted_rrf_honors_explicit_override():
    """When `vision_rrf_weights` is explicitly set (power-user override for
    pure-vision or pure-text corpora), the legacy parsed weights apply."""
    dealer = search_module.Dealer(_NullStore())
    text_cands = [
        {"candidate_key": "t1", "source": "text",
         "ranked_chunk": {"doc_id": "d1", "id": "t1"}},
    ]
    vision_cands = [
        {"candidate_key": "v1", "source": "vision",
         "payload": {"doc_id": "d2", "page_num_int": 1, "img_id": "img-1"}},
    ]
    # Vision-heavy explicit override
    fused = dealer._weighted_rrf_candidates(
        text_cands, [], vision_cands,
        parser_config={"vision_rrf_weights": "0.1,0.0,0.9"},
    )
    # Find vision candidate's score; should beat text's.
    by_key = {}
    for entry in fused:
        for branch in ("text", "vision"):
            if entry.get(branch):
                by_key[entry[branch]["candidate_key"]] = entry["score"]
    assert by_key["v1"] > by_key["t1"], "vision-weighted override must rank vision above text"


# ---------------------------------------------------------------------------
# Multimodal reranker integration (Jina-reranker-m0 path)
# ---------------------------------------------------------------------------


class _StubMultimodalReranker:
    """Stand-in for a multimodal cross-encoder (Jina M0, Cohere Rerank 4 MM, etc.).

    Returns scores from `scores_by_payload_key`, where the key is built from
    the candidate's text or "image:<id>" so tests can target the multimodal
    payload directly.
    """

    def __init__(self, scores_by_payload_key: dict[str, float], model_name: str = "stub-mm"):
        self._scores = scores_by_payload_key
        self.model_name = model_name
        self.calls: list[tuple[str, tuple[dict, ...]]] = []

    def supports_multimodal(self) -> bool:
        return True

    def similarity(self, *_args, **_kwargs):
        raise AssertionError(
            "Multimodal reranker test must call score_multimodal, not similarity"
        )

    def score_multimodal(self, query: str, candidates: list[dict]):
        self.calls.append((query, tuple(candidates)))
        scores = []
        for c in candidates:
            text = (c.get("text") or "").strip()
            image = c.get("image")
            # Resolution: try image-key first (multimodal preference), then text.
            image_key = f"image:{getattr(image, 'fake_id', '?')}" if image is not None else None
            if image_key and image_key in self._scores:
                scores.append(float(self._scores[image_key]))
            elif text in self._scores:
                scores.append(float(self._scores[text]))
            else:
                scores.append(0.0)
        return scores, 0


class _FakeImage:
    """Minimal PIL.Image stand-in with a closeable interface."""

    def __init__(self, fake_id: str):
        self.fake_id = fake_id
        self.closed = False

    def close(self):
        self.closed = True


def _vision_candidate(candidate_key: str, content: str, image_id: str, rrf_score: float = 0.01) -> dict:
    """Build a candidate shaped like a vision-bearing chunk (has image_id)."""
    return {
        "candidate_key": candidate_key,
        "score": rrf_score,
        "ranked_chunk": {
            "chunk_id": candidate_key,
            "doc_id": "doc-" + candidate_key,
            "content_with_weight": content,
            "image_id": image_id,
            "similarity": rrf_score,
            "vector_similarity": rrf_score,
            "term_similarity": rrf_score,
        },
    }


@pytest.mark.asyncio
async def test_multimodal_reranker_loads_images_for_vision_candidates(monkeypatch):
    """When `rerank_mdl.supports_multimodal()` is True, vision candidates
    (those with `image_id` in their ranked_chunk) get their image loaded
    from storage and passed alongside the text to `score_multimodal`.
    Text candidates get an image=None payload (text-only document).
    """
    dealer = search_module.Dealer(_NullStore())

    # Stub the storage `id2image` loader so we don't touch MinIO in tests.
    loaded_image_ids: list[str] = []

    def _fake_id2image(image_id, _storage_get):
        loaded_image_ids.append(image_id)
        return _FakeImage(fake_id=image_id)

    monkeypatch.setattr(search_module, "id2image", _fake_id2image)

    # Stub settings.STORAGE_IMPL so the storage_get partial doesn't crash.
    class _StubStorage:
        def get(self, *_args, **_kwargs):
            return b""
    monkeypatch.setattr(search_module.settings, "STORAGE_IMPL", _StubStorage())

    candidates = [
        # Text-only candidate (no image_id) → no image loaded, text payload
        _candidate("text-c", "text candidate content", rrf_score=0.02),
        # Vision candidate with image_id → image loaded, multimodal payload
        _vision_candidate("vision-c", "vision OCR text", "img-vision-1", rrf_score=0.01),
    ]
    reranker = _StubMultimodalReranker({
        "text candidate content": 0.3,
        "image:img-vision-1": 0.9,  # Vision candidate scored by IMAGE, not OCR text
    })

    out = await dealer._rerank_candidates_post_fusion(candidates, "query", reranker)

    # Vision candidate ranked first (scored by image at 0.9), text at 0.3
    assert [c["candidate_key"] for c in out] == ["vision-c", "text-c"]
    assert out[0]["rerank_score"] == 0.9
    assert out[1]["rerank_score"] == 0.3

    # Confirm image was loaded ONLY for the vision candidate
    assert loaded_image_ids == ["img-vision-1"]

    # Confirm the multimodal reranker received both candidates with appropriate payloads
    assert len(reranker.calls) == 1
    _query, payloads = reranker.calls[0]
    # Text candidate's payload: text set, no image
    text_payload = next(p for p in payloads if p.get("text") == "text candidate content")
    assert text_payload["image"] is None
    # Vision candidate's payload: both text and image set
    vision_payload = next(p for p in payloads if p.get("text") == "vision OCR text")
    assert vision_payload["image"] is not None
    assert vision_payload["image"].fake_id == "img-vision-1"


@pytest.mark.asyncio
async def test_multimodal_reranker_closes_loaded_images(monkeypatch):
    """After scoring, all loaded PIL Image objects must be closed to release
    file handles. Production resilience for high-throughput retrievals."""
    dealer = search_module.Dealer(_NullStore())

    loaded_images: list[_FakeImage] = []

    def _fake_id2image(image_id, _storage_get):
        img = _FakeImage(fake_id=image_id)
        loaded_images.append(img)
        return img

    monkeypatch.setattr(search_module, "id2image", _fake_id2image)
    monkeypatch.setattr(search_module.settings, "STORAGE_IMPL", type("S", (), {"get": lambda *_a, **_k: b""})())

    candidates = [
        _vision_candidate("v1", "ocr 1", "img-1"),
        _vision_candidate("v2", "ocr 2", "img-2"),
    ]
    reranker = _StubMultimodalReranker({"image:img-1": 0.5, "image:img-2": 0.7})
    await dealer._rerank_candidates_post_fusion(candidates, "query", reranker)

    # All loaded images closed
    assert len(loaded_images) == 2
    assert all(img.closed for img in loaded_images)


@pytest.mark.asyncio
async def test_multimodal_reranker_image_load_failure_falls_back_to_text(monkeypatch):
    """If `id2image` returns None for a candidate (storage NoSuchKey or
    corrupt image), the candidate's payload uses text only — it still gets
    scored, just without the image."""
    dealer = search_module.Dealer(_NullStore())

    def _fake_id2image(image_id, _storage_get):
        # Simulate a failed image load
        return None

    monkeypatch.setattr(search_module, "id2image", _fake_id2image)
    monkeypatch.setattr(search_module.settings, "STORAGE_IMPL", type("S", (), {"get": lambda *_a, **_k: b""})())

    candidates = [_vision_candidate("v1", "ocr text only", "img-broken")]
    reranker = _StubMultimodalReranker({"ocr text only": 0.4})

    out = await dealer._rerank_candidates_post_fusion(candidates, "query", reranker)

    assert out[0]["rerank_score"] == 0.4
    # Payload had no image
    _query, payloads = reranker.calls[0]
    assert payloads[0]["image"] is None
    assert payloads[0]["text"] == "ocr text only"


@pytest.mark.asyncio
async def test_text_only_reranker_does_not_load_images(monkeypatch):
    """`rerank_mdl.supports_multimodal()` False → image-loading path is
    skipped entirely. Avoids the storage I/O cost for users who configure
    a text-only reranker like BGE."""
    dealer = search_module.Dealer(_NullStore())

    image_loaded_calls: list[str] = []

    def _fake_id2image(image_id, _storage_get):
        image_loaded_calls.append(image_id)
        return _FakeImage(image_id)

    monkeypatch.setattr(search_module, "id2image", _fake_id2image)
    monkeypatch.setattr(search_module.settings, "STORAGE_IMPL", type("S", (), {"get": lambda *_a, **_k: b""})())

    candidates = [_vision_candidate("v1", "ocr text", "img-1")]
    text_only_reranker = _StubReranker({"ocr text": 0.5})  # supports_multimodal defaults to False

    out = await dealer._rerank_candidates_post_fusion(candidates, "query", text_only_reranker)

    # Scored via text (via similarity()), not via score_multimodal
    assert out[0]["rerank_score"] == 0.5
    # No image was loaded
    assert image_loaded_calls == []


@pytest.mark.asyncio
async def test_jina_rerank_supports_multimodal_detection():
    """JinaRerank should report supports_multimodal=True for m0 variants and
    False for the v1/v2 text-only line. Detection is substring-based to
    handle versioned model names like `jina-reranker-m0-distilled`.

    Importing JinaRerank pulls in `rag.llm.__init__` which transitively
    imports xgboost. The current dev venv has an xgboost / setuptools
    compat issue that breaks this import. Skip when unavailable; the test
    runs cleanly in docker where xgboost works.
    """
    _require_rerank_model()
    JinaRerank = _JINA_RERANK

    m0 = JinaRerank(key="test", model_name="jina-reranker-m0")
    assert m0.supports_multimodal() is True
    m0_variant = JinaRerank(key="test", model_name="jinaai/jina-reranker-m0-distilled")
    assert m0_variant.supports_multimodal() is True
    v2 = JinaRerank(key="test", model_name="jina-reranker-v2-base-multilingual")
    assert v2.supports_multimodal() is False
    default = JinaRerank(key="test")
    assert default.supports_multimodal() is False


@pytest.mark.asyncio
async def test_base_score_multimodal_default_falls_back_to_text_similarity():
    """The Base class default `score_multimodal` extracts text from each
    candidate dict and delegates to `similarity()`. This is the path used
    when subclasses don't override (text-only rerankers like BGE, Cohere
    Rerank 3.5, Jina v2).

    Same env-skip pattern as the JinaRerank test above — see that test's
    docstring for the xgboost-import explanation.
    """
    _require_rerank_model()
    Base = _rerank_model_module.Base

    class _StubBase(Base):
        def __init__(self):
            self.calls = []

        def similarity(self, query, texts):
            self.calls.append((query, list(texts)))
            return [0.1 * (i + 1) for i in range(len(texts))], 0

    stub = _StubBase()
    candidates = [
        {"text": "first"},
        {"text": "second", "image": object()},  # image present but ignored
    ]
    scores, _ = stub.score_multimodal("query", candidates)
    assert stub.calls == [("query", ["first", "second"])]
    assert list(scores) == [0.1, 0.2]


@pytest.mark.p2
def test_llm_bundle_delegates_multimodal_rerank_capability(monkeypatch):
    """Production retrieval receives an LLMBundle, not the raw provider.
    Multimodal capability and scoring must pass through that wrapper or the
    Jina M0 path silently degrades to text-only rerank.
    """
    try:
        from api.db.services import llm_service
    except Exception as exc:  # pragma: no cover - env-specific optional imports
        pytest.skip(f"api.db.services.llm_service import unavailable in this env: {exc}")

    class _UnderlyingMultimodalReranker:
        def __init__(self):
            self.calls = []

        @staticmethod
        def supports_multimodal():
            return True

        def score_multimodal(self, query, candidates):
            self.calls.append((query, candidates))
            return [0.8, 0.2], 7

    underlying = _UnderlyingMultimodalReranker()
    bundle = object.__new__(llm_service.LLMBundle)
    bundle.mdl = underlying
    bundle.langfuse = None
    bundle.trace_context = None
    bundle.tenant_id = "tenant-1"
    bundle.model_config = {"id": 123, "llm_name": "jinaai/jina-reranker-m0"}

    usage_updates = []
    monkeypatch.setattr(
        llm_service.TenantLLMService,
        "increase_usage_by_id",
        lambda model_id, used_tokens: usage_updates.append((model_id, used_tokens)) or True,
    )

    candidates = [{"text": "page OCR", "image": object()}, {"text": "plain text"}]
    assert bundle.supports_multimodal() is True
    scores, used_tokens = bundle.score_multimodal("query", candidates)

    assert scores == [0.8, 0.2]
    assert used_tokens == 7
    assert underlying.calls == [("query", candidates)]
    assert usage_updates == [(123, 7)]


@pytest.mark.p2
def test_jina_m0_local_vllm_uses_score_endpoint_for_multimodal(monkeypatch):
    """vLLM 0.25.1 scores one per-candidate content object at ``/score``."""
    _require_rerank_model()
    JinaRerank = _JINA_RERANK

    calls = []

    class _Response:
        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    def _fake_post(url, headers=None, json=None, timeout=None):
        calls.append({"url": url, "json": json, "timeout": timeout})
        # F4: URL is /score, not /v1/score, for local vLLM.
        assert url == "http://jina-reranker-m0:8000/score", (
            f"local vLLM /score URL contract violation; got {url!r}"
        )
        text_2 = json["text_2"]
        if not isinstance(text_2, list) or not all(isinstance(item, dict) for item in text_2):
            raise AssertionError(f"text_2 must be a list of candidate content objects: {text_2!r}")
        results = [{"index": i, "score": 0.9 - i * 0.1} for i in range(len(text_2))]
        return _Response({"data": results, "usage": {"total_tokens": 8}})

    monkeypatch.setattr(_rerank_model_module.requests, "post", _fake_post)

    reranker = JinaRerank(
        key="unused-local-key",
        model_name="jinaai/jina-reranker-m0",
        base_url="http://jina-reranker-m0:8000/v1/rerank",
    )
    # Two image candidates AND a text-only candidate retain this order in one request.
    scores, used_tokens = reranker.score_multimodal(
        "query",
        [
            {"text": "vision OCR 1", "image": "data:image/jpeg;base64,AAAA"},
            {"text": "vision OCR 2", "image": "data:image/jpeg;base64,BBBB"},
            {"text": "plain text only"},
        ],
    )

    # All three candidates scored.
    assert list(scores) == [0.9, 0.8, 0.7], (
        f"expected per-candidate scores [0.9, 0.8, 0.7]; got {list(scores)}"
    )
    assert used_tokens == 8
    assert len(calls) == 1
    payload = calls[0]["json"]
    assert payload["text_1"] == "query"
    assert payload["text_2"] == [
        {"content": [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAAA"}},
            {"type": "text", "text": "vision OCR 1"},
        ]},
        {"content": [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,BBBB"}},
            {"type": "text", "text": "vision OCR 2"},
        ]},
        {"content": [{"type": "text", "text": "plain text only"}]},
    ]


@pytest.mark.p2
def test_jina_m0_vllm_score_payload_has_one_content_object_per_candidate(monkeypatch):
    """A flat multi-image content array is one document, not two candidates."""
    _require_rerank_model()
    JinaRerank = _JINA_RERANK

    captured = {}

    class _Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"data": [{"index": 0, "score": 0.5}, {"index": 1, "score": 0.5}], "usage": {"total_tokens": 1}}

    def _fake_post(url, headers=None, json=None, timeout=None):
        captured["payload"] = json
        return _Response()

    monkeypatch.setattr(_rerank_model_module.requests, "post", _fake_post)

    reranker = JinaRerank(
        key="unused-local-key",
        model_name="jinaai/jina-reranker-m0",
        base_url="http://localhost:8000/v1/rerank",
    )
    reranker._score_multimodal_vllm(
        "query",
        [
            {"image": "data:image/jpeg;base64,AAAA"},
            {"image": "data:image/jpeg;base64,BBBB"},
        ],
    )
    text_2 = captured["payload"]["text_2"]
    assert isinstance(text_2, list)
    assert len(text_2) == 2
    for entry in text_2:
        assert entry["content"][0]["type"] == "image_url"
        assert entry["content"][1] == {"type": "text", "text": ""}


@pytest.mark.p2
def test_jina_m0_vllm_keeps_mixed_candidates_in_one_ordered_request(monkeypatch):
    """Mixed image and text candidates retain their submitted order."""
    _require_rerank_model()
    JinaRerank = _JINA_RERANK

    calls = []

    class _Response:
        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    def _fake_post(url, headers=None, json=None, timeout=None):
        calls.append(json)
        return _Response({
            "data": [
                {"index": 2, "score": 0.45},
                {"index": 0, "score": 0.95},
                {"index": 1, "score": 0.85},
            ],
            "usage": {"total_tokens": 6},
        })

    monkeypatch.setattr(_rerank_model_module.requests, "post", _fake_post)

    reranker = JinaRerank(
        key="x",
        model_name="jinaai/jina-reranker-m0",
        base_url="http://jina-reranker-m0:8000/v1/rerank",
    )
    scores, used_tokens = reranker._score_multimodal_vllm(
        "query",
        [
            {"text": "image-ocr-a", "image": "data:image/jpeg;base64,AAAA"},
            {"text": "image-ocr-b", "image": "data:image/jpeg;base64,BBBB"},
            {"text": "plain text"},
        ],
    )

    assert len(calls) == 1
    assert [entry["content"][-1]["text"] for entry in calls[0]["text_2"]] == [
        "image-ocr-a", "image-ocr-b", "plain text",
    ]
    assert list(scores) == [0.95, 0.85, 0.45]
    assert used_tokens == 6


@pytest.mark.p2
@pytest.mark.parametrize(
    "response",
    [
        {"data": [{"index": 0, "score": 0.5}]},
        {"data": [{"index": 0, "score": 0.5}, {"index": 0, "score": 0.6}]},
        {"data": [{"index": 0, "score": float("nan")}, {"index": 1, "score": 0.6}]},
    ],
)
def test_jina_m0_vllm_rejects_malformed_score_responses(monkeypatch, response):
    _require_rerank_model()
    JinaRerank = _JINA_RERANK

    class _Response:
        def raise_for_status(self):
            return None

        def json(self):
            return response

    monkeypatch.setattr(_rerank_model_module.requests, "post", lambda *args, **kwargs: _Response())
    reranker = JinaRerank(
        key="x",
        model_name="jinaai/jina-reranker-m0",
        base_url="http://jina-reranker-m0:8000/v1/rerank",
    )

    with pytest.raises(ValueError, match="vLLM /score returned"):
        reranker._score_multimodal_vllm("query", [{"text": "one"}, {"text": "two"}])


@pytest.mark.p2
def test_local_jina_runtime_score_endpoint_preserves_submitted_doc_indexes():
    """The local /score runtime must return indexes in submitted-document
    coordinates, not compact image coordinates.

    Importing docker/jina_runtime/server.py would load the HF model at module
    import time, so this is a source-level rebase guard. The behavioral client
    tests above exercise the mapper; this pins the server-side contract that
    mixed text/image requests should eventually make the compact-image fallback
    unnecessary.
    """
    server_path = Path(__file__).resolve().parents[4] / "docker" / "jina_runtime" / "server.py"
    source = server_path.read_text(encoding="utf-8")

    assert "def _extract_text_from_content" in source
    assert '"index": doc_index' in source
    assert "_encode_text_batch(texts" in source


# ---------------------------------------------------------------------------
# P15 (2026-05-22) — is_multimodal_rerank_model + factory routing.
# Capability follows the model_name, not the rerank class. The bug
# `jinaai/jina-reranker-m0___VLLM` was routed to CoHereRerank (which has
# no supports_multimodal override), returning False and dormanting the
# multimodal /v1/score path. Lock the contract here.
# ---------------------------------------------------------------------------


def test_jina_rerank_supports_multimodal_follows_model_name_for_m0():
    """F6 revert (2026-05-22): supports_multimodal follows the MODEL,
    not the server. F5 had hard-gated on local vLLM hosts to fall back
    to text-only, which violated the no-hiding contract — vLLM DOES
    support Jina M0 multimodal scoring (per the official recipe at
    https://docs.vllm.ai/projects/recipes/en/latest/Jina/Jina-reranker-m0.html).
    The prior 400 was a payload-shape issue, not a missing-capability issue.

    Contract: JinaRerank.supports_multimodal returns True for any
    M0-family model regardless of base_url. The payload-shape fix
    (see test_jina_m0_vllm_score_payload_has_one_content_object_per_candidate)
    handles vLLM's actual requirement.
    """
    _require_rerank_model()
    JinaRerank = _JINA_RERANK

    for base_url in [
        "http://jina-reranker-m0:8000/v1/rerank",
        "https://api.jina.ai/v1/rerank",
        "http://localhost:8000/v1",
    ]:
        rr = JinaRerank(
            key="x",
            model_name="jinaai/jina-reranker-m0",
            base_url=base_url,
        )
        assert rr.supports_multimodal() is True, (
            f"JinaRerank.supports_multimodal must follow MODEL not server; "
            f"got False for M0 model at base_url={base_url}"
        )


def test_jina_rerank_supports_multimodal_false_for_non_m0_model():
    """Sanity: a non-multimodal Jina model (e.g. v2) reports False
    regardless of hosting."""
    _require_rerank_model()
    JinaRerank = _JINA_RERANK

    for base_url in [
        "https://api.jina.ai/v1/rerank",
        "http://jina-reranker-m0:8000/v1/rerank",
    ]:
        rr = JinaRerank(
            key="x",
            model_name="jina-reranker-v2-base-multilingual",
            base_url=base_url,
        )
        assert rr.supports_multimodal() is False, (
            f"non-M0 model must always report supports_multimodal=False; "
            f"got True for base_url={base_url}"
        )


def test_encode_image_for_jina_wraps_bare_base64_in_data_url():
    """F7 (2026-05-22): vLLM's image_url field rejects bare base64
    strings with HTTP 400 ``"The URL must be either a HTTP, data or
    file URL."``. The encoder MUST wrap raw base64 in a
    ``data:image/jpeg;base64,...`` data URL.

    This test pins the contract for the three input shapes:
    - bare base64 string → wrapped
    - bytes → encoded + wrapped
    - already-data-URL → passed through unchanged
    """
    _require_rerank_model()
    encode = _rerank_model_module._encode_image_for_jina

    # Bare base64 string (from a caller that already encoded but didn't
    # add the data URL prefix) — MUST get the prefix.
    bare = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB"
    wrapped = encode(bare)
    assert wrapped == f"data:image/jpeg;base64,{bare}", (
        f"bare base64 must be wrapped in data URL prefix; got {wrapped!r}"
    )

    # Raw bytes — MUST get encoded AND wrapped.
    raw = b"\x89PNG\r\n\x1a\n"
    encoded = encode(raw)
    assert encoded is not None
    assert encoded.startswith("data:image/jpeg;base64,"), (
        f"bytes input must produce a data URL; got {encoded!r}"
    )

    # Already a valid data URL — MUST pass through unchanged.
    existing = "data:image/png;base64,AAAA"
    assert encode(existing) == existing

    # http(s) URLs pass through.
    assert encode("https://example.com/image.jpg") == "https://example.com/image.jpg"
    assert encode("http://localhost/img.png") == "http://localhost/img.png"

    # file:// URLs pass through (vLLM accepts file URLs per the 400 error
    # message).
    assert encode("file:///tmp/img.jpg") == "file:///tmp/img.jpg"


def test_encode_image_for_jina_pil_image_produces_data_url():
    """PIL Image input must be JPEG-encoded then base64-wrapped in a
    data URL. The earlier behavior returned the raw base64 payload
    without prefix, which is what caused the 2026-05-22 production
    400."""
    _require_rerank_model()
    encode = _rerank_model_module._encode_image_for_jina

    try:
        from PIL import Image
    except ImportError:
        pytest.skip("PIL not available in this env")

    img = Image.new("RGB", (10, 10), color="red")
    result = encode(img)
    assert result is not None
    assert result.startswith("data:image/jpeg;base64,"), (
        f"PIL image must produce a data URL; got {result[:50]!r}..."
    )
    # The base64 payload after the prefix should be non-empty (a real JPEG).
    payload = result[len("data:image/jpeg;base64,"):]
    assert len(payload) > 0
    # Round-trip: base64-decode the payload — must produce valid JPEG bytes.
    import base64 as _base64
    decoded = _base64.b64decode(payload)
    assert decoded.startswith(b"\xff\xd8"), (
        "decoded payload must be JPEG (magic FF D8); got "
        f"{decoded[:4].hex()}"
    )


def test_encode_image_for_jina_returns_none_for_empty_inputs():
    """None and empty string → None (no image to send)."""
    _require_rerank_model()
    encode = _rerank_model_module._encode_image_for_jina

    assert encode(None) is None
    assert encode("") is None


def test_jina_endpoint_url_routes_vllm_score_without_v1_prefix():
    """F4 (2026-05-22): vLLM-native runtimes deprecated `/v1/score` and
    moved scoring to `/score` (un-versioned). Production reproduction:
    `jina-reranker-m0` container returned HTTP 400 with the runtime
    warning ``"To indicate that Score API is not part of standard
    OpenAI API, we have moved it to /score. Please update your client
    accordingly."``.

    Contract:
    - For LOCAL vLLM hosts (private IPs, container names, bare
      hostnames matched by ``_looks_like_local_vllm_score_endpoint``),
      the ``score`` endpoint resolves to ``<base>/score`` — NOT
      ``<base>/v1/score``.
    - For HOSTED Jina (`api.jina.ai`), the score endpoint stays at
      ``<base>/v1/score``.
    - The ``rerank`` endpoint stays under ``/v1`` everywhere (vLLM's
      Cohere-compatible rerank route is at ``/v1/rerank``).
    """
    _require_rerank_model()
    _jina_endpoint_url = _rerank_model_module._jina_endpoint_url

    # vLLM local with /v1/rerank base — score goes to /score, rerank
    # stays at /v1/rerank.
    assert _jina_endpoint_url(
        "http://jina-reranker-m0:8000/v1/rerank", "score"
    ) == "http://jina-reranker-m0:8000/score"
    assert _jina_endpoint_url(
        "http://jina-reranker-m0:8000/v1/rerank", "rerank"
    ) == "http://jina-reranker-m0:8000/v1/rerank"

    # vLLM with /v1 base only — same: score un-versioned, rerank versioned.
    assert _jina_endpoint_url("http://localhost:8000/v1", "score") == "http://localhost:8000/score"
    assert _jina_endpoint_url("http://localhost:8000/v1", "rerank") == "http://localhost:8000/v1/rerank"

    # vLLM with bare host (no /v1) — score appended without /v1.
    assert _jina_endpoint_url("http://localhost:8000", "score") == "http://localhost:8000/score"

    # Hosted Jina — versioned for both.
    assert _jina_endpoint_url("https://api.jina.ai/v1/rerank", "score") == "https://api.jina.ai/v1/score"
    assert _jina_endpoint_url("https://api.jina.ai/v1/rerank", "rerank") == "https://api.jina.ai/v1/rerank"


def test_jina_rerank_strips_factory_suffix_from_model_name():
    """F1 (2026-05-22): the local Jina runtime validates the ``model``
    field of the /score request against its env-configured ``MODEL_NAME``
    and returns HTTP 400 ``Model mismatch`` when they differ. The
    tenant config stores model_name with the RAGFlow factory suffix
    (e.g. ``jinaai/jina-reranker-m0___VLLM``); ``CoHereRerank`` already
    strips this at init time but ``JinaRerank`` didn't, so every /score
    call after the P15 routing change failed 400.

    Lock the strip-suffix contract: ``JinaRerank(model_name=raw_name)``
    MUST have ``self.model_name`` equal to the suffix-stripped form.
    """
    _require_rerank_model()
    JinaRerank = _JINA_RERANK

    rr = JinaRerank(
        key="unused",
        model_name="jinaai/jina-reranker-m0___VLLM",
        base_url="http://jina-reranker-m0:8000/v1/rerank",
    )
    assert rr.model_name == "jinaai/jina-reranker-m0", (
        f"factory suffix must be stripped before talking to the runtime; "
        f"got {rr.model_name!r}"
    )


def test_jina_rerank_strips_other_factory_suffixes():
    """Strip any ``___<factory>`` suffix, not just ``___VLLM`` — defends
    against future factory tags that route multimodal models through JinaRerank."""
    _require_rerank_model()
    JinaRerank = _JINA_RERANK

    for raw, expected in [
        ("jinaai/jina-reranker-m0___HuggingFace", "jinaai/jina-reranker-m0"),
        ("jinaai/jina-reranker-m0___LocalAI", "jinaai/jina-reranker-m0"),
        # No suffix → unchanged.
        ("jinaai/jina-reranker-m0", "jinaai/jina-reranker-m0"),
        ("jina-reranker-v2-base-multilingual", "jina-reranker-v2-base-multilingual"),
    ]:
        rr = JinaRerank(key="x", model_name=raw)
        assert rr.model_name == expected


def test_is_multimodal_rerank_model_detects_m0_variants():
    """Substring match covers vendor prefixes, factory suffixes, and quants."""
    _require_rerank_model()
    is_multimodal_rerank_model = _rerank_model_module.is_multimodal_rerank_model

    # All of these MUST be detected as multimodal:
    assert is_multimodal_rerank_model("jina-reranker-m0")
    assert is_multimodal_rerank_model("jinaai/jina-reranker-m0")
    assert is_multimodal_rerank_model("jinaai/jina-reranker-m0___VLLM")
    assert is_multimodal_rerank_model("jina-reranker-m0-distilled")
    # Case-insensitive.
    assert is_multimodal_rerank_model("JINAAI/Jina-Reranker-M0")


def test_is_multimodal_rerank_model_rejects_text_only_models():
    """Sanity: text-only Jina/Cohere/BGE rerankers do NOT report True."""
    _require_rerank_model()
    is_multimodal_rerank_model = _rerank_model_module.is_multimodal_rerank_model

    assert not is_multimodal_rerank_model("jina-reranker-v2-base-multilingual")
    assert not is_multimodal_rerank_model("cohere-rerank-3.5")
    assert not is_multimodal_rerank_model("bge-reranker-large")
    assert not is_multimodal_rerank_model("")
    assert not is_multimodal_rerank_model(None)


def test_base_supports_multimodal_inherits_model_name_check():
    """A subclass of Base that does NOT override supports_multimodal MUST
    still report True for M0 model names via the inherited check.

    This is the regression the code review on 2026-05-22 caught:
    CoHereRerank handles both Cohere and VLLM factories. When instantiated
    with model_name `jinaai/jina-reranker-m0___VLLM` it inherited the
    `return False` default and the multimodal pipeline was dormant.
    """
    _require_rerank_model()
    Base = _rerank_model_module.Base

    class _PlainRerank(Base):
        """No supports_multimodal override — should inherit Base's check."""

        def __init__(self, model_name):
            self.model_name = model_name

        def similarity(self, query, texts):
            import numpy as np
            return np.zeros(len(texts)), 0

    assert _PlainRerank("jinaai/jina-reranker-m0___VLLM").supports_multimodal() is True
    assert _PlainRerank("cohere-rerank-3.5").supports_multimodal() is False


def test_default_blend_alpha_is_modality_aware():
    """F12 default α is modality-aware (invariant #36 / B option, 2026-07-09).

    When the operator sets no ``rerank_blend_alpha``, the retrieval caller must
    pass 0.7 on the vision-fusion path (RRF anchoring guards against a
    multimodal reranker over-promoting figure pages) and 1.0 on the text-only
    path (pure cross-encoder — no figures to over-promote). A rebase that
    collapses this back to a single ``else 0.7`` default silently re-imposes
    the vision-tuned blend on text-only chats.
    """
    assert search_module.Dealer._default_blend_alpha(True) == 0.7
    assert search_module.Dealer._default_blend_alpha(False) == 1.0
