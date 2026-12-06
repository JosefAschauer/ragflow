"""Pins for the rail-scoped `depicted_in` refresh (phase 2).

`depicted_in` is the one visual-graph rail derived from the TEXT knowledge
graph, so every graphrag run invalidates it while the four pixel-native rails
stay valid. The refresh replaces exactly that rail. Its whole contract is what
it must NOT touch:

- grounding-provenance `depicted_in` rows survive byte-for-byte, even though
  they share the relation name AND the pair-derived row id;
- the other rails and every node row survive byte-for-byte, except `rank_flt`,
  which is degree-derived and therefore MUST move with the swap — KGSearch
  ranks entities by `similarity * rank_flt`, so a stale value is a silent
  ranking defect;
- nothing is re-embedded, and nothing is declared refreshed until the store is
  observed holding exactly the replacement rows and exactly the preserved ones.
"""

import contextlib
import copy
import json
import uuid
from typing import ClassVar

import pytest

from rag.utils.vision_rag import VISION_SCOPE_FIELD, vision_index_name
from rag.visual_graph import (
    ADJACENT_REL,
    ALIGN_SOURCE_GROUNDING,
    CROSS_MODAL_SIMILAR_REL,
    DEPICTED_IN_REL,
    FIGURE_CLUSTER_ENTITY_TYPE,
    FIGURE_ENTITY_TYPE,
    IN_VISUAL_CLUSTER_REL,
    TEXT_CHUNK_ENTITY_TYPE,
    TEXT_SIMILAR_REL,
    VISUAL_GRAPH_MARKER,
    VISUAL_GRAPH_MARKER_FIELD,
    VISUALLY_SIMILAR_REL,
    _depicted_in_row,
    _edge_meta,
    _row_id,
    classify_depicted_in,
    degree_from_relations,
    figure_node_name,
    rank_flt_by_name,
    relation_row_kind,
)
from rag.visual_graph_align import ALIGN_SOURCE_SHARED_SPACE


def test_drop_diagnostics_cannot_collide_between_store_ids_and_entity_names():
    from rag.visual_graph import _alignment_drop_diagnostics

    diagnostics = _alignment_drop_diagnostics(
        {"0": "entity_kwd is absent"},
        {"0": "RuntimeError: encoder failed"},
    )

    assert diagnostics == {
        "store:0": "entity_kwd is absent",
        "entity:0": "RuntimeError: encoder failed",
    }


TENANT = "tenant0"
# The refresh takes the REAL per-KB Redis lease, so the id is scoped to this
# process: a run killed mid-test would otherwise leave the lease held and fail
# every following run for the length of its TTL.
KB = f"kb-refresh-{uuid.uuid4().hex}"

P1, P2, P3, P4 = "p1", "p2", "p3", "p4"
N1 = figure_node_name("d1", 1, P1)
N2 = figure_node_name("d1", 2, P2)
N3 = figure_node_name("d2", 5, P3)
N4 = figure_node_name("d2", 6, P4)  # a live figure the STORED graph does not hold
T1, T2 = "txt:d1:1:c1", "txt:d2:5:c2"
CLUSTER = "figcluster:kb0:0:c0"


def _vision_point(pid, doc, page):
    return {"id": pid, "doc_id": doc, "page_num_int": [page], VISION_SCOPE_FIELD: "region", "content_with_weight": f"crop {pid}"}


VISION_POINTS = [
    _vision_point(P1, "d1", 1),
    _vision_point(P2, "d1", 2),
    _vision_point(P3, "d2", 5),
    _vision_point(P4, "d2", 6),
]


def _entity_row(name, entity_type, rank):
    return {
        "id": _row_id(KB, name),
        "entity_kwd": name,
        "entity_type_kwd": entity_type,
        "knowledge_graph_kwd": "entity",
        VISUAL_GRAPH_MARKER_FIELD: VISUAL_GRAPH_MARKER,
        "rank_flt": rank,
        "kb_id": KB,
        "q_2_vec": [0.1, 0.2],
    }


def _relation_row(rel_type, from_name, to_name, detail=None, content=None):
    meta = _edge_meta(rel_type, {"weight": 1, **(detail or {})}, ["d1"])
    return {
        "id": _row_id(KB, f"{rel_type}:{from_name}->{to_name}"),
        "from_entity_kwd": from_name,
        "to_entity_kwd": to_name,
        "knowledge_graph_kwd": "relation",
        VISUAL_GRAPH_MARKER_FIELD: VISUAL_GRAPH_MARKER,
        "important_kwd": [rel_type],
        "content_with_weight": json.dumps(meta) if content is None else content,
        "weight_int": 1,
        "kb_id": KB,
        "q_2_vec": [0.3, 0.4],
    }


def _stored_graph():
    """The KB's graph before the refresh.

    `rank_flt` on N3 and T2 is already the correct post-swap value, so a refresh
    that rewrites every row instead of only the moved ones is visible.
    """
    return [
        _entity_row(N1, FIGURE_ENTITY_TYPE, 0.5),
        _entity_row(N2, FIGURE_ENTITY_TYPE, 0.5),
        _entity_row(N3, FIGURE_ENTITY_TYPE, 1.0),
        _entity_row(T1, TEXT_CHUNK_ENTITY_TYPE, 0.5),
        _entity_row(T2, TEXT_CHUNK_ENTITY_TYPE, 1 / 3),
        _entity_row(CLUSTER, FIGURE_CLUSTER_ENTITY_TYPE, 0.75),
        _relation_row(ADJACENT_REL, N1, N2),
        _relation_row(VISUALLY_SIMILAR_REL, N1, N3),
        _relation_row(TEXT_SIMILAR_REL, T1, T2),
        _relation_row(CROSS_MODAL_SIMILAR_REL, T1, N3),
        _relation_row(IN_VISUAL_CLUSTER_REL, N1, CLUSTER),
        _relation_row(DEPICTED_IN_REL, "ENTITY_A", N1, {"source": ALIGN_SOURCE_SHARED_SPACE, "mutual_rank": 1}),
        _relation_row(DEPICTED_IN_REL, "ENTITY_G", N2, {"source": ALIGN_SOURCE_GROUNDING, "mutual_rank": 1}),
        # Provenance unreadable: the metadata blob is corrupt but the relation
        # name still lives in `important_kwd`.
        _relation_row(DEPICTED_IN_REL, "ENTITY_X", N3, content="{not json"),
    ]


def _matches(payload, scroll_filter):
    """Honour the FieldConditions the caller actually sent."""
    for condition in getattr(scroll_filter, "must", None) or []:
        key = getattr(condition, "key", None)
        match = getattr(condition, "match", None)
        if key is None or match is None:
            continue
        value = payload.get(key)
        wanted = getattr(match, "any", None)
        if wanted is not None:
            if value not in wanted:
                return False
            continue
        if value != getattr(match, "value", None):
            return False
    return True


def _project(row, with_payload):
    """Return ONLY the requested payload fields, as the store does.

    Every fake in this file projects through here. A fake that hands back fields
    the caller never asked for makes the projection unpinned: dropping a field
    from `with_payload` then passes the whole suite while production reads
    `None`. That shape has produced two defects already — the reject-key collapse
    and the `UnboundLocalError` — so the guarantee is centralised rather than
    repeated per fake (codex review 2026-08-04, round 5).
    """
    if with_payload is False:
        # The real client returns `Record.payload = None`; every caller in this
        # module normalises that with `dict(payload or {})`, so an empty dict is
        # the faithful model. Latent today — every scroll here requests fields —
        # but returning the whole row would make a `with_payload=False` caller
        # silently pass (codex review 2026-08-04, round 6).
        return {}
    if isinstance(with_payload, list):
        # Top-level keys only. Qdrant include-paths apply recursively; no scroll
        # in this module uses a nested path, so that is deliberately unmodelled
        # rather than approximated.
        return {field: row[field] for field in with_payload if field in row}
    return dict(row)


