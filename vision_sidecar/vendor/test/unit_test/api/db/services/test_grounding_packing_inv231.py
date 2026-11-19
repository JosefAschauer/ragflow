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
"""Invariant 231, slice S-B (B2b-0): several units per grounder call and the R1 exception exit (plan §4.4b rows
K1-K12, E1, E2). One pin per row; each names the mutation it kills."""
import asyncio

import pytest

import api.db.services.grounding_fragments as gf
import api.db.services.grounding_waves as gw
from api.db.services.evidence_units import EvidenceUnit


def unit(uid, *indices):
    return EvidenceUnit(id=uid, kind="selected", indices=tuple(indices), member_ids=tuple(f"c{i}" for i in indices),
                        expected_ids=(), rank=0, score=None, scored=False)


def spec(uid, *members):
    return {"unit_id": uid, "members": members, "kind": "crop", "image_id": f"img:{uid}:{members}"}


def words(items):
    return sum(len(text.split()) for _, text in items)


def cut(units, specs, texts, per_call=4, budget=100):
    return gf.cut_fragments(units, specs, per_call, budget, member_text=texts, locator_cost=words)


def packed(plan, rpb, per_call):
    gf.pack_fragments(plan, regions_per_batch=rpb, per_call_budget=per_call)
    return [f.fid for f in plan.fragments]


def bounded(coro, seconds=2):
    return asyncio.run(asyncio.wait_for(coro, seconds))


class Calls(list):
    """Records `(fragment id, uris)`; `rule(fragment)` gives the outcome (default: a block per carried text member)."""

    def __init__(self, rule=None):
        super().__init__()
        self.rule = rule or (lambda f: gf.CallOutcome(gf.OK, {m: f"block {m}" for m, _ in f.text}))

    async def __call__(self, fragment, uris):
        self.append((fragment.fid, list(uris)))
        return self.rule(fragment)


def loads(fail=()):
    async def load(fragment):
        ok = [s for s, _ in fragment.specs if s not in fail]
        return gw.LoadedImages(uris=[f"data:{s}" for s in ok], specs=tuple(ok),
                               failed=tuple(s for s, _ in fragment.specs if s in fail))
    return load


def three_image_units(spec_counts=(1, 1, 1)):
    names = "abc"
    specs = [spec(names[k], k) for k, n in enumerate(spec_counts) for _ in range(n)]
    return cut([unit(names[k], k) for k in range(len(spec_counts))], specs, {k: "" for k in range(len(spec_counts))})


# --- K: packing ---------------------------------------------------------------------------------------------------

def test_pack_rpb_one_is_b1_output():
    plan = three_image_units()
    before = list(plan.fragments)
    assert packed(plan, 1, 4) == ["R1:a#0", "R1:b#0", "R1:c#0"]
    assert plan.fragments == before


def test_pack_rpb_zero_fills_to_per_call_budget_by_whole_fragments():
    plan = three_image_units((2, 1, 1))
    assert packed(plan, 0, 3) == ["R1:a#0&R1:b#0", "R1:c#0"]  # 2 + 1 = 3 fits exactly; + 1 is one over
    assert plan.fragments[0].units == ("a", "b") and len(plan.fragments[0].specs) == 3


def test_pack_rpb_counts_units_not_fragments_or_specs():
    plan = three_image_units((3, 1, 1))
    assert packed(plan, 2, 10) == ["R1:a#0&R1:b#0", "R1:c#0"]


def test_pack_never_joins_two_fragments_of_one_unit():
    plan = cut([unit("a", 0), unit("b", 1)], [spec("a", 0)] * 3 + [spec("b", 1)], {0: "", 1: ""}, per_call=2)
    assert packed(plan, 0, 4) == ["R1:a#0", "R1:a#1&R1:b#0"]


def test_pack_keeps_image_and_text_lanes_apart():
    plan = cut([unit("a", 0), unit("t", 1), unit("b", 2)], [spec("a", 0), spec("b", 2)], {0: "", 1: "t x.", 2: ""})
    assert packed(plan, 0, 4) == ["R1:a#0&R1:b#0", "R1:t#0"]
    assert not plan.fragments[1].is_image


@pytest.mark.parametrize("second, expected", [
    ("c d.", ["R1:t1#0&R1:t2#0", "R1:t3#0"]),         # 2 + 2 words = the budget of 4: joined
    ("c d e.", ["R1:t1#0", "R1:t2#0&R1:t3#0"]),       # 2 + 3 = one over: apart
])
def test_pack_text_lane_bounded_by_locator_budget_with_headers(second, expected):
    plan = cut([unit("t1", 0), unit("t2", 1), unit("t3", 2)], [], {0: "a b.", 1: second, 2: "e."}, budget=4)
    assert packed(plan, 0, 4) == expected


