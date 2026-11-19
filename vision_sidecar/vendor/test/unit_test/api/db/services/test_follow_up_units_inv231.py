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
"""Invariant 231, slice S-D: the next turn keeps a section group ONE evidence unit (plan §4.6a, pins N1-N21).

The persisted `SECTION_GROUP_KEY` is the membership map (D0); prior copies are marked `score_provenance: "prior"`
(D1, O-s) and the merge prefers the fresh copy's scores (D2, O-w); N1's cap and N3's two slices count units (D1, D3);
the prior evidence reaches every reader through one projection with two renderings (D5-D8, O-u, O-v). Each pin names
the mutation it kills."""
import importlib.util
import json
import logging
from pathlib import Path

import api.db.services.evidence_units as eu
import api.db.services.follow_up as fu
import api.db.services.section_evidence as se
from api.db.services.follow_up import ArtifactRef, FollowUpPlan
from common.token_utils import num_tokens_from_string
from rag.utils.sections import SECTION_GROUP_KEY

_spec = importlib.util.spec_from_file_location("span_fixtures", Path(__file__).with_name("test_section_span_evidence.py"))
span = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(span)

store = span.store  # the Qdrant-like stored-row fixture


def chunk(cid, gid=None, text=None, **extra):
    c = {"chunk_id": cid, "doc_id": "d", "content_with_weight": text if text is not None else f"{cid} text.", **extra}
    if gid:
        c[SECTION_GROUP_KEY] = gid
    return c


def plan(mode="local_expand", *, carry, must=(), refs=()):
    return FollowUpPlan(mode=mode, rewrite_query="q", skip_retrieval=False, pin_prior=not carry,
                        carry_prior_to_prompt=carry, hard_doc_ids=(), soft_doc_ids=(), must_include_chunk_ids=must,
                        must_include_image_ids=(), artifact_refs=refs, need_multimodal=False, reason="t",
                        fallback_intent="planner")


def ids(chunks):
    return [c["chunk_id"] for c in chunks]


def sentences(word, n):
    return " ".join(f"{word} sentence number {i} carries its own words." for i in range(n))


# --- D0 membership map -------------------------------------------------------------------------------------------

def test_member_of_by_key_value_unkeyed_chunk_is_its_own_unit():
    # N1. a and b share the key but sit apart (a fresh chunk merged between them). Mutation: key by run adjacency →
    # the split member counts as a unit of its own → 3 units → fails
    selected = [chunk("a", "g"), chunk("x"), chunk("b", "g")]
    prior, member_of = eu.membership_map(selected)
    assert prior == {"g": ["a", "b"]} and member_of == {"a": "g", "b": "g"}
    assert fu._unit_count(selected, member_of) == 2
    assert ids(fu._admit_by_units(selected, member_of, 1)) == ["a", "b"]


def test_ledger_reconstruction_is_its_own_unit_in_the_membership_map():
    # N9. A prior member whose stored chunk is gone comes back as the ledger reconstruction: it carries
    # `page_num_int` (RFC §3.1 corrected) but no key, so it is its own unit. Mutation: give it its old key → it rides
    # in a's unit under a 1-unit cap → fails
    state = {"selected_chunks": [chunk("a", "g"), chunk("b", "g")],
             "evidence_ledger": [{"index": 0, "doc_id": "d", "chunk_id": "a", "text": "a", "artifact_labels": ["Figure 1"]},
                                 {"index": 1, "doc_id": "d", "chunk_id": "gone", "page_num": 4, "text": "g",
                                  "artifact_labels": ["Figure 1"]}]}
    p = plan(carry=True, refs=(ArtifactRef(kind="figure", label="Figure 1"),))
    one = fu.resolve_plan_prior_chunks(p, state, max_chunks=1)
    assert ids(one) == ["a"]
    two = fu.resolve_plan_prior_chunks(p, state, max_chunks=2)
    assert ids(two) == ["a", "gone"]
    assert SECTION_GROUP_KEY not in two[1] and two[1]["page_num_int"] == 4
    assert all(c["score_provenance"] == "prior" for c in two)


