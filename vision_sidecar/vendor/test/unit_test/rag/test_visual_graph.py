"""Pins for the visual graph's pure core (slice 1, pass 1).

The contracts under test come from docs/develop/visual_graph_pendant_plan.md
v2.1: region points are figures; page-only documents DEGRADE visibly, never
silently upgrade; adjacency is same-doc within an operator radius; visual
similarity edges exist only on MUTUAL rank membership (absolute scores never
participate — rank-based by construction on a score-degenerate space).
"""

from rag.utils.vision_rag import VISION_SCOPE_FIELD, VISION_SOURCE_CHUNK_IDS_FIELD
from rag.visual_graph import (
    adjacency_edges,
    figure_node_name,
    mutual_knn_edges,
    select_figure_points,
    _node_meta,
)


def _pt(pid, doc, page, scope="region", **extra):
    return {
        "id": pid,
        "doc_id": doc,
        "page_num_int": [page],
        VISION_SCOPE_FIELD: scope,
        **extra,
    }


def test_the_reusable_vision_loader_owns_the_qdrant_engine_gate(monkeypatch):
    """The loader is shared with alignment refreshes, so safety cannot live only
    in the full-build caller. OceanBase exposes `.client` too; fail before any
    Qdrant method is attempted."""
    import pytest

    from common import settings
    from rag import visual_graph

    class _NotQdrantClient:
        def collection_exists(self, _name):
            raise AssertionError("a Qdrant method was called on the wrong engine")

    class _NotQdrantConnection:
        client = _NotQdrantClient()

    monkeypatch.setattr(settings, "DOC_ENGINE_QDRANT", False, raising=False)
    monkeypatch.setattr(settings, "DOC_ENGINE", "oceanbase", raising=False)
    with pytest.raises(RuntimeError, match="requires the Qdrant doc engine"):
        visual_graph._load_vision_points(_NotQdrantConnection(), "tenant", "kb", lambda *_args: None)


def test_region_points_are_figures_and_page_only_docs_degrade_counted():
    points = [
        _pt("r1", "docA", 3),
        _pt("r2", "docA", 4),
        _pt("pA", "docA", 1, scope="page"),   # doc has regions -> page point ignored
        _pt("pB1", "docB", 1, scope="page"),  # page-only doc -> degraded nodes
        _pt("pB2", "docB", 2, scope="page"),
    ]
    figures, degraded = select_figure_points(points)
    ids = {f["id"] for f in figures}
    assert ids == {"r1", "r2", "pB1", "pB2"}
    assert degraded == {"docB": 2}


def test_adjacency_is_same_doc_within_radius():
    figures = [
        _pt("a", "doc1", 1),
        _pt("b", "doc1", 2),
        _pt("c", "doc1", 5),
        _pt("d", "doc2", 2),  # other doc: never adjacent to doc1
    ]
    edges = adjacency_edges(figures, radius=1)
    assert edges == [("a", "b", 1)]
    # widening the radius is operator config, not a code change
    edges3 = adjacency_edges(figures, radius=3)
    assert ("b", "c", 3) in edges3 and ("a", "b", 1) in edges3


def test_visually_similar_requires_mutual_rank_membership():
    ranks = {
        "x": ["y", "z"],
        "y": ["x"],        # mutual with x
        "z": ["q"],        # x ranks z, z does NOT rank x -> no edge
        "q": ["z"],        # mutual with z
    }
    edges = mutual_knn_edges(ranks)
    assert edges == [("q", "z", 1), ("x", "y", 1)]


def test_mutual_edge_carries_worst_rank_not_scores():
    ranks = {"x": ["a", "b", "y"], "y": ["x"], "a": [], "b": []}
    edges = mutual_knn_edges(ranks)
    # x ranks y at 3, y ranks x at 1 -> worst rank 3; no score anywhere
    assert edges == [("x", "y", 3)]


def test_figure_node_carries_cross_modal_source_chunks_and_no_text_dependency():
    fig = _pt(
        "r9",
        "docA",
        7,
        doc_type_kwd="table",
        docnm_kwd="atlas.pdf",
        content_with_weight="",  # text-source-less table: no OCR text at all
        img_id="img-9",
        **{VISION_SOURCE_CHUNK_IDS_FIELD: ["ck1", "ck2"]},
    )
    meta = _node_meta(fig)
    assert meta["entity_type"] == "figure"
    assert meta["adjacent_chunk_ids"] == ["ck1", "ck2"]
    # description falls back to structural provenance, not extracted text
    assert "table" in meta["description"] and "atlas.pdf" in meta["description"]
    assert figure_node_name("docA", 7, "r9") == "fig:docA:7:r9"


def test_parse_figure_node_name_roundtrip_and_rejects_foreign_entities():
    from rag.visual_graph import parse_figure_node_name

    assert parse_figure_node_name(figure_node_name("docA", 7, "p1")) == ("docA", 7, "p1")
    assert parse_figure_node_name("kidney") is None
    assert parse_figure_node_name("fig:doc:notint:p") is None
    assert parse_figure_node_name("fig:doc:1") is None


def test_neighbor_expansion_returns_unretrieved_neighbors_strongest_first():
    from rag.visual_graph import neighbor_point_ids

    retrieved = [_pt("p1", "docA", 3)]
    relations = [
        {"from_entity_kwd": figure_node_name("docA", 3, "p1"), "to_entity_kwd": figure_node_name("docB", 9, "p9"), "weight_int": 5},
        {"from_entity_kwd": figure_node_name("docC", 2, "p2"), "to_entity_kwd": figure_node_name("docA", 3, "p1"), "weight_int": 7},
        # neighbor already retrieved -> excluded
        {"from_entity_kwd": figure_node_name("docA", 3, "p1"), "to_entity_kwd": figure_node_name("docA", 3, "p1"), "weight_int": 9},
        # relation touching an unretrieved crop -> ignored
        {"from_entity_kwd": figure_node_name("docX", 1, "px"), "to_entity_kwd": figure_node_name("docY", 1, "py"), "weight_int": 9},
    ]
    out = neighbor_point_ids(retrieved, relations, max_per_hit=5)
    assert out == [("p1", "p2", 7), ("p1", "p9", 5)]
    capped = neighbor_point_ids(retrieved, relations, max_per_hit=1)
    assert capped == [("p1", "p2", 7)]


