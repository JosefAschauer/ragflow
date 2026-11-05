"""Pins for slice-2 visual-graph neighbor expansion in the vision branch.

Contract: OFF (knob 0/unset) is byte-identical; ON appends unretrieved
mutual neighbors AFTER the genuine hits (RRF tail — rank-discounted, no
fabricated scores); a failing expansion returns the genuine hits and logs —
never raises into retrieval, never silently pretends it ran.
"""

import asyncio
from types import SimpleNamespace

import pytest

from rag.nlp.search import Dealer
from rag.visual_graph import VISUAL_GRAPH_MARKER_FIELD, figure_node_name


def _dealer(relations_by_field, payloads):
    dealer = Dealer.__new__(Dealer)

    async def _search(req, idx, kb_ids):
        field = "from_entity_kwd" if "from_entity_kwd" in req else "to_entity_kwd"
        assert req[VISUAL_GRAPH_MARKER_FIELD]  # ownership-scoped query
        rows = relations_by_field.get(field, [])
        return SimpleNamespace(ids=list(range(len(rows))), field={i: r for i, r in enumerate(rows)})

    dealer.search = _search
    dealer.dataStore = SimpleNamespace(get_points_payloads=lambda ids, cols: {p: payloads[p] for p in ids if p in payloads})
    dealer._vision_collection_names = lambda tenant_ids, kb_ids: ["col"]
    dealer._candidate_key = lambda chunk, chunk_id, prefer_regions: f"key:{chunk_id}"
    return dealer


def _cand(pid, doc, page):
    return {
        "id": pid,
        "candidate_key": f"key:{pid}",
        "source": "vision",
        "payload": {"id": pid, "doc_id": doc, "page_num_int": [page]},
    }


def test_off_is_byte_identical():
    dealer = _dealer({}, {})
    cands = [_cand("p1", "docA", 3)]
    out = asyncio.run(dealer._expand_visual_neighbors(list(cands), ["t"], ["kb"], {}, prefer_regions=False))
    assert out == cands


def test_neighbors_append_after_genuine_hits_and_dedupe():
    name_p1 = figure_node_name("docA", 3, "p1")
    name_n1 = figure_node_name("docB", 8, "n1")
    relations = {
        "from_entity_kwd": [
            {"from_entity_kwd": name_p1, "to_entity_kwd": name_n1, "weight_int": 5},
        ],
        "to_entity_kwd": [],
    }
    payloads = {"n1": {"id": "n1", "doc_id": "docB", "page_num_int": [8]}}
    dealer = _dealer(relations, payloads)
    cands = [_cand("p1", "docA", 3)]
    out = asyncio.run(
        dealer._expand_visual_neighbors(list(cands), ["t"], ["kb"], {"visual_graph_enabled": True, "visual_graph_neighbor_k": 2}, prefer_regions=False)
    )
    assert [c["id"] for c in out] == ["p1", "n1"]  # genuine hit first, neighbor at tail
    assert out[1]["source"] == "vision"            # same fusion branch
    assert out[1]["payload"]["visual_graph_neighbor"] == 1
    # second run with the neighbor already retrieved -> no duplicate
    out2 = asyncio.run(
        dealer._expand_visual_neighbors(list(out), ["t"], ["kb"], {"visual_graph_enabled": True, "visual_graph_neighbor_k": 2}, prefer_regions=False)
    )
    assert [c["id"] for c in out2] == ["p1", "n1"]


def test_navigation_point_cannot_reenter_evidence_through_graph_neighbor():
    """Invariant 160: a neighbor is fetched by id (bypasses the store filter); a TOC/index point is skipped."""
    relations = {"from_entity_kwd": [{"from_entity_kwd": figure_node_name("docA", 3, "p1"),
                                      "to_entity_kwd": figure_node_name("docB", 8, "n1"), "weight_int": 5}]}
    payloads = {"n1": {"id": "n1", "doc_id": "docB", "page_num_int": [8], "navigation_kind_kwd": "document_index"}}
    dealer = _dealer(relations, payloads)
    candidates = [_cand("p1", "docA", 3)]
    result = asyncio.run(dealer._expand_visual_neighbors(candidates, ["t"], ["kb"],
                        {"visual_graph_enabled": True, "visual_graph_neighbor_k": 2}, prefer_regions=False))
    assert result == candidates


