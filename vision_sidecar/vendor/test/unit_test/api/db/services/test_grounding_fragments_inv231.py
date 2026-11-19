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
"""Invariant 231, slice S-B (B1): fragment cutting, coverage, aggregation and the route validator (plan §4.4 rows
C1-C12, G1-G6, A1). One pin per row; each names the mutation it kills."""
import asyncio

import pytest

import api.db.services.grounding_fragments as gf
import api.db.services.grounding_waves as gw
from api.db.services.evidence_units import EvidenceUnit


def unit(uid, *indices, kind="selected"):
    return EvidenceUnit(id=uid, kind=kind, indices=tuple(indices), member_ids=tuple(f"c{i}" for i in indices),
                        expected_ids=(), rank=0, score=None, scored=False)


def spec(uid, *members, kind="crop"):
    return {"unit_id": uid, "members": members, "kind": kind, "image_id": f"img:{uid}:{members}"}


def words(items):
    return sum(len(text.split()) for _, text in items)


def sentences(n, size=2):
    """n sentences of `size` words each: canonical positions 0..n-1."""
    return " ".join(" ".join([f"s{k}"] + ["w"] * (size - 1)) + "." for k in range(n))


def cut(units, specs, texts, per_call=2, budget=100, origin="R1"):
    return gf.cut_fragments(units, specs, per_call, budget, member_text=texts, locator_cost=words, origin=origin)


def plan_of(fragments, positions, unit_members):
    return gf.FragmentPlan(fragments=list(fragments), positions=positions, unit_members=unit_members, oversized={},
                           locator_budget=100, locator_cost=words)


def frag(fid, uid, text=(), specs=(), status=gf.OK, origin="R1"):
    return gf.Fragment(fid=fid, unit_id=uid, ordinal=0, of=1, origin=origin, text=tuple(text),
                       specs=tuple((s, frozenset(ms)) for s, ms in specs), status=status)


def stub_call(rule, calls):
    async def call(fragment, uris):
        calls.append((fragment.fid, list(uris)))
        return rule(fragment)
    return call


def stub_load(fail=()):
    async def load(fragment):
        ok = [s for s, _ in fragment.specs if s not in fail]
        return gw.LoadedImages(uris=[f"data:{s}" for s in ok], specs=tuple(ok),
                               failed=tuple(s for s, _ in fragment.specs if s in fail))
    return load


def blocks_for_carried(fragment):
    return gf.CallOutcome(gf.OK, {m: f"block {m}" for m, _ in fragment.text})


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 5))


# --- C: cutting and coverage -------------------------------------------------------------------------------------

@pytest.mark.parametrize("children", [[(0, 2), (2, 4)], [(0, 1), (1, 2), (2, 4)]])
def test_coverage_over_positions_not_interval_keys(children):
    parent = frag("p", "g", text=[(0, (0, 4))], specs=[(0, {0})], status=gf.SUPERSEDED)
    kids = [frag(f"k{i}", "g", text=[(0, iv)], specs=[(0, {0})], status=gf.OK if iv[1] <= 2 else gf.ERROR)
            for i, iv in enumerate(children)]
    outcomes = {k.fid: gf.CallOutcome(k.status, {0: "b"} if k.status == gf.OK else {}) for k in kids}
    plan = plan_of([parent, *kids], {0: ["a.", "b.", "c.", "d."]}, {"g": (0,)})
    record = gf.aggregate([parent, *kids], outcomes, plan=plan, gate_armed=False, route="R2")
    member = record.units["g"].members[0]
    assert member.grounded == {0, 1}
    assert member.fallback_runs == ((2, 4),)
    assert record.fallback() == [("g", 0, (2, 4))]


