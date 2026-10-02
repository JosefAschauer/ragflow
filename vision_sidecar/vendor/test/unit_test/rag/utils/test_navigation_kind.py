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
"""Invariant 160: navigation content (TOC / back-of-book index) points at content, it is not content."""
import logging

import pytest

from rag.utils.navigation_backfill import plan_vision_stamps, prove_and_match, replayed_tables
from rag.utils.vision_rag import NAVIGATION_KIND_FIELD, VISION_SOURCE_CHUNK_IDS_FIELD, is_navigation_chunk, stamp_navigation_units

NAV = {NAVIGATION_KIND_FIELD: "document_index"}


# --- parse -> chunk -----------------------------------------------------------------------------

def test_tokenize_table_carries_the_navigation_label_only_when_present():
    from rag.nlp import tokenize_table

    nav = (((None, "<table><tr><td>Decoctions, 11</td></tr></table>"), [(9, 0, 10, 0, 10)], {"navigation_kind": "document_index"}))
    data = (((None, "<table><tr><td>Huang Lian 6 g</td></tr></table>"), [(19, 0, 10, 0, 10)], {}))
    chunks = tokenize_table([nav, data], {}, True)
    assert chunks[0][NAVIGATION_KIND_FIELD] == "document_index"
    assert NAVIGATION_KIND_FIELD not in chunks[1]


# --- vision units ---------------------------------------------------------------------------------

def _unit(*sources):
    return {VISION_SOURCE_CHUNK_IDS_FIELD: list(sources)}


def test_vision_unit_is_navigation_only_when_every_source_chunk_is():
    chunks = [{"id": "n1", **NAV}, {"id": "n2", **NAV}, {"id": "c1"}]
    region, page_nav, page_mixed, page_empty, page_unknown = _unit("n1"), _unit("n1", "n2"), _unit("n1", "c1"), _unit(), _unit("zz")
    stamped = stamp_navigation_units([region, page_nav, page_mixed, page_empty, page_unknown], chunks)
    assert stamped == 2
    assert region[NAVIGATION_KIND_FIELD] == page_nav[NAVIGATION_KIND_FIELD] == "document_index"
    # a mixed nav+content page, a page without chunks, and a page the layout model missed stay unmarked
    for unit in (page_mixed, page_empty, page_unknown):
        assert NAVIGATION_KIND_FIELD not in unit


def test_is_navigation_chunk_ignores_non_dicts_and_empty_values():
    assert is_navigation_chunk({**NAV})
    assert not is_navigation_chunk({NAVIGATION_KIND_FIELD: ""})
    assert not is_navigation_chunk("text")
    assert not is_navigation_chunk(None)


# --- retrieval ------------------------------------------------------------------------------------

def test_store_exclusion_composes_with_the_group_exclusion_and_caller_filter():
    from rag.nlp.search import Dealer

    composed = Dealer._exclude_navigation_points(Dealer._exclude_group_points({"exists": "compile_kwd"}))
    assert composed == {"exists": ["compile_kwd", "artifact_group_kind", NAVIGATION_KIND_FIELD]}
    assert Dealer._exclude_navigation_points(None) == {"exists": NAVIGATION_KIND_FIELD}
    # idempotent: composing twice never duplicates the field
    assert Dealer._exclude_navigation_points(composed) == composed


def test_candidate_guard_drops_navigation_and_logs(caplog):
    from rag.nlp.search import Dealer

    cands = [{"ranked_chunk": {"chunk_id": "a"}}, {"ranked_chunk": {"chunk_id": "b", **NAV}}, {"payload": {**NAV}}]
    with caplog.at_level(logging.WARNING):
        kept = Dealer._drop_navigation_candidates(cands)
    assert kept == [cands[0]]
    assert "2 navigation point(s)" in caplog.text


