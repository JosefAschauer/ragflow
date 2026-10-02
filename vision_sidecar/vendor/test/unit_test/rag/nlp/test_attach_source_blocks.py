"""Unit tests for R5 leg 1: attaching parser source blocks to merged chunks."""

import pytest

from rag.nlp import attach_source_blocks_to_chunks


def _block(idx, text, tag="", layout="text"):
    raw = f"{text}{tag}"
    return {"id": f"block-{idx}", "text": text, "raw_text": raw, "layout": layout, "positions": []}


TAG_A = "@@3\t100.0\t400.0\t50.0\t90.0##"
TAG_B = "@@4\t100.0\t400.0\t50.0\t90.0##"


@pytest.mark.p1
def test_blocks_attach_by_position_tag_without_changing_boundaries():
    blocks = [
        _block(0, "Figure caption Fig. 10", TAG_A, layout="caption"),
        _block(1, "Prose paragraph", TAG_B),
    ]
    chunks = [f"Figure caption Fig. 10{TAG_A}", f"Prose paragraph{TAG_B} and more text"]
    out = attach_source_blocks_to_chunks(chunks, blocks)
    assert len(out) == 2
    assert out[0]["source_blocks"][0]["layout"] == "caption"
    assert out[0]["text"] == chunks[0]  # boundary and content untouched
    assert out[1]["source_blocks"][0]["id"] == "block-1"


@pytest.mark.p1
def test_tagless_blocks_fall_back_to_text_match():
    blocks = [_block(0, "Unique caption text here")]
    chunks = ["Some merged chunk with Unique caption text here inside"]
    out = attach_source_blocks_to_chunks(chunks, blocks)
    assert isinstance(out[0], dict) and out[0]["source_blocks"][0]["id"] == "block-0"


@pytest.mark.p1
def test_unmatched_chunks_stay_plain_strings():
    blocks = [_block(0, "caption", TAG_A)]
    chunks = ["totally unrelated chunk"]
    out = attach_source_blocks_to_chunks(chunks, blocks)
    assert out == ["totally unrelated chunk"]


@pytest.mark.p1
def test_overlap_attaches_block_to_both_chunks():
    blocks = [_block(0, "shared", TAG_A)]
    chunks = [f"first{TAG_A}", f"{TAG_A} second (overlap)"]
    out = attach_source_blocks_to_chunks(chunks, blocks)
    assert all(isinstance(c, dict) for c in out)


@pytest.mark.p1
def test_degenerate_inputs():
    assert attach_source_blocks_to_chunks([], [{"id": "b"}]) == []
    assert attach_source_blocks_to_chunks(["chunk"], []) == ["chunk"]


@pytest.mark.p1
def test_normalize_source_blocks_applies_section_labels():
    from rag.nlp import normalize_source_blocks

    sections = [("Body paragraph text here", ""), ("Fig. 10 Composition of the formula", "")]
    blocks = normalize_source_blocks(sections, None, section_labels=["text", "caption"])
    assert blocks[0]["layout"] == "text"
    assert blocks[1]["layout"] == "caption"
    # misaligned labels are ignored, never misapplied
    blocks2 = normalize_source_blocks(sections, None, section_labels=["caption"])
    assert blocks2[0]["layout"] == ""