def test_superseded_fragment_owns_no_atoms():
    parent = frag("p", "g", text=[(0, (0, 2))], specs=[(7, {0})], status=gf.SUPERSEDED)
    child = frag("k", "g", text=[(0, (0, 2))], specs=[(8, {0})], status=gf.OK)
    plan = plan_of([parent, child], {0: ["a.", "b."]}, {"g": (0,)})
    assert gf.coverage([parent, child]).specs == {8}
    record = gf.aggregate([parent, child], {"k": gf.CallOutcome(gf.OK, {0: "b"})}, plan=plan, gate_armed=False,
                          route="R2")
    unit_record = record.units["g"]
    assert [fid for fid, _ in unit_record.members[0].placed] == ["k"]
    assert unit_record.planned_specs == {8}
    assert ("p", gf.SUPERSEDED) in record.fragments


def test_unplanned_position_is_input_delivery_failure_with_own_fallback_run():
    texts = {0: "s0 w. " + " ".join(["x"] * 12) + ". s2 w.", 1: ""}
    plan = cut([unit("t", 0), unit("v", 1)], [spec("v", 1)], texts, budget=4)  # v: a loaded image call
    outcomes = {f.fid: gf.CallOutcome(gf.OK, {0: "b"}) for f in plan.fragments}
    for f in plan.fragments:
        f.status = gf.OK
    record = gf.aggregate(plan.fragments, outcomes, plan=plan, gate_armed=False, route="R2")
    member = record.units["t"].members[0]
    assert member.planned == {0, 2}
    assert member.unplanned_runs == ((1, 2),)
    assert record.input_delivery_failures == (("t", 0, (1, 2), gf.MEMBER_OVERSIZED),)
    assert ("t", 0, (1, 2)) in record.fallback()


def test_image_fragment_text_overflow_moves_to_text_fragments_and_record_says_where():
    texts = {0: sentences(2), 1: sentences(3)}
    plan = cut([unit("g", 0, 1)], [spec("g", 0, 1)], texts, budget=6)
    image, text = plan.fragments
    assert image.specs and image.text == ((0, (0, 2)),)
    assert not text.specs and text.text == ((1, (0, 3)),)
    for f in plan.fragments:
        f.status = gf.OK
    record = gf.aggregate(plan.fragments, {f.fid: blocks_for_carried(f) for f in plan.fragments}, plan=plan,
                          gate_armed=False, route="R2")
    members = record.units["g"].members
    assert members[0].planned == {0, 1} and members[1].planned == {0, 1, 2}
    assert members[1].placed == ((text.fid, (0, 3)),)


def test_text_fragments_cut_at_member_then_interval_boundaries():
    texts = {0: sentences(2), 1: sentences(2), 2: sentences(5)}
    plan = cut([unit("g", 0, 1, 2)], [], texts, budget=8)
    assert [f.text for f in plan.fragments] == [
        ((0, (0, 2)), (1, (0, 2))),
        ((2, (0, 4)),),
        ((2, (4, 5)),),
    ]
    assert gf.coverage(plan.fragments).text[2] == {0, 1, 2, 3, 4}


def test_oversized_sentence_not_planned_recorded_member_oversized():
    texts = {0: "s0 w. " + " ".join(["x"] * 12) + "."}
    plan = cut([unit("t", 0)], [], texts, budget=4)
    assert plan.oversized == {0: (1,)}
    assert gf.coverage(plan.fragments).text[0] == {0}


def test_group_over_per_call_budget_is_fragmented_no_trailing_cut():
    specs = [spec("g", m) for m in range(5)]
    plan = cut([unit("g", 0, 1, 2, 3, 4)], specs, {m: "" for m in range(5)}, per_call=2)
    image = [f for f in plan.fragments if f.specs]
    assert [len(f.specs) for f in image] == [2, 2, 1]
    assert sorted(s for f in image for s, _ in f.specs) == [0, 1, 2, 3, 4]
    assert [(f.ordinal, f.of) for f in image] == [(0, 3), (1, 3), (2, 3)]