def _entity_points(rows, with_payload):
    """Entity-scroll rows, projected, each carrying a store point id.

    Used by the inline alignment fakes so that scroll's projection is pinned too
    — it was the one projection in the module with no fidelity guarantee at all,
    and dropping `content_with_weight` from it passed the entire suite while
    making production match EVERY entity on its bare name.
    """
    return [_Point(_project(row, with_payload), point_id=row.get("id")) for row in rows]


class _Count:
    def __init__(self, count):
        self.count = count


class _Point:
    def __init__(self, payload, point_id=None):
        # The STORE's point id is distinct from the payload's `id` field, and a
        # row whose payload omits `id` still has one. Fixtures that always supply
        # a payload `id` hid a production defect once (codex review 2026-08-04).
        self.id = point_id if point_id is not None else payload.get("id")
        self.payload = payload


class _FakeClient:
    """In-memory stand-in for the Qdrant client, faithful where it matters:
    scrolls honour the filter AND the requested payload fields, so a refresh
    that forgets to ask for a field it later reads fails here."""

    def __init__(self, rows, page_size=3):
        self.rows = {row["id"]: row for row in rows}
        self.scrolls = []
        self._page_size = page_size

    def collection_exists(self, name):
        return name == vision_index_name(TENANT, KB, generation=0)

    def scroll(self, *, collection_name, limit, with_payload, with_vectors, scroll_filter=None, offset=None):
        self.scrolls.append(collection_name)
        if collection_name == vision_index_name(TENANT, KB, generation=0):
            # Routed through `_project` like every other scroll, and the store
            # point id is kept DISTINCT from the payload `id` — production treats
            # them as two namespaces (`_qdrant_id = point.id`, mapped back to the
            # payload id via `qdrant_to_payload`), so a fake that conflates them
            # cannot catch a caller that confuses the two.
            return [
                _Point(_project(point, with_payload), point_id=f"qd-{point['id']}")
                for point in VISION_POINTS
            ], None
        out = []
        for row in self.rows.values():
            if scroll_filter is not None and not _matches(row, scroll_filter):
                continue
            # NO `setdefault("id", …)` here. Re-injecting the projected-away `id`
            # cancelled the very fidelity this fake exists to provide, for the one
            # field that had already produced a production defect — the reject-key
            # collapse of round 4 (codex review 2026-08-04, round 5). The STORE
            # supplies a point id regardless of projection, so that is modelled
            # separately, exactly as production does.
            out.append(_Point(_project(row, with_payload), point_id=row["id"]))
        # PAGE, like the real store. A fake that returns everything in one batch
        # never exercises the caller's offset loop, so a refresh that dropped the
        # offset would read one page of a 348k-row graph and still pass (codex
        # review 2026-08-03). `_page_size` is deliberately smaller than the
        # caller's `limit` so paging happens even on this small fixture.
        out.sort(key=lambda point: point.id)
        page = self._page_size or limit
        start = 0 if offset is None else next((i for i, point in enumerate(out) if point.id == offset), len(out))
        window = out[start : start + page]
        next_offset = out[start + page].id if start + page < len(out) else None
        return window, next_offset

    def count(self, *, collection_name, count_filter, exact):
        return _Count(sum(1 for row in self.rows.values() if _matches(row, count_filter)))


class _FakeConn:
    def __init__(self, client):
        self.client = client
        self.inserted = []
        self.updates = []

    def delete(self, condition, index_name, kb_id):
        ids = condition["id"]
        removed = [row_id for row_id in ids if row_id in self.client.rows]
        for row_id in removed:
            del self.client.rows[row_id]
        return len(removed)

    def insert(self, documents, index_name, kb_id):
        for doc in documents:
            self.inserted.append(doc["id"])
            self.client.rows[doc["id"]] = dict(doc)  # upsert, exactly like the store
        return []

    def update(self, condition, new_value, index_name, kb_id):
        self.updates.append((tuple(condition["id"]), dict(new_value)))
        for row_id in condition["id"]:
            row = self.client.rows.get(row_id)
            if row is None:
                return False
            row.update(new_value)  # payload only — vectors are preserved
        return True