# --- D1 N1 mark and cap ------------------------------------------------------------------------------------------

def test_prior_only_copy_marked_prior_values_kept():
    # N4 (O-s). Mutation: drop the mark → fails; zero a value → fails
    state = {"selected_chunks": [chunk("a", similarity=0.7, vector_similarity=0.6, term_similarity=0.5,
                                       score_provenance="fresh")]}
    (copy,) = fu.resolve_plan_prior_chunks(plan(carry=True), state, max_chunks=4)
    assert copy["score_provenance"] == "prior"
    assert (copy["similarity"], copy["vector_similarity"], copy["term_similarity"]) == (0.7, 0.6, 0.5)
    assert state["selected_chunks"][0]["score_provenance"] == "fresh"       # the persisted dict is not written


def test_n1_cap_counts_units_reuse_mode_lifted():
    # N5 (N1 site). Mutation: restore `matched[:cap]` → the group is cut after b → fails
    state = {"selected_chunks": [chunk("a", "g"), chunk("b", "g"), chunk("c", "g"), chunk("s"), chunk("t")],
             "cited_indices": [4]}
    assert ids(fu.resolve_plan_prior_chunks(plan(carry=True), state, max_chunks=2)) == ["a", "b", "c", "s"]
    # reuse: the cap lifts to the units of the cited union, so everything matched is kept
    assert ids(fu.resolve_plan_prior_chunks(plan("reuse", carry=False), state, max_chunks=1)) == ["a", "b", "c", "s", "t"]


def test_no_sibling_expansion_unit_counts_once_reuse_lifted():
    # N8. One member matched → only that member returns; its unit counts once. Mutation: expand siblings → a, c
    # appear → fails
    state = {"selected_chunks": [chunk("a", "g"), chunk("b", "g"), chunk("c", "g"), chunk("s")], "cited_indices": [1]}
    assert ids(fu.resolve_plan_prior_chunks(plan(carry=True, must=("b",)), state, max_chunks=1)) == ["b"]
    assert ids(fu.resolve_plan_prior_chunks(plan("reuse", carry=False, must=("b",)), state, max_chunks=1)) == ["b"]


# --- D2 merge precedence -----------------------------------------------------------------------------------------

def test_duplicate_precedence_carry_fresh_position_fresh_scores_prior_tag():
    # N2. Mutation: keep the prior copy's tag off → fails; keep the prior scores → fails
    state = {"selected_chunks": [chunk("b", similarity=0.9, term_similarity=0.8)]}
    fresh = [chunk("x", similarity=0.5), chunk("b", similarity=0.3, vector_similarity=0.2)]
    out = fu.enforce_follow_up_prompt_candidates(fresh, plan(carry=True), state, max_chunks=4)
    assert ids(out) == ["x", "b"]
    b = out[1]
    assert (b.get("similarity"), b.get("vector_similarity"), b.get("term_similarity")) == (0.3, 0.2, None)
    assert b["score_provenance"] == "fresh" and b.get("_carried") is True


def test_duplicate_precedence_pinned_prior_position_fresh_scores():
    # N3. Mutation: keep the prior scores → fails; keep the fresh position → fails
    state = {"selected_chunks": [chunk("b", similarity=0.9)]}
    fresh = [chunk("x", similarity=0.5), chunk("b", similarity=0.3)]
    out = fu.enforce_follow_up_prompt_candidates(fresh, plan(carry=False), state, max_chunks=4)
    assert ids(out) == ["b", "x"]
    assert out[0]["similarity"] == 0.3 and out[0]["score_provenance"] == "fresh" and out[0].get("_pinned") is True


