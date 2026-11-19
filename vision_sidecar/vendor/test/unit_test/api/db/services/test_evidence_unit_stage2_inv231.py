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
"""Invariant 231, slice S-C C2: Stage 2, decoration and the §8 note by unit (plan `plan_evidence_unit.md` §4.5 /
§4.5a, rows S1-S20).

Turn-level pins drive the real `async_chat` through the grounding fixture of `test_dialog_service_final_answer.py`
(section manifests through `manifests=`); helper-level pins cover the pure packers. Each pin names the mutation that
makes it fail.
"""

import logging
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_dialog_service_final_answer as fa  # noqa: E402  (module stubs + the grounding fixture)
import test_grounding_route_inv231 as routes  # noqa: E402

from api.db.services import dialog_service  # noqa: E402
from api.db.services.evidence_units import (  # noqa: E402
    EvidenceUnit, close_over_units, first_units, pack_prior_units, prior_units, window_units,
)
from api.db.services.follow_up import EvidenceLedger, FollowUpPlan  # noqa: E402
from api.db.services.grounding_fragments import DeliveryRecord, MemberDelivery, UnitDelivery  # noqa: E402
from api.db.services.section_evidence import (  # noqa: E402
    delivery_unit_items, render_delivery_note, worst_case_delivery_note,
)
from common.llm_call_kind import TurnTrace, turn_trace  # noqa: E402
from rag.prompts.generator import KNOWLEDGE_SEPARATOR, partition_evidence_windows  # noqa: E402
from rag.utils.sections import SECTION_GROUP_KEY  # noqa: E402

pytestmark = pytest.mark.p2


def _isolate(monkeypatch):
    """RC-166: the turn's database reads, stubbed with what the database returns for the fake ids. Re-applied by a
    test after its own `monkeypatch.undo()`."""
    fa.isolate_turn_database_reads(monkeypatch)
    # An unknown dataset has no configured symbol domain and no domain metadata: contract OFF (None).
    monkeypatch.setattr(dialog_service, "_detect_symbol_domains", lambda _kb_ids: None)


@pytest.fixture(autouse=True)
def _isolate_turn_database_reads(monkeypatch):
    _isolate(monkeypatch)


_SEP = KNOWLEDGE_SEPARATOR
_LONG_ANSWER = "This answer describes the grounded evidence in enough words to cite it."


def _group(gid, members, **kwargs):
    return routes._manifest(gid, members, **kwargs)


def _answer_model(monkeypatch, reply, *, max_length=None):
    """The fixture's answer model with `reply` (a string, or `reply(system_prompt)`)."""

    class Model(fa._RecordingAnswerModel):
        def __init__(self, _answer):
            super().__init__(reply if isinstance(reply, str) else "")
            if max_length is not None:
                self.max_length = max_length

        async def async_chat(self, system_prompt, messages, gen_conf, **_kwargs):
            self.prompts.append(system_prompt)
            self.gen_confs.append(dict(gen_conf))
            return reply(system_prompt) if callable(reply) else reply

    monkeypatch.setattr(fa, "_RecordingAnswerModel", Model)


def _one_unit_per_window(monkeypatch, budget=None):
    """The real packer at the cost of its largest partition unit (each unit alone fits, no two together), or at
    `budget`."""
    real = partition_evidence_windows

    def partition(units, _budget, cost, **kwargs):
        tight = budget if budget is not None else max(cost([u]) for u in units)
        return real(units, tight, cost, **kwargs)

    monkeypatch.setattr(dialog_service, "partition_evidence_windows", partition)


def _traced(run):
    trace = TurnTrace()
    token = turn_trace.set(trace)
    try:
        out = run()
    finally:
        turn_trace.reset(token)
    return out, trace


def _evidence_before_note(answer_mdl):
    evidence = fa._stage2(answer_mdl)
    return evidence.split("\n\nEvidence delivery:", 1)[0].split("\n\nSection references:", 1)[0]


def _selected_ids(final):
    return [c["chunk_id"] for c in final["reference"]["turn_state"]["selected_chunks"]]


# --- S12, S13, S18: G26 windows by unit ----------------------------------------------------------------------------


def test_g26_unit_join_window_text_byte_identical_when_one_window(monkeypatch, caplog):
    """S12 (C2d, O-m): a unit's blocks are joined with the knowledge separator, so one window's evidence is W5's text
    byte for byte. Mutation: join a unit's blocks with a blank line → the text differs → fails."""
    texts = ["Passage 0.", "Passage 1.", "Passage 2."]
    with caplog.at_level(logging.INFO):
        _, plain = fa._rc25_drive(monkeypatch, routes._grounder(), chunk_texts=texts, batched=True)
        _, grouped = fa._rc25_drive(monkeypatch, routes._grounder(), chunk_texts=texts, batched=True,
                                    manifests=[_group("g1", ["ck-0", "ck-1"])])

    assert _SEP.strip() in _evidence_before_note(grouped)
    assert _evidence_before_note(grouped) == _evidence_before_note(plain)


