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
"""Invariant 231, slice S-B B2b-2a: R1 = FRAG(R1) wired in `async_chat` (plan `plan_evidence_unit.md` §4.4d).

Every pin drives the real `async_chat` through the grounding fixture of `test_dialog_service_final_answer.py`, with
the fragmented route's seams (`enumerate_unit_specs`, `_load_fragment`) stubbed on metadata. Each pin names the
mutation that makes it fail (plan §4.4d "Pins (B2b-2a)").
"""

import logging
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_dialog_service_final_answer as fa  # noqa: E402  (module stubs + the grounding fixture)

from api.db.services import dialog_service  # noqa: E402
from api.db.services.grounding_waves import LoadedImages  # noqa: E402
from common.llm_call_kind import TurnTrace, turn_trace  # noqa: E402

pytestmark = pytest.mark.p2


@pytest.fixture(autouse=True)
def _isolate_turn_database_reads(monkeypatch):
    """RC-166: the turn's database reads, stubbed with what the database returns for the fake ids."""
    fa.isolate_turn_database_reads(monkeypatch)
    # An unknown dataset has no configured symbol domain and no domain metadata: contract OFF (None).
    monkeypatch.setattr(dialog_service, "_detect_symbol_domains", lambda _kb_ids: None)


def _manifest(gid, members, *, title="Section title", number="1.2"):
    return {"id": gid, "doc_id": "doc-v", "title": title, "number": number, "members": list(members),
            "expected": list(members), "routed": False, "anchor": members[0], "span": None,
            "ranked_score": None, "ranked_by": None}


def _page_specs(extra=None, *, events=None):
    """An enumeration stub: one page spec per chunk with an image id, tagged with its unit (`extra[i]` = more specs
    for chunk i, as dicts without the unit tag)."""
    def enumerate_specs(prompt_chunks, *, units, **_kwargs):
        if events is not None:
            events.append(("enumerate",))
        unit_of = {i: u.id for u in units for i in u.indices}
        out = []
        for i, chunk in enumerate(prompt_chunks):
            specs = []
            if chunk.get("image_id"):
                specs.append({"kind": "page", "image_id": f"img-{i}", "page_num": chunk["page_num"]})
            specs.extend((extra or {}).get(i, ()))
            out.extend({"chunk_index": i, "doc_id": chunk["doc_id"], "unit_id": unit_of[i], "members": [i], **s}
                       for s in specs)
        return out
    return enumerate_specs


def _loader(events=None, *, missing=()):
    """A loader stub: every spec loads as `IMG<chunk index>` except those whose image id is in `missing`."""
    async def load(fragment, admitted):
        ids = tuple(s for s, _ in fragment.specs)
        if events is not None:
            events.append(("load", tuple(admitted[s]["chunk_index"] for s in ids)))
        ok = tuple(s for s in ids if admitted[s]["image_id"] not in missing)
        return LoadedImages(uris=[f"data:image/png;base64,IMG{admitted[s]['chunk_index']}" for s in ok], specs=ok,
                            failed=tuple(s for s in ids if s not in ok))
    return load


# Chunk 0 a page-scoped vision chunk; chunk 1 prose of the same document with a page (a U-P page-clause member).
_PROSE_OF_DOC_V = {0: {"vision_scope": "page"}, 1: {"doc_id": "doc-v", "kb_id": "kb-1", "page_num": 3}}


def _grounder(script=None):
    return fa._ScriptedGrounder(script or (lambda regions, attempt: fa._region_reply(regions)))


def _traced(run):
    trace = TurnTrace()
    token = turn_trace.set(trace)
    try:
        out = run()
    finally:
        turn_trace.reset(token)
    return out, trace


# --- P1, P6, P22, P24, P29: what each call carries ---------------------------------------------------------------


def test_text_only_group_is_one_block_one_call_carried_set_equals_members(monkeypatch, caplog):
    """P1 (G10, D1(b)): a text-only section group is one unit: its members' stored text travels whole in ONE text
    call under one unit header, and that call may cite exactly its members. Mutation: one call per member → fails."""
    grounder = _grounder()
    with caplog.at_level(logging.INFO):
        _, answer_mdl = fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=True,
                                       text_only_texts=["Note one.", "Note two."],
                                       manifests=[_manifest("g1", ["ck-1", "ck-2"])])

    (call,) = fa._text_only_calls(grounder)
    assert call["regions"] == (1, 2)
    locator = fa._locator(call)
    assert locator.count("[Section unit g1 | Section title (1.2)") == 1
    assert "Note one." in locator and "Note two." in locator
    assert fa._fallback_members(caplog) == []
    blocks = fa._stage2_blocks(fa._stage2(answer_mdl))
    assert set(blocks) == {0, 1, 2}


def test_quota_rejected_unit_text_is_planned_and_submitted(monkeypatch, caplog):
    """P6 (F1, G16): a unit outside the image quota loses its images, not its text: its member's stored text is
    planned in a text fragment and submitted. Mutation: plan text only for admitted units → no call carries it."""
    grounder = _grounder()
    with caplog.at_level(logging.INFO):
        fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                       setting={"vision_grounding_topk": 1})

    record = fa._group_trace(caplog)
    assert record["units_not_admitted"] == ["ck-1"]
    assert [c["regions"] for c in fa._image_calls(grounder)] == [(0,)]
    (text_call,) = fa._text_only_calls(grounder)
    assert "Passage 1." in fa._locator(text_call)
    assert "Passage 1." not in fa._locator(fa._image_calls(grounder)[0])


def test_source_routed_text_chunk_grounded_in_its_fragment_by_unit(monkeypatch, caplog):
    """P22 (G10, batch filter by unit): a section group holding a page chunk and a source-routed artifact (text-only
    by classification, an image through its source payload) is one fragment: both members' images and text travel in
    one call, and no separate text call carries the artifact. Mutation: carry by chunk → the unit splits → fails."""
    grounder = _grounder()
    artifact = {"doc_type_kwd": "table", "image_id": None, "img_id": None, "vision_scope": None}
    with caplog.at_level(logging.INFO):
        fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Artifact one."], batched=True,
                       image_limit=2, source_texts=[None, ""], chunk_extra={1: artifact},
                       manifests=[_manifest("g1", ["ck-0", "ck-1"])])

    assert [c["regions"] for c in grounder.calls] == [(0, 1)]
    locator = fa._locator(grounder.calls[0])
    assert locator.count("[Section unit g1") == 1 and "Artifact one." in locator