def test_rows_carry_ownership_marker_and_deterministic_ids():
    """Cleanup ownership + rerun idempotency (codex review 2026-07-17):
    every written row bears the visual-graph marker so deletion can never
    touch foreign graph rows, and ids are deterministic so re-inserts are
    upserts — duplicates impossible even when a cleanup fails."""
    import asyncio

    from rag.visual_graph import VISUAL_GRAPH_MARKER, VISUAL_GRAPH_MARKER_FIELD, _build_rows, _row_id

    class _Embd:
        def encode(self, texts):
            return [[0.1, 0.2] for _ in texts], 0

    fig = _pt("p1", "docA", 3, docnm_kwd="atlas.pdf", doc_type_kwd="figure")
    fig2 = _pt("p2", "docA", 4, docnm_kwd="atlas.pdf", doc_type_kwd="figure")
    by_id = {"p1": fig, "p2": fig2}
    names = {"p1": figure_node_name("docA", 3, "p1"), "p2": figure_node_name("docA", 4, "p2")}
    rows = asyncio.run(
        _build_rows("kb1", _Embd(), by_id, names, [("p1", "p2", 1)], [("p1", "p2", 2)], radius=1, knn_k=6)
    )
    assert len(rows) == 4  # 2 nodes + 1 adjacent + 1 visually_similar
    assert all(r[VISUAL_GRAPH_MARKER_FIELD] == VISUAL_GRAPH_MARKER for r in rows)
    assert all("q_2_vec" in r for r in rows)
    # deterministic: same identity -> same id on a rebuild
    rows2 = asyncio.run(
        _build_rows("kb1", _Embd(), by_id, names, [("p1", "p2", 1)], [("p1", "p2", 2)], radius=1, knn_k=6)
    )
    assert [r["id"] for r in rows] == [r["id"] for r in rows2]
    assert _row_id("kb1", "x") != _row_id("kb2", "x")


def test_visual_clusters_are_similarity_only_and_drop_singletons():
    """Slice 5: clusters form over MUTUAL visually_similar edges only —
    adjacency would cluster by document while the point is the cross-doc
    visual theme; singleton communities carry no information."""
    from rag.visual_graph import visual_clusters

    figure_ids = ["a", "b", "c", "d", "lonely"]
    similar = [("a", "b", 1), ("b", "c", 2), ("a", "c", 1)]  # d/lonely unconnected
    clusters = visual_clusters(figure_ids, similar, knn_k=6, max_cluster_size=12)
    assert clusters, "connected triangle must form a community"
    all_members = {pid for level in clusters.values() for m in level.values() for pid in m}
    assert "lonely" not in all_members and "d" not in all_members
    assert {"a", "b", "c"} <= all_members
    # no edges -> no clusters, never an error
    assert visual_clusters(["x", "y"], [], knn_k=6, max_cluster_size=12) == {}


def test_6a_rows_lazy_text_nodes_and_both_edge_kinds():
    """Slice 6a pins: only edge-earning text chunks become nodes; structural
    figure↔text edges and textually_similar edges are emitted with the
    ownership marker and deterministic ids; text-node descriptions use the
    chunk's own (text-born, reliable) content."""
    import asyncio

    from rag.visual_graph import (
        ADJACENT_REL,
        TEXT_CHUNK_ENTITY_TYPE,
        TEXT_SIMILAR_REL,
        VISUAL_GRAPH_MARKER_FIELD,
        _build_rows,
        text_chunk_node_name,
    )

    captured_texts: list[str] = []

    class _Embd:
        def encode(self, texts):
            captured_texts.extend(texts)
            return [[0.5, 0.5] for _ in texts], 0

    fig = _pt("p1", "docA", 3, docnm_kwd="atlas.pdf", doc_type_kwd="figure")
    by_id = {"p1": fig}
    names = {"p1": figure_node_name("docA", 3, "p1")}
    text_nodes = {
        "c1": {"id": "c1", "doc_id": "docA", "page_num_int": [3], "docnm_kwd": "atlas.pdf", "content_with_weight": "PC6 relieves insomnia."},
        "c2": {"id": "c2", "doc_id": "docB", "page_num_int": [7], "docnm_kwd": "other.pdf", "content_with_weight": "Neiguan point details."},
    }
    rows = asyncio.run(
        _build_rows(
            "kb1", _Embd(), by_id, names, [], [],
            radius=1, knn_k=6,
            text_nodes=text_nodes,
            text_edges=[("c1", "c2", 2)],
            structural_pairs=[("p1", "c1")],
            text_k=4,
        )
    )
    by_kind = {}
    for r in rows:
        key = r.get("entity_type_kwd") or (r.get("important_kwd") or ["?"])[0]
        by_kind.setdefault(key, []).append(r)
    assert len(by_kind[TEXT_CHUNK_ENTITY_TYPE]) == 2
    assert all(r[VISUAL_GRAPH_MARKER_FIELD] == "vg1" for r in rows)
    text_row = next(r for r in by_kind[TEXT_CHUNK_ENTITY_TYPE] if "c1" in r["entity_kwd"])
    assert "PC6 relieves insomnia." in text_row["content_ltks"] or "pc6" in text_row["content_ltks"]
    adj_rows = by_kind.get(ADJACENT_REL, [])
    assert len(adj_rows) == 1 and adj_rows[0]["to_entity_kwd"] == text_chunk_node_name("docA", 3, "c1")
    sim_rows = by_kind.get(TEXT_SIMILAR_REL, [])
    assert len(sim_rows) == 1 and sim_rows[0]["weight_int"] == 3  # text_k+1-worst = 4+1-2
    # Codex finding #1 pin: the structural cross-modal edge embeds the CHUNK
    # CONTENT (not a placeholder) — KGSearch retrieves relations by dense
    # similarity on this text, so the rail must be findable in chunk terms.
    structural_texts = [x for x in captured_texts if x.startswith(ADJACENT_REL + ":")]
    assert len(structural_texts) == 1 and "PC6 relieves insomnia." in structural_texts[0]
    sim_texts = [x for x in captured_texts if x.startswith(TEXT_SIMILAR_REL + ":")]
    assert len(sim_texts) == 1 and "PC6 relieves insomnia." in sim_texts[0] and "Neiguan point details." in sim_texts[0]