def test_reuse_turn_prior_copies_on_both_sides_stay_prior():
    # N21 (O-w). On the reuse turn the "fresh" list holds N1 copies too (one with a stale tag). Mutation:
    # discriminate by list position or by tag → a prior turn's score is relabelled fresh → fails
    state = {"selected_chunks": [chunk("b", similarity=0.9)]}
    p = plan("reuse", carry=False, must=("b",))
    reuse_kbinfos = [{**c, "_carried": True} for c in fu.resolve_plan_prior_chunks(p, state, max_chunks=4)]
    out = fu.enforce_follow_up_prompt_candidates(reuse_kbinfos, p, state, max_chunks=4)
    assert ids(out) == ["b"] and out[0]["score_provenance"] == "prior" and out[0]["similarity"] == 0.9
    carried = fu.carry_forward_prior_chunks(reuse_kbinfos, plan("reuse", carry=True, must=("b",)), state, max_chunks=4)
    assert carried[0]["score_provenance"] == "prior"


# --- D3 / D4 admission by unit count -----------------------------------------------------------------------------

def test_admission_counts_units_at_both_enforcement_slices():
    # N5 (N3 sites). Mutation: restore a prefix slice → a unit is cut → fails
    carry_state = {"selected_chunks": [chunk("a", "g"), chunk("b", "g"), chunk("c", "g"), chunk("s")]}
    out = fu.enforce_follow_up_prompt_candidates([chunk("f1")], plan(carry=True), carry_state, max_chunks=1)
    assert ids(out) == ["f1", "a", "b", "c"]                         # N1 admits 1 unit; today: [f1, a]
    pinned_state = {"selected_chunks": [chunk("a", "g"), chunk("b", "g"), chunk("c", "g")]}
    out = fu.enforce_follow_up_prompt_candidates([chunk("x"), chunk("y"), chunk("c")],
                                                 plan(carry=False, must=("a",)), pinned_state, max_chunks=2)
    assert ids(out) == ["a", "x", "c"]                               # today: [a, x]
    # carry-forward (D4) has no cut; it shares the merge and keeps every chunk
    carried = fu.carry_forward_prior_chunks([chunk("f1")], plan(carry=True), carry_state, max_chunks=4)
    assert ids(carried) == ["f1", "a", "b", "c", "s"]


def test_both_returns_end_on_a_unit_boundary():
    # N7. Every unit present in the merge is kept whole at both returns. Mutation: restore `merged[:` at the pinned
    # return only → c (a's unit) is cut → fails
    state = {"selected_chunks": [chunk("a", "g"), chunk("b", "g"), chunk("c", "g"), chunk("s")]}
    _, member_of = eu.membership_map(state["selected_chunks"])
    cases = [(plan(carry=True), [chunk("f1"), chunk("f2"), chunk("f3")], 1),
             (plan(carry=False, must=("a",)), [chunk("x"), chunk("y"), chunk("c")], 2)]
    for p, fresh, max_chunks in cases:
        prior = fu.resolve_plan_prior_chunks(p, state, max_chunks=max_chunks)
        merged = fu._merge_chunk_lists_local(fresh, prior) if p.carry_prior_to_prompt else fu._merge_chunk_lists_local(prior, fresh)
        out = fu.enforce_follow_up_prompt_candidates(fresh, p, state, max_chunks=max_chunks)
        in_merge = {cid for cid in ids(merged) if member_of.get(cid) == "g"}
        kept = {cid for cid in ids(out) if member_of.get(cid) == "g"}
        assert in_merge and kept in (set(), in_merge)               # the unit whole, or not at all
    assert ids(out) == ["a", "x", "c"]