def test_empty_and_image_only_members_are_in_member_set_only(monkeypatch, caplog):
    """P24 (G1): an empty member is in the unit's member set and its image is sent, but it has no text position: the
    locator carries no block for it and it has no fallback run. Mutation: give the empty member a position → its
    block appears in the locator → fails."""
    grounder = _grounder()
    with caplog.at_level(logging.INFO):
        fa._rc25_drive(monkeypatch, grounder, chunk_texts=["", "Passage 1."], batched=True, image_limit=2,
                       manifests=[_manifest("g1", ["ck-0", "ck-1"])])

    (call,) = grounder.calls
    assert call["regions"] == (0, 1)
    locator = fa._locator(call)
    assert "[Region 0 |" not in locator and "[Region 1 | page 2]\nPassage 1." in locator
    assert fa._fallback_members(caplog) == []


def test_oversized_singleton_is_fragmented_not_cut(monkeypatch, caplog):
    """P29 (G9, C4): a singleton whose stored text exceeds one call's locator budget is split at position boundaries
    across consecutive fragments; every sentence reaches a grounder call, none is trimmed. Mutation: trim the member
    to the budget → a sentence never reaches a call → fails."""
    from common.token_utils import num_tokens_from_string

    sentences = [f"Sentence {i} of the long note carries words." for i in range(40)]
    text = " ".join(sentences)
    grounder = _grounder()
    with caplog.at_level(logging.INFO):
        fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=True, text_only_texts=[text],
                       shared_limit=num_tokens_from_string(text) // 3)

    text_calls = fa._text_only_calls(grounder)
    assert len(text_calls) > 1
    sent = "\n".join(fa._locator(c) for c in text_calls)
    assert all(s in sent for s in sentences)
    assert fa._group_trace(caplog)["input_delivery_failures"] == []


# --- P8, P9, P10, P11, P26, P30: enumeration, admission and loading -----------------------------------------------


def test_non_admitted_specs_are_never_loaded_and_metadata_precedes_load(monkeypatch, caplog):
    """P8 (F1): the whole package is enumerated on metadata first; only admitted units' specs are ever loaded.
    Mutation: load during enumeration (or before admission) → a non-admitted spec loads → fails."""
    events = []
    with caplog.at_level(logging.INFO):
        fa._rc25_drive(monkeypatch, _grounder(), chunk_texts=["Passage 0.", "Passage 1.", "Passage 2."], batched=True,
                       setting={"vision_grounding_topk": 2}, enumerate_specs=_page_specs(events=events),
                       load_fragment=_loader(events))

    assert events[0] == ("enumerate",)
    loads = [e[1] for e in events if e[0] == "load"]
    assert sorted(i for chunk_indices in loads for i in chunk_indices) == [0, 1]


def test_failed_load_keeps_quota_slot_and_reservation_when_another_loaded(monkeypatch, caplog):
    """P9 (F1/R6): a unit whose images fail to load after admission keeps its quota slot (the next unit is not
    admitted in its place) and its text is re-planned to a text call; the failed spec is recorded. Mutation:
    re-admit after loading → the third unit's image loads → fails."""
    events = []
    grounder = _grounder()
    with caplog.at_level(logging.INFO):
        fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1.", "Passage 2."], batched=True,
                       setting={"vision_grounding_topk": 2}, enumerate_specs=_page_specs(),
                       load_fragment=_loader(events, missing={"img-0"}))

    record = fa._group_trace(caplog)
    assert record["units_not_admitted"] == ["ck-2"]
    assert record["units"]["ck-0"]["images_not_admitted"] == [[0, "load"]]
    assert sorted(i for e in events for i in e[1]) == [0, 1]
    assert [c["regions"] for c in fa._image_calls(grounder)] == [(1,)]
    assert any("Passage 0." in fa._locator(c) for c in fa._text_only_calls(grounder))


def test_up_prose_member_with_page_reserves_before_admission(monkeypatch, caplog):
    """P10 (F3/R2, invariant 196 under U-P): a prose member of a document with stored page images counts as image-
    eligible for the locator reservation before admission. Mutation: count without the page clause → 1 → fails."""
    counts = []
    real_budget = dialog_service._multimodal_locator_text_budget

    def spy(*args, **kwargs):
        counts.append(kwargs.get("image_eligible_chunk_count"))
        return real_budget(*args, **kwargs)

    monkeypatch.setattr(dialog_service, "_multimodal_locator_text_budget", spy)
    with caplog.at_level(logging.INFO):
        fa._drive_grounding(monkeypatch, _grounder(), chunk_texts=["Passage 0."], batched=True, crops=True,
                            text_only_texts=["Prose of the same document."], chunk_extra=_PROSE_OF_DOC_V,
                            page_image_doc_ids={"doc-v"})

    assert counts == [2]


def test_preflight_true_with_oversized_first_group_and_empty_response_configured_reaches_grounder(monkeypatch, caplog):
    """P11 (G11, sol F6): the first unit (a three-member group, more images than one call takes) is enumerated,
    admitted and submitted whole across its fragments: the submitted spec set equals the enumerated set. Mutation:
    bound the enumeration (by `est_region_images`) → a spec is missing from the submitted set → fails."""
    # nine specs: more than `est_region_images` (6 here), which the old route's eager build was bounded by
    extra = {i: [{"kind": "page", "image_id": f"img-{i}-{k}", "page_num": 10 * (i + 1) + k} for k in (1, 2)]
             for i in range(3)}

    def run():
        with caplog.at_level(logging.INFO):
            fa._rc25_drive(monkeypatch, _grounder(), chunk_texts=["Passage 0.", "Passage 1.", "Passage 2.", "P3."],
                           batched=True, image_limit=2, setting={"vision_grounding_topk": 1},
                           enumerate_specs=_page_specs(extra), load_fragment=_loader(),
                           manifests=[_manifest("g1", ["ck-0", "ck-1", "ck-2"])])

    _, trace = _traced(run)
    (enumerated,) = trace.of_type("grounder.enumerated")
    group_keys = {k for k in enumerated["spec_keys"] if not k.startswith("3:")}
    submitted = {k for c in trace.of_type("grounder.call") for k in c["spec_keys"]}
    assert len(group_keys) == 9 and submitted == group_keys
    assert all(c["images"] <= 2 for c in trace.of_type("grounder.call"))


