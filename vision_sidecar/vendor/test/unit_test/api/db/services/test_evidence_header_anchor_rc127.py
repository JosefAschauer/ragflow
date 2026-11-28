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
"""Fork pins (RC-127): the Stage-2 merge splits evidence only at headers the
pipeline wrote. Every writer puts `[Evidence N, …]` at the start of a line, so
the split regex is line-anchored; the stored-text fallback is merged keyed and
never re-parsed, so a stored body that quotes a header literal, even at a line
start, stays in its own block."""

from pathlib import Path

from api.db.services import vision_pipeline as vp

_SEP = "\n\n------\n\n"
_QUOTE = "[Evidence 7, Page 9 | Identifier: NOT_APPLICABLE]"


def test_header_regex_finds_only_line_start_headers():
    text = f"[Evidence 1, Page 2] a quotes {_QUOTE} inline\n\n[Evidence 3, Text 1] b\nnext {_QUOTE}"
    assert [m.group(1) for m in vp._INDEXED_EVIDENCE_HEADER_RE.finditer(text)] == ["1", "3"]


def test_split_keeps_a_mid_line_literal_in_its_block():
    block = f"[Evidence 2, Text 1 | Identifier: NOT_APPLICABLE] the format is {_QUOTE} here"
    assert vp.split_indexed_blocks(block) == {2: block}


def test_merge_keeps_a_mid_line_literal_in_its_block():
    block = f"[Evidence 2, Page 4 | Identifier: NOT_APPLICABLE] see {_QUOTE} for the form"
    merged, duplicates = vp._merge_grounded_parts([block])
    assert merged == block and duplicates == 0


def test_keyed_fallback_body_with_a_line_start_literal_is_not_split():
    body = f"Intro line.\n{_QUOTE} quoted at a line start."
    fallback = {2: [f"[Evidence 2, Text 1 | Identifier: NOT_APPLICABLE] {body}"]}
    grounded = "[Evidence 0, Page 1 | Identifier: NOT_APPLICABLE] alpha"
    merged, duplicates = vp._merge_grounded_parts([grounded], fallback)
    assert merged == grounded + _SEP + fallback[2][0]
    assert duplicates == 0


def test_keyed_blocks_follow_parsed_parts_and_dedupe_with_them():
    a = "[Evidence 1, Page 2 | Identifier: NOT_APPLICABLE] alpha"
    b = "[Evidence 1, Page 2 | Identifier: NOT_APPLICABLE] beta"
    c = "[Evidence 0, Text 1 | Identifier: NOT_APPLICABLE] gamma"
    merged, duplicates = vp._merge_grounded_parts([a], {1: [b + "\n", a], 0: [c]})
    assert merged == c + _SEP + a + "\n\n" + b
    assert duplicates == 1


def test_grounded_parse_heads_each_block_at_a_line_start():
    # The grounder writer: a region body quoting the literal mid-line stays in its block.
    chunks = [{"content_with_weight": "x", "doc_type_kwd": "text"} for _ in range(3)]
    raw = f"[Region 1 | Identifier: NOT_APPLICABLE] body quotes {_QUOTE} inline\n[Region 2 | Identifier: MISSING] two"
    indexed = vp._parse_grounded_regions(raw, {1, 2}, chunks, text_only=[0, 1, 2])
    blocks = vp.split_indexed_blocks(indexed)
    assert sorted(blocks) == [1, 2]
    assert _QUOTE in blocks[1]


def test_stage2_aggregation_merges_the_fallback_keyed():
    # `_aggregated_evidence` is a closure inside the chat path; pin its call shape.
    src = (Path(__file__).resolve().parents[5] / "api" / "db" / "services" / "dialog_service.py").read_text()
    assert "return _merge_grounded_parts(parts, fallback_blocks)" in src
    assert 'parts.extend("\\n\\n".join(blocks) for blocks in fallback_blocks.values())' not in src