def test_pack_locator_cost_includes_each_units_header():
    """The cost the caller passes prices the RENDERED locator (one header per unit); packing must use it as given."""
    unit_of = {0: "t1", 1: "t2"}

    def with_headers(items):
        return words(items) + len({unit_of[m] for m, _ in items})

    plan = gf.cut_fragments([unit("t1", 0), unit("t2", 1)], [], 4, 5, member_text={0: "a b.", 1: "c d."},
                            locator_cost=with_headers)
    assert packed(plan, 0, 4) == ["R1:t1#0", "R1:t2#0"]  # 4 words + 2 headers = 6 > 5; words alone would fit


def test_pack_image_lane_bounded_by_locator_budget():
    plan = cut([unit("a", 0), unit("b", 1)], [spec("a", 0), spec("b", 1)], {0: "a b.", 1: "c d e."}, budget=4)
    assert [f.text for f in plan.fragments] == [((0, (0, 1)),), ((1, (0, 1)),)]  # each carries its member's text
    assert packed(plan, 0, 4) == ["R1:a#0", "R1:b#0"]


def _pack_ab(member_texts=("a x.", "b x.")):
    plan = cut([unit("a", 0), unit("b", 1)], [spec("a", 0), spec("a", 0), spec("b", 1)],
               {0: member_texts[0], 1: member_texts[1]})
    assert packed(plan, 0, 4) == ["R1:a#0&R1:b#0"]
    return plan


def test_packed_fragment_records_specs_and_fallback_per_unit():
    plan = _pack_ab()
    calls = Calls(lambda f: gf.CallOutcome(gf.OK, {0: "block 0"}))
    record, _ = bounded(gw.run_frag(gf.RouteMachine(), "R1", plan, call=calls, load=loads(fail={2}), parallel=2))
    a, b = record.units["a"], record.units["b"]
    assert (a.planned_specs, a.submitted_specs, a.images_not_admitted) == ({0, 1}, {0, 1}, ())
    assert (b.planned_specs, b.submitted_specs, b.images_not_admitted) == ({2}, frozenset(), ((2, "load"),))
    assert a.members[0].grounded == {0} and record.fallback() == [("b", 1, (0, 1))]


def test_partly_loaded_pack_calls_with_loaded_and_failed_unit_text_falls_back():
    plan = _pack_ab()
    calls = Calls(lambda f: gf.CallOutcome(gf.OK, {0: "block 0"}))
    record, _ = bounded(gw.run_frag(gf.RouteMachine(), "R1", plan, call=calls, load=loads(fail={2}), parallel=2))
    assert calls == [("R1:a#0&R1:b#0", ["data:0", "data:1"])]
    assert dict(record.fragments) == {"R1:a#0&R1:b#0": gf.OK}
    assert record.units["b"].members[1].submitted == {0}
    assert record.exit == "STAGE2" and ("b", 1, (0, 1)) in record.fallback()


def test_recut_of_packed_fragment_splits_by_unit_and_repacks_at_cap():
    plan = _pack_ab()
    parent = plan.fragments[0]
    children = gf.recut(plan, parent, 1)
    ids = [c.fid for c in children]
    assert ids == ["R1:a#0&R1:b#0/a#0", "R1:a#0&R1:b#0/a#1", "R1:a#0&R1:b#0/b#0"] and len(set(ids)) == len(ids)
    for child in children:
        assert {plan.spec_unit[s] for s, _ in child.specs} == set(child.unit_ids)
        assert all(m in plan.unit_members[child.unit_id] for m, _ in child.text)
        assert child.attempt == parent.attempt + 1
    assert {s for c in children for s, _ in c.specs} == {s for s, _ in parent.specs}
    assert {m for c in children for m, _ in c.text} == {m for m, _ in parent.text}
    parent.status = gf.SUPERSEDED
    for child in children:
        child.status = gf.OK if child.unit_id == "a" else gf.ERROR
    outcomes = {c.fid: gf.CallOutcome(c.status, {0: "block 0"} if c.unit_id == "a" else {}) for c in children}
    record = gf.aggregate([parent, *children], outcomes, plan=plan, gate_armed=False, route="R1")
    assert record.units["a"].members[0].grounded == {0}
    assert record.units["b"].members[1].planned == {0} and record.fallback() == [("b", 1, (0, 1))]


