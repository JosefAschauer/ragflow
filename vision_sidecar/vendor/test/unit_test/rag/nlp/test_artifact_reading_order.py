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
"""Slice-2 (RFC §3a) parse-time reading-order walk: chunk_order_int /
chunk_sub_ord_int / matched_by_tag / self_ref production, and the additive-safety
gate that keeps non-Docling parsers unchanged."""

import pytest

from rag import nlp


@pytest.fixture(autouse=True)
def stub_tokenize(monkeypatch):
    def tokenize(doc, text, eng, language="English"):
        doc["content_with_weight"] = text

    monkeypatch.setattr(nlp, "tokenize", tokenize)


# ---- tokenize_chunks: chunk_order_int / chunk_sub_ord_int ----

def _blk(flow_ord=None, matched_by_tag=None, id_="b"):
    b = {"id": id_, "text": "t", "raw_text": "t", "layout": "", "positions": []}
    if flow_ord is not None:
        b["flow_ord"] = flow_ord
    if matched_by_tag is not None:
        b["matched_by_tag"] = matched_by_tag
    return b


def test_chunk_order_int_uses_tag_matched_min_only():
    # A tag-matched block (contiguous) sets the ordinal; a substring-matched
    # block is non-contiguous and MUST NOT lower it. Expect 7, never 1.
    chunk = {"text": "para", "raw_text": "para", "source_blocks": [
        _blk(flow_ord=7, matched_by_tag=True, id_="tag"),
        _blk(flow_ord=1, matched_by_tag=False, id_="sub"),
    ]}
    doc = nlp.tokenize_chunks([chunk], {}, True)[0]
    assert doc["chunk_order_int"] == 7
    assert doc["chunk_sub_ord_int"] == 0


def test_chunk_sub_ord_int_is_non_resetting_across_siblings():
    # Two sibling chunks -> distinct sub-ordinals (the enumerate index ii),
    # so tied flow_ords still order deterministically.
    chunks = [
        {"text": "a", "raw_text": "a", "source_blocks": [_blk(flow_ord=3, matched_by_tag=True)]},
        {"text": "b", "raw_text": "b", "source_blocks": [_blk(flow_ord=3, matched_by_tag=True)]},
    ]
    docs = nlp.tokenize_chunks(chunks, {}, True)
    assert [d["chunk_sub_ord_int"] for d in docs] == [0, 1]
    assert [d["chunk_order_int"] for d in docs] == [3, 3]


def test_chunk_without_tag_matched_flow_ord_is_unset():
    chunk = {"text": "para", "raw_text": "para", "source_blocks": [_blk(flow_ord=2, matched_by_tag=False)]}
    doc = nlp.tokenize_chunks([chunk], {}, True)[0]
    assert "chunk_order_int" not in doc
    assert "chunk_sub_ord_int" not in doc


def test_children_delimiter_leaves_ords_unset():
    # split_with_pattern deep-copies d into every child; ords set here would
    # give siblings one settle key. The child path must leave them unset.
    chunk = {"text": "first\nsecond", "raw_text": "first\nsecond",
             "source_blocks": [_blk(flow_ord=4, matched_by_tag=True)]}
    docs = nlp.tokenize_chunks([chunk], {}, True, child_delimiters_pattern="\n")
    assert docs, "expected split children"
    assert all("chunk_order_int" not in d for d in docs)
    assert all("chunk_sub_ord_int" not in d for d in docs)


# ---- tokenize_table gate: Docling writes, non-Docling leaves unset ----

def test_tokenize_table_docling_metadata_sets_chunk_order_int():
    tbls = [((None, "<table><tr><td>x</td></tr></table>"), "", {"docling_flow_ord": 12, "docling_self_ref": "#/tables/0"})]
    doc = nlp.tokenize_table(tbls, {}, True)[0]
    assert doc["chunk_order_int"] == 12
    assert doc["chunk_sub_ord_int"] == 0
    assert doc["docling_self_ref"] == "#/tables/0"


def test_tokenize_table_non_docling_leaves_chunk_order_int_unset():
    # grok-required: qa/table/manual/paper/book/mineru tables carry no
    # docling_flow_ord -> field UNSET (never 0), preserving today's sort order.
    tbls = [((None, "<table><tr><td>x</td></tr></table>"), "", {"artifact_label": ""})]
    doc = nlp.tokenize_table(tbls, {}, True)[0]
    assert "chunk_order_int" not in doc
    assert "chunk_sub_ord_int" not in doc


def test_tokenize_table_picture_batches_get_incrementing_sub_ord():
    # List branch (pictures): sub-ord = i // batch_size, never a constant 0.
    rows = [f"r{i}" for i in range(5)]
    tbls = [((None, rows), "", {"docling_flow_ord": 20, "docling_self_ref": "#/pictures/0"})]
    docs = nlp.tokenize_table(tbls, {}, True, batch_size=2)
    assert all(d["chunk_order_int"] == 20 for d in docs)
    assert [d["chunk_sub_ord_int"] for d in docs] == [0, 1, 2]


# ---- merge_adjacent fold + normalize copy ----

def test_fold_source_block_ordinals_takes_min_and_unions_refs():
    host = {"flow_ord": 5, "self_ref": "#/tables/0"}
    cand = {"flow_ord": 2, "self_ref": "#/texts/9"}
    nlp._fold_source_block_ordinals(host, cand)
    assert host["flow_ord"] == 2  # earlier ordinal wins
    assert host["self_refs"] == ["#/tables/0", "#/texts/9"]


def test_fold_source_block_ordinals_guards_missing_flow_ord():
    host = {"flow_ord": 5, "self_ref": "#/tables/0"}
    cand = {"self_ref": "#/texts/9"}  # no flow_ord -> must not raise (min(None,5))
    nlp._fold_source_block_ordinals(host, cand)
    assert host["flow_ord"] == 5
    assert host["self_refs"] == ["#/tables/0", "#/texts/9"]


def test_normalize_source_blocks_copies_flow_ord_and_self_ref():
    sections = [("alpha", ""), ("beta", "")]
    blocks = nlp.normalize_source_blocks(
        sections, None,
        section_flow_ords=[10, None],
        section_self_refs=["#/texts/0", ""],
    )
    by_text = {b["text"]: b for b in blocks}
    assert by_text["alpha"]["flow_ord"] == 10
    assert by_text["alpha"]["self_ref"] == "#/texts/0"
    # None flow_ord / empty self_ref -> not copied (block stays ungrouped).
    assert "flow_ord" not in by_text["beta"]
    assert "self_ref" not in by_text["beta"]


def test_normalize_source_blocks_ignores_length_mismatched_parallel_lists():
    sections = [("alpha", ""), ("beta", "")]
    blocks = nlp.normalize_source_blocks(
        sections, None,
        section_flow_ords=[10],  # wrong length -> ignored
    )
    assert all("flow_ord" not in b for b in blocks)
