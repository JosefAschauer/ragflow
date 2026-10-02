import pytest

from api.db.services.evidence_allocator import (
    EvidenceAllocationCandidate,
    allocate_evidence,
)


@pytest.mark.p2
def test_allocator_preserves_topical_and_visual_breadth_without_hidden_count_cap():
    candidates = [
        EvidenceAllocationCandidate(index=0, doc_id="a", page_num=1, modality="image", score=0.9, tokens=100, cluster_key="a:1"),
        EvidenceAllocationCandidate(index=1, doc_id="a", page_num=2, modality="text", score=0.85, tokens=100, cluster_key="a:2"),
        EvidenceAllocationCandidate(index=2, doc_id="b", page_num=20, modality="text", score=0.8, tokens=100, cluster_key="b:20"),
    ]

    result = allocate_evidence(candidates, token_budget=300)

    assert [item.index for item in result.selected] == [0, 1, 2]
    assert result.trace[0].decision == "selected"
    assert result.trace[2].decision == "selected"


@pytest.mark.p2
def test_allocator_records_budget_exclusion_without_hiding_candidate():
    candidates = [
        EvidenceAllocationCandidate(index=0, doc_id="a", page_num=1, modality="image", score=0.9, tokens=200, cluster_key="a:1"),
        EvidenceAllocationCandidate(index=1, doc_id="a", page_num=2, modality="text", score=0.8, tokens=200, cluster_key="a:2"),
    ]

    result = allocate_evidence(candidates, token_budget=250)

    assert [item.index for item in result.selected] == [0]
    assert result.trace[1].decision == "excluded_budget"
    assert "token_budget" in result.trace[1].reason