def test_recut_of_packed_fragment_repacks_children_at_the_cap():
    plan = cut([unit("a", 0), unit("b", 1)], [spec("a", 0)] * 3 + [spec("b", 1)], {0: "", 1: ""})
    assert packed(plan, 0, 4) == ["R1:a#0&R1:b#0"]
    children = gf.recut(plan, plan.fragments[0], 2)
    p = "R1:a#0&R1:b#0"
    assert [c.fid for c in children] == [f"{p}/a#0", f"{p}/a#1&{p}/b#0"]  # a's remainder and b share a cap-2 call
    assert [len(c.specs) for c in children] == [2, 2] and children[1].units == ("a", "b")


def test_gate_on_packed_fragment_by_provenance():
    plan = _pack_ab(member_texts=("", ""))
    pack = plan.fragments[0]
    pack.status = gf.OK
    record = gf.aggregate([pack], {pack.fid: gf.CallOutcome(gf.OK, {1: "block 1"})}, plan=plan, gate_armed=True,
                          route="R1")
    assert record.gate_fired is False and record.exit == "STAGE2"


def test_packed_fragment_with_no_loaded_image_replans_all_units_text_once():
    plan = cut([unit("a", 0), unit("b", 1), unit("c", 2)], [spec("a", 0), spec("b", 1), spec("c", 2)],
               {0: "a x.", 1: "b x.", 2: ""})
    assert packed(plan, 2, 4) == ["R1:a#0&R1:b#0", "R1:c#0"]
    calls = Calls()
    record, _ = bounded(gw.run_frag(gf.RouteMachine(), "R1", plan, call=calls, load=loads(fail={0, 1}), parallel=2))
    replanned = "R1:a#0&R1:b#0~text"
    assert [fid for fid, _ in calls].count(replanned) == 1
    assert dict(record.fragments)[replanned] == gf.OK
    assert record.units["a"].members[0].submitted == {0} and record.units["b"].members[1].submitted == {0}
    assert record.units["b"].images_not_admitted == ((1, "load"),)


# --- E: the R1 exception exit -------------------------------------------------------------------------------------

def test_fail_enters_redo_only_after_frag_r1_and_once():
    machine = gf.RouteMachine()
    machine.enter("FRAG(R1)")
    machine.fail("batched_exception")
    assert machine.states == ["FRAG(R1)", "R2REDO"]
    with pytest.raises(gf.RouteError):
        machine.fail("again")
    r2 = gf.RouteMachine()
    r2.enter("R2")
    r2.enter("FRAG(R2)")
    with pytest.raises(gf.RouteError):
        r2.fail("batched_exception")
    redone = gf.RouteMachine()
    for state in ("FRAG(R1)", "NO_IMAGES", "R2REDO"):
        redone.enter(state)
    with pytest.raises(gf.RouteError):
        redone.fail("batched_exception")
    # after an exit a redo would be a second route (astra, B2b-2a); from AGG it is still legal
    for exit_state in ("STAGE2", "R3"):
        exited = gf.RouteMachine()
        for state in ("FRAG(R1)", "AGG", exit_state):
            exited.enter(state)
        with pytest.raises(gf.RouteError):
            exited.fail("batched_exception")
    aggregated = gf.RouteMachine()
    aggregated.enter("FRAG(R1)")
    aggregated.enter("AGG")
    aggregated.fail("batched_exception")
    assert aggregated.states == ["FRAG(R1)", "AGG", "R2REDO"]


def test_run_frag_entered_does_not_enter_twice_and_fail_is_legal_before_it():
    preparing = gf.RouteMachine()
    preparing.enter("FRAG(R1)")
    preparing.fail("batched_exception")  # preparation raised before the engine ran
    assert preparing.states == ["FRAG(R1)", "R2REDO"]

    machine = gf.RouteMachine()
    machine.enter("FRAG(R1)")
    plan = three_image_units()
    record, _ = bounded(gw.run_frag(machine, "R1", plan, call=Calls(lambda f: gf.CallOutcome(gf.OK, {f.specs[0][0]: "b"})),
                                    load=loads(), parallel=2, entered=True))
    assert machine.states.count("FRAG(R1)") == 1 and record.exit == "STAGE2"
    with pytest.raises(gf.RouteError):
        bounded(gw.run_frag(gf.RouteMachine(), "R1", three_image_units(), call=Calls(), load=loads(), parallel=2,
                            entered=True))