def test_g26_group_blocks_share_a_window_or_split_as_one_unit(monkeypatch, caplog):
    """S13 (C2d): with no two partition units fitting one window, a group's two blocks still travel in ONE window
    (one partition unit); the singleton gets its own. Mutation: partition by block → three windows, the group's
    members in two → fails."""
    _one_unit_per_window(monkeypatch)
    _answer_model(monkeypatch, _LONG_ANSWER)
    with caplog.at_level(logging.INFO):
        _, answer_mdl = fa._rc25_drive(monkeypatch, routes._grounder(), chunk_texts=["Passage 0.", "Passage 1.",
                                                                                      "Passage 2."],
                                       batched=True, manifests=[_group("g1", ["ck-0", "ck-1"])])

    windows = [set(fa._stage2_blocks(p.split("Evidence:\n", 1)[1].split("\n\nAnswer contract:", 1)[0]))
               for p in answer_mdl.prompts]
    assert windows == [{0, 1}, {2}]


def test_g26_split_inside_a_block_repeats_its_header_in_the_next_window():
    """S18 (C2d, sol F4): a unit split inside a block continues in the next window under that block's own header,
    counted in that window's cost. Mutation: emit the remainder bare → the second window has no header → fails."""
    header = "[Evidence 3, Page 4 | Identifier: NOT_APPLICABLE]"
    unit = f"{header} First sentence here. Second sentence here. Third sentence here."

    def cost(units):
        return sum(len(u.split()) for u in units)

    windows, omitted = partition_evidence_windows([unit], cost([f"{header} First sentence here."]), cost)

    assert omitted == []
    assert len(windows) >= 2
    assert all(w[0].startswith(header) for w in windows)
    assert all(cost(w) <= cost([f"{header} First sentence here."]) for w in windows)


def test_g26_header_only_prefix_is_omitted_not_looped():
    """S18 guard: when no sentence of the evidence fits beside its header, the unit is omitted (the overflow reply),
    never re-queued with the same header. Mutation: drop the headers-only guard → no progress → the bound trips."""
    header = "[Evidence 3, Page 4 | Identifier: NOT_APPLICABLE]"
    unit = f"{header}. A sentence that is far too long to fit beside its header in any window at all."
    calls = []

    def cost(units):
        calls.append(1)
        assert len(calls) < 500, "partition made no progress"
        return sum(len(u.split()) for u in units)

    windows, omitted = partition_evidence_windows([unit], len(header.split()) + 1, cost)

    assert windows == [] and omitted


def test_window_units_joins_adjacent_blocks_of_one_unit_only():
    """C2d helper: blocks of one unit (by `[Evidence N]` through the unit map) join; an unnumbered block and an
    unmapped index stay their own units. Mutation: join every block → one unit → fails."""
    blocks = ["[Evidence 0, Page 1] a", "[Evidence 1, Page 2] b", "loose text", "[Evidence 2, Page 3] c",
              "[Evidence 9, Page 9] z"]
    texts, ids = window_units(blocks, {0: "g1", 1: "g1", 2: "ck-2"})

    assert texts == [f"{blocks[0]}{_SEP}{blocks[1]}", blocks[2], blocks[3], blocks[4]]
    assert ids == ["g1", "block:2", "ck-2", "block:4"]


# --- S5, S17, S20: answer windows that fail or overflow ------------------------------------------------------------


def _failing_second_window(prompt):
    return "**ERROR** provider failed" if "[Evidence 2," in prompt else _LONG_ANSWER


def test_failed_window_units_traced_not_answered(monkeypatch, caplog):
    """S17 / S5 (C2e, O-o): a window whose answer is an error is traced `answer.window_failed` with the units it
    carried and logged `unit:window_failed`. Mutation: count the window as answered → no record → fails."""
    _one_unit_per_window(monkeypatch)
    _answer_model(monkeypatch, _failing_second_window)
    with caplog.at_level(logging.INFO):
        _, trace = _traced(lambda: fa._rc25_drive(
            monkeypatch, routes._grounder(), chunk_texts=["Passage 0.", "Passage 1.", "Passage 2."], batched=True,
            manifests=[_group("g1", ["ck-0", "ck-1"])]))

    assert [(r["window"], r["units"]) for r in trace.of_type("answer.window_failed")] == [(1, ["ck-2"])]
    assert any("unit:window_failed" in m and "ck-2" in m for m in fa._messages(caplog))
    partition = trace.of_type("answer.partition")[0]["windows"]
    assert [w["unit_ids"] for w in partition] == [["g1"], ["ck-2"]]


def test_failed_window_units_named_in_the_answer_suffix(monkeypatch, caplog):
    """S20 (O-o, sol F6): the merged answer ends with the fixed suffix naming the units whose window failed (after
    every post-processing pass), the failed window's error text left out. Mutation: log only → no suffix → fails."""
    _one_unit_per_window(monkeypatch)
    _answer_model(monkeypatch, _failing_second_window)
    with caplog.at_level(logging.INFO):
        final, _ = fa._rc25_drive(monkeypatch, routes._grounder(), chunk_texts=["Passage 0.", "Passage 1.",
                                                                             "Passage 2."],
                                  batched=True, manifests=[_group("g1", ["ck-0", "ck-1"])])

    assert "**ERROR**" not in final["answer"]
    assert final["answer"].rstrip().endswith(
        "Part of the evidence could not be answered, because the request that carried it failed: vision.pdf, page 3.")