def test_6a_text_knn_failure_raises_before_any_result():
    """Contract #51(7) fail-closed: a failing text-kNN batch aborts the
    extension with RuntimeError instead of returning a partial edge set."""
    import asyncio

    import pytest

    from rag.visual_graph import _evidence_text_extension

    class _Pt:
        def __init__(self, cid):
            self.payload = {"id": cid, "doc_id": "d", "page_num_int": [1], "content_with_weight": "x"}
            self.id = f"q-{cid}"

    class _Client:
        def scroll(self, **kw):
            return [_Pt("c1"), _Pt("c2")], None

        def query_batch_points(self, **kw):
            raise TimeoutError("store fell over")

    with pytest.raises(RuntimeError, match="aborting before write"):
        asyncio.run(
            _evidence_text_extension(
                client=_Client(), text_index="idx", kb_id="kb1",
                figures_by_id={}, text_k=4, scope="dataset", progress=lambda *a, **k: None,
            )
        )


def test_evidence_universe_excludes_raptor_and_unavailable_rows():
    """The 6a/6b universe is REAL source chunks only. Derived rows — RAPTOR
    summaries and knowledge-compilation artifacts — carry no
    knowledge_graph_kwd, so without explicit guards they'd enter the evidence
    graph (and spend 6b vision budget) whenever their task ran before the
    visual graph — a task-order-dependent result."""
    import asyncio

    from rag.visual_graph import _evidence_text_extension

    captured = {}

    class _Client:
        def scroll(self, **kw):
            captured["filter"] = kw["scroll_filter"]
            return [], None

    asyncio.run(
        _evidence_text_extension(
            client=_Client(), text_index="idx", kb_id="kb1",
            figures_by_id={}, text_k=0, scope="dataset", progress=lambda *a, **k: None,
        )
    )

    must_empty = {c.is_empty.key for c in captured["filter"].must if getattr(c, "is_empty", None) is not None}
    assert must_empty == {"knowledge_graph_kwd", "compile_kwd"}
    must_not = {c.key: c for c in captured["filter"].must_not or []}
    assert set(must_not) == {"raptor_kwd", "available_int"}
    assert set(must_not["raptor_kwd"].match.any) == {"raptor", "raptor_tree"}
    # `< 1`, not `== 0`: available_int is compared that way everywhere else, so
    # a row written as 0.0 or -1 is excluded too. Still an exclusion — a row
    # MISSING the field is never matched, so the universe cannot silently shrink.
    assert must_not["available_int"].range.lt == 1
    assert must_not["available_int"].match is None
    # RC-42: rows without the dense vector (chunks without evidence text) are
    # outside the universe; querying one by id on `dense` 404s its whole batch.
    from rag.utils.sparse_vector import DENSE_VECTOR_NAME

    assert [c.has_vector for c in captured["filter"].must if getattr(c, "has_vector", None)] == [DENSE_VECTOR_NAME]


class _VectorAwareClient:
    """Fake text store that behaves like Qdrant on the RC-42 path: scroll and
    query honor ``has_vector`` against each point's vector names, and a query
    BY ID for a point without the ``dense`` vector fails its whole batch."""

    def __init__(self, points, neighbors):
        # points: {cid: (vector_names, doc_id)}; neighbors: {cid: [cid, ...]} in rank order
        self.points = points
        self.neighbors = neighbors
        self.filters = []
        self.query_filters = []

    @staticmethod
    def _required_vectors(flt):
        return {c.has_vector for c in (getattr(flt, "must", None) or []) if getattr(c, "has_vector", None)}

    def _visible(self, cid, flt):
        return self._required_vectors(flt) <= self.points[cid][0]

    def _pt(self, cid):
        class _P:
            pass

        p = _P()
        p.id = f"q-{cid}"
        p.payload = {"id": cid, "doc_id": self.points[cid][1], "page_num_int": [1], "content_with_weight": "" if "dense" not in self.points[cid][0] else f"text {cid}"}
        return p

    def scroll(self, **kw):
        self.filters.append(kw["scroll_filter"])
        return [self._pt(cid) for cid in sorted(self.points) if self._visible(cid, kw["scroll_filter"])], None

    def query_batch_points(self, **kw):
        out = []
        for req in kw["requests"]:
            self.query_filters.append(req.filter)
            cid = str(req.query)[2:]
            if req.using not in self.points[cid][0]:
                raise RuntimeError(f'Not found: Vector with name "{req.using}" for point {req.query}')

            class _R:
                pass

            r = _R()
            r.points = [self._pt(n) for n in self.neighbors.get(cid, []) if self._visible(n, req.filter)][: req.limit]
            out.append(r)
        return out


def _run_extension(client, figures_by_id=None, scope="dataset", text_k=2):
    import asyncio

    from rag.visual_graph import _evidence_text_extension

    return asyncio.run(
        _evidence_text_extension(
            client=client, text_index="idx", kb_id="kb1",
            figures_by_id=figures_by_id or {}, text_k=text_k, scope=scope, progress=lambda *a, **k: None,
        )
    )


