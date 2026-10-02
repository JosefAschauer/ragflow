"""Unit tests for R4: rank-preserving cross-document grounding-region budget."""

import pytest

from api.db.services.vision_pipeline import _allocate_region_budget_across_docs


def _unit(doc, tag):
    return ([{"kind": "page", "image_id": tag, "chunk_index": 0, "doc_id": doc}], [f"uri-{tag}"])


def _tags(units):
    return [specs[0]["image_id"] for specs, _ in units]


@pytest.mark.p1
def test_flat_slice_when_budget_covers_all():
    units = [_unit("a", f"a{i}") for i in range(3)]
    assert _tags(_allocate_region_budget_across_docs(units, 5)) == ["a0", "a1", "a2"]


@pytest.mark.p1
def test_single_doc_identical_to_flat_slice():
    units = [_unit("a", f"a{i}") for i in range(10)]
    assert _tags(_allocate_region_budget_across_docs(units, 4)) == ["a0", "a1", "a2", "a3"]


@pytest.mark.p1
def test_minority_doc_keeps_representation():
    # tcm-004 failure class: 22 dominant-book candidates ranked above 4 from
    # the book that actually answers. Flat top-8 would take zero minority
    # units when they rank below position 8.
    units = [_unit("dominant", f"d{i}") for i in range(22)] + [_unit("minority", f"m{i}") for i in range(4)]
    selected = _tags(_allocate_region_budget_across_docs(units, 8))
    minority = [t for t in selected if t.startswith("m")]
    assert len(selected) == 8
    assert 1 <= len(minority) <= 2  # ~proportional share (8*4/26 ≈ 1.2)
    assert selected == sorted(selected, key=lambda t: (t[0] != "d", t))  # rank order preserved per doc


@pytest.mark.p1
def test_proportional_apportionment_two_docs():
    units = [_unit("a", f"a{i}") for i in range(6)] + [_unit("b", f"b{i}") for i in range(6)]
    selected = _tags(_allocate_region_budget_across_docs(units, 6))
    assert sum(1 for t in selected if t.startswith("a")) == 3
    assert sum(1 for t in selected if t.startswith("b")) == 3


@pytest.mark.p1
def test_more_docs_than_budget_takes_best_ranked_docs():
    units = [_unit(f"doc{i}", f"u{i}") for i in range(6)]
    selected = _tags(_allocate_region_budget_across_docs(units, 3))
    assert selected == ["u0", "u1", "u2"]


@pytest.mark.p1
def test_unused_quota_returns_to_global_rank():
    # minority doc has fewer candidates than its quota → surplus goes back to rank
    units = [_unit("a", f"a{i}") for i in range(10)] + [_unit("b", "b0")]
    selected = _tags(_allocate_region_budget_across_docs(units, 6))
    assert "b0" in selected
    assert len(selected) == 6
    assert sum(1 for t in selected if t.startswith("a")) == 5


@pytest.mark.p1
def test_output_preserves_relevance_order():
    units = [_unit("a", "a0"), _unit("b", "b0"), _unit("a", "a1"), _unit("b", "b1"), _unit("a", "a2")]
    selected = _tags(_allocate_region_budget_across_docs(units, 4))
    assert selected == [t for t in ["a0", "b0", "a1", "b1", "a2"] if t in selected]


@pytest.mark.p1
def test_docless_units_are_singletons():
    units = [
        ([{"kind": "page", "image_id": "x0", "chunk_index": 0}], ["u0"]),
        _unit("a", "a0"),
        _unit("a", "a1"),
    ]
    selected = _tags(_allocate_region_budget_across_docs(units, 2))
    assert "x0" in selected and "a0" in selected


@pytest.mark.p1
def test_relevance_sized_budget():
    from api.db.services.vision_pipeline import relevance_sized_region_budget

    chunks = [
        {"similarity": 0.9},
        {"similarity": 0.8},
        {"similarity": 0.5},
        {"similarity": 0.1},
    ]
    # min_relative 0.5 → threshold 0.45 → 3 qualify
    assert relevance_sized_region_budget(chunks, ceiling=25, min_relative=0.5) == 3
    # ceiling clamps
    assert relevance_sized_region_budget(chunks, ceiling=2, min_relative=0.1) == 2
    # no scores → ceiling (never starve on missing telemetry)
    assert relevance_sized_region_budget([{}, {}], ceiling=7, min_relative=0.5) == 7
    # empty candidates → ceiling
    assert relevance_sized_region_budget([], ceiling=5, min_relative=0.5) == 5
    # floor of 1
    assert relevance_sized_region_budget([{"similarity": 0.9}], ceiling=25, min_relative=1.0) >= 1


@pytest.mark.p1
def test_budget_mode_toggle():
    from rag.utils.vision_rag import vision_grounding_budget_mode

    assert vision_grounding_budget_mode(None) == "fixed"
    assert vision_grounding_budget_mode({"vision_grounding_budget_mode": "relevance"}) == "relevance"
    assert vision_grounding_budget_mode({"vision_grounding_budget_mode": "bogus"}) == "fixed"