def test_window_record_reports_omitted_per_unit(monkeypatch, caplog):
    """S5 (G26): a unit no window can hold is reported by unit id (record and log) and the turn ends in the overflow
    reply. Mutation: report partition positions only → no unit ids → fails."""
    _one_unit_per_window(monkeypatch, budget=1)
    with caplog.at_level(logging.INFO):
        (final, _), trace = _traced(lambda: fa._rc25_drive(
            monkeypatch, routes._grounder(), chunk_texts=["Passage 0.", "Passage 1."], batched=True,
            manifests=[_group("g1", ["ck-0", "ck-1"])]))

    assert final["answer"].startswith("This turn cannot fit retrieved evidence")
    (record,) = trace.of_type("answer.partition")[0]["windows"]
    assert record["omitted"] and record["unit_ids"] == ["g1"]
    assert any("cannot fit any answer window: ['g1']" in m for m in fa._messages(caplog))


# --- S4: G24b catalog demotion --------------------------------------------------------------------------------------


@pytest.mark.parametrize("manifests,demoted", [([_group("g1", ["ck-0", "ck-1"])], True), (None, False)])
def test_catalog_demotion_counts_one_group_once(monkeypatch, caplog, manifests, demoted):
    """S4 (G24b, invariant 158 amended): a catalog turn whose grounded evidence is one section group (two blocks) is
    demoted to ranked; two singletons are not. Mutation: count indices → the group counts twice → not demoted → the
    first cell fails."""
    with caplog.at_level(logging.INFO):
        fa._rc25_drive(monkeypatch, routes._grounder(), chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                       mode="catalog", manifests=manifests)

    hit = [m for m in fa._messages(caplog) if m.startswith("Demoting catalog → ranked")]
    assert hit == (["Demoting catalog → ranked: grounded evidence has 1 distinct unit(s)"] if demoted else [])


# --- S3: A1a marker fallback ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("manifests,cited", [([_group("g1", ["ck-0", "ck-1"])], [0, 1]), (None, [0])])
def test_marker_fallback_takes_whole_units_up_to_the_unit_cap(monkeypatch, caplog, manifests, cited):
    """S3 (A1a, C2h): with `citation_fallback_max` 1 an uncited grounded answer gets the markers of the first UNIT:
    every member of a group, one chunk otherwise. Mutation: cap by indices → only [ID:0] for the group → fails."""
    _answer_model(monkeypatch, _LONG_ANSWER)
    with caplog.at_level(logging.INFO):
        final, _ = fa._rc25_drive(monkeypatch, routes._grounder(), chunk_texts=["Passage 0.", "Passage 1.",
                                                                             "Passage 2."],
                                  batched=True, knowledges=("K",), setting={"citation_fallback_max": 1},
                                  manifests=manifests)

    assert final["reference"]["turn_state"]["cited_indices"] == cited


# --- S1, S2: persisted selection and image ids ----------------------------------------------------------------------


def _text_turn_with_revision(monkeypatch, *, revise_to, spy=None):
    """A text turn (no multimodal answer) over a vision chunk ck-0 and a two-member group g1 = (ck-1, ck-2); the
    answer cites one member; with `revise_to` the faithfulness check fails and the revision writer runs."""
    _answer_model(monkeypatch, "Answer citing one member of the section [ID:1].")
    setting = {"vision_multimodal_answer": False}
    if revise_to is not None:
        setting.update({"answer_faithfulness_check": True, "answer_revision_enabled": True})

        async def verify(**_kwargs):
            return SimpleNamespace(passed=False, skipped=False, to_trace=lambda: {"passed": False})

        async def revise(**_kwargs):
            return SimpleNamespace(revised=True, reason="revised", revised_answer=revise_to)

        monkeypatch.setattr(dialog_service, "verify_answer_faithfulness", verify)
        monkeypatch.setattr(dialog_service, "revise_unfaithful_answer", revise)
    if spy is not None:
        real = dialog_service._selected_prompt_image_ids

        def recording(chunks, **kwargs):
            spy.append(kwargs)
            return real(chunks, **kwargs)

        monkeypatch.setattr(dialog_service, "_selected_prompt_image_ids", recording)
    final, _ = fa._rc25_drive(monkeypatch, routes._grounder(), chunk_texts=["Passage 0.", "Passage 1.", "Passage 2."],
                              batched=True, knowledges=("K",), setting=setting,
                              manifests=[_group("g1", ["ck-1", "ck-2"])])
    return final


def test_a2a_closure_and_remap(monkeypatch):
    """S1 (A2a, C2i): the persisted selection pulls the cited member's whole unit, and the cited index is remapped
    into the closed list. Mutation: skip the closure → only ck-1 → fails."""
    final = _text_turn_with_revision(monkeypatch, revise_to=None)

    assert _selected_ids(final) == ["ck-1", "ck-2"]
    assert final["reference"]["turn_state"]["cited_indices"] == [0]


def test_a2b_closure_keeps_no_grounded_union(monkeypatch):
    """S1 (A2b, C2i): the revision writer closes over units too. Mutation: skip the closure on A2b → only ck-1 →
    fails."""
    final = _text_turn_with_revision(monkeypatch, revise_to="Revised answer citing one member [ID:1].")

    assert final["reference"]["answer_revision"]["revised"] is True
    assert _selected_ids(final) == ["ck-1", "ck-2"]