def test_missing_page_dispositions(monkeypatch, caplog):
    """P26 (three cells, a page image missing from storage): a member with a stored crop keeps its crop; a member
    whose only spec is the missing page reaches the grounder as text (re-planned) and its spec is recorded `load`;
    a text-only member is text. The enumerator cell (an unmarked structural member gets no crop, invariant 208) is
    `test_unmarked_structural_sends_page` (B2a). Mutation: drop the re-plan → member 1's text never reaches a call."""
    extra = {0: [{"kind": "stored", "image_id": "crop-0", "page_num": 1}]}
    grounder = _grounder()
    with caplog.at_level(logging.INFO):
        fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True, image_limit=2,
                       text_only_texts=["Note two."], enumerate_specs=_page_specs(extra),
                       load_fragment=_loader(missing={"img-0", "img-1"}))

    record = fa._group_trace(caplog)
    (image_call,) = fa._image_calls(grounder)
    assert image_call["regions"] == (0,) and image_call["images"] == 1  # the crop, not the missing page
    assert record["units"]["ck-0"]["images_not_admitted"] == [[0, "load"]]
    assert record["units"]["ck-1"]["images_not_admitted"] == [[2, "load"]]
    text = "\n".join(fa._locator(c) for c in fa._text_only_calls(grounder))
    assert "Passage 1." in text and "Note two." in text


def test_failed_load_singleton_text_reaches_the_grounder_when_another_loaded(monkeypatch, caplog):
    """P30 (§2.2, FRAG): a singleton whose every image fails to load is re-planned as a text fragment and its stored
    text reaches a grounder call, because another fragment loaded. Mutation: drop the re-plan → fails."""
    grounder = _grounder()
    with caplog.at_level(logging.INFO):
        fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                       enumerate_specs=_page_specs(), load_fragment=_loader(missing={"img-1"}))

    assert [c["regions"] for c in fa._image_calls(grounder)] == [(0,)]
    (text_call,) = fa._text_only_calls(grounder)
    assert "Passage 1." in fa._locator(text_call)
    assert dict(fa._group_trace(caplog)["fragments"])["R1:ck-1#0"] == "no_images"


# --- R1, R9a, W-exc, W-ua: the route and its exits -----------------------------------------------------------------


def test_no_model_is_r0(monkeypatch, caplog):
    """R1 / R1+ (B2b-2b X1, O-i): without a grounder model the turn is R0: no enumeration, no image load, no grounder
    call, no delivery record. Mutations: route to FRAG(R1) without a model → the enumeration runs → fails; enter the
    single-call loop and break after loading (today's load-and-break) → a load event → fails."""
    events = []
    with caplog.at_level(logging.INFO):
        fa._rc25_drive(monkeypatch, None, chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                       enumerate_specs=_page_specs(events=events), load_fragment=_loader(events))

    assert events == []
    assert not any(m.startswith("Evidence trace [groups]") for m in fa._messages(caplog))


def test_wired_r1_gate_redo_states(monkeypatch, caplog):
    """R9a: the gate fires (no image call produced a block or carried stored text) → R2REDO → today's single call;
    the states are acyclic and R2REDO is entered once. Mutation: skip the exit mapping → no single call → fails."""
    def script(regions, attempt):
        return fa._region_reply(regions) if attempt == 1 else ""  # the R1 calls say nothing, the redo answers

    grounder = _grounder(script)

    def run():
        with caplog.at_level(logging.INFO):
            return fa._rc25_drive(monkeypatch, grounder, chunk_texts=["", ""], batched=True)

    (_, answer_mdl), trace = _traced(run)
    record = fa._group_trace(caplog, route="R1")
    assert record["states"] == ["FRAG(R1)", "AGG", "R2REDO"] and record["gate_fired"] is True
    assert [r.get("reason") for r in trace.of_type("route") if r["route"] == "R2REDO"] == ["no_image_batch_evidence"]
    assert [c["regions"] for c in grounder.calls] == [(0,), (1,), (0,)]  # the redo: one call at the cap (B2b-2b X2)
    redo = fa._group_trace(caplog, route="R2REDO")  # X4: the redo's call goes through AGG with the gate off
    assert redo["states"] == ["FRAG(R1)", "AGG", "R2REDO", "AGG", "STAGE2"] and redo["gate_fired"] is None
    assert "Grounded region 0 text." in fa._stage2(answer_mdl)


def test_r1_preparation_exception_takes_the_single_call_redo(monkeypatch, caplog):
    """W-exc (P-exc): an exception in the R1 preparation (here the enumeration) is caught inside FRAG(R1) and takes
    today's single-call redo. Mutation: catch outside the R1 block → the exception propagates → fails."""
    real = _page_specs()
    enumerations = []

    def broken_once(*args, **kwargs):  # R2REDO enumerates again (B2b-2b, O-j): only R1's enumeration breaks
        enumerations.append(1)
        if len(enumerations) == 1:
            raise RuntimeError("enumeration broke")
        return real(*args, **kwargs)

    grounder = _grounder()
    with caplog.at_level(logging.INFO):
        _, answer_mdl = fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                                       enumerate_specs=broken_once)

    assert any(m.startswith("Batched grounding failed") for m in fa._messages(caplog))
    assert [c["regions"] for c in grounder.calls] == [(0,)]  # today's single call at the cap, no R1 call
    assert "Grounded region 0 text." in fa._stage2(answer_mdl)