def test_unit_admission_is_a_superset_of_the_chunk_prefix():
    # N5b. Groupless lists: identical to today's slice. Mutation: count chunks → fewer kept on the group case
    # (test_admission_counts_units…) → fails; drop the legacy-prefix clause → x dropped below → fails
    state = {"selected_chunks": [chunk(f"p{i}") for i in range(4)]}
    fresh = [chunk(f"f{i}") for i in range(5)]
    for carry, max_chunks in [(True, 1), (True, 3), (False, 2), (False, 6)]:
        prior = fu.resolve_plan_prior_chunks(plan(carry=carry), state, max_chunks=max_chunks)
        merged = fu._merge_chunk_lists_local(fresh, prior) if carry else fu._merge_chunk_lists_local(prior, fresh)
        today = merged[: max_chunks + min(len(prior), 2)] if carry else merged[: max(max_chunks, len(prior))]
        out = fu.enforce_follow_up_prompt_candidates(fresh, plan(carry=carry), state, max_chunks=max_chunks)
        assert ids(out) == ids(today)
    # sol F3: two id-less priors share one identity; they collapse in the merge but count twice in today's limit
    idless = {"doc_id": "d", "content_with_weight": "same body"}
    state = {"selected_chunks": [dict(idless), dict(idless)]}
    out = fu.enforce_follow_up_prompt_candidates([chunk("x")], plan(carry=False), state, max_chunks=1)
    assert ids([c for c in out if "chunk_id" in c]) == ["x"] and len(out) == 2


def test_fresh_bx_persisted_abc_carry_and_pinned(store):
    # N6, §3.1 worked case. Persisted unit [a, b, c] (stale prior scores 0.9); fresh [b 0.8, x 0.6]. Carry merges
    # [b, x, a, c], pinned [a, b, c, x]; both assemble to [a, b, c, x] scored by b (D9 ignores the stale 0.9).
    # Mutation: pinned keeps the fresh position → [b, x, a, c] → fails; read the prior score → ranked_by a → fails
    rows = [span.row("a", 1, 1, "Alpha"), span.row("b", 1, 2, "alpha body"), span.row("c", 2, 3, "more alpha"),
            span.row("x", 2, 4, "alpha tail"), span.row("hB", 3, 10, "Beta")]
    store(rows)
    nodes = [span.node(0, "Alpha", 1, 1), span.node(1, "Beta", 1, 3)]
    state = {"selected_chunks": [{**span.ranked(r), SECTION_GROUP_KEY: "g", "similarity": 0.9} for r in rows[:3]]}
    for carry, merged_order in [(True, ["b", "x", "a", "c"]), (False, ["a", "b", "c", "x"])]:
        fresh = [{**span.ranked(rows[1]), "similarity": 0.8}, {**span.ranked(rows[3]), "similarity": 0.6}]
        out = fu.enforce_follow_up_prompt_candidates(fresh, plan(carry=carry), state, max_chunks=2)
        assert ids(out) == merged_order
        package, manifests, _o = se.assemble_groups_sync(out, [], span.Catalog({"d": span.outlined(nodes)}))
        assert ids(package) == ["a", "b", "c", "x"]
        assert [(m["members"], m["ranked_score"], m["ranked_by"]) for m in manifests] == [(["a", "b", "c", "x"], 0.8, "b")]


# --- D9 ranked_score honours the mark ----------------------------------------------------------------------------

def test_group_of_prior_members_is_unscored_and_qualifies_by_tag():
    # N18. Mutation: read the stale value → the group scores 0.05, below the threshold → 1 qualifying → fails
    prior = [chunk("a", "g", similarity=0.05, score_provenance="prior"),
             chunk("b", "g", similarity=0.05, score_provenance="prior")]
    assert eu.ranked_score(prior, ["a", "b"]) == (None, None)
    package = prior + [chunk("s1", similarity=0.9)]
    units = eu.evidence_units(package, [{"id": "g", "members": ["a", "b"], "anchor": "a",
                                         "ranked_score": eu.ranked_score(prior, ["a", "b"])[0]}])
    assert [u.scored for u in units] == [False, True]
    assert eu.qualifying_units(units, ceiling=10, min_relative=0.5) == 2


# --- D5 projection -----------------------------------------------------------------------------------------------

GROUNDED = ("[Evidence 9] beta block. ------ [Evidence 7] alpha block. ------ [Evidence 3] single block. ------ "
            "[Evidence 5] orphan block.")


def grounded_state():
    return {"selected_chunks": [chunk("a", "g", docnm_kwd="Doc", page_num_int=[2]), chunk("b", "g", page_num_int=[3]),
                                chunk("s")],
            "evidence_ledger": [{"index": 7, "chunk_id": "a"}, {"index": 9, "chunk_id": "b"},
                                {"index": 3, "chunk_id": "s"}, {"index": 5, "chunk_id": "zz"}],
            "used_excerpts": GROUNDED}