def test_selected_image_ids_max_units_both_writers_same_value(monkeypatch):
    """S2 (A2c, C2j): both persisted-image writers pass the same `max_units` and nothing else. Mutation: count
    images (`max_images=`) at one writer → fails."""
    spy = []
    _text_turn_with_revision(monkeypatch, revise_to="Revised answer citing one member [ID:1].", spy=spy)

    assert len(spy) == 2
    assert spy[0] == spy[1] and set(spy[0]) == {"max_units"}


def test_selected_image_ids_count_units_not_images():
    """S2 helper (C2j): a section group's images count as ONE unit. Mutation: count image ids → the cap stops inside
    the group → fails."""
    group = [{"chunk_id": f"g{i}", "image_id": f"img-g{i}", SECTION_GROUP_KEY: "s1"} for i in range(3)]
    single = [{"chunk_id": "c9", "image_id": "img-c9"}, {"chunk_id": "c10", "image_id": "img-c10"}]
    ids = dialog_service._selected_prompt_image_ids(group + single, max_units=2)

    assert ids == ["img-g0", "img-g1", "img-g2", "img-c9"]


def test_close_over_units_pulls_present_members_in_package_order():
    units = [EvidenceUnit("g1", "selected", (1, 2, 3), ("a", "b", "c"), ("a", "b", "c"), 0, None, False)]

    assert close_over_units({4, 2}, units, limit=5) == [1, 2, 3, 4]
    assert close_over_units({2}, units, limit=3) == [1, 2]  # a member past the package end is not pulled
    assert close_over_units({0}, units, limit=5) == [0]


def test_first_units_caps_units_with_every_candidate_member():
    assert first_units([3, 0, 1, 2], {0: "g", 1: "g", 2: "x"}, 1) == ({0, 1}, 3)
    assert first_units([0, 1, 2], {}, 2) == ({0, 1}, 3)


# --- S7, S8, S9: G25 prior excerpts by unit -------------------------------------------------------------------------


def _prior_state(blocks, selected):
    ledger = [{"index": i, "doc_id": "doc-p", "chunk_id": cid, "text": "t"} for i, cid in blocks if cid]
    used = _SEP.join(text for (_i, _cid), text in zip(blocks, _prior_texts(blocks)))
    return {"turn_state": {"used_excerpts": used, "evidence_ledger": ledger, "selected_chunks": selected,
                           "mode": "fresh", "selection_mode": "ranked"}}


def _prior_texts(blocks):
    return [_PRIOR_TEXT.get(i, f"[Evidence {i}, Page {i + 1} | Identifier: NOT_APPLICABLE] Prior block {i}.")
            for i, _ in blocks]


_PRIOR_TEXT: dict = {}


def test_g25_joins_blocks_through_ledger_chunk_id_and_unmapped():
    """S8 (C2c): blocks join their prior unit through the ledger's chunk id and the persisted key runs, never by
    position; an index the ledger lacks is its own `unmapped` unit; the whitespace-normalised form the next turn
    loads (` ------ `) splits the same. Mutation: join by position (block i → selected_chunks[i]) → fails."""
    selected = [{"chunk_id": "p-x"}, {"chunk_id": "p-a", SECTION_GROUP_KEY: "s"},
                {"chunk_id": "p-b", SECTION_GROUP_KEY: "s"}]
    ledger = EvidenceLedger.from_dicts([{"index": 4, "chunk_id": "p-a"}, {"index": 5, "chunk_id": "p-b"},
                                        {"index": 6, "chunk_id": "p-x"}])
    raw = _SEP.join(["[Evidence 4, Page 1] a.", "[Evidence 5, Page 2] b.", "[Evidence 6, Page 3] x.",
                     "[Evidence 7, Page 4] q."])
    normalised = " ".join(raw.split())

    for text in (raw, normalised):
        units = prior_units(text, ledger, selected)
        assert [label for label, _ in units] == ["p-a,p-b", "p-x", "unmapped:7"]
        assert [len(blocks) for _, blocks in units] == [2, 1, 1]
        assert units[0][1][0].startswith("[Evidence 4") and "------" not in units[0][1][0]


def test_g25_packs_units_in_order_and_stops_at_the_first_misfit():
    """S7 helper (C2c, D1(b)): whole units in stored order; at the first unit that does not fit, it and every later
    unit are not sent, even one that would fit. Mutation: skip and continue → the small last unit is kept → fails."""
    units = [("u1", ["aa"]), ("u2", ["b" * 50]), ("u3", ["c"])]
    kept, not_sent = pack_prior_units(units, lambda blocks: sum(len(b) for b in blocks) <= 10)

    assert kept == ["aa"] and not_sent == ["u2", "u3"]


def _prior_turn(monkeypatch, caplog, prior, *, limit):
    """A grounded turn that carries `prior` (a prior reference) into the grounded answer prompt; every derived prompt
    budget is `limit`."""
    plan = FollowUpPlan(mode="local_expand", rewrite_query="What do the images say?", skip_retrieval=False,
                        pin_prior=False, carry_prior_to_prompt=True, hard_doc_ids=(), soft_doc_ids=(),
                        must_include_chunk_ids=(), must_include_image_ids=(), artifact_refs=(),
                        need_multimodal=False, reason="continuation")

    async def build_plan(**_kwargs):
        return plan

    monkeypatch.setattr(dialog_service, "build_follow_up_plan", build_plan)
    monkeypatch.setattr(dialog_service, "derive_prompt_budget", lambda *_a, **_k: limit)
    real_chat = dialog_service.async_chat
    monkeypatch.setattr(dialog_service, "async_chat",
                        lambda d, m, stream=True, **kw: real_chat(d, m, stream, prior_reference=prior, **kw))
    _answer_model(monkeypatch, _LONG_ANSWER)
    with caplog.at_level(logging.INFO):
        _, answer_mdl = fa._rc25_drive(monkeypatch, routes._grounder(), chunk_texts=["Passage 0."], batched=True)
    return answer_mdl


