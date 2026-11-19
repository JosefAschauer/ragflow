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
"""Invariant 231, slice A: a section group is ONE evidence unit (units, scoring, join helpers, G28 packing and the
assembly cells of RFC §13). One pin per cell; each names the mutation it kills."""
import importlib.util
import logging
from pathlib import Path

import pytest

import api.db.services.evidence_units as eu
import api.db.services.section_evidence as se
from api.db.services.follow_up import EvidenceLedger
from rag.utils.sections import SECTION_GROUP_KEY

_spec = importlib.util.spec_from_file_location("span_fixtures", Path(__file__).with_name("test_section_span_evidence.py"))
span = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(span)

store = span.store  # the Qdrant-like stored-row fixture


def chunk(cid, gid=None, **extra):
    c = {"chunk_id": cid, "doc_id": "d", "content_with_weight": cid, **extra}
    if gid:
        c[SECTION_GROUP_KEY] = gid
    return c


def scored(row, sim, **extra):
    return {**span.ranked(row), "similarity": sim, **extra}


# --- D2 unit formation -------------------------------------------------------------------------------------------

def test_non_contiguous_members_degrade_to_singletons_at_error_level(caplog):
    # mutation: return the group anyway → one unit with indices (0, 2) → fails
    package = [chunk("a", "g"), chunk("x"), chunk("b", "g")]
    caplog.set_level(logging.ERROR)
    units = eu.evidence_units(package, [{"id": "g", "members": ["a", "b"], "anchor": "a", "ranked_score": 0.5}])
    assert [(u.kind, u.indices) for u in units] == [("singleton", (0,)), ("singleton", (1,)), ("singleton", (2,))]
    assert "unit:non_contiguous" in caplog.text and any(r.levelno == logging.ERROR for r in caplog.records)


def test_units_follow_package_order_with_kind_rank_and_members():
    package = [chunk("r1", "gr"), chunk("r2", "gr"), chunk("s"), chunk("a", "gs"), chunk("b", "gs"), chunk("o", "go")]
    manifests = [{"id": "gr", "members": ["r1", "r2"], "routed": True, "anchor": None, "ranked_score": None},
                 {"id": "gs", "members": ["a", "b"], "routed": False, "anchor": "b", "ranked_score": 0.7},
                 {"id": "go", "members": ["o"], "routed": False, "anchor": None, "ranked_score": None}]
    units = eu.evidence_units(package, manifests)
    assert [(u.id, u.kind, u.indices, u.rank, u.scored) for u in units] == [
        ("gr", "routed", (0, 1), 0, False), ("s", "singleton", (2,), 1, False),
        ("gs", "selected", (3, 4), 2, True), ("go", "overlap", (5,), 3, False)]
    assert units[2].member_ids == ("a", "b") and eu.unit_of(units, 4) is units[2]


# --- §3 scoring --------------------------------------------------------------------------------------------------

def test_ranked_score_is_max_over_owned_ranked_members(store):
    # x and y are both RANKED; the group grown from x places y as a STORED row (no scores). The unit score is y's
    # ranked 0.7, read from the candidates. Mutation: read from the package → y's stored row has no signal and
    # x's 0.4 wins → fails
    store(span.ROWS)
    candidates = [scored(span.ROWS[1], 0.4), scored(span.ROWS[2], 0.7)]
    package, manifests, _o = se.assemble_groups_sync(candidates, [], span.Catalog({"d": span.outlined(span.NODES)}))
    assert [m["members"] for m in manifests] == [["hA", "x", "y"]]
    assert (manifests[0]["ranked_score"], manifests[0]["ranked_by"]) == (0.7, "y")
    assert package[2] is not candidates[1] and eu.best_signal(package[2]) == 0.0    # the substituted 0.0 stored row


def test_routed_unscored_qualifies_by_tag():
    # mutation: treat an unscored unit as score 0 and drop it → 1 qualifying → fails
    package = [chunk("r1", "gr"), chunk("top", similarity=1.0), chunk("low", similarity=0.1)]
    units = eu.evidence_units(package, [{"id": "gr", "members": ["r1"], "routed": True, "ranked_score": None}])
    assert [u.scored for u in units] == [False, True, True]
    assert eu.qualifying_units(units, ceiling=10, min_relative=0.5) == 2


