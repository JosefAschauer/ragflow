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
"""Invariants 162/231: kb_prompt(groups=...) emits a section group as ONE unit, whole, or stops (D1(b))."""
import re

import pytest

from rag.utils.sections import SECTION_GROUP_KEY

LONG = "Pour another 200 ml of cold water onto the herbs and cook for 20 minutes. " * 3


@pytest.fixture(autouse=True)
def _no_metadata(monkeypatch):
    from api.db.services import doc_metadata_service, document_service

    monkeypatch.setattr(document_service.DocumentService, "get_by_ids", classmethod(lambda cls, ids: []))
    monkeypatch.setattr(doc_metadata_service.DocMetadataService, "get_document_metadata", classmethod(lambda cls, i: {}))


def ck(cid, text, doc="d1", group=None, page=20):
    chunk = {"chunk_id": cid, "doc_id": doc, "content_with_weight": text, "page_num_int": [page]}
    if group:
        chunk[SECTION_GROUP_KEY] = group
    return chunk


def manifest(gid, members, anchor=None, **extra):
    return {"id": gid, "members": list(members), "anchor": anchor, "expected": list(members), **extra}


def run(chunks, budget, groups, **kw):
    from rag.prompts.generator import kb_prompt

    emission = []
    knowledges, selected = kb_prompt({"chunks": chunks}, budget, return_chunks=True, budget_is_exact=True,
                                     emission_out=emission, groups=groups, **kw)
    return knowledges, [c["chunk_id"] for c in selected], {e["id"]: e for e in emission}


def ids(knowledges):
    return [m for k in knowledges for m in re.findall(r"^ID: (\d+)$", k, flags=re.M)]


def cost(knowledges):
    from rag.prompts.generator import counted_prompt_tokens

    return sum(counted_prompt_tokens(k) for k in knowledges)


def test_group_is_one_allowance_unit_and_never_text_deduped():
    chunks = [ck("h", "5.1 Decoctions", group="g"), ck("m1", "Same line.", group="g"), ck("m2", "Same line.", group="g"),
              ck("other", "Another passage of the same book.")]
    knowledges, selected, rec = run(chunks, 1_000_000, [manifest("g", ["h", "m1", "m2"])], max_chunks_per_doc=1)
    assert selected == ["h", "m1", "m2"]                               # the repeated line is still section text
    assert rec["g"]["status"] == "group:complete" and rec["other"]["status"] == "removed:per_doc_allowance"
    assert ids(knowledges) == ["0", "1", "2"]


def test_over_budget_group_stops_emission_and_names_later_units():
    # invariant 162 amended by 231 (D1(b)): no anchor-alone fallback; the group and every later unit are not sent
    chunks = [ck("h", "5.1 Decoctions", group="g"), ck("m1", LONG, group="g"), ck("anchor", "Place the dry herbs.", group="g"),
              ck("later", "A later passage.", doc="d2"), ck("h2", "6 Pills", doc="d3", group="g2")]
    groups = [manifest("g", ["h", "m1", "anchor"], anchor="anchor"), manifest("g2", ["h2"], anchor="h2")]
    _k, selected, rec = run(chunks, 120, groups)
    assert selected == []
    assert rec["g"]["status"] == rec["g2"]["status"] == "unit:not_sent"
    assert {rec[c]["status"] for c in ("h", "m1", "anchor", "later", "h2")} == {"dropped:unit_not_sent"}
    assert {rec[c]["stopped_by"] for c in ("h", "m1", "anchor", "later", "h2", "g", "g2")} == {"g"}


def test_later_singleton_after_a_stopped_group_is_not_emitted():
    chunks = [ck("first", "A ranked passage that fits."), ck("h", "5.1 Decoctions", group="g"), ck("m1", LONG, group="g"),
              ck("small", "Fits easily.", doc="d2")]
    knowledges, selected, rec = run(chunks, 120, [manifest("g", ["h", "m1"], anchor="m1")])
    assert selected == ["first"] and rec["first"]["status"] == "full"
    assert rec["g"]["status"] == "unit:not_sent" and rec["small"]["status"] == "dropped:unit_not_sent"


def test_singleton_over_budget_is_trimmed_and_emission_continues():
    # singletons keep today's rule (operator 2026-11-05): leading sentences, then the next unit is tried
    long_single = "First sentence here. " + "word " * 400 + "end."   # the second sentence alone exceeds the budget
    chunks = [ck("big", long_single), ck("h", "5.1 Decoctions", doc="d2", group="g"), ck("m1", "Short.", doc="d2", group="g")]
    knowledges, selected, rec = run(chunks, 170, [manifest("g", ["h", "m1"], anchor="m1")])
    assert rec["big"]["status"] == "trimmed"
    assert selected == ["big", "h", "m1"] and rec["g"]["status"] == "group:complete"