def test_6a_one_vectorless_chunk_builds_and_earns_no_edge():
    """RC-42 shape: one chunk without the dense vector among real chunks. The
    build succeeds (no 404 batch failure), the vectorless chunk is outside the
    universe, and it earns neither a text edge nor a structural edge."""
    from rag.utils.vision_rag import VISION_SOURCE_CHUNK_IDS_FIELD

    dense = {"dense", "sparse"}
    client = _VectorAwareClient(
        points={"a": (dense, "d"), "b": (dense, "d"), "img": (set(), "d")},
        neighbors={"a": ["img", "b"], "b": ["img", "a"]},
    )
    fig = {"id": "p1", VISION_SOURCE_CHUNK_IDS_FIELD: ["img", "a"]}
    nodes, edges, structural, universe = _run_extension(client, figures_by_id={"p1": fig}, scope="file")

    assert set(universe) == {"a", "b"}
    assert [(x, y) for x, y, _r in edges] == [("a", "b")]
    assert structural == [("p1", "a")]
    assert "img" not in nodes
    # The scroll filter and every per-point kNN filter (file scope adds doc_id)
    # require the dense vector.
    assert client.filters and all(client._required_vectors(f) == {"dense"} for f in client.filters)
    assert len(client.query_filters) == 2
    for f in client.query_filters:
        assert client._required_vectors(f) == {"dense"}
        assert any(getattr(c, "key", None) == "doc_id" and c.match.value == "d" for c in f.must)


def test_6a_all_chunks_vectorless_returns_empty_without_raising():
    client = _VectorAwareClient(points={"x": (set(), "d"), "y": (set(), "d")}, neighbors={"x": ["y"], "y": ["x"]})
    assert _run_extension(client) == ({}, [], [], {})


def test_6a_no_vectorless_chunk_keeps_the_mutual_knn_edges():
    dense = {"dense"}
    client = _VectorAwareClient(
        points={"a": (dense, "d"), "b": (dense, "d"), "c": (dense, "d")},
        neighbors={"a": ["b", "c"], "b": ["a", "c"], "c": ["a", "b"]},
    )
    nodes, edges, structural, universe = _run_extension(client)
    assert set(universe) == {"a", "b", "c"}
    assert sorted((x, y) for x, y, _r in edges) == [("a", "b"), ("a", "c"), ("b", "c")]
    assert set(nodes) == {"a", "b", "c"} and structural == []


def test_graph_scope_and_scoped_knn_filter():
    """File scope constrains similarity NOMINATION to the point's own doc;
    dataset scope (default, incl. junk values) leaves the base filter alone."""
    from qdrant_client import models as qmodels

    from rag.visual_graph import _scoped_knn_filter, graph_scope

    assert graph_scope(None) == "dataset"
    assert graph_scope({"visual_graph_scope": "FILE "}) == "file"
    assert graph_scope({"visual_graph_scope": "banana"}) == "dataset"

    base = qmodels.Filter(must=[qmodels.FieldCondition(key="kb_id", match=qmodels.MatchValue(value="kb1"))])
    assert _scoped_knn_filter(base, "docA", "dataset", qmodels) is base
    assert _scoped_knn_filter(None, "docA", "dataset", qmodels) is None
    scoped = _scoped_knn_filter(base, "docA", "file", qmodels)
    keys = [c.key for c in scoped.must]
    assert keys == ["kb_id", "doc_id"] and scoped.must[1].match.value == "docA"
    solo = _scoped_knn_filter(None, "docA", "file", qmodels)
    assert [c.key for c in solo.must] == ["doc_id"]


def test_6b_budget_selection_is_degree_ranked_and_deterministic():
    """Slice 6b pins: budget selection is graph-native (6a evidence-graph
    degree, most load-bearing first), deterministic (chunk-id tie-break),
    and honors 0 = off with no hidden cap anywhere."""
    from rag.visual_graph import budget_ranked_chunk_ids

    all_points = {cid: {"id": cid} for cid in ["c1", "c2", "c3", "c4", "c5"]}
    text_edges = [("c2", "c3", 1), ("c2", "c4", 2)]      # c2 deg 2; c3/c4 deg 1
    structural = [("p1", "c4"), ("p2", "c4"), ("p1", "c1")]  # c4 deg 3; c1 deg 1

    ranked = budget_ranked_chunk_ids(all_points, text_edges, structural, budget=10)
    assert ranked == ["c4", "c2", "c1", "c3", "c5"]  # degree desc, id tie-break
    assert budget_ranked_chunk_ids(all_points, text_edges, structural, budget=2) == ["c4", "c2"]
    assert budget_ranked_chunk_ids(all_points, text_edges, structural, budget=0) == []
    assert budget_ranked_chunk_ids({}, text_edges, structural, budget=5) == []


def test_6b_cross_modal_edges_are_mutual_rank_only_and_fail_closed():
    """Slice 6b pins: chunk→figure candidates come from the vision-dense kNN,
    figure→chunk ranks are derived by RANK-OF-RANK inversion (scores never
    compared across queries), an edge exists only on MUTUAL membership, and
    a kNN failure raises before any result (fail-closed).

    Encode failures are handled separately and are pinned in
    test_visual_graph_align.py: they are per-input and bounded, so a chunk that
    cannot be encoded is dropped and NAMED rather than discarding the run. The
    kNN half below is unchanged — a store that falls over still aborts."""
    import asyncio

    import pytest

    from rag.visual_graph import _cross_modal_text_vision_edges

    class _Vision:
        def encode_visual_query(self, text):
            return [[0.1, 0.2]], 1

    class _Hit:
        def __init__(self, qid):
            self.id = qid

    class _Res:
        def __init__(self, qids):
            self.points = [_Hit(q) for q in qids]

    class _Client:
        def __init__(self, per_chunk):
            self.per_chunk = per_chunk
            self.calls = 0

        def query_batch_points(self, collection_name, requests, timeout=None):
            batch = self.per_chunk[self.calls : self.calls + len(requests)]
            self.calls += len(requests)
            return [_Res(qids) for qids in batch]

    all_points = {
        "c1": {"id": "c1", "content_with_weight": "chunk one"},
        "c2": {"id": "c2", "content_with_weight": "chunk two"},
    }
    # qdrant ids map to figure payload ids p1/p2; c1 ranks [p1, p2], c2 ranks [p2].
    q2p = {"q1": "p1", "q2": "p2"}
    client = _Client(per_chunk=[["q1", "q2"], ["q2"]])
    edges, skipped = asyncio.run(
        _cross_modal_text_vision_edges(
            client=client,
            used_collection="coll",
            all_text_points=all_points,
            text_edges=[],
            structural_pairs=[("p1", "c1")],  # c1 deg 1 -> ranked before c2
            figure_names_by_pid={"p1": "fig:p1", "p2": "fig:p2"},
            qdrant_to_payload=q2p,
            vision_model=_Vision(),
            budget=2,
            tv_k=2,
            knn_filter=None,
            progress=lambda *a, **k: None,
        )
    )
    # Inversion: p1's rankers = [c1@1]; p2's = [c1@2, c2@1] -> ordered [c2, c1].
    # Mutual pairs: (c1,p1,worst 1), (c1,p2,worst max(2,2)=2), (c2,p2,worst 1).
    assert edges == [("c1", "p1", 1), ("c1", "p2", 2), ("c2", "p2", 1)]
    assert skipped == {}, "a clean run must report nothing dropped"

    class _BrokenClient:
        def query_batch_points(self, **kw):
            raise TimeoutError("store fell over")

    with pytest.raises(TimeoutError):
        asyncio.run(
            _cross_modal_text_vision_edges(
                client=_BrokenClient(),
                used_collection="coll",
                all_text_points=all_points,
                text_edges=[],
                structural_pairs=[],
                figure_names_by_pid={"p1": "fig:p1"},
                qdrant_to_payload=q2p,
                vision_model=_Vision(),
                budget=1,
                tv_k=2,
                knn_filter=None,
                progress=lambda *a, **k: None,
            )
        )