def test_fragment_exact_fit_and_one_over_at_both_budgets():
    specs2 = [spec("g", 0), spec("g", 1)]
    assert len(cut([unit("g", 0, 1)], specs2, {0: "", 1: ""}, per_call=2).fragments) == 1
    specs3 = specs2 + [spec("g", 2)]
    assert len(cut([unit("g", 0, 1, 2)], specs3, {0: "", 1: "", 2: ""}, per_call=2).fragments) == 2
    exact = cut([unit("t", 0)], [], {0: sentences(4)}, budget=8)
    assert [f.text for f in exact.fragments] == [((0, (0, 4)),)]
    over = cut([unit("t", 0)], [], {0: sentences(4)}, budget=7)
    assert [f.text for f in over.fragments] == [((0, (0, 3)),), ((0, (3, 4)),)]


def test_member_split_one_part_failed_keeps_excerpt_plus_fallback_for_failed_interval():
    plan = cut([unit("v", 1), unit("t", 0)], [spec("v", 1)], {0: sentences(5), 1: ""}, budget=8)
    image, first, second = plan.fragments
    image.status, first.status, second.status = gf.OK, gf.OK, gf.ERROR
    record = gf.aggregate(plan.fragments, {image.fid: gf.CallOutcome(gf.OK),
                                           first.fid: gf.CallOutcome(gf.OK, {0: "excerpt"}),
                                           second.fid: gf.CallOutcome(gf.ERROR)},
                          plan=plan, gate_armed=False, route="R2")
    member = record.units["t"].members[0]
    assert member.grounded == {0, 1, 2, 3}
    assert member.fallback_runs == ((4, 5),)


def test_fragment_failure_fallback_once_per_interval_timeout_never_wave_two():
    units = [unit("a", 0), unit("b", 1), unit("c", 2), unit("t", 3)]
    specs = [spec("a", 0), spec("b", 1), spec("b", 1), spec("c", 2), spec("c", 2)]
    texts = {0: sentences(1), 1: sentences(1), 2: sentences(1), 3: sentences(1)}
    plan = cut(units, specs, texts, per_call=2)

    def rule(f):
        if f.unit_id == "a":
            return blocks_for_carried(f)
        if f.unit_id == "b":
            return gf.CallOutcome(gf.TIMEOUT)
        if f.unit_id == "c":
            return gf.CallOutcome(gf.IMAGE_LIMIT, image_limit=1) if len(f.specs) == 2 else blocks_for_carried(f)
        return gf.CallOutcome(gf.PARSE_EMPTY)

    calls = []
    record, _ = run(gw.run_frag(gf.RouteMachine(), "R1", plan, call=stub_call(rule, calls), load=stub_load(),
                                parallel=2))
    called = [fid for fid, _ in calls]
    assert called.count("R1:b#0") == 1
    assert not any(fid.startswith("R1:b#0#") for fid in called)
    assert len([fid for fid in called if fid.startswith("R1:c#0#")]) == 2
    assert record.fallback() == [("b", 1, (0, 1)), ("t", 3, (0, 1))]


def test_image_limit_one_fragment_recut_once():
    plan = cut([unit("g", 0, 1, 2)], [spec("g", 0), spec("g", 1), spec("g", 2)],
               {0: sentences(1), 1: sentences(1), 2: sentences(1)}, per_call=3)

    def rule(f):
        if len(f.specs) == 3:
            return gf.CallOutcome(gf.IMAGE_LIMIT, image_limit=2)
        if len(f.specs) == 2:
            return gf.CallOutcome(gf.IMAGE_LIMIT, image_limit=1)
        return blocks_for_carried(f)

    calls = []
    record, _ = run(gw.run_frag(gf.RouteMachine(), "R1", plan, call=stub_call(rule, calls), load=stub_load(),
                                parallel=2))
    assert len(calls) == 3  # the parent, then its two children once; no wave 3
    statuses = dict(record.fragments)
    assert statuses["R1:g#0"] == gf.SUPERSEDED
    assert statuses["R1:g#0#0"] == gf.IMAGE_LIMIT
    assert [run_ for _, _, run_ in record.fallback()] == [(0, 1), (0, 1)]