def test_context_only_page_cannot_reenter_evidence_through_graph_neighbor():
    relations = {"from_entity_kwd": [{"from_entity_kwd": figure_node_name("docA", 3, "p1"),
                                      "to_entity_kwd": figure_node_name("docB", 8, "n1"), "weight_int": 5}]}
    payloads = {"n1": {"id": "n1", "doc_id": "docB", "page_num_int": [8], "vision_context_only_b": True}}
    dealer = _dealer(relations, payloads)
    candidates = [_cand("p1", "docA", 3)]
    result = asyncio.run(dealer._expand_visual_neighbors(candidates, ["t"], ["kb"],
                        {"visual_graph_enabled": True, "visual_graph_neighbor_k": 2}, prefer_regions=False))
    assert result == candidates


def test_failure_logs_and_returns_genuine_hits(caplog):
    dealer = Dealer.__new__(Dealer)

    async def _boom(req, idx, kb_ids):
        raise RuntimeError("store down")

    dealer.search = _boom
    cands = [_cand("p1", "docA", 3)]
    with caplog.at_level("WARNING"):
        out = asyncio.run(
            dealer._expand_visual_neighbors(list(cands), ["t"], ["kb"], {"visual_graph_enabled": True, "visual_graph_neighbor_k": 2}, prefer_regions=False)
        )
    assert out == cands
    assert any("neighbor expansion failed" in r.message for r in caplog.records)


@pytest.mark.p1
def test_static_pin_expansion_runs_inside_vision_branch():
    import pathlib

    src = (pathlib.Path(__file__).resolve().parents[4] / "rag/nlp/search.py").read_text()
    branch = src.split("async def _vision_branch_candidates", 1)[1].split("async def _expand_visual_neighbors", 1)[0]
    assert "_expand_visual_neighbors(" in branch, "vision branch must route through neighbor expansion"


def test_master_toggle_off_gates_expansion_even_with_neighbor_k_set():
    """visual_graph_enabled=False must stop chat-time graph use even when the
    graph exists and neighbor_k stays configured (off = not used, not deleted)."""
    name_p1 = figure_node_name("docA", 3, "p1")
    name_n1 = figure_node_name("docB", 8, "n1")
    relations = {
        "from_entity_kwd": [
            {"from_entity_kwd": name_p1, "to_entity_kwd": name_n1, "weight_int": 5},
        ],
        "to_entity_kwd": [],
    }
    payloads = {"n1": {"id": "n1", "doc_id": "docB", "page_num_int": [8]}}
    dealer = _dealer(relations, payloads)
    cands = [_cand("p1", "docA", 3)]
    out = asyncio.run(
        dealer._expand_visual_neighbors(
            list(cands), ["t"], ["kb"], {"visual_graph_enabled": False, "visual_graph_neighbor_k": 2}, prefer_regions=False
        )
    )
    assert out == cands


def test_static_pin_kg_retrieval_gates_visual_graph_inside_kgsearch():
    """The master gate lives INSIDE KGSearch.retrieval so every KG entry point
    (chat, SDK, bot, Dify, retrieval-test, agent tools) is covered — a
    call-site-only gate silently missed seven of them (codex finding,
    2026-07-18). The gate excludes marker rows for KBs whose
    visual_graph_enabled is off and merges into the single filters dict all
    query legs deep-copy."""
    import inspect

    from rag.graphrag.search import KGSearch

    ksrc = inspect.getsource(KGSearch.retrieval)
    assert "visual_graph_enabled" in ksrc
    # Invariant 229: the marker is added to the request's must_not, which already carries the compile_kwd exclusion.
    assert 'req["must_not"][VISUAL_GRAPH_MARKER_FIELD] = VISUAL_GRAPH_MARKER' in ksrc
    assert "self.get_filters(req)" in ksrc