def _install(monkeypatch, rows, aligned, considered=7, on_align=None, align_skipped=None, align_unreadable=None):
    from common import settings
    from rag import visual_graph

    from api.db.services.knowledgebase_service import KnowledgebaseService

    client = _FakeClient(rows)
    conn = _FakeConn(client)
    # RC-267: the dataset is at generation 0, so its collection keeps the name the fake client serves.
    monkeypatch.setattr(KnowledgebaseService, "get_vision_generation", classmethod(lambda cls, kb_id: 0))
    monkeypatch.setattr(settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(settings, "docStoreConn", conn, raising=False)

    async def _aligned(**_kwargs):
        # Alignment is where the wall-clock goes, so it is also the window in
        # which another build can change the graph under us. `on_align` lets a
        # test mutate the store exactly there.
        if on_align is not None:
            on_align()
        return list(aligned), considered, dict(align_skipped or {}), dict(align_unreadable or {})

    monkeypatch.setattr(visual_graph, "_align_entities_to_figures", _aligned)
    return conn, client


class _Embedder:
    model_config: ClassVar[dict] = {"llm_name": "test-embedder@Local"}

    def __init__(self):
        self.encoded = []

    def encode(self, batch):
        self.encoded.extend(batch)
        return [[0.5, 0.6] for _ in batch], 0


async def _refresh(**overrides):
    from rag import visual_graph

    kwargs = {
        "tenant_id": TENANT,
        "kb_id": KB,
        "embedding_model": _Embedder(),
        "vision_model": object(),
        "parser_config": {"visual_graph_align_k": 4},
    }
    kwargs.update(overrides)
    return await visual_graph.refresh_depicted_in_for_kb(**kwargs)


ALIGNED = [("ENTITY_B", P1, 1), ("ENTITY_G", P2, 2), ("ENTITY_C", P4, 1)]


async def test_only_the_shared_space_rail_is_replaced_and_everything_else_survives(monkeypatch):
    rows = _stored_graph()
    _conn, client = _install(monkeypatch, rows, ALIGNED)
    replaced_id = _row_id(KB, f"{DEPICTED_IN_REL}:ENTITY_A->{N1}")
    untouched_before = {row["id"]: copy.deepcopy(row) for row in rows if row["id"] != replaced_id}

    result = await _refresh()

    assert result["replaced_edges"] == 1 and result["depicted_in_edges"] == 1
    assert replaced_id not in client.rows, "the stale shared-space edge survived the refresh"
    new_id = _row_id(KB, f"{DEPICTED_IN_REL}:ENTITY_B->{N1}")
    assert new_id in client.rows, "the replacement shared-space edge was never written"

    # Every pre-existing row is byte-identical apart from the rank_flt values the
    # swap is REQUIRED to move.
    moved = {_row_id(KB, N1): 1.0, _row_id(KB, N2): 2 / 3, _row_id(KB, T1): 2 / 3}
    for row_id, before in untouched_before.items():
        after = client.rows[row_id]
        if row_id in moved:
            assert after["rank_flt"] == moved[row_id], f"{row_id} rank_flt is stale after the swap"
            before = {**before, "rank_flt": moved[row_id]}
        assert after == before, f"the refresh modified a row it does not own: {row_id}"


async def test_a_grounding_edge_is_preserved_and_its_pair_is_never_overwritten(monkeypatch):
    """Row ids are derived from the PAIR alone, so a replacement row for a pair a
    grounding row already owns would overwrite it rather than sit beside it —
    silently downgrading a VLM-cited anchor to a shared-space guess."""
    rows = _stored_graph()
    conn, client = _install(monkeypatch, rows, ALIGNED)
    grounding_id = _row_id(KB, f"{DEPICTED_IN_REL}:ENTITY_G->{N2}")
    grounding_before = copy.deepcopy(client.rows[grounding_id])
    # The hazard is real, not hypothetical: ALIGNED re-derives the same
    # (ENTITY_G, N2) pair, and a replacement row built from it would carry the
    # grounding row's own id — so the exclusion is what stops an overwrite, not
    # luck about which ids happen to differ.
    assert ("ENTITY_G", P2, 2) in ALIGNED
    would_be, _text = _depicted_in_row(KB, "ENTITY_G", N2, _vision_point(P2, "d1", 2), 2, ALIGN_SOURCE_SHARED_SPACE, 4)
    assert would_be["id"] == grounding_id, "fixture no longer reproduces the pair-id collision"

    result = await _refresh()

    assert grounding_id not in conn.inserted, "the refresh rewrote a grounding-provenance edge"
    assert client.rows[grounding_id] == grounding_before
    assert result["preserved_edges"] == 2


async def test_an_unreadable_provenance_is_preserved_and_counted(monkeypatch):
    """Deleting a row whose provenance could not be read is the one mistake this
    operation must never make, so it is preserved — and NAMED, because its pair
    is frozen until a full build rewrites it."""
    rows = _stored_graph()
    _conn, client = _install(monkeypatch, rows, ALIGNED)
    corrupt_id = _row_id(KB, f"{DEPICTED_IN_REL}:ENTITY_X->{N3}")
    before = copy.deepcopy(client.rows[corrupt_id])

    result = await _refresh()

    assert client.rows[corrupt_id] == before, "a depicted_in row with unreadable provenance was destroyed"
    assert result["unreadable_provenance_edges"] == 1, "an unreadable row was preserved SILENTLY"


async def test_only_moved_rank_flt_values_are_rewritten_and_nothing_is_re_embedded(monkeypatch):
    rows = _stored_graph()
    conn, client = _install(monkeypatch, rows, ALIGNED)
    embedder = _Embedder()

    result = await _refresh(embedding_model=embedder)

    # Only CANDIDATE rows are embedded — one per aligned edge — and never a row
    # the store already holds. Re-embedding an unchanged graph is the cost this
    # whole operation exists to avoid; embedding the handful of candidates the
    # in-lock pass then yields is the accepted price of letting that pass be the
    # only thing that decides a write.
    assert len(embedder.encoded) == len(ALIGNED), f"the refresh embedded {len(embedder.encoded)} rows, not one per aligned edge"
    assert all(text.startswith(f"{DEPICTED_IN_REL}:") for text in embedder.encoded), (
        f"the refresh re-embedded rows outside the rail it replaces: {embedder.encoded}"
    )
    assert len(embedder.encoded) < len(rows), "the refresh embedded as much as a full rebuild would"
    assert conn.inserted == [_row_id(KB, f"{DEPICTED_IN_REL}:ENTITY_B->{N1}")]
    assert client.rows[_row_id(KB, N3)]["q_2_vec"] == [0.1, 0.2]

    # N3 and T2 already held their post-swap value; rewriting them would mean the
    # refresh cannot tell a moved degree from a stable one.
    assert result["reranked_entities"] == 3
    rewritten = {row_id for ids, _value in conn.updates for row_id in ids}
    assert rewritten == {_row_id(KB, N1), _row_id(KB, N2), _row_id(KB, T1)}
    assert all(set(value) == {"rank_flt"} for _ids, value in conn.updates), "the rank rewrite touched other fields"
    # Cluster rank_flt is normalized member count; no edge change can move it.
    assert client.rows[_row_id(KB, CLUSTER)]["rank_flt"] == 0.75


async def test_alignment_edges_to_figures_the_graph_does_not_hold_are_dropped_and_counted(monkeypatch):
    """A rail refresh may not INVENT nodes: an edge to a figure with no entity row
    would dangle. Materializing new figures is the full build's job."""
    rows = _stored_graph()
    _conn, client = _install(monkeypatch, rows, ALIGNED)

    result = await _refresh()

    assert result["edges_off_graph"] == 1
    assert _row_id(KB, f"{DEPICTED_IN_REL}:ENTITY_C->{N4}") not in client.rows


async def test_the_refresh_refuses_when_there_is_no_rail_to_refresh(monkeypatch):
    _install(monkeypatch, _stored_graph(), ALIGNED)
    with pytest.raises(RuntimeError, match="alignment is off"):
        await _refresh(parser_config={"visual_graph_align_k": 0})


async def test_the_refresh_refuses_without_the_vision_model(monkeypatch):
    _install(monkeypatch, _stored_graph(), ALIGNED)
    with pytest.raises(RuntimeError, match="vision retrieval model"):
        await _refresh(vision_model=None)


async def test_the_refresh_refuses_on_a_kb_that_was_never_built(monkeypatch):
    """Without node rows every replacement edge would dangle, so a refresh is not
    a substitute for the first build."""
    relations_only = [row for row in _stored_graph() if row["knowledge_graph_kwd"] == "relation"]
    _install(monkeypatch, relations_only, ALIGNED)
    with pytest.raises(RuntimeError, match="run a full build"):
        await _refresh()


def _no_polling(monkeypatch):
    """Skip the write verification's back-off waits; the logic under test is its
    verdict, not the wait.

    Only the SHORT sleeps are shortcut. The build lease's renewer sleeps on the
    same clock, and returning instantly there turns it into a busy loop that
    starves the event loop the refresh is running on.
    """
    import asyncio

    from rag.visual_graph import VISUAL_GRAPH_BUILD_LEASE_SECONDS

    real_sleep = asyncio.sleep

    async def _instant(seconds, *args, **kwargs):
        if seconds >= VISUAL_GRAPH_BUILD_LEASE_SECONDS / 3:
            return await real_sleep(seconds, *args, **kwargs)
        return None

    monkeypatch.setattr(asyncio, "sleep", _instant)


async def test_a_store_that_lost_rows_is_not_a_refreshed_rail(monkeypatch):
    """`wait=False` upserts are acknowledged, not applied. A count that never
    reaches the expected total means the swap is unverified, and an unverified
    swap must not report success."""
    rows = _stored_graph()
    conn, _client = _install(monkeypatch, rows, ALIGNED)
    original_insert = conn.insert
    conn.insert = lambda documents, index_name, kb_id: original_insert([], index_name, kb_id)
    _no_polling(monkeypatch)

    with pytest.raises(RuntimeError, match="aborting rather than reporting a partial rail"):
        await _refresh()


async def test_a_rail_that_did_not_come_out_as_written_fails_closed(monkeypatch):
    """The row COUNT can be right while the rail is wrong. Here the replacement
    rows land under different ids — one in, one out, total unchanged — so only a
    check that reads the rail back catches it."""
    rows = _stored_graph()
    conn, _client = _install(monkeypatch, rows, ALIGNED)
    original_insert = conn.insert

    def _insert_under_a_different_id(documents, index_name, kb_id):
        return original_insert([{**doc, "id": "drifted-" + doc["id"]} for doc in documents], index_name, kb_id)

    conn.insert = _insert_under_a_different_id
    with pytest.raises(RuntimeError, match="shared-space depicted_in row"):
        await _refresh()


async def test_damaging_a_preserved_edge_fails_closed(monkeypatch):
    """Defense in depth behind the count: a refresh that deleted more than its own
    rail would normally trip the total check first, so this test compensates the
    count to isolate the identity check that must catch it either way."""
    rows = _stored_graph()
    conn, client = _install(monkeypatch, rows, ALIGNED)
    original_delete = conn.delete
    grounding_id = _row_id(KB, f"{DEPICTED_IN_REL}:ENTITY_G->{N2}")

    def _delete_a_preserved_row_too(condition, index_name, kb_id):
        removed = original_delete(condition, index_name, kb_id)
        del client.rows[grounding_id]
        filler = _relation_row(ADJACENT_REL, N2, N3)
        client.rows[filler["id"]] = filler
        return removed

    conn.delete = _delete_a_preserved_row_too
    with pytest.raises(RuntimeError, match="preserved depicted_in row"):
        await _refresh()


async def test_a_failed_rank_rewrite_aborts_instead_of_leaving_a_stale_ranking(monkeypatch):
    rows = _stored_graph()
    conn, _client = _install(monkeypatch, rows, ALIGNED)
    conn.update = lambda condition, new_value, index_name, kb_id: False

    with pytest.raises(RuntimeError, match="could not rewrite rank_flt"):
        await _refresh()


async def test_a_rank_rewrite_that_silently_did_nothing_is_caught(monkeypatch):
    """The store's update path answers True when a LIST id condition matches
    nothing, so a rewrite that wrote nowhere reports success. Only reading the
    ranks back catches it — and a graph half-ranked against the old edge set
    misranks in KGSearch with nothing downstream able to tell."""
    rows = _stored_graph()
    conn, _client = _install(monkeypatch, rows, ALIGNED)
    conn.update = lambda condition, new_value, index_name, kb_id: True  # accepted, not applied

    with pytest.raises(RuntimeError, match="aborting rather than leaving KGSearch ranking on stale degrees"):
        await _refresh()


async def test_a_pair_that_became_grounding_while_alignment_ran_is_not_deleted(monkeypatch):
    """The classification that decides a DELETE must be the one taken UNDER the
    lease. Alignment runs for minutes to hours; a build landing in that window
    can fold a harvested grounding anchor for a pair the pre-lock snapshot saw as
    shared-space — and because row ids come from the pair alone, it rewrites that
    row IN PLACE, at the same id.

    Deleting by the stale snapshot then destroys a grounding row and reinstates
    our shared-space replacement, and EVERY read-back afterwards agrees: the
    total, the degrees and the rail ids all still match. Only re-reading catches
    it (codex review 2026-08-03).
    """
    rows = _stored_graph()
    replaced_id = _row_id(KB, f"{DEPICTED_IN_REL}:ENTITY_A->{N1}")
    client_box = {}

    def _a_build_lands_mid_alignment():
        # Same pair, same id, provenance flipped in place.
        promoted = _relation_row(DEPICTED_IN_REL, "ENTITY_A", N1, {"source": ALIGN_SOURCE_GROUNDING, "mutual_rank": 1})
        assert promoted["id"] == replaced_id, "fixture no longer reproduces the in-place provenance flip"
        client_box["client"].rows[replaced_id] = promoted

    # The alignment result still contains that pair, so without the in-lock
    # re-read the refresh would delete the grounding row and re-insert its own.
    aligned = [("ENTITY_A", P1, 1), ("ENTITY_B", P1, 2)]
    conn, client = _install(monkeypatch, rows, aligned, on_align=_a_build_lands_mid_alignment)
    client_box["client"] = client

    result = await _refresh()

    survivor = client.rows[replaced_id]
    assert relation_row_kind(survivor) == (DEPICTED_IN_REL, ALIGN_SOURCE_GROUNDING), (
        "the refresh deleted a grounding edge that was created while it was aligning"
    )
    assert replaced_id not in conn.inserted, "the refresh overwrote a grounding edge at its pair-derived id"
    assert result["edges_yielded_under_lease"] == 1, "the yielded pair was not reported"
    assert result["replaced_edges"] == 0, "a row that is no longer shared-space was still counted as replaced"


async def test_an_empty_knowledge_graph_does_not_wipe_the_rail(monkeypatch):
    """`_align_entities_to_figures` returns an empty list both when the text KG
    has no entities yet and when alignment ran but no mutual pair survived. To
    the BUILD both mean "skip the rail"; to a refresh the first would mean
    "delete the rail because graphrag has not run" (codex review 2026-08-03)."""
    rows = _stored_graph()
    _conn, client = _install(monkeypatch, rows, [], considered=0)
    replaced_id = _row_id(KB, f"{DEPICTED_IN_REL}:ENTITY_A->{N1}")

    with pytest.raises(RuntimeError, match="run graphrag first"):
        await _refresh()
    assert replaced_id in client.rows, "the rail was deleted before the refusal"


async def test_an_alignment_that_found_no_mutual_pair_still_replaces_the_rail(monkeypatch):
    """The other side of the same coin: entities WERE considered and none matched,
    which is a real (if drastic) outcome and must not be confused with an
    unbuilt KG."""
    rows = _stored_graph()
    _conn, client = _install(monkeypatch, rows, [], considered=12)
    replaced_id = _row_id(KB, f"{DEPICTED_IN_REL}:ENTITY_A->{N1}")

    result = await _refresh()

    assert replaced_id not in client.rows
    assert result["depicted_in_edges"] == 0 and result["replaced_edges"] == 1
    assert result["aligned_entities"] == 12


def test_alignment_never_treats_this_modules_own_nodes_as_kg_entities():
    """Slice-6a `txt:` chunk nodes are entity rows written by THIS module. Aligning
    them produced bogus `depicted_in: txt:… → fig:…` edges that also inflated
    figure degree, and therefore rank_flt. Ownership is the marker, not a list of
    name prefixes (codex review 2026-08-03)."""
    import asyncio

    from rag import visual_graph

    scrolled = {}

    class _EntityClient:
        def scroll(self, **kwargs):
            scrolled["filter"] = kwargs.get("scroll_filter")
            rows = [
                {"id": "e1", "entity_kwd": "REAL CONCEPT", "content_with_weight": json.dumps({"description": "a concept"})},
                {"id": "e2", "entity_kwd": T1, "content_with_weight": json.dumps({"description": "prose"}),
                 VISUAL_GRAPH_MARKER_FIELD: VISUAL_GRAPH_MARKER},
            ]
            return _entity_points(rows, kwargs.get("with_payload")), None

    encoded = []

    class _VisionModel:
        def encode_visual_query(self, text):
            encoded.append(text)
            return [0.1, 0.2], 0

    class _QueryClient:
        def query_batch_points(self, **kwargs):
            return [type("R", (), {"points": []})() for _ in kwargs["requests"]]

    from common import settings

    original = getattr(settings, "docStoreConn", None)
    settings.docStoreConn = type("C", (), {"client": _EntityClient()})()
    try:
        edges, considered, _skipped, _unreadable = asyncio.run(
            visual_graph._align_entities_to_figures(
                client=_QueryClient(), used_collection="vis", tenant_id=TENANT, kb_id=KB,
                figure_names_by_pid={P1: N1}, qdrant_to_payload={}, vision_model=_VisionModel(),
                align_k=4, knn_filter=None, progress=lambda *_a: None, tolerate_dropped_entities=True,
            )
        )
    finally:
        settings.docStoreConn = original

    assert edges == [] and considered == 1, f"a visual-graph node entered the alignment set: {encoded}"
    assert not any(name.startswith("txt:") for name in encoded), f"a text-chunk node was encoded as a KG entity: {encoded}"
    # ...and the exclusion is pushed to the STORE, not left to a name prefix.
    keys = [getattr(condition, "key", None) or getattr(getattr(condition, "is_empty", None), "key", None)
            for condition in scrolled["filter"].must]
    assert VISUAL_GRAPH_MARKER_FIELD in keys, "the entity scroll does not exclude marker-owned rows"


def test_the_visual_graph_is_non_generative_so_the_extraction_contract_does_not_apply():
    """Phase 2 asks nothing of a chat model, and that is WHY invariant #54's
    recursive completion splitting is not wired here.

    `_extract_with_splitting` bounds a generative call: it exists because a
    completion can hit a token ceiling mid-thought, so the source content is
    split losslessly and merged. An embedding call has no such failure mode — it
    returns a fixed-shape vector or it raises — so there is nothing to split and
    nothing to admit against a context window.

    That reasoning holds only while this module stays encode-only. The moment a
    chat or VLM completion is added anywhere in it — a describe-the-figure pass,
    an LLM verifier for the ambiguous band, a caption rewriter — the argument
    above evaporates and that call MUST inherit the full invariant #54 contract:
    a completion ceiling sent before provider dispatch, request admission
    counting the complete system+history against both the per-KB prompt ceiling
    and `llm.max_length`, lossless recursive split-and-merge on a length stop /
    context rejection / oversized response / wall-clock timeout, and a loud
    failure rather than a partial graph. This test is what makes that
    unskippable: adding the call fails here, and the fix is to route it through
    `rag/graphrag/general/extractor.py::Extractor._extract_with_splitting` (or an
    equivalent that satisfies every clause), never to relax this assertion.
    """
    import ast
    import inspect

    from rag import visual_graph

    generative = {
        "chat", "async_chat", "chat_streamly", "async_chat_streamly",
        "describe", "describe_with_prompt", "completion", "acompletion",
    }
    tree = ast.parse(inspect.getsource(visual_graph))
    called = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert not (called & generative), (
        f"rag/visual_graph.py now makes a generative call ({sorted(called & generative)}). "
        "It must inherit the bounded-completion / context-admission / lossless-split / fail-closed "
        "contract of invariant #54 — see this test's docstring."
    )
    # ...and the model surface it DOES use is encoders only.
    assert {"encode", "encode_visual_query"} & called, "the encode path vanished; this pin no longer guards anything"


def test_entity_text_is_not_truncated_before_the_encoder():
    """The whole merged description goes to the encoder.

    This was capped at 512 CHARACTERS — about 128 tokens against this encoder's
    own `encode_text(max_length=32768)` default. GraphRAG merges an entity's
    description across every chunk it appears in, so the cap bit hardest on the
    richest entities and then matched them to figures on a PREFIX, silently
    changing which figures they aligned to. Slice 6a removed the same `[:512]`
    and `[:120]` cuts for the same reason (commit 9eec82e2b).
    """
    import ast
    import inspect
    import textwrap

    from rag import visual_graph

    tree = ast.parse(textwrap.dedent(inspect.getsource(visual_graph._align_entities_to_figures)))
    # Assert on the ASSIGNMENT that builds the encoder input, not on the
    # substring "512" (a comment explaining the removed cap would satisfy a text
    # match forever) and not on slices anywhere in the function (batching slices
    # like `entity_names[start:start + batch]` are not truncation).
    written = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and any(
            isinstance(target, ast.Subscript) and getattr(target.value, "id", "") == "entity_texts"
            for target in node.targets
        )
    ]
    assert written, "the encoder input is no longer built here; this pin no longer guards anything"
    # `description` is inspected too, not just the final assignment: restoring
    # `description = str(json.loads(...).get("description") or "")[:512]` one line
    # earlier reinstates exactly the truncation this guards, and a pin that only
    # walked the `entity_texts[...]` RHS would pass (codex review 2026-08-04).
    written += [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and any(getattr(target, "id", "") == "description" for target in node.targets)
    ]
    for node in written:
        cuts = [
            ast.unparse(sub)
            for sub in ast.walk(node.value)
            if isinstance(sub, ast.Subscript) and isinstance(sub.slice, ast.Slice)
        ]
        assert not cuts, f"entity text is truncated before encoding: {cuts}"