def test_projection_joins_blocks_through_ledger_chunk_id():
    # N10. [Evidence 9] and [Evidence 7] are b and a by the ledger (positions 9 and 7 do not exist). Mutation: join
    # by position → every block unmapped → fails
    view, _summary, excerpts = fu.evidence_units_projection(grounded_state())
    assert [(u["kind"], u["member_ids"]) for u in view[:2]] == [("group", ["a", "b"]), ("singleton", ["s"])]
    assert "beta block" in view[0]["text"] and "alpha block" in view[0]["text"]
    assert view[0]["title"] == "Doc" and view[0]["pages"] == [2, 3]
    assert excerpts == GROUNDED                                      # uncompacted: the persisted string itself


def test_block_absent_from_selected_chunks_is_unmapped_projection_unit():
    # N11. Mutation: drop the block → fails
    view, _s, _e = fu.evidence_units_projection(grounded_state())
    assert view[-1]["kind"] == "unmapped" and view[-1]["member_ids"] == [] and "orphan block" in view[-1]["text"]


def test_summary_without_groups_is_summarize_chunks_byte_for_byte():
    # N14b. Mutation: sentence-cut a singleton → fails
    chunks = [chunk("a", text=sentences("alpha", 20)), chunk("b", text=""), chunk("c", text="short."),
              chunk("d", text=sentences("delta", 5))]
    assert fu._summarize_units(chunks) == fu._summarize_chunks(chunks)
    assert fu._summarize_units(chunks[2:]) == fu._summarize_chunks(chunks[2:])
    # a group past the first 3 units does not change the summary
    tail_group = chunks + [chunk("g1", "g"), chunk("g2", "g")]
    assert fu._summarize_units(tail_group) == fu._summarize_chunks(tail_group)


def test_excerpts_without_groups_is_the_normalised_used_excerpts():
    # N14b. Mutation: re-join the stripped blocks → separator bytes differ (these blocks carry no rule) → fails
    state = {"selected_chunks": [chunk("s"), chunk("t")], "evidence_ledger": [{"index": 1, "chunk_id": "s"},
                                                                             {"index": 2, "chunk_id": "t"}],
             "used_excerpts": "Lead-in.\n[Evidence 1]  s   body.\n\n[Evidence 2] t body."}
    _view, _summary, excerpts = fu.evidence_units_projection(state)
    assert excerpts == fu._normalize_text(state["used_excerpts"])


def group_state(**extra):
    chunks = [chunk("a", "g", text=sentences("alpha", 12) + " zebraword ends alpha.", docnm_kwd="Mandragora Compendium",
                    page_num_int=[3]),
              chunk("b", "g", text="beta body.", page_num_int=[4]), chunk("c", "g", text="gamma body.", page_num_int=[4]),
              chunk("s", text="single body.")]
    return {"selected_chunks": chunks, **extra}


def test_text_prior_view_whole_cited_units():
    # (D5, sol F1) only b cited → the whole unit a, b, c; s not cited. Mutation: filter before forming units → a, c
    # lost → fails
    view, _summary, excerpts = fu.evidence_units_projection(group_state(cited_indices=[1], used_excerpts="stale"))
    assert [u["member_ids"] for u in view] == [["a", "b", "c"]]
    assert "zebraword" in excerpts and "gamma body" in excerpts and "single body" not in excerpts


# --- D7 readers --------------------------------------------------------------------------------------------------

def test_reader_build_conversation_context():
    # N14. Mutation: read `_summarize_chunks` → no unit header → fails
    state = group_state()
    context = fu.build_conversation_context(messages=[{"role": "user", "content": "q"}], prior_turn_state=state)
    assert context["evidence_summary"] == fu._normalize_text(fu._summarize_units(state["selected_chunks"]))
    assert "Mandragora Compendium" in context["evidence_summary"]