def test_6b_rows_cross_modal_edges_marker_weight_and_both_endpoint_embed():
    """Slice 6b pins: cross_modal_similar edge rows carry the ownership
    marker + deterministic ids, weight is the mutual-rank tier
    (tv_k + 1 - worst), degree from cross-modal edges folds into rank_flt,
    and the embed text carries BOTH endpoints (chunk content AND figure
    description)."""
    import asyncio

    from rag.visual_graph import (
        CROSS_MODAL_SIMILAR_REL,
        VISUAL_GRAPH_MARKER,
        VISUAL_GRAPH_MARKER_FIELD,
        _build_rows,
    )

    captured_texts: list[str] = []

    class _Embd:
        def encode(self, texts):
            captured_texts.extend(texts)
            return [[0.5, 0.5] for _ in texts], 0

    fig = _pt("p1", "docA", 3, docnm_kwd="atlas.pdf", doc_type_kwd="figure")
    by_id = {"p1": fig}
    names = {"p1": figure_node_name("docA", 3, "p1")}
    text_nodes = {
        "c1": {"id": "c1", "doc_id": "docB", "page_num_int": [7], "docnm_kwd": "other.pdf", "content_with_weight": "Moxibustion protocol."},
    }
    rows = asyncio.run(
        _build_rows(
            "kb1", _Embd(), by_id, names, [], [],
            radius=1, knn_k=6,
            text_nodes=text_nodes,
            cross_edges=[("c1", "p1", 3)],
            tv_k=8,
        )
    )
    cm_rows = [r for r in rows if r.get("important_kwd") == [CROSS_MODAL_SIMILAR_REL]]
    assert len(cm_rows) == 1
    edge = cm_rows[0]
    assert edge[VISUAL_GRAPH_MARKER_FIELD] == VISUAL_GRAPH_MARKER
    assert edge["weight_int"] == 6  # tv_k + 1 - worst = 8 + 1 - 3
    assert edge["from_entity_kwd"].startswith("txt:docB:7:") and edge["to_entity_kwd"] == names["p1"]
    # cross-doc edge: both docs in source_id
    assert edge["source_id"] == ["docA", "docB"]
    embed = [t for t in captured_texts if t.startswith(CROSS_MODAL_SIMILAR_REL + ":")]
    assert len(embed) == 1 and "Moxibustion protocol." in embed[0] and "atlas.pdf" in embed[0]
    # degree fold: both endpoints have degree 1 -> rank_flt 1.0 on each node
    node_rows = [r for r in rows if r.get("knowledge_graph_kwd") == "entity"]
    assert all(r["rank_flt"] == 1.0 for r in node_rows)
    # deterministic rebuild
    rows2 = asyncio.run(
        _build_rows(
            "kb1", _Embd(), by_id, names, [], [],
            radius=1, knn_k=6, text_nodes=text_nodes, cross_edges=[("c1", "p1", 3)], tv_k=8,
        )
    )
    assert [r["id"] for r in rows] == [r["id"] for r in rows2]


def test_6b_partial_knn_response_raises_before_any_result():
    """Codex finding 2026-07-19: a short query_batch_points response must
    raise (zip would silently drop the unmatched chunks — a partially
    degraded edge set is exactly what fail-closed forbids)."""
    import asyncio

    import pytest

    from rag.visual_graph import _cross_modal_text_vision_edges

    class _Vision:
        def encode_visual_query(self, text):
            return [[0.1, 0.2]], 1

    class _ShortClient:
        def query_batch_points(self, collection_name, requests, timeout=None):
            return []  # fewer responses than requests

    with pytest.raises(RuntimeError, match="aborting before write"):
        asyncio.run(
            _cross_modal_text_vision_edges(
                client=_ShortClient(),
                used_collection="coll",
                all_text_points={"c1": {"id": "c1", "content_with_weight": "x"}},
                text_edges=[],
                structural_pairs=[],
                figure_names_by_pid={"p1": "fig:p1"},
                qdrant_to_payload={"q1": "p1"},
                vision_model=_Vision(),
                budget=1,
                tv_k=2,
                knn_filter=None,
                progress=lambda *a, **k: None,
            )
        )


def test_static_pin_task_handler_resolves_vision_model_for_6b_budget():
    """Codex finding 2026-07-19 (round 2): the task handler must resolve the
    vision retrieval model when EITHER alignment OR the 6b text-vision budget
    is enabled — resolving only for align_k>0 made every budget-on/
    alignment-off build fail before writes. Static pin: importing the handler
    pulls the full api surface, so assert on the source text."""
    from pathlib import Path

    src = Path(__file__).resolve().parents[3].joinpath(
        "rag", "svr", "task_executor_refactor", "task_handler.py"
    ).read_text(encoding="utf-8")
    assert "visual_graph_text_vision_budget" in src
    assert "align_k > 0 or tv_budget > 0" in src