def test_image_limit_two_concurrent_fragments_each_recut_no_duplicate_fallback():
    specs = [spec("a", 0), spec("a", 0), spec("b", 1), spec("b", 1)]
    plan = cut([unit("a", 0), unit("b", 1)], specs, {0: sentences(2), 1: sentences(2)}, per_call=2)

    def rule(f):
        if f.wave == 1:
            return gf.CallOutcome(gf.IMAGE_LIMIT, image_limit=1)
        return blocks_for_carried(f) if f.unit_id == "a" else gf.CallOutcome(gf.ERROR)

    calls = []
    record, _ = run(gw.run_frag(gf.RouteMachine(), "R1", plan, call=stub_call(rule, calls), load=stub_load(),
                                parallel=2))
    statuses = dict(record.fragments)
    assert statuses["R1:a#0"] == statuses["R1:b#0"] == gf.SUPERSEDED
    assert len([fid for fid, _ in calls if "#0#" in fid]) == 4
    assert record.fallback() == [("b", 1, (0, 2))]


def test_single_fragment_omitted_region_and_empty_parse_take_aggregator_fallback():
    texts = {0: sentences(1), 1: sentences(2)}
    for status, produced, expected in ((gf.OK, {0: "b"}, [("g", 1, (0, 2))]),
                                       (gf.PARSE_EMPTY, {}, [("g", 0, (0, 1)), ("g", 1, (0, 2))])):
        plan = cut([unit("g", 0, 1)], [spec("g", 0, 1)], texts, origin="R2")
        (only,) = plan.fragments
        only.status = status
        record = gf.aggregate(plan.fragments, {only.fid: gf.CallOutcome(status, produced)}, plan=plan,
                              gate_armed=False, route="R2")
        assert record.fallback() == expected
        assert record.exit == "STAGE2"


def test_r2x_empty_reply_writes_planned_and_submitted_only_no_fallback():
    plan = cut([unit("g", 0)], [spec("g", 0)], {0: sentences(2)})
    (only,) = plan.fragments
    only.status = gf.PARSE_EMPTY
    record = gf.aggregate(plan.fragments, {only.fid: gf.CallOutcome(gf.PARSE_EMPTY)}, plan=plan, gate_armed=False,
                          route="R2X")
    member = record.units["g"].members[0]
    assert member.planned == member.submitted == {0, 1}
    assert record.fallback() == []
    assert record.exit == "R2y"


# --- G: the gate and the route machine ---------------------------------------------------------------------------

def _gate_record(plan, rule):
    outcomes = {}
    for f in plan.fragments:
        outcomes[f.fid] = rule(f)
        f.status = outcomes[f.fid].status
    return gf.aggregate(plan.fragments, outcomes, plan=plan, gate_armed=True, route="R1")


def test_gate_fires_when_image_fragment_empty_without_stored_text_and_text_fragment_grounded():
    plan = cut([unit("v", 0), unit("t", 1)], [spec("v", 0)], {0: "", 1: sentences(2)})
    record = _gate_record(plan, lambda f: gf.CallOutcome(gf.OK) if f.specs else blocks_for_carried(f))
    assert record.gate_fired is True and record.exit == "R2REDO"
    assert record.fallback() == []


def test_gate_does_not_fire_when_image_fragment_has_own_fallback():
    plan = cut([unit("v", 0)], [spec("v", 0)], {0: sentences(2)})
    record = _gate_record(plan, lambda f: gf.CallOutcome(gf.ERROR))
    assert record.gate_fired is False and record.exit == "STAGE2"
    assert record.fallback() == [("v", 0, (0, 2))]


def test_gate_fires_for_mixed_unit_prose_grounded_in_text_fragment_image_nothing():
    plan = cut([unit("g", 0, 1)], [spec("g", 0)], {0: "", 1: sentences(2)})
    assert [bool(f.specs) for f in plan.fragments] == [True, False]
    record = _gate_record(plan, lambda f: gf.CallOutcome(gf.OK) if f.specs else blocks_for_carried(f))
    assert record.gate_fired is True and record.exit == "R2REDO"