class _Excluded(BaseException):
    pass


def test_baseexception_passes_the_r1_catch(monkeypatch):
    """W-ua: a BaseException (the harness's `UAExcluded`, a cancellation) is never a redo: it leaves the R1 block.
    Mutation: `except BaseException` → swallowed → a single call runs → fails."""
    def excluded(*_args, **_kwargs):
        raise _Excluded()

    grounder = _grounder()
    with pytest.raises(_Excluded):
        fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                       enumerate_specs=excluded)
    assert grounder.calls == []


# --- W-spec, W-stage2, W-redo0, W-loc, W-cls, W-lim, W-cat: outputs -------------------------------------------------


def test_persisted_specs_are_the_submitted_specs_in_admitted_order(monkeypatch, caplog):
    """W-spec: the persisted image specs are the specs that reached a grounder call, in admitted order; a spec that
    failed to load is not persisted. Mutation: report the admitted specs → the failed one is persisted → fails."""
    with caplog.at_level(logging.INFO):
        final, _ = fa._rc25_drive(monkeypatch, _grounder(), chunk_texts=["Passage 0.", "Passage 1.", "Passage 2."],
                                  batched=True, enumerate_specs=_page_specs(),
                                  load_fragment=_loader(missing={"img-1"}))

    persisted = final["reference"]["multimodal_prompt_image_specs"]  # sanitized to kind / image_id / page_num
    assert [s["image_id"] for s in persisted] == ["img-0", "img-2"]


def test_r1_stage2_turn_answers_from_grounded_evidence_without_uris(monkeypatch, caplog):
    """W-stage2 (O-c): FRAG(R1) releases every fragment's images after its call, yet the turn takes the grounded
    Stage-2 answer (the delivered flag, not `multimodal_images`). Mutation: test `multimodal_images` at the post-
    grounding gate → the text answer runs → fails."""
    with caplog.at_level(logging.INFO):
        _, answer_mdl = fa._rc25_drive(monkeypatch, _grounder(), chunk_texts=["Passage 0.", "Passage 1."],
                                       batched=True)

    assert fa._group_trace(caplog)["exit"] == "STAGE2"
    evidence = fa._stage2(answer_mdl)
    assert "Grounded region 0 text." in evidence and "Grounded region 1 text." in evidence


def test_r1_gate_fires_then_redo_loads_no_images_takes_the_text_exit(monkeypatch, caplog):
    """W-redo0 (sol F1): FRAG(R1) delivered images, the gate fired, and the single-call redo loads none: the turn
    takes the no-evidence route, not the grounded one. Mutation (sol F1's failure mode): set the delivered flag when
    FRAG(R1) reaches AGG and keep it through R2REDO (no reset, the single call only adds to it) → the post-grounding
    branch is entered with no images → fails. The R2REDO reset alone is defensive: the flag is set only on the
    STAGE2/R3 exits and the single call rewrites it, so removing just the reset changes nothing (sol diff review)."""
    grounder = _grounder(lambda regions, attempt: "")
    with caplog.at_level(logging.INFO):
        fa._rc25_drive(monkeypatch, grounder, chunk_texts=["", ""], batched=True, load_images=1)

    assert fa._group_trace(caplog, route="R1")["gate_fired"] is True
    assert [c["regions"] for c in grounder.calls] == [(0,), (1,)]  # the redo loaded nothing and made no call
    assert fa._group_trace(caplog, route="R2REDO")["states"][-2:] == ["NO_IMAGES", "R4"]
    assert not any(m.startswith("Multimodal grounding produced no usable evidence") for m in fa._messages(caplog))
    assert not any(m.startswith("Using grounded multimodal final answer") for m in fa._messages(caplog))


def test_r1_call_locator_is_the_rendered_unit_locator_with_rule(monkeypatch, caplog):
    """W-loc (sol F3): an R1 call's locator is the rendered unit locator of the stored text, byte for byte (a body
    holding `[Page 2 | locator]` and `[Locator]` is not rewritten), and the prompt carries the unit-header rule.
    Mutation: pass the locator through `_locator_text_for_grounder` → the body is rewritten → fails."""
    body = "See [Page 2 | locator] and [Locator] in the margin."
    grounder = _grounder()
    with caplog.at_level(logging.INFO):
        fa._rc25_drive(monkeypatch, grounder, chunk_texts=[body], batched=True, text_only_texts=["Note one."])

    (call,) = fa._image_calls(grounder)
    assert fa._locator(call) == fa._unit_locator((0, body, 1))
    assert "[Section unit" in call["system"].split("Rules:\n", 1)[1]


def test_up_prose_member_grounded_block_is_headed_page_like_its_fallback(monkeypatch, caplog):
    """W-cls (sol F4): under the page clause a prose member with a page spec is not text-only for the grounder: its
    locator block, its grounded block and its fallback all carry `Page P`. Mutation: drop `text_only=` at the parse →
    the grounded block is headed `Text K` → fails."""
    def enumerate_specs(prompt_chunks, *, units, page_clause, **_kwargs):
        assert page_clause is True
        return [{"chunk_index": 1, "kind": "page", "image_id": "img-1", "page_num": 3, "doc_id": "doc-v",
                 "unit_id": "ck-1", "members": [1]}] + _page_specs()(prompt_chunks, units=units)

    def script(regions, attempt):
        return "[Region 1 | Identifier: NOT_APPLICABLE] Grounded prose." if regions == (1,) else fa._region_reply(regions)

    grounder = _grounder(script)
    with caplog.at_level(logging.INFO):
        _, answer_mdl = fa._drive_grounding(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=True,
                                            crops=True, text_only_texts=["Prose of the same document."],
                                            chunk_extra=_PROSE_OF_DOC_V, page_image_doc_ids={"doc-v"},
                                            enumerate_specs=enumerate_specs)

    prose_call = next(c for c in fa._image_calls(grounder) if c["regions"] == (1,))
    assert "[Region 1 | page 3]" in fa._locator(prose_call)
    assert fa._stage2_blocks(fa._stage2(answer_mdl))[1] == ["[Evidence 1, Page 3 | Identifier: NOT_APPLICABLE] Grounded prose."]


