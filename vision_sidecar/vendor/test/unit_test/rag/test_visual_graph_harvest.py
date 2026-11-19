"""Pins for the grounding-harvest module (slice 4).

Contracts: the chat-side push may NEVER raise; vision chunks are recognized
by structural fields (img_id / modality / source_branch), not content; the
build folds pairs only for figures it actually graphed; malformed harvest
entries are skipped loudly, never fatal.
"""

from rag.visual_graph_harvest import _vision_point_ids, maybe_push_harvest


def test_vision_point_ids_use_structural_markers_only():
    chunks = [
        {"chunk_id": "t1", "content_with_weight": "PC6 is an acupoint"},          # text chunk: excluded
        {"chunk_id": "v1", "img_id": "img-1"},                                      # image linkage
        {"chunk_id": "v2", "modality": "vision"},                                   # modality marker
        {"chunk_id": "v3", "source_branch": "vision+text"},                         # fused branch marker
        {"img_id": "img-4"},                                                        # no id at all: excluded
    ]
    assert _vision_point_ids(chunks) == ["v1", "v2", "v3"]


def test_push_never_raises_and_returns_zero_on_any_failure(monkeypatch):
    # No KB service, no redis, nothing importable in this env path — the
    # helper must swallow everything and report 0.
    # RC-166: "kb1" has no dataset row ((False, None)), as the database answered, so no dataset opted in.
    from api.db.services.knowledgebase_service import KnowledgebaseService

    monkeypatch.setattr(KnowledgebaseService, "get_by_id", classmethod(lambda cls, _kb_id: (False, None)))
    assert maybe_push_harvest(kb_ids=["kb1"], question="q", cited_chunks=[{"chunk_id": "v1", "img_id": "i"}]) == 0
    assert maybe_push_harvest(kb_ids=[], question="q", cited_chunks=[]) == 0


def test_read_harvest_skips_malformed_entries(monkeypatch):
    """Deterministic regardless of prior sys.modules state: the redis module
    is replaced for the duration of the test (setitem restores it)."""
    import sys
    from types import SimpleNamespace

    import rag.visual_graph_harvest as h

    class _Redis:
        def smembers(self, key):
            return ['["PC6", "p1"]', "not json", '["dup", "p2"]', '["dup", "p2"]']

    monkeypatch.setitem(sys.modules, "rag.utils.redis_conn", SimpleNamespace(REDIS_CONN=_Redis()))
    assert h.read_harvest("kb1") == [("PC6", "p1"), ("dup", "p2")]