def test_reader_conversation_context_text_takes_projection_not_raw_excerpts():
    # N14/N15 (continuation reader). Mutation: read the raw `used_excerpts` → no zebraword → fails
    text = fu._conversation_context_text({}, group_state(cited_indices=[1], used_excerpts="stale"))
    assert "zebraword" in text and "stale" not in text


def test_reader_fresh_plan_override_reason():
    # N14. The query's terms meet the prior evidence only in the unit header (the document). Mutation: read the raw
    # summary → no overlap → "topic_shift_low_overlap" → fails
    question = "mandragora compendium tinctures dosage"
    messages = [{"role": "user", "content": "root extraction methods overview"}, {"role": "user", "content": question}]
    p = FollowUpPlan(mode="local_expand", rewrite_query=question, skip_retrieval=False, pin_prior=True,
                     carry_prior_to_prompt=True, hard_doc_ids=(), soft_doc_ids=(), must_include_chunk_ids=(),
                     must_include_image_ids=(), artifact_refs=(), need_multimodal=False, reason="t")
    state = group_state()
    assert fu._fresh_plan_override_reason(plan=p, messages=messages, latest_question=question, prior_turn_state=state) is None
    raw = {"selected_chunks": [{k: v for k, v in c.items() if k != SECTION_GROUP_KEY} for c in state["selected_chunks"]]}
    assert fu._fresh_plan_override_reason(plan=p, messages=messages, latest_question=question,
                                          prior_turn_state=raw) == "topic_shift_low_overlap"


def test_reader_short_query_introduces_new_topic():
    # N14. Mutation: read the raw summary → "mandragora" is new → True → fails
    question = "what about mandragora?"
    messages = [{"role": "user", "content": "q"}, {"role": "user", "content": question}]
    assert fu._short_query_introduces_new_topic(messages=messages, latest_question=question,
                                                prior_turn_state=group_state()) is False


def test_reader_planner_prior_turn_summary():
    # N14 (O-x). Mutation: read the raw fields → empty summary / "stale" → fails
    summary = fu._planner_prior_turn_summary(group_state(cited_indices=[1], used_excerpts="stale"))
    assert "Mandragora Compendium" in summary["evidence_summary"]
    assert "zebraword" in summary["used_excerpts"] and "stale" not in summary["used_excerpts"]
    assert "member_ids" not in json.dumps(summary)


def test_reader_build_legacy_turn_state():
    # N14. Mutation: `_summarize_chunks` → no unit header → fails
    legacy = fu._build_legacy_turn_state({"chunks": group_state()["selected_chunks"]})
    assert "Mandragora Compendium" in legacy["evidence_summary"]


# --- D6 A5c compaction -------------------------------------------------------------------------------------------

def view_unit(gid, kind, text):
    return {"gid": gid, "kind": kind, "title": "", "pages": [], "member_ids": [gid], "text": text}


def test_a5c_exact_fit_and_one_over():
    # N16. Mutation: `<` for `<=` → the exact fit drops g2 → fails
    view = [view_unit("g1", "group", sentences("one", 3)), view_unit("g2", "group", sentences("two", 3))]
    exact = num_tokens_from_string(fu._render_units(view))
    assert fu._pack_prior_units(view, exact) == fu._render_units(view)
    assert fu._pack_prior_units(view, exact - 1) == fu._render_units(view[:1])


def test_a5c_group_stop_singleton_trim(caplog):
    # N17. A singleton that does not fit is trimmed to the remainder; the first group that does not fit stops
    # packing. Mutation: stop on a singleton → "" for the first case → fails
    view = [view_unit("s1", "singleton", sentences("solo", 40)), view_unit("g", "group", sentences("grp", 2)),
            view_unit("s2", "singleton", "late.")]
    out = fu._pack_prior_units(view, 60)
    assert out.startswith("solo sentence number 0") and out.endswith("...") and "grp" not in out and "late" not in out
    assert num_tokens_from_string(out) <= 60
    caplog.set_level(logging.INFO)
    stopped = fu._pack_prior_units([view_unit("g", "group", sentences("grp", 40)), view_unit("s", "singleton", "x.")], 60)
    assert stopped == "" and "unit:not_sent" in caplog.text