_PRIOR_SELECTED = [{"chunk_id": "p-a", SECTION_GROUP_KEY: "s"}, {"chunk_id": "p-b", SECTION_GROUP_KEY: "s"},
                   {"chunk_id": "p-big"}, {"chunk_id": "p-c"}]
_PRIOR_BLOCKS = [(0, "p-a"), (1, "p-b"), (2, "p-big"), (3, "p-c")]


def test_g25_packs_units_until_first_misfit_not_whole_drop(monkeypatch, caplog):
    """S7 (C2c): the prior group (two blocks) is kept whole in window 0; the oversized prior block stops packing and
    the small block after it is not sent (`prior:not_sent`). Mutation: today's whole-excerpt drop → the group is
    absent → fails; skip-and-continue → the last block is present → fails."""
    monkeypatch.setitem(_PRIOR_TEXT, 2, "[Evidence 2, Page 3 | Identifier: NOT_APPLICABLE] " + "word " * 30000)
    answer_mdl = _prior_turn(monkeypatch, caplog, _prior_state(_PRIOR_BLOCKS, _PRIOR_SELECTED), limit=20000)

    prompt = answer_mdl.prompts[-1]
    assert "Prior block 0." in prompt and "Prior block 1." in prompt
    assert "Prior block 3." not in prompt and "word word" not in prompt
    assert any("prior:not_sent ['p-big', 'p-c']" in m for m in fa._messages(caplog))


def test_g25_exact_fit_and_one_over(monkeypatch, caplog):
    """S9 (C2c): the prior unit is kept when the window-0 payload equals the limit exactly and dropped one token
    below. Mutation: `<` for `<=` → the exact-fit cell drops it → fails."""
    from rag.prompts.generator import prompt_payload_tokens

    prior = _prior_state([(0, "p-c")], [{"chunk_id": "p-c"}])
    history = [{"role": "user", "content": "Answer the user request using only the grounded visual evidence."}]
    probe = _prior_turn(monkeypatch, caplog, prior, limit=50000)
    exact = prompt_payload_tokens(probe.prompts[-1], history, tool_tokens=0)
    assert "Prior block 0." in probe.prompts[-1]

    monkeypatch.undo()
    _isolate(monkeypatch)
    kept = _prior_turn(monkeypatch, caplog, prior, limit=exact)
    assert "Prior block 0." in kept.prompts[-1]
    monkeypatch.undo()
    _isolate(monkeypatch)
    dropped = _prior_turn(monkeypatch, caplog, prior, limit=exact - 1)
    assert "Prior block 0." not in dropped.prompts[-1]


# --- S6, S10, S11, S14, S15, S19: the §8 note -----------------------------------------------------------------------


def _unit(uid, indices, member_ids, expected=None, kind="selected"):
    return EvidenceUnit(uid, kind, tuple(indices), tuple(member_ids), tuple(expected or member_ids), 0, None, False)


def _md(n, planned=None, submitted=None, unplanned=()):
    planned = frozenset(range(n)) if planned is None else frozenset(planned)
    submitted = planned if submitted is None else frozenset(submitted)
    return MemberDelivery(positions=n, planned=planned, submitted=submitted, grounded=submitted, fallback_runs=(),
                          unplanned_runs=tuple(unplanned), placed=())


def _record(units, failures=()):
    return DeliveryRecord(route="R1", exit="STAGE2", gate_fired=False, units=units, fragments=(),
                          input_delivery_failures=tuple(failures))


_PACKAGE = [{"chunk_id": "a", "docnm_kwd": "doc.pdf", "page_num": 1}, {"chunk_id": "b", "docnm_kwd": "doc.pdf", "page_num": 2}]
_MANIFEST = [{"id": "g1", "title": "Section title", "number": "1.2", "members": ["a", "b"], "expected": ["a", "b", "z"]}]


def test_overlap_unit_completeness_over_expected_span():
    """S6 (§8): completeness is measured over the expected span: a member that never reached the package makes the
    unit incomplete at `assembled` although every present member was delivered. Mutation: measure over `members` →
    reported complete → fails."""
    unit = _unit("g1", (0, 1), ("a", "b"), expected=("a", "b", "z"), kind="overlap")
    record = _record({"g1": UnitDelivery("g1", {0: _md(2), 1: _md(2)}, frozenset(), frozenset(), ())})

    (item,) = delivery_unit_items(record, [unit], _PACKAGE, _MANIFEST)
    assert item["text"] == "assembled" and item["label"] == "Section title (1.2)"