def _exact_case():
    chunks = [ck("h", "5.1 Decoctions", group="g"), ck("m1", "Boil the herbs for twenty minutes.", group="g")]
    groups = [manifest("g", ["h", "m1"], anchor="m1", title="Decoctions", number="5.1")]
    whole, _sel, _rec = run(chunks, 1_000_000, groups)
    return chunks, groups, cost(whole)


def test_group_exactly_at_budget_is_emitted():
    chunks, groups, exact = _exact_case()
    _k, selected, rec = run([dict(c) for c in chunks], exact, groups)
    assert selected == ["h", "m1"] and rec["g"]["status"] == "group:complete"


def test_group_one_token_over_stops():
    chunks, groups, exact = _exact_case()
    _k, selected, rec = run([dict(c) for c in chunks], exact - 1, groups)
    assert selected == [] and rec["g"]["status"] == "unit:not_sent"


def test_group_renders_one_header_then_member_blocks_in_flow_order_with_emitted_ids():
    # T5: one unit header (title, number, pages in reading order) on the first member's block; each member keeps
    # its own emitted-order ID, so the citation remap is unchanged
    chunks = [ck("single", "A ranked passage.", doc="d0"),
              ck("h", "5.1 Decoctions", group="g", page=190), ck("m1", "Boil.", group="g", page=191),
              ck("m2", "Strain.", group="g", page=191)]
    groups = [manifest("g", ["h", "m1", "m2"], anchor="m1", title="Decoctions", number="5.1")]
    knowledges, selected, _rec = run(chunks, 1_000_000, groups)
    assert selected == ["single", "h", "m1", "m2"] and ids(knowledges) == ["0", "1", "2", "3"]
    headers = [k for k in knowledges if "Section unit" in k]
    assert headers == [knowledges[1]]
    first_line = knowledges[1].strip().splitlines()[0]
    assert first_line.startswith("Section unit: Decoctions (5.1), pages 190, 191.") and "3 evidence blocks" in first_line
    assert knowledges[1].index("Section unit") < knowledges[1].index("ID: 1")
    assert [k.split("Content:\n")[-1] for k in knowledges[1:]] == ["5.1 Decoctions", "Boil.", "Strain."]


def test_no_sentence_trimming_inside_a_group():
    chunks = [ck("m1", "One. Two. Three.", group="g"), ck("m2", LONG, group="g")]
    whole, _s, _r = run([dict(c) for c in chunks], 1_000_000, [manifest("g", ["m1", "m2"])])
    _k, selected, rec = run(chunks, cost(whole) // 2, [manifest("g", ["m1", "m2"])])
    assert selected == [] and rec["g"]["status"] == "unit:not_sent"   # never a trimmed member, never a partial group


def test_without_groups_the_ordinary_path_is_unchanged():
    chunks = [ck("m1", "Same line.", group="g"), ck("m2", "Same line.", group="g")]
    _k, selected, rec = run(chunks, 1_000_000, None)
    assert selected == ["m1"] and rec["m2"]["status"] == "removed:duplicate_text" and "g" not in rec


# Output of kb_prompt at HEAD 08cafafaf (before invariant 231 slice A) for this fixed input; a caller without
# manifests (every non-chat caller) must keep it byte for byte.
TRIMMABLE = "First sentence. Second sentence. Third sentence that is long enough to trim. "
NO_GROUPS_INPUT = [ck("d", "Another document.", doc="d2"), ck("a", TRIMMABLE * 3),
                   ck("b", "Same line.", group="g"), ck("c", "Same line.", group="g")]
NO_GROUPS_HEAD = (
    ["\nID: 0\n├── Page: 20\n└── Content:\nAnother document.",
     "\nID: 1\n├── Page: 20\n└── Content:\n" + (TRIMMABLE * 2).strip()],
    ["d", "a"],
    {"c": "removed:per_doc_allowance", "d": "full", "a": "trimmed", "b": "dropped:budget"},
)


def test_kb_prompt_without_groups_is_byte_identical():
    knowledges, selected, rec = run([dict(c) for c in NO_GROUPS_INPUT], 75, None, separator="\n\n------\n\n")
    assert (knowledges, selected, {k: v["status"] for k, v in rec.items()}) == NO_GROUPS_HEAD