async def test_a_refresh_aborts_when_alignment_reports_an_unencodable_entity(monkeypatch):
    """Backstop at the call site, independent of the flag the helper was given:
    a refresh that reported success while omitting an entity would delete that
    entity's edges and never replace them."""
    rows = _stored_graph()
    _conn, client = _install(monkeypatch, rows, ALIGNED, align_skipped={"CONCEPT 9": "RuntimeError: CUDA OOM"})
    replaced_id = _row_id(KB, f"{DEPICTED_IN_REL}:ENTITY_A->{N1}")

    with pytest.raises(RuntimeError, match="could not be encoded"):
        await _refresh()
    assert replaced_id in client.rows, "the rail was modified before the refusal"


async def test_the_build_returns_its_result_with_alignment_off(monkeypatch):
    """EXECUTES `run_visual_graph_for_kb` end to end, which nothing else in the
    tree does — every other reference is an AST pin or hits an early raise.

    That gap let a real defect through a green 1448-test run: a result field was
    bound only inside `if align_k > 0`, so with alignment OFF — the default — the
    return dict raised `UnboundLocalError` after every row had been written and
    after progress(1.0) had reported the graph as built. The executor recorded a
    completed hours-long build as failed (codex review 2026-08-04).

    Alignment off is the configuration BOTH live KBs use, so this path is the
    common one, not the edge case.
    """
    from rag import visual_graph

    reported = []
    rows = [{"id": "r1", "kb_id": KB}]

    monkeypatch.setattr(
        visual_graph, "_load_vision_points",
        lambda conn, tenant_id, kb_id, progress: (_FakeClient([]), "vis", "vis-legacy", list(VISION_POINTS)),
    )
    monkeypatch.setattr(visual_graph, "adjacency_edges", lambda figures, radius: [])
    monkeypatch.setattr(visual_graph, "mutual_knn_edges", lambda ranks: [])

    async def _no_text_extension(**_kwargs):
        return {}, [], [], {}

    async def _rows(*_args, **_kwargs):
        return list(rows)

    monkeypatch.setattr(visual_graph, "_evidence_text_extension", _no_text_extension)
    monkeypatch.setattr(visual_graph, "_build_rows", _rows)

    async def _written(_index, _kb, expected):
        return expected

    monkeypatch.setattr(visual_graph, "_await_written_rows", _written)

    class _Lease:
        @staticmethod
        def owned():
            return True

        async def store_call(self, fn, *args):
            return fn(*args)

    @contextlib.asynccontextmanager
    async def _lock(_kb_id):
        yield _Lease()

    monkeypatch.setattr(visual_graph, "_kb_build_lock", _lock)

    class _Retriever:
        async def search(self, *_a, **_k):
            return type("R", (), {"ids": []})()

    from common import settings

    conn = _FakeConn(_FakeClient([]))
    conn.delete = lambda condition, index_name, kb_id: 0
    monkeypatch.setattr(settings, "docStoreConn", conn, raising=False)
    monkeypatch.setattr(settings, "retriever", _Retriever(), raising=False)

    result = await visual_graph.run_visual_graph_for_kb(
        tenant_id=TENANT,
        kb_id=KB,
        embedding_model=_Embedder(),
        parser_config={},  # alignment OFF — the default
        vision_model=None,
        callback=lambda fraction, message: reported.append((fraction, message)),
    )

    assert result["rows"] == 1
    # The fields that were unbound. Present and empty, not missing and not
    # raising — and asserted individually, because a mutation that deletes
    # either one from the return dict must fail here (codex review 2026-08-04).
    assert result["alignment_dropped_entities"] == []
    assert result["alignment_unreadable_entity_metadata"] == []
    assert reported[-1][0] == 1.0, "the build did not reach its completion callback"