def test_ranked_chunk_carries_the_label_only_for_navigation_chunks():
    from rag.nlp.search import Dealer

    dealer = Dealer.__new__(Dealer)
    base = {"content_ltks": "x", "content_with_weight": "x", "kb_id": "kb"}
    assert NAVIGATION_KIND_FIELD not in dealer._build_ranked_chunk("c", dict(base), 1, 1, 1, None)
    assert dealer._build_ranked_chunk("c", {**base, **NAV}, 1, 1, 1, None)[NAVIGATION_KIND_FIELD] == "document_index"


def test_vision_payload_merge_keeps_the_navigation_label():
    from rag.nlp.search import Dealer

    dealer = Dealer.__new__(Dealer)
    merged = dealer._apply_vision_payload({"chunk_id": "p"}, {**NAV})
    assert merged[NAVIGATION_KIND_FIELD] == "document_index"


def test_parent_substitution_skips_a_navigation_parent():
    from types import SimpleNamespace

    from rag.nlp.search import Dealer

    dealer = Dealer.__new__(Dealer)
    dealer.dataStore = SimpleNamespace(get=lambda cid, idx, kbs: {"content_with_weight": "index", "doc_id": "d", "kb_id": "kb", **NAV})
    child = {"chunk_id": "c", "mom_id": "m", "kb_id": "kb", "content_ltks": "x", "similarity": 0.5}
    assert dealer.retrieval_by_children([child], ["t"]) == []


# --- prompt assembly (last line) --------------------------------------------------------------------

def test_kb_prompt_removes_navigation_chunks_and_reports_them(monkeypatch, caplog):
    import rag.prompts.generator as gen
    from api.db.services import document_service, doc_metadata_service

    monkeypatch.setattr(document_service.DocumentService, "get_by_ids", classmethod(lambda cls, ids: []))
    monkeypatch.setattr(doc_metadata_service.DocMetadataService, "get_document_metadata", classmethod(lambda cls, i: {}))
    chunks = [{"chunk_id": "c1", "doc_id": "d", "content_with_weight": "Place the dry herbs in a pot."},
              {"chunk_id": "n1", "doc_id": "d", "content_with_weight": "Decoctions, 11", **NAV}]
    emission = []
    with caplog.at_level(logging.WARNING):
        knowledge = gen.kb_prompt({"chunks": chunks}, 10_000, budget_is_exact=True, emission_out=emission)
    text = "\n".join(knowledge)
    assert "Place the dry herbs" in text and "Decoctions, 11" not in text
    assert {"id": "n1", "status": "removed:navigation", "kept_chars": 0, "total_chars": len("Decoctions, 11")} in emission
    assert "navigation chunk(s) reached prompt assembly" in caplog.text


# --- follow-up reuse --------------------------------------------------------------------------------

def test_follow_up_reuse_never_carries_a_navigation_chunk(monkeypatch):
    import api.db.services.follow_up as fu

    prior = [{"chunk_id": "c1", "content_with_weight": "recipe"}, {"chunk_id": "n1", "content_with_weight": "index", **NAV}]
    monkeypatch.setattr(fu, "resolve_plan_prior_chunks", lambda plan, state, max_chunks: prior)
    assert [c["chunk_id"] for c in fu._prior_evidence_chunks(object(), {}, max_chunks=4)] == ["c1"]


# --- backfill: identity replay + proof gate ----------------------------------------------------------

def _replay(ref, kind, pos, stored=True):
    return {ref: {"navigation_kind": kind, "position_int": [list(pos)], "stored": stored}}


def test_replayed_tables_use_the_stored_position_convention():
    tables = [(((None, "<table/>"), [(427, 63, 493, 46, 646)], {"docling_self_ref": "#/tables/7", "navigation_kind": "document_index"})),
              (((None, ""), [(10, 0, 1, 0, 1)], {"docling_self_ref": "#/tables/8"}))]
    assert replayed_tables(tables) == {
        "#/tables/7": {"navigation_kind": "document_index", "position_int": [[428, 63, 493, 46, 646]], "stored": True},
        # empty rows: tokenize_table never wrote a chunk, so the store is not expected to hold it
        "#/tables/8": {"navigation_kind": "", "position_int": [[11, 0, 1, 0, 1]], "stored": False},
    }