def test_merge_adjacent_source_blocks_absorbs_the_herb_name_into_the_table():
    from rag.nlp import merge_adjacent_source_blocks, repair_chunk_source_blocks

    header = {
        "id": "block-0",
        "text": "Magnoliae Flos (xin yi hua)",
        "raw_text": "Magnoliae Flos (xin yi hua)",
        "layout": "section_header",
        "positions": [(1110, 10, 400, 20, 48)],
    }
    table = {
        "id": "block-1",
        "text": "Disperses wind, unblocks the nose | Blocked nose, sinusitis",
        "raw_text": "Disperses wind, unblocks the nose | Blocked nose, sinusitis",
        "layout": "table",
        "positions": [(1110, 10, 400, 50, 140)],
    }
    prose = {
        "id": "block-2",
        "text": "A later paragraph on the same page.",
        "raw_text": "A later paragraph on the same page.",
        "layout": "text",
        "positions": [(1110, 10, 400, 300, 360)],
    }
    merged = merge_adjacent_source_blocks([header, table, prose])
    assert len(merged) == 2
    host = next(b for b in merged if b["layout"] == "table")
    assert "Magnoliae Flos" in host["text"]
    assert (1110, 10, 400, 20, 48) in host["positions"]
    assert any(b["layout"] == "text" for b in merged)

    already = merge_adjacent_source_blocks(merged)
    assert already == merged

    chunks, n = repair_chunk_source_blocks(
        [{"id": "c1", "source_blocks_json": __import__("json").dumps([header, table, prose])}]
    )
    assert n == 1
    repaired = __import__("json").loads(chunks[0]["source_blocks_json"])
    assert len(repaired) == 2


def test_repair_attaches_a_header_chunk_onto_a_tokenize_table_chunk():
    """The reported corpus: herb name is a text chunk; the sliver is a table chunk."""
    from rag.nlp import repair_chunk_source_blocks
    import json

    header_chunk = {
        "id": "text-1",
        "doc_type_kwd": "text",
        "source_blocks_json": json.dumps(
            [
                {
                    "id": "block-0",
                    "text": "Magnoliae Flos (xin yi hua)",
                    "raw_text": "Magnoliae Flos (xin yi hua)",
                    "layout": "section_header",
                    "positions": [(1110, 10, 400, 20, 48)],
                }
            ]
        ),
    }
    table_chunk = {
        "id": "table-1",
        "doc_type_kwd": "table",
        "content_with_weight": "<table><tr><td>Disperses wind</td><td>sinusitis</td></tr></table>",
        "position_int": [[1110, 10, 400, 50, 140]],
    }
    out, n = repair_chunk_source_blocks([header_chunk, table_chunk])
    assert n >= 1
    table_blocks = json.loads(out[1]["source_blocks_json"])
    assert any("Magnoliae Flos" in (b.get("text") or "") for b in table_blocks)
    header_blocks = json.loads(out[0].get("source_blocks_json") or "[]")
    assert not any("Magnoliae Flos" in (b.get("text") or "") for b in header_blocks)


def test_tokenize_table_keeps_body_identity_and_indexes_artifact_label():
    from PIL import Image
    from rag.nlp import tokenize_table

    html = "<table><tr><td>Disperses wind</td><td>sinusitis</td></tr></table>"
    canonical = Image.new("RGB", (100, 20), "white")
    display = Image.new("RGB", (100, 34), "white")
    tables = [
        (
            ((canonical, html)),
            [(1110, 10, 110, 50, 70)],
            {
                "artifact_label": "Magnoliae Flos (xin yi hua)",
                "artifact_relation": "preceding_section_header",
                "artifact_relation_ver": 1,
                "display_image": display,
                "display_positions": [(1110, 20, 80, 35, 48), (1110, 10, 110, 50, 70)],
            },
        )
    ]

    chunk = tokenize_table(tables, {"doc_id": "d"}, True)[0]
    assert chunk["content_with_weight"] == html
    assert "magnolia" in chunk["content_ltks"].lower()
    assert chunk["artifact_label"] == "Magnoliae Flos (xin yi hua)"
    assert chunk["display_image"].size == (100, 34)
    assert chunk["position_int"] == [(1111, 10, 110, 50, 70)]
    assert chunk["display_position_int"] == [[1111, 20, 80, 35, 48], [1111, 10, 110, 50, 70]]


def test_table_artifact_unpacking_accepts_legacy_and_companion_shapes():
    from rag import nlp

    legacy = (("image", "<table>legacy</table>"), [[1, 2, 3, 4, 5]])
    companion = (*legacy, {"artifact_label": "Table A"})

    assert nlp.unpack_table_artifact(legacy) == (*legacy, {})
    assert nlp.unpack_table_artifact(companion) == companion