def test_the_refresh_asks_alignment_to_fail_closed_and_the_build_does_not():
    """Pins the POLICY at both call sites. The parameter is required precisely so
    a future caller has to choose; a default would let one silently inherit the
    wrong cost model."""
    import ast
    import inspect
    import textwrap

    from rag import visual_graph

    def _policy(func):
        tree = ast.parse(textwrap.dedent(inspect.getsource(func)))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and "_align_entities_to_figures" in ast.unparse(node.func):
                for kw in node.keywords:
                    if kw.arg == "tolerate_dropped_entities":
                        return ast.unparse(kw.value)
        return None

    assert _policy(visual_graph.refresh_depicted_in_for_kb) == "False", (
        "the refresh tolerates unencodable entities — its drops are destructive and it is cheap to re-run"
    )
    assert _policy(visual_graph.run_visual_graph_for_kb) == "True", (
        "the build fails closed on one outsized entity, throwing away hours of completed work"
    )


async def test_a_build_drops_and_names_an_entity_it_cannot_encode():
    """The other side of the same policy: a build must not lose hours over one
    outsized entity, so it drops, NAMES and keeps going."""
    from rag import visual_graph

    class _EntityClient:
        def scroll(self, **kwargs):
            rows = [
                {"id": f"e{i}", "entity_kwd": f"CONCEPT {i}",
                 "content_with_weight": json.dumps({"description": "d" * 100})}
                for i in range(4)
            ]
            return _entity_points(rows, kwargs.get("with_payload")), None

    class _OneOutsizedEntity:
        def encode_visual_query(self, text):
            if "CONCEPT 2" in text:
                raise RuntimeError("CUDA out of memory")
            return [0.1, 0.2], 0

    class _QueryClient:
        def query_batch_points(self, **kwargs):
            return [type("R", (), {"points": []})() for _ in kwargs["requests"]]

    from common import settings

    original = getattr(settings, "docStoreConn", None)
    settings.docStoreConn = type("C", (), {"client": _EntityClient()})()
    try:
        edges, considered, skipped, _unreadable = await visual_graph._align_entities_to_figures(
            client=_QueryClient(), used_collection="vis", tenant_id=TENANT, kb_id=KB,
            figure_names_by_pid={P1: N1}, qdrant_to_payload={}, vision_model=_OneOutsizedEntity(),
            align_k=4, knn_filter=None, progress=lambda *_a: None, tolerate_dropped_entities=True,
        )

        assert edges == []
        assert considered == 4, "a dropped entity must still count as considered"
        assert list(skipped) == ["entity:CONCEPT 2"], f"the unencodable entity was not named: {skipped}"
        assert "out of memory" in skipped["entity:CONCEPT 2"]

        # ...and the same input under the refresh's policy raises instead, at the
        # failing entity rather than after burning the rest of the encode budget.
        with pytest.raises(RuntimeError, match="could not be encoded"):
            await visual_graph._align_entities_to_figures(
                client=_QueryClient(), used_collection="vis", tenant_id=TENANT, kb_id=KB,
                figure_names_by_pid={P1: N1}, qdrant_to_payload={}, vision_model=_OneOutsizedEntity(),
                align_k=4, knn_filter=None, progress=lambda *_a: None, tolerate_dropped_entities=False,
            )
    finally:
        settings.docStoreConn = original