def big_context(evidence):
    return {"root_user_query": "q", "active_topic": "q", "running_summary": "", "evidence_summary": evidence,
            "recent_messages": [], "active_terms": []}


def test_compaction_drops_group_units_whole_trims_singletons_rerenders():
    # N12. Mutation: trim inside a group unit → part of g appears → fails
    view = [view_unit("s0", "singleton", "lead body."), view_unit("g", "group", sentences("grp", 80)),
            view_unit("s2", "singleton", "tail body.")]
    context = big_context(fu._render_units(view))
    out = fu._compact_conversation_context(context, 320, units_view=view)
    assert out["evidence_summary"] == "lead body."
    assert "units_view" not in out and "member_ids" not in json.dumps(out)


def test_compaction_without_group_units_is_todays_trim_byte_for_byte():
    # N12b. Mutation: always unit-pack → the view's bytes replace the string → fails
    view = [view_unit("s0", "singleton", "view-only " + sentences("solo", 80))]
    context = big_context(sentences("string", 80))
    assert fu._compact_conversation_context(context, 320, units_view=view) == fu._compact_conversation_context(context, 320)
    assert fu._compact_conversation_context(context, 320, units_view=None) == fu._compact_conversation_context(context, 320)


def test_context_and_turn_state_have_no_units_view_and_token_count_equals_string():
    # N13 (R4). Mutation: store the view in `context` → member_ids in the JSON → fails
    state = grounded_state()
    context = fu.build_conversation_context(messages=[{"role": "user", "content": "q"}], prior_turn_state=state,
                                            max_tokens=80)
    assert set(context) == {"root_user_query", "active_topic", "running_summary", "evidence_summary",
                            "recent_messages", "active_terms"}
    assert "member_ids" not in json.dumps(context)
    assert fu._conversation_context_token_count(context) == num_tokens_from_string(
        json.dumps(context, ensure_ascii=False, sort_keys=True))
    turn = fu.build_turn_state(plan=plan(carry=True), user_query="q", retrieval_query="q", selection_mode="ranked",
                               selected_chunks=state["selected_chunks"], selected_doc_aggs=[], cited_indices=[0],
                               conversation_context=context)
    assert "member_ids" not in json.dumps(turn, default=str) and "units_view" not in turn


# --- D8 text-turn excerpt ----------------------------------------------------------------------------------------

def test_text_turn_used_excerpts_whole_cited_units_and_summary_when_uncited():
    # N19 (sol F1, F2). Mutations: keep `_summarize_chunks` → zebraword cut → fails; filter before forming units →
    # a, c lost → fails; rebuild the uncited view from the whole selection on reload → whole text → fails
    selected = group_state()["selected_chunks"]
    cited = fu.build_turn_state(plan=plan(carry=True), user_query="q", retrieval_query="q", selection_mode="ranked",
                                selected_chunks=selected, selected_doc_aggs=[], cited_indices=[1])
    assert "zebraword" in cited["used_excerpts"] and "gamma body" in cited["used_excerpts"]
    assert "single body" not in cited["used_excerpts"]
    assert cited["evidence_summary"] == fu._summarize_units(selected)
    uncited = fu.build_turn_state(plan=plan(carry=True), user_query="q", retrieval_query="q", selection_mode="ranked",
                                  selected_chunks=selected, selected_doc_aggs=[])
    summary = fu._normalize_text(fu._summarize_units(selected))
    assert uncited["used_excerpts"] == summary and "zebraword" not in summary
    reloaded = fu.load_prior_turn_state({"turn_state": uncited})
    context = fu.build_conversation_context(messages=[{"role": "user", "content": "q"}], prior_turn_state=reloaded)
    assert context["evidence_summary"] == summary
    assert fu._planner_prior_turn_summary(reloaded)["used_excerpts"] == summary