def test_an_embedder_returning_too_few_vectors_aborts_the_build():
    """A short result would pair vectors with the wrong rows and leave the tail
    unembedded — silently unsearchable rows in a graph reported as complete.

    Note this pins the PER-BATCH length check, not the final reconciliation. The
    reconciliation (`embedded + reused != len(rows)`) is a structural backstop:
    every index goes to exactly one of the two paths by construction, so it
    cannot be reached today and is not independently pinned. It exists so a
    future refactor that adds a third path fails loudly instead of writing a
    partially embedded graph."""
    import asyncio

    from rag import visual_graph

    class _ShortEmbedder:
        model_config = {"llm_name": "test-embedder@Local"}

        def encode(self, batch):
            full = [[0.1, 0.2] for _ in batch]
            return (full if len(batch) == 1 else full[:-1]), 0  # canary ok, row batch short  # one vector short

    figures = {
        f"p{i}": {"id": f"p{i}", "doc_id": "d", "page_num_int": [i], "content_with_weight": f"fig {i}"}
        for i in range(3)
    }
    names = {pid: visual_graph.figure_node_name("d", 1, pid) for pid in figures}
    try:
        asyncio.run(visual_graph._build_rows("kb", _ShortEmbedder(), figures, names, [], [], radius=0, knn_k=0))
    except RuntimeError as exc:
        assert "aborting" in str(exc)
    else:
        raise AssertionError("a short embedder result was written as a complete graph")


def test_duplicate_row_ids_are_rejected_before_anything_is_written():
    """Two rows sharing an id both carry correct vectors, but the store derives
    one storage id from the row id, so one silently overwrites the other while
    the insert count reports both (codex review 2026-08-02)."""
    import asyncio

    from rag import visual_graph

    encoded = {"n": 0}

    class _Embedder:
        model_config = {"llm_name": "test-embedder@Local"}

        def encode(self, batch):
            encoded["n"] += len(batch)
            return [[0.1, 0.2] for _ in batch], 0

    figures = {
        "p1": {"id": "p1", "doc_id": "d", "page_num_int": [1], "content_with_weight": "one"},
        "p2": {"id": "p2", "doc_id": "d", "page_num_int": [2], "content_with_weight": "two"},
    }
    names = {pid: visual_graph.figure_node_name("d", i + 1, pid) for i, pid in enumerate(figures)}
    original = visual_graph._row_id
    visual_graph._row_id = lambda kb_id, identity: "collided"
    try:
        asyncio.run(visual_graph._build_rows("kb", _Embedder(), figures, names, [], [], radius=0, knn_k=1))
    except RuntimeError as exc:
        assert "share id" in str(exc)
        # ...and before any encoding: moving the check after the encode would
        # still abort, but only after paying for every vector.
        assert encoded["n"] == 0, f"{encoded['n']} rows were encoded before the collision was caught"
    else:
        raise AssertionError("colliding row ids were written; one silently overwrites the other")
    finally:
        visual_graph._row_id = original


def test_a_numpy_returning_embedder_is_handled():
    """Production embedders return `np.array`, not lists, and every stub in this
    file returns lists — so a guard written as `if not vectors` passes the whole
    suite while raising "truth value of an array is ambiguous" on every real
    build. Keep one pin that runs the build path with numpy returns.
    """
    import asyncio

    import numpy as np

    from rag import visual_graph

    class _NumpyEmbedder:
        model_config = {"llm_name": "bge-m3@Local"}

        def encode(self, batch):
            return np.array([[0.1, 0.2] for _ in batch], dtype=np.float32), 0

    figures = {
        f"p{i}": {"id": f"p{i}", "doc_id": "d", "page_num_int": [i], "content_with_weight": f"f{i}"}
        for i in range(4)
    }
    names = {pid: visual_graph.figure_node_name("d", i + 1, pid) for i, pid in enumerate(figures)}
    rows = asyncio.run(visual_graph._build_rows("kb", _NumpyEmbedder(), figures, names, [], [], radius=0, knn_k=0))
    assert len(rows) == 4 and all("q_2_vec" in r for r in rows), "a numpy-returning embedder did not embed every row"


def test_an_inconsistent_vector_width_aborts_the_build():
    """A correctly-COUNTED batch can still return the wrong width — the rows are
    then written under a `q_<other>_vec` key the store cannot match, so they exist
    and never retrieve (codex review 2026-08-02)."""
    import asyncio

    from rag import visual_graph

    class _WidthDrifts:
        model_config = {"llm_name": "test@Local"}

        def __init__(self):
            self.calls = 0

        def encode(self, batch):
            self.calls += 1
            width = 2 if self.calls == 1 else 3
            return [[0.1] * width for _ in batch], 0

    figures = {
        f"p{i}": {"id": f"p{i}", "doc_id": "d", "page_num_int": [i], "content_with_weight": f"f{i}"}
        for i in range(70)  # forces a second batch, where the width drifts
    }
    names = {pid: visual_graph.figure_node_name("d", i + 1, pid) for i, pid in enumerate(figures)}
    try:
        asyncio.run(visual_graph._build_rows("kb", _WidthDrifts(), figures, names, [], [], radius=0, knn_k=0))
    except RuntimeError as exc:
        assert "width" in str(exc)
    else:
        raise AssertionError("a drifting vector width was written as a valid graph")


def test_a_second_build_on_the_same_kb_is_refused():
    """Two builds can each pass an "is one running?" check, both finish
    delete-and-verify before either inserts, then interleave 64-row upserts
    issued with `wait=False`. Both report success while the KB holds rows from
    two builds — and because every row is individually valid, nothing downstream
    can tell (codex review 2026-08-02).

    Fail-CLOSED: the second build refuses rather than proceeding.
    """
    import asyncio

    from rag import visual_graph

    async def _both():
        async with visual_graph._kb_build_lock("kb-contended"):
            try:
                async with visual_graph._kb_build_lock("kb-contended"):
                    raise AssertionError("a second build acquired the lease for a KB already being built")
            except RuntimeError as exc:
                assert "refusing to run a second one" in str(exc)
        # ...and the lease is released afterwards, so the KB is not blocked.
        async with visual_graph._kb_build_lock("kb-contended"):
            pass

    asyncio.run(_both())