async def test_every_route_to_a_bare_name_match_is_named_not_just_the_parse_error():
    """An entity matched on its bare NAME queries something different from
    "name: <merged description>", so it aligns to different figures.

    FOUR routes reach that state and an earlier fix recorded only the exception
    one, leaving three silent (codex review 2026-08-04, round 2): a missing
    `content_with_weight`, an empty one, a non-object, and a parsed object with
    no `description`. None of those is a normal state — graphrag's writer indexes
    `meta["description"]` unconditionally (`rag/graphrag/utils.py:426`).

    This is a DEGRADATION, not a drop: the entity still participates, so both
    callers proceed and report rather than refuse. `tolerate_dropped_entities` must
    not gate it — a flag named for encoder failures deciding metadata policy too
    is how a caller ends up opting into something it never read about.
    """
    from rag import visual_graph

    class _EntityClient:
        def scroll(self, **kwargs):
            rows = [
                {"id": "e0", "entity_kwd": "HEALTHY", "content_with_weight": json.dumps({"description": "real merged text"})},
                {"id": "e1", "entity_kwd": "UNPARSEABLE", "content_with_weight": "{not json"},
                {"id": "e2", "entity_kwd": "ABSENT"},
                {"id": "e3", "entity_kwd": "EMPTY", "content_with_weight": ""},
                {"id": "e4", "entity_kwd": "NO_DESCRIPTION", "content_with_weight": json.dumps({"entity_type": "x"})},
                {"id": "e5", "entity_kwd": "NOT_AN_OBJECT", "content_with_weight": json.dumps(["a"])},
                {"id": "e6", "entity_kwd": "BLANK_DESCRIPTION", "content_with_weight": json.dumps({"description": "   "})},
                {"id": "e7", "entity_kwd": "NON_STRING_DESCRIPTION", "content_with_weight": json.dumps({"description": ["a", "b"]})},
            ]
            return _entity_points(rows, kwargs.get("with_payload")), None

    encoded = []

    class _Encoder:
        def encode_visual_query(self, text):
            encoded.append(text)
            return [0.1, 0.2], 0

    class _QueryClient:
        def query_batch_points(self, **kwargs):
            return [type("R", (), {"points": []})() for _ in kwargs["requests"]]

    from common import settings

    original = getattr(settings, "docStoreConn", None)
    settings.docStoreConn = type("C", (), {"client": _EntityClient()})()
    try:
        for policy in (True, False):
            _edges, considered, skipped, unreadable = await visual_graph._align_entities_to_figures(
                client=_QueryClient(), used_collection="vis", tenant_id=TENANT, kb_id=KB,
                figure_names_by_pid={P1: N1}, qdrant_to_payload={}, vision_model=_Encoder(),
                align_k=4, knn_filter=None, progress=lambda *_a: None, tolerate_dropped_entities=policy,
            )
            assert considered == 8
            assert skipped == {}, "a degradation was misreported as a drop"
            assert sorted(unreadable) == [
                "ABSENT", "BLANK_DESCRIPTION", "EMPTY", "NON_STRING_DESCRIPTION", "NOT_AN_OBJECT",
                "NO_DESCRIPTION", "UNPARSEABLE",
            ], f"a route to bare-name matching went unnamed under tolerate={policy}: {sorted(unreadable)}"
            # Distinct REASONS, not just distinct names: collapsing two routes
            # onto one string loses the only clue an operator gets about which
            # corruption they are looking at (codex review 2026-08-04).
            assert len(set(unreadable.values())) == len(unreadable), (
                f"two routes share a reason string: {unreadable}"
            )
        # The healthy control keeps its description, so the fixture proves the
        # detection is not simply flagging everything.
        assert "HEALTHY: real merged text" in encoded
        assert "ABSENT" in encoded, "fixture is wrong: the degraded entity was never encoded"
        # No Python repr ever reaches the encoder: "E: ['a', 'b']" is neither the
        # description nor a bare-name match.
        assert not any("[" in text or "{" in text for text in encoded), f"a repr was embedded: {encoded}"
        assert not any(text.rstrip() != text for text in encoded), f"a blank-padded query was embedded: {encoded}"
    finally:
        settings.docStoreConn = original