def test_r1_image_limit_recuts_a_packed_fragment_at_the_cap(monkeypatch, caplog):
    """W-lim (sol F7): with `regions_per_batch` 0 two units share one image call; the provider rejects it (`X > N`):
    wave 2 re-cuts the pack at the learned cap, a child that fails takes its unit's stored-text fallback, and the
    persisted specs are the submitted ones. Mutation: map the limit error to ERROR → no child call → fails."""
    def script(regions, attempt):
        if len(regions) == 2:
            return "**ERROR**: Too many images in request: 2 > 1"
        return "**ERROR**: SERVER_ERROR - upstream 503" if regions == (1,) else fa._region_reply(regions)

    grounder = _grounder(script)
    with caplog.at_level(logging.INFO):
        final, answer_mdl = fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."],
                                           batched=True, image_limit=2,
                                           setting={"vision_grounding_regions_per_batch": 0})

    regions = [c["regions"] for c in grounder.calls]
    assert regions[0] == (0, 1) and (0,) in regions and (1,) in regions
    assert fa._fallback_members(caplog) == [1]
    blocks = fa._stage2_blocks(fa._stage2(answer_mdl))
    assert blocks[0] == ["[Evidence 0, Page 1 | Identifier: NOT_APPLICABLE] Grounded region 0 text."]
    assert blocks[1] == ["[Evidence 1, Page 2 | Identifier: NOT_APPLICABLE] Passage 1."]
    persisted = final["reference"]["multimodal_prompt_image_specs"]  # sanitized to kind / image_id / page_num
    assert [s["image_id"] for s in persisted] == ["img-0", "img-1"]


def test_catalog_r1_fragments_carry_stored_text_and_keep_fallback(monkeypatch, caplog):
    """W-cat (O-e revised, sol F2): a catalog turn without crops plans every member's stored text like every mode:
    an image fragment carries it, a failed image call falls back to it, and a text-only member gets its text call
    (supersedes `rc25_catalog_without_crops_has_no_main_locator_and_no_text_only_section`). Mutation: withhold the
    catalog member text → no fallback, the gate fires → fails."""
    def script(regions, attempt):
        return "**ERROR**: SERVER_ERROR - upstream 503" if regions == (0,) else fa._region_reply(regions)

    grounder = _grounder(script)
    with caplog.at_level(logging.INFO):
        _, answer_mdl = fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                                       mode="catalog", crops=False, text_only_texts=["Epub note two."])

    assert [fa._locator(c) for c in fa._image_calls(grounder) if c["regions"] == (1,)] == [
        fa._unit_locator((1, "Passage 1.", 2))]
    assert [fa._locator(c) for c in fa._text_only_calls(grounder)] == [fa._unit_locator((2, "Epub note two.", None))]
    assert fa._group_trace(caplog)["exit"] == "STAGE2" and fa._fallback_members(caplog) == [0]
    assert "[Evidence 0, Page 1 | Identifier: NOT_APPLICABLE] Passage 0." in fa._stage2(answer_mdl)


# === B2b-2b: the single-call routes on unit admission (plan §4.4e "Pins (B2b-2b)") ================================


def _single_call_cap(monkeypatch, cap):
    """The turn's image limit (`final_limit`) at `cap`: the single call's attempt cap is `cap` and the turn stays on
    the single-call routes (the estimate never exceeds the per-call budget)."""
    import dataclasses

    real = dialog_service._multimodal_image_budget
    monkeypatch.setattr(dialog_service, "_multimodal_image_budget",
                        lambda *a, **kw: dataclasses.replace(real(*a, **kw), final_limit=cap))


def _cost(*members):
    from common.token_utils import num_tokens_from_string

    return num_tokens_from_string(fa._unit_locator(*members))


def _broken_once(real):
    """An enumeration that breaks on R1 only (W-exc → R2REDO, `batched_exception`); the redo enumerates again (O-j)."""
    calls = []

    def enumerate_specs(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("enumeration broke")
        return real(*args, **kwargs)
    return enumerate_specs


def _extraction_query(monkeypatch):
    """The turn is a passage-extraction query: mode extraction (R2X) and the grounded direct answer."""
    monkeypatch.setattr(dialog_service, "_is_passage_extraction_query", lambda _q: True)


def test_r2_one_call_carries_every_unit_text_and_image(monkeypatch, caplog):
    """X-one (X0, G10b): a text-only unit beside an image unit, locator within budget: exactly one `grounder.single`
    call carries the image and every unit's stored text; no text call. Mutation: build the plan with `cut_fragments` →
    the text-only unit gets its own text fragment → a second call → fails."""
    grounder = _grounder()
    with caplog.at_level(logging.INFO):
        _, answer_mdl = fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=False,
                                       text_only_texts=["Note one."])

    (call,) = grounder.calls
    assert call["kind"] == "grounder.single" and call["regions"] == (0,)
    assert fa._locator(call) == fa._unit_locator((0, "Passage 0.", 1), (1, "Note one.", None))
    record = fa._group_trace(caplog)
    assert record["states"] == ["R2", "AGG", "STAGE2"] and record["fragments"] == [["R2:single", "ok"]]
    assert "Grounded region 0 text." in fa._stage2(answer_mdl)


def test_zero_images_r2x_breaks_text_answer_no_r2y(monkeypatch, caplog):
    """R2 (§2.2): an extraction turn whose single call loads no image makes no call and exits NO_IMAGES → R4, the text
    answer, never R2y's fixed reply. Mutation: enter R2y (aggregate's R2X exit) on zero images → the fixed text → fails."""
    from api.db.services.vision_pipeline import _multimodal_insufficient_visible_evidence

    _extraction_query(monkeypatch)
    grounder = _grounder()
    with caplog.at_level(logging.INFO):
        final, _ = fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=False, load_images=False)

    assert grounder.calls == []
    assert fa._group_trace(caplog)["states"] == ["R2X", "NO_IMAGES", "R4"]
    assert final["answer"] != _multimodal_insufficient_visible_evidence("extraction")
    assert not any(m.startswith("Multimodal grounding produced no usable evidence") for m in fa._messages(caplog))


