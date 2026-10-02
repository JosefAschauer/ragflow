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
"""Invariant 162: kb_prompt(groups=...) emits a section group whole or not at all."""
import pytest

from rag.utils.sections import SECTION_GROUP_KEY

LONG = "Pour another 200 ml of cold water onto the herbs and cook for 20 minutes. " * 3


@pytest.fixture(autouse=True)
def _no_metadata(monkeypatch):
    from api.db.services import doc_metadata_service, document_service

    monkeypatch.setattr(document_service.DocumentService, "get_by_ids", classmethod(lambda cls, ids: []))
    monkeypatch.setattr(doc_metadata_service.DocMetadataService, "get_document_metadata", classmethod(lambda cls, i: {}))


def ck(cid, text, doc="d1", group=None):
    chunk = {"chunk_id": cid, "doc_id": doc, "content_with_weight": text, "page_num_int": [20]}
    if group:
        chunk[SECTION_GROUP_KEY] = group
    return chunk


def run(chunks, budget, groups, **kw):
    from rag.prompts.generator import kb_prompt

    emission = []
    knowledges, selected = kb_prompt({"chunks": chunks}, budget, return_chunks=True, budget_is_exact=True,
                                     emission_out=emission, groups=groups, **kw)
    return knowledges, [c["chunk_id"] for c in selected], {e["id"]: e["status"] for e in emission}


def test_group_is_one_allowance_unit_and_never_text_deduped():
    chunks = [ck("h", "5.1 Decoctions", group="g"), ck("m1", "Same line.", group="g"), ck("m2", "Same line.", group="g"),
              ck("other", "Another passage of the same book.")]
    knowledges, selected, status = run(chunks, 1_000_000, [{"id": "g", "anchor": None}], max_chunks_per_doc=1)
    assert selected == ["h", "m1", "m2"]                               # the repeated line is still section text
    assert status["g"] == "group:complete" and status["other"] == "removed:per_doc_allowance"
    assert [k.split("\n")[1] for k in knowledges] == ["ID: 0", "ID: 1", "ID: 2"]


def test_over_budget_group_emits_nothing_and_its_anchor_competes_alone():
    chunks = [ck("h", "5.1 Decoctions", group="g"), ck("m1", LONG, group="g"), ck("anchor", "Place the dry herbs.", group="g")]
    _k, selected, status = run(chunks, 120, [{"id": "g", "anchor": "anchor"}])
    assert status["g"] == "group:over_budget"
    assert selected == ["anchor"] and status["anchor"] == "full"
    assert status["h"] == status["m1"] == "dropped:group_over_budget"


def test_no_sentence_trimming_inside_a_group():
    from rag.prompts.generator import kb_prompt

    chunks = [ck("m1", "One. Two. Three.", group="g"), ck("m2", LONG, group="g")]
    whole = sum(len(k) for k in kb_prompt({"chunks": chunks}, 1_000_000, budget_is_exact=True, groups=[{"id": "g"}]))
    _k, selected, status = run(chunks, max(1, whole // 4 - 30), [{"id": "g", "anchor": None}])
    assert selected == [] and status["g"] == "group:over_budget"      # never a trimmed member, never a partial group


def test_without_groups_the_ordinary_path_is_unchanged():
    chunks = [ck("m1", "Same line.", group="g"), ck("m2", "Same line.", group="g")]
    _k, selected, status = run(chunks, 1_000_000, None)
    assert selected == ["m1"] and status["m2"] == "removed:duplicate_text" and "g" not in status