def test_overlap_scores_residual_members_only(store):
    # the residual group (anchor None) owns only z; x and y carry their score in the group that placed them.
    # Mutation: include already-placed members (the expected span) → the residual unit scores 0.9 → fails
    store(span.OVERLAP_ROWS)
    candidates = [scored(span.OVERLAP_ROWS[2], 0.3), scored(span.OVERLAP_ROWS[3], 0.9)]
    package, manifests, _o = se.assemble_groups_sync(candidates, [], span.Catalog({"d": span.outlined(span.OVERLAP_NODES)}))
    assert [(m["members"], m["anchor"]) for m in manifests] == [(["hA", "a1", "x", "y"], "x"), (["z"], None)]
    assert [(m["ranked_score"], m["ranked_by"]) for m in manifests] == [(0.9, "y"), (None, None)]
    units = eu.evidence_units(package, manifests)
    assert [(u.kind, u.scored) for u in units] == [("selected", True), ("overlap", False)]


def test_mixed_scored_and_unscored_units_rule():
    # threshold over SCORED units only; every unscored unit qualifies. Mutation: threshold over all units
    # (unscored as 0) → the unscored unit drops → fails
    units = eu.evidence_units(
        [chunk("g1", "g"), chunk("s1", similarity=0.9), chunk("s2", similarity=0.5), chunk("s3", similarity=0.2)],
        [{"id": "g", "members": ["g1"], "routed": True, "ranked_score": None}])
    assert eu.qualifying_units(units, ceiling=10, min_relative=0.5) == 3      # g, s1, s2
    assert eu.qualifying_units(units, ceiling=2, min_relative=0.5) == 2       # the ceiling clamps


def test_all_units_unscored_budget_is_ceiling():
    units = eu.evidence_units([chunk("p", score_provenance="prior", similarity=0.0), chunk("q")], [])
    assert [u.scored for u in units] == [False, False]
    assert eu.qualifying_units(units, ceiling=7, min_relative=0.5) == 7


# --- join helpers (support for F5, S-C/S-D) ----------------------------------------------------------------------

def test_unit_key_runs_from_selected_chunks():
    selected = [chunk("a", "g"), chunk("b", "g"), chunk("s"), chunk("c", "h"), chunk("t")]
    assert eu.unit_key_runs(selected) == [["a", "b"], ["s"], ["c"], ["t"]]


def test_join_grounded_block_by_ledger_chunk_id():
    # the package members sit at ledger indices [4, 5]; the compacted selected_chunks hold them at [0, 1].
    # Mutation: join by position (selected_chunks[4]) → "unmapped"/wrong unit → fails
    package = [chunk(f"p{i}") for i in range(4)] + [chunk("a", "g"), chunk("b", "g")]
    ledger = EvidenceLedger.from_prompt_chunks(package)
    selected = [chunk("a", "g"), chunk("b", "g"), chunk("p1")]
    assert eu.join_grounded_block(ledger, selected, 5) == ["a", "b"]
    assert eu.join_grounded_block(ledger, selected, 1) == ["p1"]
    assert eu.join_grounded_block(ledger, selected, 0) == "unmapped"


# --- G28 condensed fallback --------------------------------------------------------------------------------------

def _pack(blocks, units, limit):
    def tokens(kept, body):
        return len(eu._SEPARATOR.join(kept + [body]))

    def trim(kept, body):
        room = limit - len(eu._SEPARATOR.join(kept + [""]))
        sentences = body.split(". ")
        for n in range(len(sentences) - 1, 0, -1):
            prefix = ". ".join(sentences[:n]) + "."
            if len(prefix) <= room:
                return prefix, {"kept": n, "total": len(sentences)}
        return None, {}

    return eu.pack_condensed_blocks(blocks, units, limit=limit, cost=tokens, trim=trim)


def _g28_units():
    package = [chunk("s0"), chunk("a", "g"), chunk("b", "g"), chunk("s3")]
    return eu.evidence_units(package, [{"id": "g", "members": ["a", "b"], "anchor": "a", "ranked_score": 0.5}])