@pytest.mark.parametrize("cell", ["R2", "R2REDO"])
def test_zero_images_r2_and_r2redo_single_call_exit_r4_no_fallback(monkeypatch, caplog, cell):
    """R3 (§2.2): zero images loaded on R2 / R2REDO: no call, NO_IMAGES → R4, the delivery record writes no fallback and
    the turn takes the text answer. Mutation: aggregate on NO_IMAGES with a write → fallback runs → fails."""
    grounder = _grounder()
    kwargs = ({"batched": False} if cell == "R2"
              else {"batched": True, "enumerate_specs": _broken_once(_page_specs())})
    with caplog.at_level(logging.INFO):
        fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], load_images=False, **kwargs)

    assert grounder.calls == []
    record = fa._group_trace(caplog, route=cell)
    assert record["states"][-2:] == ["NO_IMAGES", "R4"]
    assert all(not unit["fallback_runs"] for unit in record["units"].values())
    assert not any(m.startswith("Multimodal grounding produced no usable evidence") for m in fa._messages(caplog))


def _failed_visual_member_turn(monkeypatch, caplog, **kwargs):
    grounder = _grounder(lambda regions, attempt: fa._region_reply((0, 1)))
    with caplog.at_level(logging.INFO):
        _, answer_mdl = fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."],
                                       load_fragment=_loader(missing={"img-1"}), **kwargs)
    (call,) = grounder.calls
    return call, answer_mdl


def test_r2_failed_visual_member_keeps_locator_block_and_valid_region_from_admitted_units(monkeypatch, caplog):
    """R4 (O-g, G20/G21): unit ck-1's image fails to load; the call still carries its stored text and may cite it, so
    its grounded block reaches Stage 2. Mutation: derive locator/regions from the loaded specs → member 1 absent from
    the locator, its block dropped → fails."""
    call, answer_mdl = _failed_visual_member_turn(monkeypatch, caplog, batched=False,
                                                  enumerate_specs=_page_specs())

    assert call["regions"] == (0,) and "Passage 1." in fa._locator(call)
    assert "Grounded region 1 text." in fa._stage2(answer_mdl)
    assert fa._group_trace(caplog)["units"]["ck-1"]["images_not_admitted"] == [[1, "load"]]


def test_r2redo_failed_visual_member_keeps_locator_block_and_valid_region(monkeypatch, caplog):
    """R5: as R4 on the redo (R1's enumeration broke → R2REDO, which enumerates again). Mutation: as R4 → fails."""
    call, answer_mdl = _failed_visual_member_turn(monkeypatch, caplog, batched=True,
                                                  enumerate_specs=_broken_once(_page_specs()))

    assert call["regions"] == (0,) and "Passage 1." in fa._locator(call)
    assert "Grounded region 1 text." in fa._stage2(answer_mdl)
    assert fa._group_trace(caplog, route="R2REDO")["states"] == ["FRAG(R1)", "R2REDO", "AGG", "STAGE2"]


def test_r2_partial_admission_text_complete(monkeypatch, caplog):
    """R6 (G10b): images over `attempt_max_images` are admitted unit by unit (ck-1's image is not admitted); text is
    never decided by image admission: the call carries both units' stored text. Mutation: cut the text with the
    images → "Passage 1." absent → fails."""
    _single_call_cap(monkeypatch, 1)
    grounder = _grounder()
    with caplog.at_level(logging.INFO):
        _, answer_mdl = fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."],
                                       batched=False)

    (call,) = grounder.calls
    assert call["regions"] == (0,)
    assert "Passage 0." in fa._locator(call) and "Passage 1." in fa._locator(call)
    assert fa._group_trace(caplog)["units_not_admitted"] == ["ck-1"]


def test_r2x_not_sent_and_note(monkeypatch, caplog):
    """R7 (X6, D1(b), O-h): R2X never enters FRAG; at the first unit whose text does not fit the locator budget it and
    every later unit are `unit:not_sent`, named by the record and its log. Mutation: enter FRAG on R2X → two calls /
    FRAG states → fails."""
    _extraction_query(monkeypatch)
    grounder = _grounder(lambda regions, attempt: "Transcribed passage.")
    with caplog.at_level(logging.INFO):
        fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1.", "Passage 2."], batched=False,
                       shared_limit=_cost((0, "Passage 0.", 1)))

    (call,) = grounder.calls
    assert call["kind"] == "grounder.extraction" and call["regions"] == (0, 1, 2)
    assert fa._locator(call) == fa._unit_locator((0, "Passage 0.", 1))  # the prefix that fits, later units absent
    record = fa._group_trace(caplog)
    assert record["states"] == ["R2X", "R2x"] and record["not_sent"] == ["ck-1", "ck-2"]
    assert [(u, m, cause) for u, m, _run, cause in record["input_delivery_failures"]] == [
        ("ck-1", 1, "unit:not_sent"), ("ck-2", 2, "unit:not_sent")]


def test_r2x_locator_is_the_unit_locator_of_the_units_that_fit(monkeypatch, caplog):
    """X-r2xloc (sol F3 of §4.4d): the extraction call's locator is the rendered unit locator of the units it sends,
    the stored text as stored, not the trimmed source-payload build. Mutation: send the trimmed build → fails."""
    _extraction_query(monkeypatch)
    grounder = _grounder(lambda regions, attempt: "Transcribed passage.")
    with caplog.at_level(logging.INFO):
        fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=False,
                       source_texts=["Source zero locator.", "Source one locator."])

    (call,) = grounder.calls
    assert fa._locator(call) == fa._unit_locator((0, "Passage 0.", 1), (1, "Passage 1.", 2))