def test_note_reports_member_oversized_and_not_sent_as_input_delivery_failures():
    """S11 (F6, §8): input-delivery failures are reported as such with their fallback disposition, beside the first
    coverage missed; never as preservation. Mutation: report them as fallback (no failure line) → fails."""
    unit = _unit("g1", (0, 1), ("a", "b"))
    record = _record(
        {"g1": UnitDelivery("g1", {0: _md(3, planned={0, 1}, unplanned=((2, 3),)), 1: _md(2)}, frozenset(),
                            frozenset(), ())},
        failures=[("g1", 0, (2, 3), "unit:member_oversized")])

    (item,) = delivery_unit_items(record, [unit], _PACKAGE, [{**_MANIFEST[0], "expected": ["a", "b"]}],
                                  not_sent=["g1"])
    assert item["text"] == "planned"
    assert item["failures"] == [{"cause": "unit:member_oversized", "fallback": True},
                                {"cause": "unit:not_sent", "fallback": False}]
    note = render_delivery_note([], [item])
    assert "a passage too long to send (its stored text is in the evidence instead)" in note
    assert "a part that did not fit the request" in note


def test_member_image_states_and_foreign_member_union():
    """Review F4 helper: member-level image states (not admitted, failed load, planned-but-not-sent) and an overlap
    unit taking the state of its expected member another unit owns. Mutation: ignore foreign members → the overlap
    unit reports no image loss → fails."""
    from api.db.services.section_evidence import member_image_states

    specs = [{"members": [0]}, {"members": [1]}, {"members": [1]}, {"members": [2]}]
    admitted = specs[:3]  # spec 3 (member 2) not admitted
    record = _record({"g1": UnitDelivery("g1", {0: _md(1), 1: _md(1)}, frozenset({0, 1, 2}), frozenset({0, 2}),
                                         ())})
    states = member_image_states(record, specs, admitted)
    assert states == {1: "submitted", 2: "admitted"}

    package = _PACKAGE + [{"chunk_id": "c", "docnm_kwd": "doc.pdf", "page_num": 3}]
    g1 = _unit("g1", (0, 1), ("a", "b"))
    g2 = _unit("g2", (2,), ("c",), expected=("b", "c"), kind="overlap")
    manifests = [{**_MANIFEST[0], "expected": ["a", "b"]},
                 {"id": "g2", "title": "Overlap", "number": "", "members": ["c"], "expected": ["b", "c"]}]
    items = delivery_unit_items(_record({"g1": record.units["g1"], "g2": UnitDelivery("g2", {2: _md(1)}, frozenset(),
                                                                                         frozenset(), ())}),
                                [g1, g2], package, manifests, member_images={1: "submitted"})
    by_id = {item["unit_id"]: item for item in items}
    assert by_id["g2"]["images"] == "submitted"
    assert {"cause": "unit:images_partial", "fallback": False} in by_id["g2"]["failures"]


def test_overlap_group_names_the_image_loss_of_a_member_another_group_owns(monkeypatch, caplog):
    """Review F4 (RFC §8, union over the expected span for images): an overlap group whose expected member ck-1 is
    owned by g1 is named when ck-1's page image fails to load. Mutation: drop the member states at the capture →
    the overlap group's line is absent → fails."""
    overlap = {**_group("g2", ["ck-2"], title="Overlap"), "expected": ["ck-1", "ck-2"]}
    with caplog.at_level(logging.INFO):
        _, answer_mdl = fa._rc25_drive(monkeypatch, routes._grounder(), chunk_texts=["Passage 0.", "Passage 1.",
                                                                                      "Passage 2."],
                                       batched=True, load_fragment=routes._loader(missing={"img-1"}),
                                       manifests=[_group("g1", ["ck-0", "ck-1"]), overlap])

    stage2 = fa._stage2(answer_mdl)
    assert "- Overlap (1.2) (one document section): not all of its page images were included" in stage2


def test_complete_delivery_renders_no_unit_line():
    unit = _unit("g1", (0, 1), ("a", "b"))
    record = _record({"g1": UnitDelivery("g1", {0: _md(2), 1: _md(2)}, frozenset({1}), frozenset({1}), ())})

    assert delivery_unit_items(record, [unit], _PACKAGE, [{**_MANIFEST[0], "expected": ["a", "b"]}]) == []


def test_section_note_renders_from_delivery_record_without_trace_sink(monkeypatch, caplog):
    """S10 (T6/T7, astra #2): with no turn trace installed the grounded answer's note names the unit whose images were
    not admitted, read from the delivery record. Mutation: read a trace sink → no sink → no note → fails."""
    assert dialog_service.trace_enabled() is False
    with caplog.at_level(logging.INFO):
        _, answer_mdl = fa._rc25_drive(monkeypatch, routes._grounder(), chunk_texts=["Passage 0.", "Passage 1."],
                                       batched=True, setting={"vision_grounding_topk": 1})

    assert fa._group_trace(caplog)["units_not_admitted"] == ["ck-1"]
    stage2 = fa._stage2(answer_mdl)
    assert "Evidence delivery:" in stage2
    assert "- vision.pdf, page 2: not all of its page images were included; page images that could not be included." in stage2