def test_condensed_fallback_packs_whole_group_or_stops():
    # image-locator blocks come first, text-only blocks after (today's order), so a mixed group's blocks are apart;
    # the unit's blocks go together at its first block. Mutation: trim a group block → a partial group → fails
    blocks = ["ID: 0\nshort", "ID: 1\n" + "A" * 40, "ID: 3\nlater", "ID: 2\n" + "B" * 40]
    kept, status = _pack(blocks, _g28_units(), 1_000)
    assert kept == [blocks[0], blocks[1], blocks[3], blocks[2]]
    assert status == {0: "in_answer_prompt", 1: "in_answer_prompt", 2: "in_answer_prompt", 3: "in_answer_prompt"}
    kept, status = _pack(blocks, _g28_units(), 60)
    assert kept == [blocks[0]]
    assert status == {0: "in_answer_prompt", 1: eu.NOT_SENT, 2: eu.NOT_SENT, 3: eu.NOT_SENT}


def test_condensed_packs_in_rank_order_not_block_order():
    # sol r1 #1: the fallback lists image-locator blocks first, so the lower-ranked image group h comes before the
    # higher-ranked text-only group g. Packing in block order would keep h, then stop at g: a lower-ranked unit in
    # g's place. In rank order g goes first, does not fit, and packing stops with nothing kept.
    # Mutation: pack in block order (no rank sort) → h kept → fails
    package = [chunk("a1", "g"), chunk("a2", "g"), chunk("b1", "h")]
    units = eu.evidence_units(package, [{"id": "g", "members": ["a1", "a2"], "anchor": "a1", "ranked_score": 0.9},
                                        {"id": "h", "members": ["b1"], "anchor": "b1", "ranked_score": 0.4}])
    blocks = ["ID: 2\nimage text", "ID: 0\n" + "A" * 40, "ID: 1\n" + "B" * 40]
    kept, status = _pack(blocks, units, 60)
    assert kept == [] and status == {0: eu.NOT_SENT, 1: eu.NOT_SENT, 2: eu.NOT_SENT}
    kept, _status = _pack(blocks, units, 1_000)
    assert kept == [blocks[1], blocks[2], blocks[0]]                       # rank order once anything is grouped


def test_overlapping_manifests_are_refused_not_looped(caplog):
    # sol r1 #2: assembly never shares a member between manifests; the helper refuses such a manifest (and never
    # loops on a repeated id). Mutation: drop the claimed-positions check → g2 replaces g1 at position 0 → fails
    caplog.set_level(logging.ERROR)
    package = [chunk("a", "g1"), chunk("b", "g1")]
    units = eu.evidence_units(package, [{"id": "g1", "members": ["a", "b"], "anchor": "a"},
                                        {"id": "g2", "members": ["a"], "anchor": "a"}])
    assert [(u.id, u.indices) for u in units] == [("g1", (0, 1))] and "unit:overlapping" in caplog.text
    units = eu.evidence_units(package, [{"id": "g", "members": ["b"], "anchor": "b"},
                                        {"id": "g", "members": ["a"], "anchor": "a"}])
    assert [(u.id, u.indices) for u in units] == [("g", (0,)), ("g", (1,))]


def test_condensed_singleton_prefix_trim_kept():
    # singletons keep today's rule: whole, else leading sentences, else skipped; packing continues after them
    long_single = "ID: 0\nFirst. " + "word " * 40 + "end."    # the second sentence alone exceeds the limit
    kept, status = _pack([long_single, "ID: 3\nok"], _g28_units(), 40)
    assert status == {0: "in_answer_prompt_trimmed", 3: "in_answer_prompt"} and kept == ["ID: 0\nFirst.", "ID: 3\nok"]


def test_condensed_group_exact_fit_and_one_over():
    blocks = ["ID: 1\n" + "A" * 20, "ID: 2\n" + "B" * 20]
    exact = len(eu._SEPARATOR.join(blocks))     # nothing kept before: the cost is the unit's body alone
    _kept, status = _pack(blocks, _g28_units(), exact)
    assert status == {1: "in_answer_prompt", 2: "in_answer_prompt"}
    _kept, status = _pack(blocks, _g28_units(), exact - 1)
    assert status == {1: eu.NOT_SENT, 2: eu.NOT_SENT}


# --- assembly cells (§3.1; prior members are ordinary candidates) ------------------------------------------------

