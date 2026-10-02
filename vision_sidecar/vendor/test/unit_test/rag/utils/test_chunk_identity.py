"""Invariant 156: a chunk's identity includes WHERE it is, so repeated text keeps its own chunk."""
from rag.utils.chunk_identity import chunk_identity, dataflow_chunk_id, mother_chunk_id, parse_chunk_id


def test_position_less_chunks_with_identical_text_stay_apart_by_ordinal():
    # Text-born formats (EPUB, DOCX, HTML, Markdown) carry no geometry: before the ordinal, two
    # identical chunks of one document collapsed into one id and the first was overwritten.
    a = {"content_with_weight": "Preparation"}
    assert parse_chunk_id(a, "doc", "0:3") != parse_chunk_id(dict(a), "doc", "0:17")
    assert parse_chunk_id(a, "doc", "0:3") == parse_chunk_id(dict(a), "doc", "0:3")  # deterministic


def test_children_sharing_their_parents_positions_stay_apart():
    # split_with_pattern gives every child its parent's positions; two identical child strings
    # collided while positions alone decided the id (gpt-6-astra review, 2026-09-24).
    child = {"content_with_weight": "Take warm.", "position_int": [[3, 1, 2, 3, 4]]}
    assert parse_chunk_id(child, "doc", "0:1") != parse_chunk_id(dict(child), "doc", "0:2")


def test_pipeline_chunks_use_the_same_identity():
    a = {"text": "Preparation", "positions": [[1, 0, 10, 0, 5]]}
    b = {"text": "Preparation", "positions": [[2, 0, 10, 0, 5]]}
    assert dataflow_chunk_id(a, "doc", 0) != dataflow_chunk_id(b, "doc", 1)
    assert dataflow_chunk_id({"text": "t"}, "doc", 4) == chunk_identity("t", "doc", None, 4)


def test_mother_chunk_id_is_scoped_to_the_document():
    # Upstream hashed the parent text alone: two documents with the same parent text overwrote
    # each other's parent chunk across documents.
    assert mother_chunk_id("same parent", "doc-a") != mother_chunk_id("same parent", "doc-b")
    assert mother_chunk_id("same parent", "doc-a") == mother_chunk_id("same parent", "doc-a")


def test_create_mother_chunks_keeps_one_parent_per_document():
    from rag.svr.task_executor_refactor.chunk_service import ChunkService

    chunks = [
        {"id": "c1", "doc_id": "doc-a", "mom": "Shared parent text", "content_with_weight": "child 1"},
        {"id": "c2", "doc_id": "doc-a", "mom": "Shared parent text", "content_with_weight": "child 2"},
        {"id": "c3", "doc_id": "doc-b", "mom": "Shared parent text", "content_with_weight": "child 3"},
    ]
    mothers = ChunkService._create_mother_chunks(chunks)
    assert chunks[0]["mom_id"] == chunks[1]["mom_id"] != chunks[2]["mom_id"]
    assert sorted(m["id"] for m in mothers) == sorted({chunks[0]["mom_id"], chunks[2]["mom_id"]})