def test_proof_gate_rejects_a_replayed_table_missing_from_the_store():
    """Review finding: a partial replay must not pass on what it did reproduce — and a table the replay
    finds but the store lacks (the stored document drifted) fails the document too."""
    stored = [{"id": "i", "docling_self_ref": "#/tables/7", "position_int": [[428, 63, 493, 46, 646]]}]
    replay = {1: {**_replay("#/tables/7", "document_index", (428, 63, 493, 46, 646)),
                  **_replay("#/tables/9", "", (429, 1, 2, 3, 4))}}
    report = prove_and_match(stored, {"i": 1}, replay)
    assert not report["ok"] and report["navigation"] == {}
    assert report["mismatches"][0] == {"ref": "#/tables/9", "task": 1, "why": "replayed table not in the store"}
    # an empty-content replayed table is not expected in the store
    replay[1]["#/tables/9"]["stored"] = False
    assert prove_and_match(stored, {"i": 1}, replay)["ok"]


def test_proof_gate_marks_navigation_only_when_every_stored_table_is_reproduced():
    stored = [{"id": "i", "docling_self_ref": "#/tables/7", "position_int": [[428, 63, 493, 46, 646]]},
              {"id": "t", "docling_self_ref": "#/tables/2", "position_int": [[20, 1, 2, 3, 4]]},
              {"id": "p", "docling_self_ref": "#/pictures/1", "position_int": [[20, 0, 0, 0, 0]]}]
    task_of = {"i": 1, "t": 0, "p": 0}
    replay = {1: _replay("#/tables/7", "document_index", (428, 63, 493, 46, 646)), 0: _replay("#/tables/2", "", (20, 1, 2, 3, 4))}
    report = prove_and_match(stored, task_of, replay)
    assert report["ok"] and report["checked"] == 2  # pictures are not table identities
    assert report["navigation"] == {"i": "document_index"}


@pytest.mark.parametrize("task_of, replay, why", [
    ({"i": 1}, {1: _replay("#/tables/7", "document_index", (428, 63, 493, 46, 999))}, "position differs"),
    ({"i": 1}, {1: _replay("#/tables/8", "document_index", (428, 63, 493, 46, 646))}, "self_ref not reproduced"),
    ({}, {1: _replay("#/tables/7", "document_index", (428, 63, 493, 46, 646))}, "chunk not listed by any parse task"),
])
def test_proof_gate_fails_closed_on_any_identity_drift(task_of, replay, why):
    stored = [{"id": "i", "docling_self_ref": "#/tables/7", "position_int": [[428, 63, 493, 46, 646]]}]
    report = prove_and_match(stored, task_of, replay)
    assert not report["ok"] and report["navigation"] == {}
    assert why in {m["why"] for m in report["mismatches"]}


def test_backfill_vision_stamps_follow_the_ingestion_rule():
    text = [{"id": "n1"}, {"id": "n2"}, {"id": "c1"}]
    # keyed by (collection, point id): the same id may live in the per-KB AND the legacy collection
    points = {("kb_col", "region"): {VISION_SOURCE_CHUNK_IDS_FIELD: ["n1"]},
              ("legacy_col", "region"): {VISION_SOURCE_CHUNK_IDS_FIELD: ["n1"]},
              ("kb_col", "navpage"): {VISION_SOURCE_CHUNK_IDS_FIELD: ["n1", "n2"]},
              ("kb_col", "mixedpage"): {VISION_SOURCE_CHUNK_IDS_FIELD: ["n2", "c1"]}}
    assert plan_vision_stamps(points, text, {"n1": "document_index", "n2": "document_index"}) == {
        ("kb_col", "region"): "document_index", ("legacy_col", "region"): "document_index",
        ("kb_col", "navpage"): "document_index"}