def test_single_call_partial_admission_is_named_in_the_note(monkeypatch, caplog):
    """Review F1 (G10b, §8 visual `planned`): a group whose images the single call admits only partly (cap 2, three
    specs, every load OK) is named with `unit:images_partial`. Mutation: drop the partial unit → no line → fails."""
    routes._single_call_cap(monkeypatch, 2)
    with caplog.at_level(logging.INFO):
        _, answer_mdl = fa._rc25_drive(monkeypatch, routes._grounder(), chunk_texts=["Passage 0.", "Passage 1.",
                                                                                      "Passage 2."],
                                       batched=False, manifests=[_group("g1", ["ck-0", "ck-1", "ck-2"])])

    stage2 = fa._stage2(answer_mdl)
    assert ("- Section title (1.2) (one document section): not all of its page images were included; "
            "some page images left out.") in stage2


def test_text_turn_note_unchanged_without_delivery_record(monkeypatch):
    """S14 (C2f): a turn that answers from the text prompt carries the text path's note, never a delivery note.
    Mutation: render the delivery note on a text turn → "Evidence delivery" in the prompt → fails."""
    _answer_model(monkeypatch, _LONG_ANSWER)
    _, answer_mdl = fa._rc25_drive(monkeypatch, routes._grounder(), chunk_texts=["Passage 0.", "Passage 1."],
                                   batched=True, knowledges=("K",), setting={"vision_multimodal_answer": False},
                                   manifests=[_group("g1", ["ck-0", "ck-1"])])

    assert all("Evidence delivery" not in p for p in answer_mdl.prompts)


def test_worst_case_note_bounds_every_delivery_note():
    """S15 helper (C2g): the reserved worst case is at least as long (in tokens) as any note the units can produce.
    Mutation: reserve the text path's note → shorter than a real delivery note → fails."""
    from common.token_utils import num_tokens_from_string

    units = [_unit("g1", (0, 1), ("a", "b"))]
    worst = num_tokens_from_string(worst_case_delivery_note([], units, _PACKAGE, _MANIFEST))
    for text in ("assembled", "planned", "submitted", "kept", None):
        for images in ("admitted", "submitted", None):
            item = {"unit_id": "g1", "label": "Section title (1.2)", "group": True, "text": text, "images": images,
                    "failures": [{"cause": c, "fallback": True} for c in
                                 ("unit:member_oversized", "unit:not_sent", "unit:images_partial")]}
            assert num_tokens_from_string(render_delivery_note([], [item])) <= worst


def test_worst_case_note_bounds_a_routed_reference_not_sent():
    """Review F3: the worst case (`completeness=None`) renders a routed reference's longest status (`over_budget`), so
    the text path's reserve (invariant 162, `style_for_budget`) bounds the note of a group kb_prompt could not send,
    and the delivery-note reserve bounds an R3 note naming it. Mutation: worst case renders `incomplete` → the text
    path's reserve is shorter than its real note → fails. (On the delivery note the worst-case unit lines' extra
    causes already cover the difference.)"""
    from common.token_utils import num_tokens_from_string
    from api.db.services.section_evidence import (
        NOT_SENT, ReferenceResolution, _group_id, delivery_completeness, render_unresolved_note,
        unresolved_reference_items,
    )

    section = SimpleNamespace(span=None, node_ord=4, doc_id="doc-p")
    gid = _group_id(section)
    res = ReferenceResolution(reference=SimpleNamespace(text="1.2 Section title"), status="routed", section=section)
    units = [_unit(gid, (0, 1), ("a", "b"))]
    manifests = [{**_MANIFEST[0], "id": gid, "expected": ["a", "b"]}]
    items = delivery_unit_items(None, units, _PACKAGE, manifests, not_sent=[gid], kept_status={0: "unit:not_sent"})
    real = render_delivery_note(unresolved_reference_items([res], delivery_completeness(manifests, units, items)), items)

    assert "too long to include whole" in real
    assert num_tokens_from_string(real) <= num_tokens_from_string(
        worst_case_delivery_note([res], units, _PACKAGE, manifests))
    text_real = render_unresolved_note(unresolved_reference_items(
        [res], [{"id": gid, "status": "incomplete", "emission": NOT_SENT}]))
    text_reserve = render_unresolved_note(unresolved_reference_items([res], None))
    assert num_tokens_from_string(text_real) <= num_tokens_from_string(text_reserve)


def test_condensed_irreducible_singleton_is_recorded_not_sent_and_named():
    """Review F2: G28 records a singleton it cannot fit even in part as `unit:not_sent` (before: no status, so the
    R3 note took it as delivered). Mutation: leave it without status → no line → fails."""
    from api.db.services.evidence_units import NOT_SENT, pack_condensed_blocks

    blocks = ["ID: 0\nshort.", "ID: 1\n" + "x" * 200]
    kept, status = pack_condensed_blocks(blocks, [_unit("a", (0,), ("a",), kind="singleton"),
                                                  _unit("b", (1,), ("b",), kind="singleton")],
                                         limit=50, cost=lambda kept, body: len(_SEP.join(kept + [body])),
                                         trim=lambda kept, body: (None, {}))
    assert kept == ["ID: 0\nshort."] and status == {0: "in_answer_prompt", 1: NOT_SENT}
    units = [_unit("a", (0,), ("a",), kind="singleton"), _unit("b", (1,), ("b",), kind="singleton")]
    (item,) = delivery_unit_items(None, units, _PACKAGE, [], kept_status=status)
    assert item["unit_id"] == "b" and item["text"] == "kept"