async def test_a_degenerate_entity_name_is_a_drop_not_a_silent_skip():
    """`entity_kwd` is the graph identity, so a degenerate one produces NO edges —
    a drop, which the refresh must refuse over.

    Both modes were silent (codex review 2026-08-04, round 3). A falsy name was
    skipped with no counter, and on a refresh that entity's existing rows are
    still classified replaceable FROM THE STORE, so they were deleted with
    nothing to replace them. A truthy non-string was worse: `str()` fabricated an
    identity — `["A"]` became `"['A']"` — which would be written into
    `from_entity_kwd` and counted into `rank_flt`.
    """
    from rag import visual_graph

    class _EntityClient:
        def scroll(self, **kwargs):
            rows = [
                {"id": "e0", "entity_kwd": "HEALTHY", "content_with_weight": json.dumps({"description": "text"})},
                {"id": "e1", "entity_kwd": ""},
                {"id": "e2"},
                {"id": "e3", "entity_kwd": "   "},
                {"id": "e4", "entity_kwd": ["ENTITY_A"]},
            ]
            projection = kwargs.get("with_payload")
            points = _entity_points(rows, projection)
            # NO payload `id` at all — the shape the store returns for a row whose
            # `id` field is absent. Two such rows must not collapse onto one
            # diagnostic key, so each still carries a distinct STORE point id.
            points.append(_Point(_project({"entity_kwd": 42}, projection), point_id="store-e5"))
            points.append(_Point(_project({"entity_kwd": {}}, projection), point_id="store-e6"))
            # Payload id and store id DIFFER, so the key proves which namespace
            # wins. Without this the ordering was unpinned: every other row
            # carries the same value in both, so reverting to payload-first
            # passed (codex review 2026-08-04, round 6).
            points.append(_Point(_project({"id": "payload-e7", "entity_kwd": None}, projection), point_id="store-e7"))
            # A store id of 0 is legal and FALSY. `or` would treat it as absent
            # and fall through to the payload id, collapsing this row onto
            # "payload-e8" and losing the distinction the ordering guarantees.
            points.append(_Point(_project({"id": "payload-e8", "entity_kwd": []}, projection), point_id=0))
            return points, None

    encoded = []

    class _Encoder:
        def encode_visual_query(self, text):
            encoded.append(text)
            return [0.1, 0.2], 0

    class _QueryClient:
        def query_batch_points(self, **kwargs):
            return [type("R", (), {"points": []})() for _ in kwargs["requests"]]

    from common import settings

    original = getattr(settings, "docStoreConn", None)
    settings.docStoreConn = type("C", (), {"client": _EntityClient()})()
    try:
        _edges, considered, dropped, _unreadable = await visual_graph._align_entities_to_figures(
            client=_QueryClient(), used_collection="vis", tenant_id=TENANT, kb_id=KB,
            figure_names_by_pid={P1: N1}, qdrant_to_payload={}, vision_model=_Encoder(),
            align_k=4, knn_filter=None, progress=lambda *_a: None, tolerate_dropped_entities=True,
        )
    finally:
        settings.docStoreConn = original

    assert considered == 1, "a degenerate name was counted as an aligned entity"
    # EIGHT rejects, eight distinct keys, and the keys prove the PRIORITY:
    # "store-e7" (not "payload-e7") shows the store id wins when both exist, and
    # "0" (not "payload-e8") shows a falsy-but-legal store id is still preferred.
    assert sorted(dropped) == [
        "store:0",
        "store:e1",
        "store:e2",
        "store:e3",
        "store:e4",
        "store:store-e5",
        "store:store-e6",
        "store:store-e7",
    ], (
        f"a degenerate identity went unnamed, collapsed onto a shared key, or used the wrong id namespace: {dropped}"
    )
    assert encoded == ["HEALTHY: text"], f"a fabricated identity reached the encoder: {encoded}"


async def test_a_refresh_reports_degraded_entities_instead_of_refusing(monkeypatch):
    """Refusal is reserved for DROPS.

    NOT because a degraded entity loses nothing — it loses more than a drop does,
    being removed from its old figures' back-lists AND inserted into different
    ones. Because a drop leaves NO row for the pair (invisible, indistinguishable
    from "matched nothing") while a degradation leaves a complete rail with one
    named weak input, and because an encode failure is evidence about the encoder
    while a metadata defect is confined to the corrupt rows.
    """
    rows = _stored_graph()
    _conn, client = _install(monkeypatch, rows, ALIGNED, align_unreadable={"BROKEN": "will not parse"})
    replaced_id = _row_id(KB, f"{DEPICTED_IN_REL}:ENTITY_A->{N1}")
    reported = []

    result = await _refresh(callback=lambda fraction, message: reported.append(message))

    assert replaced_id not in client.rows, "the refresh refused over a degradation rather than a drop"
    assert result["alignment_unreadable_entity_metadata"] == ["BROKEN"], (
        "the refresh replaced the rail without reporting that an entity was matched on its bare name"
    )
    # Reported to an operator WATCHING, not only to whoever reads the result
    # dict afterwards — both the mid-run notice and the completion line.
    assert any("bare name" in message for message in reported[:-1]), (
        f"the degradation was never surfaced during the run: {reported}"
    )
    assert "bare name" in reported[-1], f"the completion line hides the degradation: {reported[-1]}"


async def test_a_graph_of_corrupt_identities_is_not_reported_as_an_empty_graph():
    """"Run graphrag first" is false advice when the KG is full but its identities
    are unusable, and the refresh's empty-KG refusal reads this same signal.

    Also pins the early return's drop list: returning `{}` there loses every
    reject on the all-corrupt path (mutation survivor, codex review 2026-08-04).
    """
    from rag import visual_graph

    class _EntityClient:
        def scroll(self, **kwargs):
            rows = [{"id": "r1", "entity_kwd": None}, {"id": "r2", "entity_kwd": 7}]
            return _entity_points(rows, kwargs.get("with_payload")), None

    class _QueryClient:
        def query_batch_points(self, **kwargs):  # pragma: no cover - never reached
            raise AssertionError("no entity was alignable, so nothing should be queried")

    from common import settings

    reported = []
    original = getattr(settings, "docStoreConn", None)
    settings.docStoreConn = type("C", (), {"client": _EntityClient()})()
    try:
        edges, considered, dropped, _unreadable = await visual_graph._align_entities_to_figures(
            client=_QueryClient(), used_collection="vis", tenant_id=TENANT, kb_id=KB,
            figure_names_by_pid={P1: N1}, qdrant_to_payload={}, vision_model=object(),
            align_k=4, knn_filter=None, progress=lambda _f, message: reported.append(message),
            tolerate_dropped_entities=True,
        )
    finally:
        settings.docStoreConn = original

    assert edges == [] and considered == 0
    assert sorted(dropped) == ["store:r1", "store:r2"], f"the early return lost the drop record: {dropped}"
    assert not any("run graphrag first" in message for message in reported), (
        f"a corrupt-identity graph was reported as an unbuilt one: {reported}"
    )
    assert any("identities are corrupt" in message for message in reported), reported


async def test_a_dead_encoder_still_fails_the_alignment_run():
    """Drop-and-name must not become drop-everything-and-succeed.

    Driven through `_align_entities_to_figures`, not by calling the guard
    directly: a direct call passes even if the build never invokes the guard at
    all, which is exactly the hole the 6b equivalent avoids by driving
    `_cross_modal_text_vision_edges` end to end (codex review 2026-08-04). With
    the guard removed, the build would drop every entity and write an empty rail
    as a success.
    """
    from rag import visual_graph

    class _EntityClient:
        def scroll(self, **kwargs):
            rows = [
                {"id": f"e{i}", "entity_kwd": f"CONCEPT {i}",
                 "content_with_weight": json.dumps({"description": "d" * 50})}
                for i in range(40)
            ]
            return _entity_points(rows, kwargs.get("with_payload")), None

    class _DeadEncoder:
        def encode_visual_query(self, _text):
            raise RuntimeError("CUDA out of memory")

    class _QueryClient:
        def query_batch_points(self, **kwargs):
            return [type("R", (), {"points": []})() for _ in kwargs["requests"]]

    from common import settings

    original = getattr(settings, "docStoreConn", None)
    settings.docStoreConn = type("C", (), {"client": _EntityClient()})()
    try:
        # tolerate=True is the BUILD's policy — the one where a dead encoder could
        # otherwise be mistaken for forty outliers.
        with pytest.raises(RuntimeError, match="aborting before write"):
            await visual_graph._align_entities_to_figures(
                client=_QueryClient(), used_collection="vis", tenant_id=TENANT, kb_id=KB,
                figure_names_by_pid={P1: N1}, qdrant_to_payload={}, vision_model=_DeadEncoder(),
                align_k=4, knn_filter=None, progress=lambda *_a: None, tolerate_dropped_entities=True,
            )
    finally:
        settings.docStoreConn = original