def test_gate_page_spec_widens_image_fragments_own_fallback_under_up():
    texts = {0: "", 1: sentences(4)}
    # U-P: the page spec's member set holds the prose member; its text does not fit beside the images
    up = cut([unit("g", 0, 1)], [spec("g", 0, 1, kind="page")], texts, budget=6)
    assert up.fragments[0].text == () and up.fragments[1].text == ((1, (0, 3)),)
    record_up = _gate_record(up, lambda f: gf.CallOutcome(gf.ERROR) if f.specs else blocks_for_carried(f))
    assert record_up.gate_fired is False
    # U-T: the crop's member set is the visual member only
    ut = cut([unit("g", 0, 1)], [spec("g", 0)], texts, budget=6)
    record_ut = _gate_record(ut, lambda f: gf.CallOutcome(gf.ERROR) if f.specs else blocks_for_carried(f))
    assert record_ut.gate_fired is True


def _r1_then_redo_overflow():
    """FRAG(R1): image calls produce nothing, no stored text → gate fires → R2REDO; the redo's locator overflows →
    FRAG(R2REDO) with the gate off."""
    machine = gf.RouteMachine()
    calls = []
    texts = {0: "", 1: ""}
    plan = cut([unit("g", 0, 1)], [spec("g", 0), spec("g", 1)], texts, per_call=1)
    record, _ = run(gw.run_frag(machine, "R1", plan, call=stub_call(lambda f: gf.CallOutcome(gf.OK), calls),
                                load=stub_load(), parallel=2))
    assert record.exit == "R2REDO"
    redo = cut([unit("g", 0, 1)], [spec("g", 0), spec("g", 1)], texts, per_call=1, origin="R2REDO")
    record2, _ = run(gw.run_frag(machine, "R2REDO", redo, call=stub_call(lambda f: gf.CallOutcome(gf.OK), calls),
                                 load=stub_load(), parallel=2))
    return machine, record2


def test_states_visited_are_acyclic_frag_le_2_redo_le_1():
    machine, record = _r1_then_redo_overflow()
    assert machine.states == ["FRAG(R1)", "AGG", "R2REDO", "FRAG(R2REDO)", "AGG", "R3"]
    assert record.states == tuple(machine.states)
    machine2 = gf.RouteMachine()
    for state in ("FRAG(R1)", "AGG", "R2REDO", "AGG"):
        machine2.enter(state)
    with pytest.raises(gf.RouteError):
        machine2.enter("R2REDO")
    assert sum(s.startswith("FRAG") for s in machine.states) <= 2


def test_redo_overflow_enters_frag_gate_off_no_second_redo():
    machine, record = _r1_then_redo_overflow()
    assert record.gate_fired is None
    assert record.exit == "R3"
    assert machine.states.count("R2REDO") == 1


def test_engine_returns_delivery_record_without_trace_sink():
    from common.llm_call_kind import trace_enabled
    assert not trace_enabled()
    plan = cut([unit("g", 0, 1)], [spec("g", 0)], {0: sentences(1), 1: sentences(2)})
    record, outcomes = run(gw.run_frag(gf.RouteMachine(), "R1", plan, call=stub_call(blocks_for_carried, []),
                                       load=stub_load(), parallel=2))
    assert isinstance(record, gf.DeliveryRecord)
    assert record.exit == "STAGE2" and record.states == ("FRAG(R1)", "AGG", "STAGE2")
    assert set(record.units["g"].members) == {0, 1}
    assert record.units["g"].members[1].grounded == {0, 1}
    assert len(outcomes) == 2


# --- B2b-2b X0: the single call as a one-fragment plan (plan §4.4e) ------------------------------------------------


def single(units, specs, texts, budget=100, origin="R2", units_sent=None):
    return gf.single_fragment(units, specs, member_text=texts, locator_budget=budget, locator_cost=words,
                              origin=origin, units_sent=units_sent)