def test_a_different_kb_is_not_blocked():
    """The lease is per KB: one build must not stop every other dataset."""
    import asyncio

    from rag import visual_graph

    async def _two_kbs():
        async with visual_graph._kb_build_lock("kb-a"):
            async with visual_graph._kb_build_lock("kb-b"):
                pass

    asyncio.run(_two_kbs())


def test_losing_the_lease_stops_the_build_before_it_writes():
    """A lease can expire mid-build — a long GC pause, a Redis blip — and by then
    another build may own the KB. Ownership is therefore re-checked immediately
    before each destructive step, not just at the start."""
    import pytest

    from rag import visual_graph

    class _Lost:
        @staticmethod
        def owned():
            return False

    with pytest.raises(RuntimeError, match="lost the build lease"):
        visual_graph._assert_still_owned(_Lost(), "kb", "deleting the previous graph")


def test_a_lease_that_stopped_renewing_stops_being_trusted():
    """`owned()` on the raw lock only reports whether the TTL has lapsed YET, so
    a lease whose renewals are failing still reads as owned right up to expiry —
    long enough for a write to start and continue past another build acquiring
    the key.

    But a SINGLE transient Redis error must not permanently poison an otherwise
    healthy build: aborting after the delete destroys a graph for nothing. Trust
    is therefore time-based — the lease is untrustworthy only once enough time
    has passed that it could actually have lapsed (both codex review 2026-08-02).
    """
    import time

    from rag import visual_graph

    class _RawLock:
        class lock:
            @staticmethod
            def owned():
                return True  # TTL has not lapsed yet

    lease = visual_graph._BuildLease(_RawLock(), lease_seconds=100)
    assert lease.owned(), "a freshly renewed lease should be trusted"

    # One failed renewal, then a successful one: still trusted.
    lease.renewed()
    assert lease.owned(), "a single transient renewal failure permanently poisoned the lease"

    # Renewals stopped long enough ago that the lease could have lapsed.
    lease.last_renewed = time.monotonic() - 101
    assert not lease.owned(), "a lease that stopped renewing is still trusted"


def test_a_successful_renewal_refreshes_the_trust_window():
    """Pins the WIRING: the renewer must call `renewed()`, or the time-based
    trust window expires mid-build even while renewals are succeeding."""
    import ast
    import inspect
    import textwrap

    from rag import visual_graph

    source = textwrap.dedent(inspect.getsource(visual_graph._kb_build_lock))
    tree = ast.parse(source)
    extends = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and "extend" in ast.unparse(n)]
    assert extends, "the renewer never extends the lease"
    assert "lease.renewed()" in ast.unparse(tree), (
        "a successful renewal does not refresh the trust window, so the build aborts itself mid-write"
    )


def test_draining_waits_for_a_store_worker_that_cannot_be_cancelled():
    """EXECUTED, not inspected. `run_in_executor` cannot cancel a worker that has
    already started, so the lease must WAIT for it — a bounded wait silently gave
    up and released with the worker still writing, because
    `asyncio.wait(timeout=...)` returns its pending set rather than raising
    (codex review 2026-08-02).
    """
    import asyncio
    import time

    from rag import visual_graph

    finished = []

    def _slow_store_write():
        time.sleep(0.3)
        finished.append("written")

    class _RawLock:
        class lock:
            @staticmethod
            def owned():
                return True

    async def _cancel_mid_write():
        lease = visual_graph._BuildLease(_RawLock(), lease_seconds=100)
        writing = asyncio.ensure_future(lease.store_call(_slow_store_write))
        await asyncio.sleep(0.05)  # let the worker actually start
        writing.cancel()
        try:
            await writing
        except asyncio.CancelledError:
            pass
        assert not finished, "fixture is wrong: the worker finished before the drain"
        await lease.drain()
        assert finished == ["written"], (
            "the lease was released while a store worker was still writing — another build could acquire it mid-write"
        )

    asyncio.run(_cancel_mid_write())


def test_a_cancelled_build_does_not_hand_over_the_kb_mid_write():
    """`run_in_executor` cannot cancel a worker that has already started, so a
    cancelled build would release the lease while its own delete or upsert was
    still running — and a second build could acquire it mid-write (codex review
    2026-08-02, reproduced). The lease drains in-flight store calls first."""
    import ast
    import inspect
    import textwrap

    from rag import visual_graph

    lease_src = textwrap.dedent(inspect.getsource(visual_graph._kb_build_lock))
    tree = ast.parse(lease_src)
    finallys = [n for n in ast.walk(tree) if isinstance(n, ast.Try) and n.finalbody]
    assert finallys, "the lease has no finally block"
    # Assert on the CALL, not on text: an earlier version matched the substring
    # "drain" and was satisfied by the log message inside the except handler
    # (found by mutation, 2026-08-02).
    finalbody = [n for f in finallys for n in f.finalbody]
    calls = [n for n in ast.walk(ast.Module(body=finalbody, type_ignores=[])) if isinstance(n, ast.Call)]
    drains = [c for c in calls if getattr(c.func, "attr", "") == "drain"]
    releases = [c for c in calls if getattr(c.func, "attr", "") == "release"]
    assert drains, "the lease releases without waiting for in-flight store calls"
    assert releases, "the lease is never released"
    assert min(d.lineno for d in drains) < min(r.lineno for r in releases), (
        "the lease is released before its writes have settled"
    )

    # ...and the store calls must actually go through the lease.
    build = ast.parse(textwrap.dedent(inspect.getsource(visual_graph.run_visual_graph_for_kb)))
    routed = {
        ast.unparse(call.args[0])
        for call in ast.walk(build)
        if isinstance(call, ast.Call) and getattr(call.func, "attr", "") == "store_call" and call.args
    }
    for op in ("docStoreConn.delete", "docStoreConn.insert"):
        assert any(op in r for r in routed), (
            f"{op} does not run through the lease ({routed}), so it is not drained on cancellation"
        )