def test_classification_is_one_function_because_it_runs_twice():
    """The refresh classifies once to shape its candidates and again under the
    lease, where the answer decides a DELETE. Two copies would be two chances to
    disagree about which rows a delete owns, so the contract is pinned here on
    the shared function rather than only through the orchestration."""
    result = classify_depicted_in([
        _relation_row(ADJACENT_REL, N1, N2),
        _relation_row(DEPICTED_IN_REL, "E_S", N1, {"source": ALIGN_SOURCE_SHARED_SPACE}),
        _relation_row(DEPICTED_IN_REL, "E_G", N2, {"source": ALIGN_SOURCE_GROUNDING}),
        _relation_row(DEPICTED_IN_REL, "E_X", N3, content="{not json"),
    ])
    assert result["replaceable"] == [_row_id(KB, f"{DEPICTED_IN_REL}:E_S->{N1}")]
    assert result["preserved_ids"] == {
        _row_id(KB, f"{DEPICTED_IN_REL}:E_G->{N2}"),
        _row_id(KB, f"{DEPICTED_IN_REL}:E_X->{N3}"),
    }
    assert result["preserved_pairs"] == {("E_G", N2), ("E_X", N3)}
    assert result["unreadable"] == 1
    # The replaced rail is NOT kept for degree — it is about to stop existing —
    # while both preserved edges are.
    assert result["kept"] == [
        (ADJACENT_REL, N1, N2),
        (DEPICTED_IN_REL, "E_G", N2),
        (DEPICTED_IN_REL, "E_X", N3),
    ]


def test_relation_kind_reads_the_type_from_a_real_field_not_only_the_blob():
    """`important_kwd` is a payload field; the alignment source only exists inside
    the serialized metadata. Reading the type from the blob alone demotes a
    corrupt depicted_in row to an unknown relation — whose pair nothing then
    protects from being overwritten."""
    corrupt = _relation_row(DEPICTED_IN_REL, "E", N1, content="{not json")
    assert relation_row_kind(corrupt) == (DEPICTED_IN_REL, "")
    grounded = _relation_row(DEPICTED_IN_REL, "E", N1, {"source": ALIGN_SOURCE_GROUNDING})
    assert relation_row_kind(grounded) == (DEPICTED_IN_REL, ALIGN_SOURCE_GROUNDING)
    assert relation_row_kind({}) == ("", "")


def test_degree_from_stored_rows_reproduces_what_the_build_computed():
    """The refresh derives rank_flt from the rows the store holds; the build
    derives it from its in-memory edge lists. If those two disagree, a refreshed
    graph ranks differently from a rebuilt one and nothing downstream can tell.

    Pins the two asymmetries that make this non-obvious: `depicted_in` counts the
    FIGURE only (its other endpoint is a foreign KG entity), and
    `in_visual_cluster` counts nothing.

    The fixture is shaped so both asymmetries are LOAD-BEARING: one entity is
    depicted in four figures and the cluster has three members, so counting
    either the entity side or the cluster edges makes that node — not a figure —
    the maximum degree, and every normalized rank moves. A flatter fixture
    passes under both mutations (found by mutation, 2026-08-03).
    """
    import asyncio

    from rag import visual_graph

    figures = {
        P1: _vision_point(P1, "d1", 1),
        P2: _vision_point(P2, "d1", 2),
        P3: _vision_point(P3, "d2", 5),
        P4: _vision_point(P4, "d2", 6),
    }
    names = {P1: N1, P2: N2, P3: N3, P4: N4}
    adj = [(P1, P2, 1)]
    similar = [(P1, P3, 1)]
    depicted = [
        ("ENTITY_A", P1, 1, ALIGN_SOURCE_SHARED_SPACE),
        ("ENTITY_A", P2, 1, ALIGN_SOURCE_SHARED_SPACE),
        ("ENTITY_A", P3, 1, ALIGN_SOURCE_SHARED_SPACE),
        ("ENTITY_A", P4, 1, ALIGN_SOURCE_GROUNDING),
    ]
    clusters = {0: {"c0": [P1, P2, P3]}}

    rows = asyncio.run(
        visual_graph._build_rows(
            KB, _Embedder(), figures, names, adj, similar,
            radius=1, knn_k=6, depicted=depicted, align_k=4, clusters=clusters,
        )
    )
    triples = [
        (relation_row_kind(row)[0], row["from_entity_kwd"], row["to_entity_kwd"])
        for row in rows
        if row["knowledge_graph_kwd"] == "relation"
    ]
    degree = degree_from_relations(triples)
    figure_names = [row["entity_kwd"] for row in rows if row.get("entity_type_kwd") == FIGURE_ENTITY_TYPE]
    recomputed = rank_flt_by_name(degree, figure_names)
    built = {row["entity_kwd"]: row["rank_flt"] for row in rows if row.get("entity_type_kwd") == FIGURE_ENTITY_TYPE}
    assert recomputed == built, "a refreshed graph would rank differently from a rebuilt one"


def test_the_write_steps_are_all_inside_the_lease():
    """Delete, insert, the rank rewrite and the verification are one transaction:
    a lease that does not span them all leaves exactly the window it exists to
    close."""
    import ast
    import inspect
    import textwrap

    from rag import visual_graph

    tree = ast.parse(textwrap.dedent(inspect.getsource(visual_graph.refresh_depicted_in_for_kb)))
    guarded = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.AsyncWith) and "_kb_build_lock" in ast.unparse(node.items[0].context_expr)
    ]
    assert guarded, "the refresh never takes the per-KB lease"
    # Assert on the CALLS routed through the lease, not on substrings: matching
    # text alone is satisfied by a mention in a comment or an error message.
    routed = {
        ast.unparse(call.args[0])
        for call in ast.walk(guarded[0])
        if isinstance(call, ast.Call) and getattr(call.func, "attr", "") == "store_call" and call.args
    }
    for op in ("docStoreConn.delete", "docStoreConn.insert", "docStoreConn.update"):
        assert any(op in routed_call for routed_call in routed), (
            f"{op} does not run through the lease ({routed}), so it is not drained on cancellation"
        )
    body = ast.unparse(guarded[0])
    assert "_await_written_rows" in body, "the write is verified outside the lease"
    assert body.count("_assert_still_owned") >= 4, (
        "ownership is not re-checked before each destructive step"
    )
    for loop in [node for node in ast.walk(guarded[0]) if isinstance(node, ast.For)]:
        if "store_call" in ast.unparse(loop):
            assert "_assert_still_owned" in ast.unparse(loop), (
                "a write loop does not re-check ownership, so a lease lost midway lets its "
                "remaining batches interleave with another build"
            )


def test_the_embedding_guards_are_shared_with_the_build():
    """The refresh embeds its own rows. Duplicating the length/width guards would
    let one path drift into writing rows the store cannot match."""
    import ast
    import inspect
    import textwrap

    from rag import visual_graph

    for func in (visual_graph._build_rows, visual_graph.refresh_depicted_in_for_kb):
        tree = ast.parse(textwrap.dedent(inspect.getsource(func)))
        called = {
            getattr(node.func, "id", "") for node in ast.walk(tree) if isinstance(node, ast.Call)
        }
        assert "_embed_rows" in called, f"{func.__name__} does not embed through the shared helper"
        assert "_assert_unique_row_ids" in called, f"{func.__name__} does not check for colliding row ids"