PRIOR_NODES = [span.node(0, "Alpha", 1, 1), span.node(1, "Beta", 1, 3)]
PRIOR_ROWS = [span.row("a", 1, 1, "Alpha"), span.row("b", 1, 2, "alpha body"), span.row("c", 2, 3, "more alpha"),
              span.row("x", 2, 4, "alpha tail"), span.row("hB", 3, 10, "Beta")]


def test_prior_members_and_fresh_x_form_one_group_at_first_walk_position(store):
    # F2 worked case, carry mode: merged [b (fresh), x (fresh), a (prior), c (prior)]; a, b, c, x share the Alpha
    # span this turn → ONE contiguous group at b's slot, in flow order, scored by b. Mutation: append x after the
    # residual → [a, b, x, c] / two units → fails
    store(PRIOR_ROWS)
    prior = {"similarity": 0.0, "score_provenance": "prior", "_carried": True}
    candidates = [scored(PRIOR_ROWS[1], 0.8), scored(PRIOR_ROWS[3], 0.6),
                  scored(PRIOR_ROWS[0], 0.0, **prior), scored(PRIOR_ROWS[2], 0.0, **prior)]
    package, manifests, _o = se.assemble_groups_sync(candidates, [], span.Catalog({"d": span.outlined(PRIOR_NODES)}))
    assert [c["chunk_id"] for c in package] == ["a", "b", "c", "x"]
    assert [(m["members"], m["anchor"], m["ranked_score"], m["ranked_by"]) for m in manifests] == [
        (["a", "b", "c", "x"], "b", 0.8, "b")]
    assert [u.indices for u in eu.evidence_units(package, manifests)] == [(0, 1, 2, 3)]


CHAPTER_NODES = [span.node(0, "Chapter", 1, 1), span.node(1, "Alpha", 2, 1), span.node(2, "Beta", 2, 2),
                 span.node(3, "Next", 1, 3)]
CHAPTER_ROWS = [span.row("hC", 1, 1, "Chapter"), span.row("hA", 1, 2, "Alpha"), span.row("a1", 1, 3, "alpha body"),
                span.row("hB", 2, 4, "Beta"), span.row("b1", 2, 5, "beta body"), span.row("hN", 3, 10, "Next")]


def test_prior_routed_group_returns_as_segments(store):
    # the prior turn routed the whole Chapter; next turn its members are ordinary candidates (no routing), so each
    # comes back as its own heading segment, each whole. Mutation: re-form the whole routed section → fails
    store(CHAPTER_ROWS)
    prior = {"score_provenance": "prior", "_carried": True}
    candidates = [scored(r, 0.0, **prior) for r in CHAPTER_ROWS[:5]]
    package, manifests, _o = se.assemble_groups_sync(candidates, [], span.Catalog({"d": span.outlined(CHAPTER_NODES)}))
    assert [m["members"] for m in manifests] == [["hC"], ["hA", "a1"], ["hB", "b1"]]
    assert not any(m["routed"] for m in manifests)
    assert [c["chunk_id"] for c in package] == ["hC", "hA", "a1", "hB", "b1"]


def test_prior_member_without_stored_row_is_singleton(store):
    # a persisted member whose stored row is gone comes back reconstructed from the ledger (no page) and stays a
    # singleton (`no_stored_row`), unscored. Mutation: form a group from the reconstructed row → fails
    store(PRIOR_ROWS)
    ghost = {**EvidenceLedger.from_dicts([{"index": 0, "doc_id": "d", "chunk_id": "gone", "text": "t"}]).records[0].to_chunk(),
             "score_provenance": "prior", "_carried": True}
    package, manifests, outcomes = se.assemble_groups_sync([ghost], [], span.Catalog({"d": span.outlined(PRIOR_NODES)}))
    assert manifests == [] and [c["chunk_id"] for c in package] == ["gone"]
    assert [o["status"] for o in outcomes] == ["no_stored_row"]
    assert [(u.kind, u.scored) for u in eu.evidence_units(package, manifests)] == [("singleton", False)]


@pytest.mark.parametrize("value, expected", [({"similarity": "0.3", "term_similarity": 0.6}, 0.6),
                                             ({"similarity": 0.9, "term_similarity": 0.2}, 0.9), ({}, None),
                                             ({"vector_similarity": "n/a"}, None)])
def test_best_signal_reads_the_three_retrieval_signals(value, expected):
    assert eu.best_signal(value) == expected