def test_the_destructive_steps_are_all_inside_the_lease():
    """A lease that does not span delete AND insert leaves exactly the window it
    exists to close."""
    import ast
    import inspect

    from rag import visual_graph

    tree = ast.parse(inspect.getsource(visual_graph.run_visual_graph_for_kb).lstrip())
    guarded = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.AsyncWith) and "_kb_build_lock" in ast.unparse(n.items[0].context_expr)
    ]
    assert guarded, "the build never takes the per-KB lease"
    body = ast.unparse(guarded[0])
    for step in ("docStoreConn.delete", "docStoreConn.insert", "_await_written_rows"):
        assert step in body, f"{step} happens outside the build lease"
    # ...and ownership is re-checked at each destructive step.
    assert body.count("_assert_still_owned") >= 3, "ownership is not re-checked before each destructive step"
    # ...and one of them must be INSIDE the insert loop: counting calls alone
    # passes if the per-batch check is hoisted out of it (codex review
    # 2026-08-02).
    loops = [
        n for n in ast.walk(guarded[0])
        if isinstance(n, ast.For) and "docStoreConn.insert" in ast.unparse(n)
    ]
    assert loops, "no insert loop found inside the lease"
    assert "_assert_still_owned" in ast.unparse(loops[0]), (
        "ownership is not re-checked inside the insert loop, so a lease lost midway "
        "lets the remaining batches interleave with another build"
    )


def test_an_uncountable_store_is_not_a_verified_store():
    """`wait=False` upserts are acknowledged, not applied. If the verification
    count cannot be taken at all, the write is UNVERIFIED — treating that as
    success releases the lease over rows that may surface later and mix with the
    next build's cleanup (codex review 2026-08-02). The build is idempotent, so
    failing here costs a re-run, not data."""
    import ast
    import inspect
    import textwrap

    from rag import visual_graph

    tree = ast.parse(textwrap.dedent(inspect.getsource(visual_graph.run_visual_graph_for_kb)))
    guards = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.If)
        and "stored is None" in ast.unparse(n.test)
        and any(isinstance(x, ast.Raise) for x in ast.walk(n))
    ]
    assert guards, "an uncountable write is treated as verified, so an unconfirmed graph reports as built"


# --- aftermath P1 (invariant 302): the collection probe raises on a read error -------------------------------------

class _ProbeReadError(Exception):
    pass


class _ProbeClient:
    """`collection_exists` answers from `answers` (True, False, or an exception to raise); `scroll` records kwargs."""

    def __init__(self, answers):
        self.answers = answers
        self.asked = []
        self.scrolls = []

    def collection_exists(self, name):
        self.asked.append(name)
        answer = self.answers[name]
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def scroll(self, **kwargs):
        self.scrolls.append(kwargs)
        return [], None


_CURRENT = "ragflow_t1_kb1_g4_vision"
_TENANT_WIDE = "ragflow_t1_vision"


def _probe(monkeypatch, answers):
    from types import SimpleNamespace

    from api.db.services.knowledgebase_service import KnowledgebaseService
    from common import settings
    from rag import visual_graph

    monkeypatch.setattr(settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(KnowledgebaseService, "get_vision_generation", classmethod(lambda cls, kb: 4))
    client = _ProbeClient(answers)
    return client, lambda: visual_graph._load_vision_points(SimpleNamespace(client=client), "t1", "kb1", lambda *a: None)


def test_aftermath_a_current_collection_read_error_raises_and_never_falls_back_to_legacy(monkeypatch):
    import pytest

    error = _ProbeReadError("qdrant unreachable")
    client, load = _probe(monkeypatch, {_CURRENT: error, _TENANT_WIDE: True})
    with pytest.raises(_ProbeReadError) as raised:
        load()
    assert raised.value is error
    assert client.asked == [_CURRENT] and client.scrolls == []


def test_aftermath_a_legacy_collection_read_error_raises_instead_of_no_collection_found(monkeypatch):
    import pytest

    error = _ProbeReadError("qdrant unreachable")
    client, load = _probe(monkeypatch, {_CURRENT: False, _TENANT_WIDE: error})
    with pytest.raises(_ProbeReadError) as raised:
        load()
    assert raised.value is error
    assert client.asked == [_CURRENT, _TENANT_WIDE] and client.scrolls == []


def test_aftermath_a_clean_absent_current_collection_still_falls_back_to_legacy_with_the_kb_filter(monkeypatch):
    client, load = _probe(monkeypatch, {_CURRENT: False, _TENANT_WIDE: True})
    _client, used, legacy, points = load()
    assert used == legacy == _TENANT_WIDE and points == []
    assert client.asked == [_CURRENT, _TENANT_WIDE]
    (scroll,) = client.scrolls
    assert scroll["collection_name"] == _TENANT_WIDE
    (condition,) = scroll["scroll_filter"].must
    assert condition.key == "kb_id" and condition.match.value == "kb1"


def test_aftermath_both_collections_cleanly_absent_keeps_the_no_collection_message(monkeypatch):
    import re

    import pytest

    client, load = _probe(monkeypatch, {_CURRENT: False, _TENANT_WIDE: False})
    message = "visual_graph: no vision collection found for KB kb1 — is Vision RAG enabled and ingested?"
    with pytest.raises(RuntimeError, match=f"^{re.escape(message)}$"):
        load()
    assert client.asked == [_CURRENT, _TENANT_WIDE] and client.scrolls == []


def test_aftermath_a_present_current_collection_is_used_without_asking_legacy(monkeypatch):
    client, load = _probe(monkeypatch, {_CURRENT: True, _TENANT_WIDE: _ProbeReadError("must not be asked")})
    _client, used, legacy, points = load()
    assert used == _CURRENT and legacy == _TENANT_WIDE and points == []
    assert client.asked == [_CURRENT]
    (scroll,) = client.scrolls
    assert scroll["collection_name"] == _CURRENT and "scroll_filter" not in scroll