def test_single_fragment_carries_every_unit_text_and_every_admitted_spec_in_one_fragment():
    """X0 (G10b): one fragment, every unit in rank order, every admitted spec in admitted order, every text member
    whole in unit flow order, a text-only unit beside an image unit included. Mutation: the fragment carries the
    first unit only (`units=unit_ids[:1]`) → fails. (The `cut_fragments` plan on the route is X-one's mutant.)"""
    units = [unit("a", 0, 1), unit("t", 2)]
    plan = single(units, [spec("a", 0)], {0: sentences(1), 1: sentences(2), 2: sentences(3)})
    (fragment,) = plan.fragments
    assert fragment.fid == "R2:single" and fragment.unit_ids == ("a", "t")
    assert [s for s, _ in fragment.specs] == [0]
    assert fragment.text == ((0, (0, 1)), (1, (0, 2)), (2, (0, 3)))
    assert gf.single_fits(plan) and plan.not_sent == ()


def test_single_fragment_not_sent_units_are_not_sent_not_oversized():
    """X0-ns (O-k): on R2X the units outside `units_sent` are recorded as `unit:not_sent`, never
    `unit:member_oversized`, and take no fallback. Mutation: report them `member_oversized` → fails."""
    units = [unit("a", 0), unit("b", 1), unit("c", 2)]
    texts = {0: sentences(2), 1: sentences(3), 2: sentences(1)}
    full = single(units, [spec("a", 0)], texts, budget=6, origin="R2X")
    sent = gf.units_within_budget(full)
    assert sent == ["a"]  # b does not fit (4 + 6 words > 6): b and every later unit (c would fit alone) are not sent
    plan = single(units, [spec("a", 0)], texts, budget=6, origin="R2X", units_sent=sent)
    assert plan.not_sent == ("b", "c")
    (fragment,) = plan.fragments
    fragment.status = gf.OK
    record = gf.aggregate(plan.fragments, {fragment.fid: gf.CallOutcome(gf.OK, text="Transcribed.")}, plan=plan,
                          gate_armed=False, route="R2X")
    assert {(u, m, cause) for u, m, _, cause in record.input_delivery_failures} == {
        ("b", 1, gf.NOT_SENT), ("c", 2, gf.NOT_SENT)}
    assert record.fallback() == []


def test_single_fragment_r2x_text_outcome_exits_r2x_without_fallback():
    """X-r2x (engine, sol F2): an extraction call's transcription (no blocks) is a produced outcome: AGG exits R2x
    with no fallback. Mutation: keep `aggregate`'s blocks-only predicate → R2y → fails."""
    plan = single([unit("a", 0)], [spec("a", 0)], {0: sentences(2)}, origin="R2X")
    (fragment,) = plan.fragments
    fragment.status = gf.OK
    record = gf.aggregate(plan.fragments, {fragment.fid: gf.CallOutcome(gf.OK, text="Transcribed.")}, plan=plan,
                          gate_armed=False, route="R2X")
    assert record.exit == "R2x" and record.fallback() == []
    empty = gf.aggregate(plan.fragments, {fragment.fid: gf.CallOutcome(gf.OK)}, plan=plan, gate_armed=False,
                         route="R2X")
    assert empty.exit == "R2y"


def test_single_fragment_failed_call_takes_the_stored_text_fallback_gate_off():
    """X-tmo (engine, C9/C11): a timed-out single call leaves every planned run to the stored-text fallback, gate off,
    exit STAGE2; with no stored text it exits R3. Mutation: no fallback runs for a failed fragment's planned text
    (`fallback_runs=()`) → fails."""
    plan = single([unit("a", 0, 1)], [spec("a", 0)], {0: sentences(2), 1: ""})
    plan.fragments[0].status = gf.TIMEOUT
    record = gf.aggregate(plan.fragments, {plan.fragments[0].fid: gf.CallOutcome(gf.TIMEOUT)}, plan=plan,
                          gate_armed=False, route="R2")
    assert record.exit == "STAGE2" and record.fallback() == [("a", 0, (0, 2))]
    empty = single([unit("a", 0)], [spec("a", 0)], {0: ""})
    empty.fragments[0].status = gf.TIMEOUT
    assert gf.aggregate(empty.fragments, {}, plan=empty, gate_armed=False, route="R2").exit == "R3"
