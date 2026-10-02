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
"""Pins the markup-blindness contract (2026-07-14).

Table chunks keep their HTML in the LLM prompt (the markup IS the row/column
structure and the model reads it). But every place that treats chunk text as a
BAG OF WORDS or splits it into readable segments must see markup-free text —
otherwise `table`/`tbody`/`td`/`div`/`colspan` compete as vocabulary, table
chunks lose every lexical tie to prose chunks, and the operator's observation
follows exactly: HTML-heavy evidence is retrieved but never cited.
"""
from api.db.services.citation_attribution import _citation_alignment_tokens
from api.db.services.reference_payload import chunk_lexical_text, chunk_text, citation_text_for_chunk
from api.db.services.vision_pipeline import (
    _best_locator_excerpt,
    _query_overlap_score,
    _split_locator_segments,
    _text_terms,
)

TABLE_HTML = (
    '<table><caption><div class="caption">Table 5.4 Differentiation of pain</div></caption>'
    "<tbody><tr><td>Location</td><th>moving</th><th>fixed</th></tr>"
    "<tr><td>Pulse</td><td>wiry</td><td>choppy</td></tr></tbody></table>"
)


def test_text_terms_carry_no_markup_vocabulary():
    terms = _text_terms(TABLE_HTML)
    # ("table" would be a false alarm here — the caption TEXT says "Table 5.4")
    assert not {"tbody", "colspan", "div", "class", "thead"} & terms
    assert {"location", "pulse", "wiry", "choppy"} <= terms


def test_query_overlap_scores_wire_chunks_that_only_have_content():
    """Carried-forward / persisted chunks carry `content`, not
    `content_with_weight` (see generator.chunks_format). Reading only
    content_with_weight scored them 0 and dropped them from evidence selection
    on every follow-up turn."""
    query_terms = {"pulse", "choppy"}
    retrieval_chunk = {"content_with_weight": TABLE_HTML}
    wire_chunk = {"content": TABLE_HTML}
    assert _query_overlap_score(retrieval_chunk, query_terms) > 0
    assert _query_overlap_score(wire_chunk, query_terms) > 0


def test_locator_excerpt_of_a_one_line_table_is_readable():
    """A one-line <table> has no paragraph breaks and no sentence punctuation:
    the excerpt used to be 600 chars of raw <td> markup."""
    segments = _split_locator_segments(TABLE_HTML)
    assert len(segments) >= 2
    excerpt = _best_locator_excerpt(TABLE_HTML, {"pulse"})
    assert "<td" not in excerpt and "<table" not in excerpt
    assert "Pulse" in excerpt or "pulse" in excerpt.lower()


def test_citation_alignment_tokens_ignore_markup():
    """This is the tie-break that decides whether a table record can be
    attributed an [ID:N] at all: tag tokens used to dilute its overlap so a
    prose record always won."""
    tokens = _citation_alignment_tokens(TABLE_HTML)
    assert not {"tbody", "colspan", "thead", "div"} & tokens
    assert "choppy" in tokens


def test_chunk_text_accessors():
    assert chunk_text({"content_with_weight": "a", "content": "b"}) == "a"
    assert chunk_text({"content": "b"}) == "b"
    assert chunk_text({}) == "" and chunk_text(None) == ""
    assert "<td" not in chunk_lexical_text({"content": TABLE_HTML})
    assert "<td" not in citation_text_for_chunk({"content_with_weight": TABLE_HTML})