def test_r2_locator_overflow_enters_frag_once_gate_off(monkeypatch, caplog):
    """R8 (G9): the single call's text over the shared locator budget is never trimmed: the turn enters FRAG(R2) once,
    the gate off, and each fragment carries its unit's whole text. Mutation: FRAG re-enters ROUTE or arms the gate →
    other states / gate_fired → fails."""
    limit = max(_cost((0, "Passage 0.", 1)), _cost((1, "Passage 1.", 2)))
    grounder = _grounder()
    with caplog.at_level(logging.INFO):
        _, answer_mdl = fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."],
                                       batched=False, shared_limit=limit)

    assert [(c["kind"], c["regions"]) for c in grounder.calls] == [
        ("grounder.image_batch", (0,)), ("grounder.image_batch", (1,))]
    assert [fa._locator(c) for c in grounder.calls] == [
        fa._unit_locator((0, "Passage 0.", 1)), fa._unit_locator((1, "Passage 1.", 2))]
    record = fa._group_trace(caplog)
    assert record["states"] == ["R2", "FRAG(R2)", "AGG", "STAGE2"] and record["gate_fired"] is None
    evidence = fa._stage2(answer_mdl)
    assert "Grounded region 0 text." in evidence and "Grounded region 1 text." in evidence


def test_wired_states_visited_acyclic(monkeypatch, caplog):
    """R9 (RFC §6.5): R1 → gate → R2REDO → FRAG(R2REDO) when the redo's text overflows (the R2REDO → AGG cell is
    `test_wired_r1_gate_redo_states`); R2REDO once, FRAG at most twice. Mutation: a second redo → RouteError → fails."""
    limit = max(_cost((2, "Note one.", None)), _cost((3, "Note two.", None)))
    grounder = _grounder(lambda regions, attempt: "")
    with caplog.at_level(logging.INFO):
        fa._rc25_drive(monkeypatch, grounder, chunk_texts=["", ""], batched=True, shared_limit=limit,
                       text_only_texts=["Note one.", "Note two."])

    assert fa._group_trace(caplog, route="R1")["gate_fired"] is True
    states = fa._group_trace(caplog, route="R2REDO")["states"]
    assert states == ["FRAG(R1)", "AGG", "R2REDO", "FRAG(R2REDO)", "AGG", "STAGE2"]
    assert states.count("R2REDO") == 1 and sum(s.startswith("FRAG") for s in states) == 2


@pytest.mark.parametrize("reply", ["stall", "empty"])
def test_r2_timeout_and_empty_parse_take_the_stored_text_fallback(monkeypatch, caplog, reply):
    """X-tmo (C9/C11): a timed-out or empty-parsing single call answers from the stored-text fallback through STAGE2
    (AGG, gate off). Mutation: route a failed call to R3 → the condensed path → fails."""
    grounder = _grounder(lambda regions, attempt: fa._STALL if reply == "stall" else "")
    with caplog.at_level(logging.INFO):
        _, answer_mdl = fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=False)

    record = fa._group_trace(caplog)
    assert record["exit"] == "STAGE2" and dict(record["fragments"]) == {
        "R2:single": "timeout" if reply == "stall" else "parse_empty"}
    assert "Passage 0." in fa._stage2(answer_mdl)
    assert not any(m.startswith("Multimodal grounding produced no usable evidence") for m in fa._messages(caplog))


def test_r2_image_limit_readmits_at_the_cap_by_unit(monkeypatch, caplog):
    """X-lim (X2): a limit error re-admits at the learned cap by unit: unit ck-1's second image no longer fits and
    ck-1 is `unit:images_partial`. Mutation: retry with the same admitted set → the same 3 images → fails."""
    def script(regions, attempt):
        return "**ERROR**: Too many images in request: 3 > 2" if len(regions) == 3 else fa._region_reply(regions)

    grounder = _grounder(script)
    extra = {1: [{"kind": "page", "image_id": "img-1b", "page_num": 2}]}
    with caplog.at_level(logging.INFO):
        fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=False,
                       enumerate_specs=_page_specs(extra))

    assert [c["regions"] for c in grounder.calls] == [(0, 1, 1), (0, 1)]
    assert any("unit:images_partial ck-1" in m for m in fa._messages(caplog))
    assert fa._group_trace(caplog)["exit"] == "STAGE2"


def test_r2_three_shrinking_limit_rejections_stop_at_max_attempts_and_fall_back(monkeypatch, caplog):
    """X-limx (sol F3): every reply discloses a smaller cap: exactly `_GROUNDING_IMAGE_LIMIT_MAX_ATTEMPTS` calls, then
    the call is an error (no wave 2 on the single call) and the turn answers from the stored-text fallback. Mutation:
    loop until the limit stops shrinking → a fourth call → fails."""
    from api.db.services.vision_pipeline import _GROUNDING_IMAGE_LIMIT_MAX_ATTEMPTS

    _single_call_cap(monkeypatch, 4)
    grounder = _grounder(lambda regions, attempt: f"**ERROR**: Too many images in request: {len(regions)} > "
                                                  f"{len(regions) - 1}")

    def run():
        with caplog.at_level(logging.INFO):
            return fa._rc25_drive(monkeypatch, grounder, chunk_texts=[f"Passage {i}." for i in range(4)],
                                  batched=False)

    (_, answer_mdl), trace = _traced(run)
    assert [len(c["regions"]) for c in grounder.calls] == [4, 3, 2][:_GROUNDING_IMAGE_LIMIT_MAX_ATTEMPTS]
    # every attempt is a call record, the rejected ones too (sol diff review): two limit rejections, then the error
    assert [(r["attempts"], r["images"], r["status"]) for r in trace.of_type("grounder.call")] == [
        (1, 4, "image_limit"), (2, 3, "image_limit"), (3, 2, "error")]
    record = fa._group_trace(caplog)
    assert record["exit"] == "STAGE2" and dict(record["fragments"]) == {"R2:single": "error"}
    assert "Passage 0." in fa._stage2(answer_mdl) and "Passage 3." in fa._stage2(answer_mdl)