def test_g26_carried_header_that_does_not_fit_continues_bare():
    """Review F5: when the carried header is what keeps the remainder's first sentence out of a window, the remainder
    continues bare (the split as before) instead of being omitted. Mutation: omit it → the overflow → fails."""
    header = "[Evidence 3, Page 4 | Identifier: NOT_APPLICABLE]"
    second = "C d e f g h i j."
    unit = f"{header} A b. {second}"
    calls = []

    def cost(units):
        calls.append(1)
        assert len(calls) < 500, "partition made no progress"
        return sum(len(u.split()) for u in units)

    budget = cost([f"{header} A b."])  # the header + the first sentence exactly; the second fits only bare
    assert cost([second]) <= budget < cost([f"{header}\n{second}"])
    windows, omitted = partition_evidence_windows([unit], budget, cost)

    assert omitted == [] and windows == [[f"{header} A b."], [second]]


def test_g26_remainder_at_the_next_block_keeps_that_blocks_header():
    """Review F5: a split at the separator leaves the next block's own header in front; no rule and no borrowed
    header precede it. Mutation: prepend the previous header → fails."""
    first = "[Evidence 1, Page 2 | Identifier: NOT_APPLICABLE] Alpha beta gamma."
    second = "[Evidence 2, Page 3 | Identifier: NOT_APPLICABLE] Delta epsilon zeta."
    unit = f"{first}{_SEP}{second}"

    def cost(units):
        return sum(len(u.split()) for u in units)

    # exactly the first block: the separator's rule (its own sentence) does not fit and starts the remainder
    windows, omitted = partition_evidence_windows([unit], cost([first]), cost)

    assert omitted == [] and windows == [[first], [second]]


def test_g26_text_without_headers_packs_as_before():
    """Review F5: the headers-only guard never applies to text without headers. Mutation: reject any prefix without a
    word character → the symbol-only unit is omitted → fails."""
    windows, omitted = partition_evidence_windows(["--- *** ---. Words follow here."], 3,
                                                  lambda units: sum(len(u.split()) for u in units))

    assert omitted == [] and windows[0] == ["--- *** ---."]


def test_frag_budget_reserves_the_worst_case_delivery_note(monkeypatch, caplog):
    """S15 (C2g): FRAG(R1)'s evidence budget measures the answer template with the worst-case delivery note: a longer
    reserve lowers the logged budget by its size. Mutation: reserve today's note → the budget does not move → fails."""
    import re

    def budget(reserve):
        caplog.clear()
        monkeypatch.setattr(dialog_service, "worst_case_delivery_note", lambda *_a, **_k: reserve)
        with caplog.at_level(logging.INFO):
            fa._rc25_drive(monkeypatch, routes._grounder(), chunk_texts=["Passage 0."], batched=True)
        (line,) = [m for m in fa._messages(caplog) if m.startswith("Grounding map-reduce:")]
        return int(re.search(r"evidence_token_budget=(\d+)", line).group(1))

    assert budget("") - budget("\n\nreserve " * 200) >= 200


def test_r3_condensed_prompt_carries_the_delivery_note_with_g28_not_sent(monkeypatch, caplog):
    """S19 (C2f', sol F2): on R3 the condensed prompt carries the delivery note built from the R3 record and G28's
    kept status: a group G28 could not keep is named as not sent. Mutation: keep the text path's note on R3 → no
    delivery note → fails."""
    from api.db.services import evidence_units

    real_pack = evidence_units.pack_condensed_blocks

    def pack(blocks, units, **kwargs):
        kept, status = real_pack(blocks, units, **kwargs)
        return kept[:1], {**status, **{i: evidence_units.NOT_SENT for i in (1, 2)}}

    monkeypatch.setattr(dialog_service, "pack_condensed_blocks", pack)
    _answer_model(monkeypatch, _LONG_ANSWER)
    grounder = routes._grounder(lambda regions, attempt: "")
    with caplog.at_level(logging.INFO):
        _, answer_mdl = fa._rc25_drive(monkeypatch, grounder, chunk_texts=["", "", ""], batched=True,
                                       source_texts=["Source 0.", "Source 1.", "Source 2."],
                                       manifests=[_group("g1", ["ck-1", "ck-2"])])

    prompt = answer_mdl.prompts[-1]
    assert "Evidence delivery:" in prompt
    (line,) = [ln for ln in prompt.splitlines() if ln.startswith("- Section title (1.2) (one document section): ")]
    assert "part of its text did not fit this request" in line
    assert line.endswith("a part that did not fit the request.")


# --- S16: R2x reply suffix ------------------------------------------------------------------------------------------


def test_r2x_not_sent_units_named_in_the_reply(monkeypatch, caplog):
    """S16 (O-q): the extraction call is the answer; the units R2X did not send are named in its reply suffix.
    Mutation: log only → the reply lacks the suffix → fails."""
    routes._extraction_query(monkeypatch)
    grounder = routes._grounder(lambda regions, attempt: "Transcribed passage.")
    with caplog.at_level(logging.INFO):
        final, _ = fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1.", "Passage 2."],
                                  batched=False, shared_limit=routes._cost((0, "Passage 0.", 1)))

    assert final["answer"].rstrip().endswith(
        "Part of the evidence was not transcribed, because it did not fit one request: "
        "vision.pdf, page 2; vision.pdf, page 3.")