def test_frag_r2_second_limit_in_wave_two_takes_the_fallback_no_third_wave(monkeypatch, caplog):
    """X-limf (sol F3): on FRAG(R2) an image-limit error re-cuts once (wave 2); a second limit error in wave 2 (whose
    fragment could be re-cut again at the smaller cap) takes the stored-text fallback, no third wave. Mutation:
    re-cut again in a third wave → extra calls → fails."""
    def script(regions, attempt):
        if 0 in regions and len(regions) > 1:
            return f"**ERROR**: Too many images in request: {len(regions)} > {len(regions) - 1}"
        return fa._region_reply(regions)

    limit = max(_cost((0, "Passage 0.", 1)), _cost((1, "Passage 1.", 2)))
    grounder = _grounder(script)
    extra = {0: [{"kind": "page", "image_id": f"img-0{c}", "page_num": 1} for c in "bc"]}
    with caplog.at_level(logging.INFO):
        _, answer_mdl = fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."],
                                       batched=False, shared_limit=limit, enumerate_specs=_page_specs(extra))

    # wave 1: three images, "3 > 2"; wave 2 at cap 2: (0, 0) answers "2 > 1" and is not re-cut, (0,) answers
    assert [c["regions"] for c in grounder.calls if 0 in c["regions"]] == [(0, 0, 0), (0, 0), (0,)]
    record = fa._group_trace(caplog)
    assert record["states"] == ["R2", "FRAG(R2)", "AGG", "STAGE2"]
    # the wave-2 limit error stays `image_limit` (no re-cut); member 0's text travels with both wave-2 image
    # fragments (B1 `_cut_unit`), and the one-image fragment grounded it
    assert record["fragments"] == [["R2:ck-0#0", "superseded"], ["R2:ck-1#0", "ok"], ["R2:ck-0#0#0", "image_limit"],
                                   ["R2:ck-0#0#1", "ok"]]
    assert "Grounded region 0 text." in fa._stage2(answer_mdl)


def test_r2_no_stored_text_reaches_the_condensed_fallback(monkeypatch, caplog):
    """X-r3 (G28): AGG has no evidence (no grounded block, no stored text) → R3 → the condensed path over the source
    text. Mutation: write evidence for an empty member → STAGE2 → fails."""
    grounder = _grounder(lambda regions, attempt: "")
    with caplog.at_level(logging.INFO):
        fa._drive_grounding(monkeypatch, grounder, chunk_texts=[""], source_texts=["Passage 0."], batched=False)

    assert fa._group_trace(caplog)["exit"] == "R3"
    assert fa._no_evidence_route(caplog) == ["condensed retrieved-text answer"]


def test_r2x_transcription_is_the_direct_answer(monkeypatch, caplog):
    """X-r2x (async_chat, sol F2): an R2X call's transcription exits R2x and is the turn's direct answer, with no
    fallback block. Mutation: keep `aggregate`'s blocks-only predicate → R2y → the fixed failure text → fails."""
    _extraction_query(monkeypatch)
    grounder = _grounder(lambda regions, attempt: "Transcribed passage.")
    with caplog.at_level(logging.INFO):
        final, _ = fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=False)

    record = fa._group_trace(caplog)
    assert record["states"] == ["R2X", "R2x"] and all(not u["fallback_runs"] for u in record["units"].values())
    assert final["answer"].startswith("Transcribed passage.")


def test_r2x_keeps_the_loaded_uris_for_a_cv_answer_model(monkeypatch, caplog):
    """X-img (sol F1): on R2x the loaded URIs outlive the call; a CV answer model receives them with the extraction
    prompt (the grounded synthesis keeps clearing them, not pinned here). Mutation: release the URIs as FRAG does →
    the assembled answer payload counts no image → fails."""
    _extraction_query(monkeypatch)
    monkeypatch.setattr(fa, "_LLM_CONFIG", {**fa._LLM_CONFIG, "model_type": "image2text"})
    image_counts = []
    real = dialog_service.prompt_payload_tokens

    def spy(prompt, history, image_count, *args, **kwargs):
        image_counts.append(image_count)
        return real(prompt, history, image_count, *args, **kwargs)

    monkeypatch.setattr(dialog_service, "prompt_payload_tokens", spy)
    grounder = _grounder(lambda regions, attempt: "Transcribed passage.")
    with caplog.at_level(logging.INFO):
        fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=False)

    assert fa._group_trace(caplog)["exit"] == "R2x"
    assert image_counts[-1] == 2


def test_r2x_never_calls_index_grounded_evidence(monkeypatch, caplog):
    """P15: the R2X transcription is the answer, never re-indexed. Mutation: call `_index_grounded_evidence` on R2X →
    fails."""
    _extraction_query(monkeypatch)
    calls = []
    monkeypatch.setattr(dialog_service, "_index_grounded_evidence", lambda *a, **k: calls.append(1) or "")
    grounder = _grounder(lambda regions, attempt: "Transcribed passage.")
    with caplog.at_level(logging.INFO):
        fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0."], batched=False)

    assert fa._group_trace(caplog)["exit"] == "R2x" and calls == []


def test_singleton_within_budgets_under_ut_is_todays_output(monkeypatch, caplog):
    """P28: singletons within every budget, U-T, every image loaded, every member grounded: Stage 2 receives today's
    blocks byte for byte (recorded at HEAD 060062d75 from a git archive, the eager single call), joined as R1 joins
    them (W5, `_merge_grounded_parts`: KNOWLEDGE_SEPARATOR between evidence units, where HEAD's single call joined its
    parse with a blank line; plan §4.4e X4 shares W5, so "today's output" holds for the blocks, the plan-internal
    conflict recorded in the audit). Mutation: any change on that path → fails."""
    monkeypatch.setattr(dialog_service, "GROUNDING_PAGE_CLAUSE", False)
    grounder = _grounder()
    with caplog.at_level(logging.INFO):
        _, answer_mdl = fa._rc25_drive(monkeypatch, grounder, chunk_texts=["Passage 0.", "Passage 1."], batched=False)

    assert [c["regions"] for c in grounder.calls] == [(0, 1)]
    assert fa._stage2(answer_mdl) == (
        "[Evidence 0, Page 1 | Identifier: NOT_APPLICABLE] Grounded region 0 text.\n\n------\n\n"
        "[Evidence 1, Page 2 | Identifier: NOT_APPLICABLE] Grounded region 1 text.")
