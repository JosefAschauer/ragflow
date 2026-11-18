import asyncio
import json
import logging
import re

import pytest

from api.db.services import citation_attribution
from api.db.services.citation_attribution import (
    ClaimAttributionVerdict,
    _anchor_verdicts_to_evidence,
    _claim_anchor_records,
    _claim_records,
    _distinctive_anchor_index,
    align_citations_to_claims,
    attribute_answer_claims,
    preserve_artifact_labels,
    render_attributed_answer,
    resolve_locator_citations,
)
from api.db.services.follow_up import EvidenceLedger, EvidenceRecord, build_locator_index


@pytest.mark.p2
def test_align_citations_to_claims_moves_herb_off_unrelated_text():
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 0, Page 1110 | Identifier: NOT_APPLICABLE] "
        "<table><tr><td>Disperses wind-dampness, opens the nasal passages</td>"
        "<td>Nasal or sinus problems with thick, viscous discharge</td></tr></table> "
        "[Evidence 1, Text 1 | Identifier: NOT_APPLICABLE] "
        "Herbal oil exfiltration may damage the components, decrease the quality "
        "and potency of medicinal oils stored in warm rooms.",
        [{}, {}],
    )
    result = align_citations_to_claims(
        "Xanthii Fructus (cang er zi) disperses wind-dampness and opens the "
        "nasal passages; indicated for nasal or sinus problems [ID:1].",
        ledger,
    )
    assert "[ID:0]" in result.answer
    assert "[ID:1]" not in result.answer


def test_align_citations_moves_magnoliae_off_xanthii_glued_table():
    """Live TCM HTML glues cell words; Magnoliae must not stay on Xanthii."""
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 0, Page 1110 | Identifier: NOT_APPLICABLE] "
        "<table><tbody><tr><td>Disperses wind-dampness,opens the nasal passages</td>"
        "<td>Nasal or sinus problemswith thick, viscous discharge</td></tr></table> "
        "[Evidence 4, Page 1110 | Identifier: NOT_APPLICABLE] "
        "<table><tbody><tr><td>Disperseswind, unblocksthe nose</td>"
        "<td>Blockednose, sinusitis</td></tr></tbody></table>",
        [{}, {}, {}, {}, {}],
    )
    result = align_citations_to_claims(
        "Magnoliae Flos (xīn yí huā) — This herb is specifically indicated "
        "for dispersing wind and unblocking the nose, making it suitable "
        "for conditions such as blocked nose and sinusitis [ID:0].",
        ledger,
    )
    assert "[ID:4]" in result.answer
    assert "[ID:0]" not in result.answer


def test_align_citations_to_claims_rewrites_wrong_image_backed_id():
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 2, Page 72 | Identifier: EXPLICIT:Pericardium 6] "
        "Fig. 20. Pericardium 6 is useful for carpal tunnel syndrome causing a painful wrist. "
        "[Evidence 4, Page 245 | Identifier: NOT_APPLICABLE] "
        "Fig. 24. Feng Shi Pian and Feng Shi Xiao Tong Pian are herbal formulas listed for carpal tunnel syndrome.",
        [{} for _ in range(5)],
    )

    result = align_citations_to_claims(
        "Feng Shi Pian and Feng Shi Xiao Tong Pian are listed as formulas [ID:2].",
        ledger,
    )

    assert result.answer == "Feng Shi Pian and Feng Shi Xiao Tong Pian are listed as formulas [ID:4]."
    assert result.cited_indices == {4}
    assert result.repairs[0].from_index == 2
    assert result.repairs[0].to_index == 4


@pytest.mark.p2
def test_distinctive_anchor_index_overrides_to_unique_holder():
    # Entailment chose record 8, but the claim's distinctive phrase lives only in 10.
    streams = {
        8: " te 5 waiguan is an acupuncture point on the forearm ",
        10: " shi quan da bu tang ten inclusive great tonifying decoction aristolochia guang fang ji gentiana qin jiao ",
    }
    assert _distinctive_anchor_index("Shi Quan Da Bu Tang nourishes Qi and Blood", streams, {8}) == 10
    # When the chosen record already contains the distinctive phrase, do not override.
    assert _distinctive_anchor_index("Shi Quan Da Bu Tang nourishes Qi and Blood", streams, {10}) is None
    # A phrase shared by both records is not distinctive — no override.
    shared = {1: " tonifies qi and blood pattern ", 2: " tonifies qi and blood pattern again "}
    assert _distinctive_anchor_index("tonifies qi and blood", shared, {2}) is None


@pytest.mark.p2
def test_anchor_verdicts_corrects_misattributed_figure_claim():
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 8, Page 60 | Identifier: NOT_APPLICABLE] "
        "Fig. 8. Triple Energizer 5 (TE 5, Waiguan) is needled for wrist disorders. "
        "[Evidence 10, Page 446 | Identifier: NOT_APPLICABLE] "
        "Fig. 10. Shi Quan Da Bu Tang (Ten Inclusive Great Tonifying Decoction) contains "
        "Aristolochia Guang Fang Ji and Gentiana Qin Jiao and tonifies Qi and Blood.",
        [{} for _ in range(12)],
    )
    # Entailment mis-mapped the herb-formula claim to the TE-5 record (8) -> would inject Fig. 8.
    verdicts = (
        ClaimAttributionVerdict(claim_id="c1", status="supported", replacement_indices=(8,), reason="model"),
    )
    claims = [{"claim_id": "c1", "text": "Shi Quan Da Bu Tang tonifies Qi and Blood"}]
    corrected = _anchor_verdicts_to_evidence(verdicts, claims, ledger)
    assert corrected[0].replacement_indices == (10,)
    assert "lexical-anchor override" in corrected[0].reason
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 1, Text 1 | Identifier: NOT_APPLICABLE] "
        "Acupressure on Pericardium 6 can relieve wrist pain. "
        "[Evidence 3, Text 2 | Identifier: NOT_APPLICABLE] "
        "Gui Pi Wan and Shi Quan Da Bu Wan are patent remedies for the Deficiency of Blood pattern.",
        [{} for _ in range(4)],
    )

    result = align_citations_to_claims(
        "Gui Pi Wan and Shi Quan Da Bu Wan are patent remedies for the Deficiency of Blood pattern [ID:1].",
        ledger,
    )

    assert result.answer.endswith("[ID:3].")
    assert result.cited_indices == {3}


@pytest.mark.p2
def test_align_citations_to_claims_keeps_strong_current_citation_on_marginal_overlap_gain():
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 31, Page 243 | Identifier: EXPLICIT:MA HUANG FU ZI XI XIN TANG] "
        "Ephedra, Prepared Aconite, and Asarum Decoction is indicated in wrist pain due to "
        "invasion of Wind-Cold. Qiang Huo, Du Huo, Hai Feng Teng, and Chuan Xiong should "
        "be added to promote sweating and relieve the pain. "
        "[Evidence 38, Page 493 | Identifier: EXPLICIT:BAI HU JIA GUI ZHI TANG] "
        "White Tiger Ramulus Cinnamomi Decoction can clear Heat, remove Toxin, reduce "
        "swelling and relieve hand pain. A table of modified herbs like Ephedra, Prepared "
        "Aconite, Asarum Decoction, Wind-Cold, wrist pain, Qiang Huo, Du Huo, Hai Feng "
        "Teng, Chuan Xiong, invasion, indicated, due, and added herbs appears nearby but "
        "is not the formula entry for this claim.",
        [{} for _ in range(39)],
    )

    result = align_citations_to_claims(
        "Ephedra, Prepared Aconite, and Asarum Decoction is indicated for wrist pain "
        "due to invasion of Wind-Cold; may be modified with added herbs like Qiang Huo, "
        "Du Huo, Hai Feng Teng, and Chuan Xiong [ID:31].",
        ledger,
    )

    assert result.answer.endswith("[ID:31].")
    assert result.cited_indices == {31}
    assert result.repairs == ()


@pytest.mark.p2
def test_preserve_artifact_labels_selects_matching_segment_label():
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 1, Page 245 | Identifier: NOT_APPLICABLE] "
        "Fig. 22. Feng Shi Pian is listed as a wind-damp formula. "
        "Fig. 23. Gui Pi Wan is listed under a separate deficiency pattern.",
        [{}, {}],
    )

    result = preserve_artifact_labels(
        "Gui Pi Wan is listed under a separate deficiency pattern [ID:1].",
        ledger,
    )

    assert result == "Gui Pi Wan is listed under a separate deficiency pattern (Fig. 23) [ID:1]."


def test_citation_attribution_prompt_is_claim_local_and_structured():
    from rag.prompts.generator import CITATION_ATTRIBUTION_PROMPT

    assert "Return JSON only" in CITATION_ATTRIBUTION_PROMPT
    assert "claim-local" in CITATION_ATTRIBUTION_PROMPT
    assert "supported" in CITATION_ATTRIBUTION_PROMPT
    assert "unsupported" in CITATION_ATTRIBUTION_PROMPT
    assert "ambiguous" in CITATION_ATTRIBUTION_PROMPT


class _FakeChatModel:
    def __init__(self, response: str):
        self.response = response
        self.calls = []

    async def async_chat(self, prompt, messages, gen_conf):
        self.calls.append((prompt, messages, gen_conf))
        return self.response


class _HangingChatModel:
    def __init__(self):
        self.calls = []

    async def async_chat(self, prompt, messages, gen_conf):
        self.calls.append((prompt, messages, gen_conf))
        await asyncio.sleep(60)
        return "{}"


@pytest.mark.asyncio
async def test_attribute_answer_claims_uses_model_supported_replacement():
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 2, Page 72 | Identifier: EXPLICIT:Pericardium 6] "
        "Fig. 20. Pericardium 6 is useful for carpal tunnel syndrome causing a painful wrist. "
        "[Evidence 4, Page 245 | Identifier: NOT_APPLICABLE] "
        "Fig. 24. Feng Shi Pian and Feng Shi Xiao Tong Pian are herbal formulas listed for carpal tunnel syndrome.",
        [{} for _ in range(5)],
    )
    model = _FakeChatModel(
        """
        {
          "claims": [
            {
              "claim_id": "c1",
              "status": "supported",
              "replacement_indices": [4],
              "reason": "Claim names Feng Shi Pian, which appears in Evidence 4."
            }
          ]
        }
        """
    )

    # The entailment model only runs when structured attribution is required. In the
    # legacy [ID:N] path (require_attribution=False) the model is never consulted — see
    # test_attribute_off_skips_model_on_direct_id_answer below — so this test, which
    # verifies the model-supported replacement mechanism, must opt in.
    result = await attribute_answer_claims(
        answer="Feng Shi Pian is listed as a formula [ID:2].",
        evidence_ledger=ledger,
        chat_mdl=model,
        max_tokens=4096,
        require_attribution=True,
    )

    assert result.answer == "Feng Shi Pian is listed as a formula [ID:4]."
    assert result.cited_indices == {4}
    assert result.fallback_used is False
    assert result.verdicts[0].claim_id == "c1"


@pytest.mark.asyncio
async def test_attribute_off_skips_model_on_direct_id_answer():
    # Contract (GUI tooltip + chat_api default): when structured citation attribution is
    # OFF, "only lexical alignment runs" — the entailment model must NOT be invoked, so it
    # cannot re-derive claim->evidence from text and mis-rewrite the grounder-chosen IDs.
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 2, Page 72 | Identifier: EXPLICIT:Pericardium 6] "
        "Fig. 20. Pericardium 6 is useful for carpal tunnel syndrome causing a painful wrist. "
        "[Evidence 4, Page 245 | Identifier: NOT_APPLICABLE] "
        "Fig. 24. Feng Shi Pian and Feng Shi Xiao Tong Pian are herbal formulas listed for carpal tunnel syndrome.",
        [{} for _ in range(5)],
    )
    model = _FakeChatModel(
        '{"claims": [{"claim_id": "c1", "status": "supported", "replacement_indices": [2], "reason": "x"}]}'
    )

    result = await attribute_answer_claims(
        answer="Feng Shi Pian is listed as a formula [ID:4].",
        evidence_ledger=ledger,
        chat_mdl=model,
        max_tokens=4096,
        require_attribution=False,
    )

    # Model never called; the lexically-correct [ID:4] is preserved (not rewritten to [ID:2]).
    assert model.calls == []
    assert result.fallback_used is True
    assert result.cited_indices == {4}


@pytest.mark.asyncio
async def test_attribute_answer_claims_falls_back_to_lexical_alignment_on_bad_json():
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 1, Text 1 | Identifier: NOT_APPLICABLE] "
        "Acupressure on Pericardium 6 can relieve wrist pain. "
        "[Evidence 3, Text 2 | Identifier: NOT_APPLICABLE] "
        "Gui Pi Wan and Shi Quan Da Bu Wan are patent remedies for the Deficiency of Blood pattern.",
        [{} for _ in range(4)],
    )
    model = _FakeChatModel("not json")

    result = await attribute_answer_claims(
        answer="Gui Pi Wan and Shi Quan Da Bu Wan are patent remedies for the Deficiency of Blood pattern [ID:1].",
        evidence_ledger=ledger,
        chat_mdl=model,
        max_tokens=4096,
    )

    assert result.answer.endswith("[ID:3].")
    assert result.cited_indices == {3}
    assert result.fallback_used is True


@pytest.mark.asyncio
async def test_attribute_answer_claims_timeout_uses_lexical_anchor_fallback():
    # When the attribution model times out in claim-anchor mode, the fallback
    # must NOT drop every citation — it assigns each claim to its best
    # lexically-overlapping evidence so the answer stays cited (approximate,
    # not entailment-validated).
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 1, Text 1 | Identifier: NOT_APPLICABLE] Acupressure on Pericardium 6 can relieve wrist pain.",
        [{} for _ in range(2)],
    )
    model = _HangingChatModel()

    result = await attribute_answer_claims(
        answer="Acupressure can relieve wrist pain {{CLAIM:c1}}.",
        evidence_ledger=ledger,
        chat_mdl=model,
        max_tokens=4096,
        timeout_seconds=0.01,
    )

    assert "{{CLAIM" not in result.answer  # anchor resolved, not leaked
    assert result.answer == "Acupressure can relieve wrist pain [ID:1]."
    assert result.cited_indices == {1}
    assert result.fallback_used is True
    assert model.calls
    assert model.calls


@pytest.mark.asyncio
async def test_attribute_answer_claims_timeout_handles_anchor_after_sentence_punctuation():
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 3, Text 2 | Identifier: NOT_APPLICABLE] "
        "Gui Pi Wan and Shi Quan Da Bu Wan are patent remedies for the Deficiency of Blood pattern.",
        [{} for _ in range(4)],
    )
    model = _HangingChatModel()

    result = await attribute_answer_claims(
        answer=(
            "Gui Pi Wan and Shi Quan Da Bu Wan are patent remedies "
            "for the Deficiency of Blood pattern. {{CLAIM:c1}}"
        ),
        evidence_ledger=ledger,
        chat_mdl=model,
        max_tokens=4096,
        timeout_seconds=0.01,
    )

    assert "{{CLAIM" not in result.answer
    assert result.answer == (
        "Gui Pi Wan and Shi Quan Da Bu Wan are patent remedies "
        "for the Deficiency of Blood pattern. [ID:3]"
    )
    assert result.cited_indices == {3}
    assert result.fallback_used is True


def test_render_attributed_answer_replaces_claim_anchors_with_id_markers():
    answer = "Acupuncture helps wrist pain {{CLAIM:c1}}. Gui Pi Wan is a patent remedy {{CLAIM:c2}}."
    verdicts = {
        "c1": (2,),
        "c2": (4,),
    }

    rendered = render_attributed_answer(answer, verdicts)

    assert rendered == "Acupuncture helps wrist pain [ID:2]. Gui Pi Wan is a patent remedy [ID:4]."


def test_render_attributed_answer_resolves_multi_id_claim_anchor():
    # The answer model combines ids when one clause cites two evidence pieces.
    answer = "Huang Qi Gui Zhi tonifies Qi and Blood {{CLAIM:c8,c5}}. Plain {{CLAIM:c1}}."
    verdicts = {"c8": (8,), "c5": (5,), "c1": (1,)}

    rendered = render_attributed_answer(answer, verdicts)

    assert rendered == "Huang Qi Gui Zhi tonifies Qi and Blood [ID:8] [ID:5]. Plain [ID:1]."
    assert "{{CLAIM" not in rendered


def test_render_attributed_answer_drops_fully_unresolved_multi_id_anchor_without_double_space():
    answer = "A claim with no support {{CLAIM:c9,c10}}. Done."
    rendered = render_attributed_answer(answer, {})

    assert "{{CLAIM" not in rendered
    assert "  " not in rendered  # the leading space is consumed with the anchor
    assert rendered == "A claim with no support. Done."


def test_resolve_locator_citations_rewrites_unique_page_text_image():
    locator_index = {("page", 380): (5,), ("text", 2): (1,), ("image", 9): (3,)}
    answer = "Wrist herbs [Page 380]. A point [Text 2]. A figure [Image 9]."
    out = resolve_locator_citations(answer, locator_index)
    assert out == "Wrist herbs [ID:5]. A point [ID:1]. A figure [ID:3]."


def test_resolve_locator_citations_leaves_ambiguous_and_unknown_untouched():
    # ("page", 12) maps to two evidence indices (multi-chunk page or cross-doc) ->
    # refuse to guess. ("page", 99) is not evidence at all -> leave as-is.
    locator_index = {("page", 12): (4, 7), ("page", 380): (5,)}
    answer = "Ambiguous [Page 12]. Unknown [Page 99]. Fine [Page 380]."
    out = resolve_locator_citations(answer, locator_index)
    assert out == "Ambiguous [Page 12]. Unknown [Page 99]. Fine [ID:5]."


def test_resolve_locator_citations_preserves_fig_and_markdown_links():
    locator_index = {("page", 12): (5,)}
    answer = "See Fig. 12 and the chart [Page 12](http://x). Real [Page 12]."
    out = resolve_locator_citations(answer, locator_index)
    # Fig. 12 untouched; markdown link [Page 12](...) untouched; bare [Page 12] rewritten.
    assert "Fig. 12" in out
    assert "[Page 12](http://x)" in out
    assert out.endswith("Real [ID:5].")


def test_resolve_locator_citations_compound_image_falls_back_to_page():
    # [Image 7, Page 381]: image slot 7 unknown -> fall back to page 381.
    locator_index = {("page", 381): (8,)}
    answer = "Compound [Image 7, Page 381]."
    out = resolve_locator_citations(answer, locator_index)
    assert out == "Compound [ID:8]."


def test_resolve_locator_citations_arabic_digits_and_empty_map():
    assert resolve_locator_citations("x [Page ٣٨٠]", {("page", 380): (5,)}) == "x [ID:5]"
    assert resolve_locator_citations("x [Page 380]", {}) == "x [Page 380]"  # empty map -> no-op


def test_build_locator_index_maps_page_text_image_and_collects_indices():
    indexed = (
        "[Evidence 5, Page 380 | Identifier: NOT_APPLICABLE] formula text "
        "[Evidence 7, Page 380 | Identifier: NOT_APPLICABLE] another chunk same page "
        "[Evidence 1, Text 2 | Identifier: NOT_APPLICABLE] epub text "
        "[Evidence 3, Image 9, Page 381 | Identifier: NOT_APPLICABLE] image block"
    )
    index_map = build_locator_index(indexed)
    assert index_map[("page", 380)] == (5, 7)   # repeated page collects both -> ambiguous
    assert index_map[("text", 2)] == (1,)
    assert index_map[("image", 9)] == (3,)
    assert index_map[("page", 381)] == (3,)      # compound image header also keys by page
    # End-to-end: the ambiguous page is left raw, the unique ones resolve.
    answer = "A [Page 380]. B [Text 2]. C [Image 9]."
    out = resolve_locator_citations(answer, index_map)
    assert out == "A [Page 380]. B [ID:1]. C [ID:3]."


def test_render_attributed_answer_resolves_arabic_digit_anchor():
    # Anchors numbered with Arabic-Indic (c٣) and extended-Arabic (c۲) digits
    # must match end-to-end. The verdict dict is keyed by CANONICAL ASCII ids —
    # the model routinely echoes c٣ back as c3 — and the render lookup must still
    # resolve them instead of leaking the literal {{CLAIM:cN}} text.
    answer = "الوخز بالإبر يساعد {{CLAIM:c٣}}. Extended {{CLAIM:c۲}}."
    rendered = render_attributed_answer(answer, {"c3": (3,), "c2": (2,)})

    assert rendered == "الوخز بالإبر يساعد [ID:3]. Extended [ID:2]."
    assert "{{CLAIM" not in rendered


def test_claim_anchor_records_split_on_arabic_comma_and_canonicalize():
    # An RTL answer may combine ids with an Arabic comma (U+060C) and Arabic
    # digits. The whole anchor must still split into canonical ASCII ids.
    records = _claim_anchor_records("See {{CLAIM:c١،c٢}} now.")

    assert [r["claim_id"] for r in records] == ["c1", "c2"]


def test_claim_anchor_records_warns_on_canonical_collision(caplog):
    import logging

    with caplog.at_level(logging.WARNING):
        records = _claim_anchor_records("First {{CLAIM:c٣}}. Second {{CLAIM:c3}}.")

    # Both anchors collapse to the same canonical id, and that is logged.
    assert [r["claim_id"] for r in records] == ["c3", "c3"]
    assert "canonicalize to the same id" in caplog.text


def test_claim_records_never_extract_empty_text_for_marker_after_heading_newline():
    answer = (
        "### Eye Pain Related to Qi Deficiency\n"
        "[ID:5]\n"
        "- BU ZHONG YI QI TANG is listed as a formula."
    )

    records = _claim_records(answer)

    assert len(records) == 1
    assert records[0]["text"]
    assert "Eye Pain Related to Qi Deficiency" in records[0]["text"]


def test_claim_anchor_records_never_extract_empty_text_for_anchor_after_heading_newline():
    answer = (
        "### Tongue Pain Due to Kidney-Yang Deficiency\n"
        "{{CLAIM:c1}}\n"
        "- DI HUANG YIN ZI is listed as the main formula."
    )

    records = _claim_anchor_records(answer)

    assert len(records) == 1
    assert records[0]["text"]
    assert "Tongue Pain Due to Kidney-Yang Deficiency" in records[0]["text"]


@pytest.mark.asyncio
async def test_attribute_answer_claims_handles_model_ignoring_claim_anchor_mode():
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 1, Text 1 | Identifier: NOT_APPLICABLE] "
        "Acupressure on Pericardium 6 can relieve wrist pain. "
        "[Evidence 3, Text 2 | Identifier: NOT_APPLICABLE] "
        "Gui Pi Wan and Shi Quan Da Bu Wan are patent remedies for the Deficiency of Blood pattern.",
        [{} for _ in range(4)],
    )
    model = _FakeChatModel("not json")

    result = await attribute_answer_claims(
        answer="Gui Pi Wan and Shi Quan Da Bu Wan are patent remedies for the Deficiency of Blood pattern [ID:1].",
        evidence_ledger=ledger,
        chat_mdl=model,
        max_tokens=4096,
    )

    assert result.answer.endswith("[ID:3].")
    assert result.fallback_used is True


@pytest.mark.asyncio
async def test_attribute_answer_claims_requires_attribution_for_uncited_plain_answer():
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 1, Text 1 | Identifier: NOT_APPLICABLE] "
        "Acupressure on Pericardium 6 can relieve wrist pain. "
        "[Evidence 3, Text 2 | Identifier: NOT_APPLICABLE] "
        "Gui Pi Wan and Shi Quan Da Bu Wan are patent remedies for the Deficiency of Blood pattern.",
        [{} for _ in range(4)],
    )
    model = _FakeChatModel(
        """
        {
          "claims": [
            {
              "claim_id": "c1",
              "status": "supported",
              "replacement_indices": [3],
              "reason": "The formula names and pattern appear in Evidence 3."
            }
          ]
        }
        """
    )

    result = await attribute_answer_claims(
        answer="Gui Pi Wan and Shi Quan Da Bu Wan are patent remedies for the Deficiency of Blood pattern.",
        evidence_ledger=ledger,
        chat_mdl=model,
        max_tokens=4096,
        require_attribution=True,
    )

    assert result.answer == (
        "Gui Pi Wan and Shi Quan Da Bu Wan are patent remedies "
        "for the Deficiency of Blood pattern [ID:3]."
    )
    assert result.cited_indices == {3}
    assert result.fallback_used is False
    assert "current_citation_indices" in model.calls[0][0]


@pytest.mark.asyncio
async def test_attribute_answer_claims_required_attribution_preserves_markdown_table_rows():
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 3, Text 2 | Identifier: NOT_APPLICABLE] "
        "Gui Pi Wan and Shi Quan Da Bu Wan are patent remedies for the Deficiency of Blood pattern.",
        [{} for _ in range(4)],
    )
    model = _FakeChatModel(
        """
        {
          "claims": [
            {
              "claim_id": "c1",
              "status": "supported",
              "replacement_indices": [3],
              "reason": "The row names remedies from Evidence 3."
            }
          ]
        }
        """
    )
    answer = (
        "| Treatment | Use |\n"
        "| --- | --- |\n"
        "| Gui Pi Wan | patent remedy for the Deficiency of Blood pattern |"
    )

    result = await attribute_answer_claims(
        answer=answer,
        evidence_ledger=ledger,
        chat_mdl=model,
        max_tokens=4096,
        require_attribution=True,
    )

    assert result.answer == (
        "| Treatment | Use |\n"
        "| --- | --- |\n"
        "| Gui Pi Wan | patent remedy for the Deficiency of Blood pattern [ID:3] |"
    )
    assert result.cited_indices == {3}


@pytest.mark.asyncio
async def test_attribute_answer_claims_required_attribution_uses_lexical_fallback():
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 1, Text 1 | Identifier: NOT_APPLICABLE] "
        "Acupressure on Pericardium 6 can relieve wrist pain. "
        "[Evidence 3, Text 2 | Identifier: NOT_APPLICABLE] "
        "Gui Pi Wan and Shi Quan Da Bu Wan are patent remedies for the Deficiency of Blood pattern.",
        [{} for _ in range(4)],
    )
    model = _FakeChatModel("not json")

    result = await attribute_answer_claims(
        answer="Gui Pi Wan and Shi Quan Da Bu Wan are patent remedies for the Deficiency of Blood pattern.",
        evidence_ledger=ledger,
        chat_mdl=model,
        max_tokens=4096,
        require_attribution=True,
    )

    assert result.answer.endswith("[ID:3].")
    assert result.cited_indices == {3}
    assert result.fallback_used is True


@pytest.mark.asyncio
async def test_attribute_answer_claims_strips_residual_claim_anchors_when_model_emits_both():
    """Defensive contract: when the answer model emits BOTH ``[ID:N]`` and
    ``{{CLAIM:cN}}`` (i.e. ignores rule W's supersede instruction and writes
    both citation forms), the attributor takes the ``[ID:N]`` precedence
    path and ``_apply_attribution_verdicts`` ignores the anchors. Without
    a final strip, the anchors would leak into the user-visible answer.

    Lock the strip so a future commit can't reintroduce the leak.
    """
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 1, Text 1 | Identifier: NOT_APPLICABLE] "
        "Acupressure on Pericardium 6 can relieve wrist pain. "
        "[Evidence 3, Text 2 | Identifier: NOT_APPLICABLE] "
        "Gui Pi Wan and Shi Quan Da Bu Wan are patent remedies for the Deficiency of Blood pattern.",
        [{} for _ in range(4)],
    )
    model = _FakeChatModel(
        """
        {
          "claims": [
            {
              "claim_id": "c1",
              "status": "supported",
              "replacement_indices": [3],
              "reason": "Claim names the herbal formulas in Evidence 3."
            }
          ]
        }
        """
    )

    # Model emits BOTH [ID:N] AND {{CLAIM:cN}} for the same claim.
    answer = (
        "Gui Pi Wan and Shi Quan Da Bu Wan are patent remedies "
        "for the Deficiency of Blood pattern [ID:1] {{CLAIM:c1}}."
    )
    result = await attribute_answer_claims(
        answer=answer,
        evidence_ledger=ledger,
        chat_mdl=model,
        max_tokens=4096,
    )

    # No residual ``{{CLAIM:cN}}`` text in the user-visible answer.
    assert "{{CLAIM" not in result.answer, (
        f"residual claim anchor leaked into final answer: {result.answer!r}"
    )
    # [ID:N] citation path still works (lexical or attribution repair).
    assert "[ID:" in result.answer


@pytest.mark.p2
def test_uncited_claim_records_skips_table_like_lines_inside_code_fence():
    # structured_citation_attribution=ON derived path: a |...| / --- line inside a ``` fence
    # must NOT be mis-segmented into a claim (it is code, not a table row).
    from api.db.services.citation_attribution import _uncited_claim_records

    answer = (
        "Here is the daily procedure for the wrist exercise routine to follow.\n"
        "```\n"
        "| not | a | real table row inside code block |\n"
        "| --- | --- | --- |\n"
        "```\n"
        "The exercise improves flexibility of the wrist joints over time.\n"
    )
    texts = " ".join(r["text"] for r in _uncited_claim_records(answer))
    # prose claims captured; fenced table-like content excluded
    assert "flexibility of the wrist" in texts.lower()
    assert "real table row inside code block" not in texts


@pytest.mark.p2
def test_uncited_claim_records_still_reads_real_table_rows_outside_fence():
    from api.db.services.citation_attribution import _uncited_claim_records

    answer = "| Astragalus tonifies qi and blood for deficiency patterns | dosage nine grams |"
    texts = " ".join(r["text"] for r in _uncited_claim_records(answer))
    assert "astragalus tonifies qi" in texts.lower()


def test_align_citations_keeps_all_corroborating_ids_per_claim():
    # Multi-citation contract (2026-07-10, prompt rule G2): when the answer
    # model cites several evidence blocks for ONE claim — with NO upper limit
    # (no-fixed-caps contract) — the lexical alignment pass (the only pass
    # that runs with structured attribution OFF, the production default) must
    # keep every marker: no repairs, no drops, order preserved.
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 1, Page 10 | Identifier: NOT_APPLICABLE] "
        "The northern region reports annual flooding along the main river basin. "
        "[Evidence 2, Page 11 | Identifier: NOT_APPLICABLE] "
        "Flooding in the northern region occurs each year near the river basin. "
        "[Evidence 3, Image 1, Page 12 | Identifier: NOT_APPLICABLE] "
        "Map of the northern region river basin showing annual flooding extent. "
        "[Evidence 4, Page 13 | Identifier: NOT_APPLICABLE] "
        "A survey of the northern region confirms yearly flooding of the basin. "
        "[Evidence 5, Page 14 | Identifier: NOT_APPLICABLE] "
        "River basin flooding in the northern region is recorded annually. "
        "[Evidence 6, Page 15 | Identifier: NOT_APPLICABLE] "
        "Annual flood records for the northern region's river basin.",
        [{} for _ in range(7)],
    )

    answer = (
        "The northern region's river basin floods every year "
        "[ID:1] [ID:2] [ID:3] [ID:4] [ID:5] [ID:6]."
    )
    result = align_citations_to_claims(answer, ledger)

    assert result.answer == answer
    assert result.cited_indices == {1, 2, 3, 4, 5, 6}
    assert result.repairs == ()


# ---------------------------------------------------------------------------
# Invariant 231, slice S-C C1 (plan_evidence_unit.md §4.5 / §4.5a, rows D1-D25): A1d packs whole records by unit
# into as many calls as the request budget needs, reduces verdicts per claim, and restricts each claim's override
# and alignment to its ledger view; the renderers report the spans their markers occupy in the final text.
# ---------------------------------------------------------------------------

_INDEX_RE = re.compile(r'"index": (\d+)')
# Claim tokens are spread across R_STRONG without any three-token phrase in order, so only alignment (not the
# lexical-anchor override) can move a marker to it.
_CLAIM = "Ginseng tonifies spleen qi strongly"
R_WEAK = "Ginseng appears in many formulas."
R_STRONG = "Strongly, the spleen benefits; it tonifies when ginseng is taken."
R_OTHER = "Unrelated weather report about rain."


def _ledger(*texts: str) -> EvidenceLedger:
    return EvidenceLedger(tuple(EvidenceRecord(index=index, text=text) for index, text in enumerate(texts)))


def _v(claim_id: str, status: str, *indices: int) -> dict:
    return {"claim_id": claim_id, "status": status, "replacement_indices": list(indices), "reason": "r"}


def _char_tokens(prompt, history=None, image_count=0, tool_tokens=0):
    return len(prompt or "") + sum(len(message.get("content") or "") for message in history or [])


@pytest.fixture
def char_tokens(monkeypatch):
    """One character = one token, so a budget can be set to an exact request size."""
    monkeypatch.setattr(citation_attribution, "prompt_payload_tokens", _char_tokens)


def _request(answer: str, ledger: EvidenceLedger, positions, texts: dict | None = None) -> int:
    payloads = citation_attribution._evidence_records(ledger)
    evidence = [{**payloads[p], "text": (texts or {}).get(p, payloads[p]["text"])} for p in positions]
    claims = citation_attribution._claim_records(answer) or citation_attribution._claim_anchor_records(answer)
    return citation_attribution._attribution_request_tokens(citation_attribution._attribution_claims_json(claims), evidence)


def _max_tokens(budget: int) -> int:
    return citation_attribution._ATTRIBUTION_OUTPUT_TOKENS + budget


class _ScriptedChatModel:
    """Answers each attribution call from ``respond(ordinal, evidence indices)``; records each call's prompt."""

    def __init__(self, respond):
        self.respond = respond
        self.prompts = []
        self.calls = []

    async def async_chat(self, prompt, messages, gen_conf):
        indices = [int(value) for value in _INDEX_RE.findall(prompt)]
        self.prompts.append(prompt)
        self.calls.append(indices)
        result = self.respond(len(self.calls) - 1, indices)
        if isinstance(result, Exception):
            raise result
        return json.dumps({"claims": result})


# --- D1-D7: rendered spans and alignment views -------------------------------------------------------------


def test_rendered_spans_expanded_marker():
    """D1: one marker expanded to several [ID:N] is one span; a residual anchor strip before it moves the span."""
    answer = "Intro {{CLAIM:c9}} line.\nA claim [ID:1]."
    verdicts = (ClaimAttributionVerdict("c1", "supported", (2, 3), "r"),)
    spans: list = []
    rendered = citation_attribution._apply_attribution_verdicts(answer, verdicts, spans_out=spans)
    final = citation_attribution._strip_residual_anchors(rendered, spans)

    assert final == "Intro line.\nA claim [ID:2] [ID:3]."
    assert [span["claim_ids"] for span in spans] == [("c1",)]
    assert final[spans[0]["start"]:spans[0]["end"]].strip() == "[ID:2] [ID:3]"


def test_rendered_spans_multi_id_anchor():
    """D2: a multi-id anchor is one span carrying every id of the anchor."""
    spans: list = []
    rendered = render_attributed_answer("X holds {{CLAIM:c1,c2}}.", {"c1": (4,), "c2": (5,)}, spans_out=spans)

    assert rendered == "X holds [ID:4] [ID:5]."
    assert spans == [{"claim_ids": ("c1", "c2"), "start": 8, "end": 21}]
    assert rendered[8:21] == "[ID:4] [ID:5]"


def test_rendered_spans_repeated_claim_text_two_claims():
    """D3: repeated claim text is two claims, keyed by position, each with its own span."""
    answer = "Same claim [ID:1]. Same claim [ID:1]."
    verdicts = (
        ClaimAttributionVerdict("c1", "supported", (2,), "r"),
        ClaimAttributionVerdict("c2", "supported", (3,), "r"),
    )
    spans: list = []
    rendered = citation_attribution._apply_attribution_verdicts(answer, verdicts, spans_out=spans)

    assert rendered == "Same claim [ID:2]. Same claim [ID:3]."
    assert [(span["claim_ids"], rendered[span["start"]:span["end"]]) for span in spans] == [
        (("c1",), "[ID:2]"),
        (("c2",), "[ID:3]"),
    ]


def test_rendered_spans_anchor_mode():
    """D4: anchor mode; spans index the output after earlier anchors grew or were dropped."""
    answer = "First {{CLAIM:c1}}. Dropped {{CLAIM:c2}}. Third {{CLAIM:c3}}."
    spans: list = []
    rendered = render_attributed_answer(answer, {"c1": (10, 11), "c3": (7,)}, spans_out=spans)

    assert rendered == "First [ID:10] [ID:11]. Dropped. Third [ID:7]."
    assert [(span["claim_ids"], rendered[span["start"]:span["end"]]) for span in spans] == [
        (("c1",), "[ID:10] [ID:11]"),
        (("c3",), "[ID:7]"),
    ]


def test_rendered_spans_derived_mode():
    """D5: derived mode uses the supplied claims' positions; a kept (unsupported) claim still gets its span."""
    answer = "Ginseng tonifies the spleen well. Rain falls on the hills often."
    claims = citation_attribution._uncited_claim_records(answer)
    verdicts = (ClaimAttributionVerdict("c1", "supported", (4,), "r"),)
    spans: list = []
    rendered = citation_attribution._apply_attribution_verdicts(answer, verdicts, claims, spans_out=spans)

    assert rendered == "Ginseng tonifies the spleen well [ID:4]. Rain falls on the hills often."
    assert [span["claim_ids"] for span in spans] == [("c1",), ("c2",)]
    assert rendered[spans[0]["start"]:spans[0]["end"]] == " [ID:4]"


def test_model_emitted_marker_outside_spans_uses_whole_ledger():
    """D6: a marker inside a span searches its claim's view; one outside every span searches the whole ledger."""
    ledger = _ledger(R_WEAK, R_STRONG)
    answer = f"{_CLAIM} [ID:0]. {_CLAIM} [ID:0]."
    second = answer.rindex("[ID:0]")
    views = {"c1": EvidenceLedger((ledger.records[0],))}
    spans = [{"claim_ids": ("c1",), "start": answer.index("[ID:0]"), "end": answer.index("[ID:0]") + 6}]

    result = align_citations_to_claims(answer, ledger, claim_views=views, rendered_spans=spans)

    assert result.answer == f"{_CLAIM} [ID:0]. {_CLAIM} [ID:1]."
    assert second > spans[0]["end"]


def test_claim_views_none_is_byte_identical():
    """D7: with claim_views=None the spans are ignored: today's alignment, byte for byte."""
    ledger = _ledger(R_WEAK, R_STRONG)
    answer = f"{_CLAIM} [ID:0]."
    spans = [{"claim_ids": ("c1",), "start": answer.index("[ID:0]"), "end": len(answer)}]

    with_spans = align_citations_to_claims(answer, ledger, claim_views=None, rendered_spans=spans)
    today = align_citations_to_claims(answer, ledger)

    assert with_spans == today
    assert with_spans.answer == f"{_CLAIM} [ID:1]."


def test_repair_grounded_citation_alignment_byte_identical():
    """D12: the module-attribute wrapper passes no views and keeps today's result."""
    from api.db.services import dialog_service

    ledger = _ledger(R_WEAK, R_STRONG)
    answer = f"{_CLAIM} [ID:0]."
    today = align_citations_to_claims(answer, ledger)

    assert dialog_service._repair_grounded_citation_alignment(answer, ledger) == (today.answer, today.cited_indices)


# --- D8-D11, D17, D21: per-claim views on the full path ---------------------------------------------------


@pytest.mark.asyncio
async def test_f7_supported_view_is_supporting_calls_records(char_tokens):
    """D8: a supported claim's alignment searches the supporting call's records only."""
    ledger = _ledger(R_OTHER, R_WEAK, R_STRONG)
    answer = f"{_CLAIM} [ID:1]."
    budget = max(_request(answer, ledger, [0, 1]), _request(answer, ledger, [2]))
    model = _ScriptedChatModel(lambda ordinal, _: [_v("c1", "supported", 1)] if ordinal == 0 else [_v("c1", "unsupported")])

    result = await attribute_answer_claims(
        answer=answer, evidence_ledger=ledger, chat_mdl=model, max_tokens=_max_tokens(budget), require_attribution=True
    )

    assert model.calls == [[0, 1], [2]]
    assert result.answer == f"{_CLAIM} [ID:1]."
    assert align_citations_to_claims(answer, ledger).answer == f"{_CLAIM} [ID:2]."  # the whole ledger would move it


def _one_record_per_call_budget(answer: str, ledger: EvidenceLedger) -> int:
    return max(_request(answer, ledger, [position]) for position in range(len(ledger.records)))


@pytest.mark.asyncio
async def test_f7_ambiguous_unsupported_view_is_union_of_verdict_calls(char_tokens):
    """D9: an ambiguous/unsupported claim searches the records of every call that returned a verdict for it."""
    ledger = _ledger(R_WEAK, R_STRONG, R_OTHER)
    answer = f"{_CLAIM} [ID:0]."
    script = {0: [_v("c1", "ambiguous")], 1: [_v("c9", "unsupported")], 2: [_v("c1", "unsupported")]}
    model = _ScriptedChatModel(lambda ordinal, _: script[ordinal])

    result = await attribute_answer_claims(
        answer=answer, evidence_ledger=ledger, chat_mdl=model,
        max_tokens=_max_tokens(_one_record_per_call_budget(answer, ledger)), require_attribution=True,
    )

    assert model.calls == [[0], [1], [2]]
    assert (result.verdicts[0].claim_id, result.verdicts[0].status) == ("c1", "ambiguous")
    assert result.answer == f"{_CLAIM} [ID:0]."  # record 1 (no verdict for c1 there) is outside the view


@pytest.mark.asyncio
async def test_f7_no_verdict_whole_ledger(char_tokens):
    """D10: a claim no call answered searches the whole ledger (today's rule)."""
    ledger = _ledger(R_WEAK, R_STRONG, R_OTHER)
    answer = f"{_CLAIM} [ID:0]."
    model = _ScriptedChatModel(lambda ordinal, _: [_v("c9", "unsupported")])

    result = await attribute_answer_claims(
        answer=answer, evidence_ledger=ledger, chat_mdl=model,
        max_tokens=_max_tokens(_one_record_per_call_budget(answer, ledger)), require_attribution=True,
    )

    assert len(model.calls) == 3
    assert result.fallback_used is False
    assert result.answer == f"{_CLAIM} [ID:1]."


@pytest.mark.asyncio
async def test_f7_failed_call_contributes_nothing_supporting_view_wins(char_tokens):
    """D11: one call failed, another supported: the supporting call's view, never the failed call's records."""
    ledger = _ledger(R_WEAK, R_STRONG, R_OTHER)
    answer = f"{_CLAIM} [ID:0]."
    script = {0: [_v("c1", "supported", 0)], 1: RuntimeError("provider down"), 2: [_v("c9", "unsupported")]}
    model = _ScriptedChatModel(lambda ordinal, _: script[ordinal])

    result = await attribute_answer_claims(
        answer=answer, evidence_ledger=ledger, chat_mdl=model,
        max_tokens=_max_tokens(_one_record_per_call_budget(answer, ledger)), require_attribution=True,
    )

    assert result.fallback_used is False
    assert result.answer == f"{_CLAIM} [ID:0]."


@pytest.mark.asyncio
async def test_a1d_one_failed_call_contributes_nothing(char_tokens):
    """D17: a failed call is not an unsupported verdict: its records join no view."""
    ledger = _ledger(R_WEAK, R_STRONG, R_OTHER)
    answer = f"{_CLAIM} [ID:0]."
    script = {0: [_v("c1", "ambiguous")], 1: TimeoutError(), 2: [_v("c9", "unsupported")]}
    model = _ScriptedChatModel(lambda ordinal, _: script[ordinal])

    result = await attribute_answer_claims(
        answer=answer, evidence_ledger=ledger, chat_mdl=model,
        max_tokens=_max_tokens(_one_record_per_call_budget(answer, ledger)), require_attribution=True,
    )

    assert (result.verdicts[0].claim_id, result.verdicts[0].status) == ("c1", "ambiguous")
    assert result.answer == f"{_CLAIM} [ID:0]."


@pytest.mark.asyncio
async def test_override_and_alignment_search_the_supporting_calls_records(char_tokens):
    """D21: the lexical-anchor override searches the supporting call's records: a distinctive phrase held only by
    a record the model did not support (another call) does not re-cite it."""
    claim = "Feng Shi Pian treats wrist pain"
    ledger = _ledger(R_OTHER, "Wrist formulas are listed here.", "Feng Shi Pian treats wrist pain in old texts.")
    answer = f"{claim} [ID:1]."
    budget = max(_request(answer, ledger, [0, 1]), _request(answer, ledger, [2]))
    model = _ScriptedChatModel(lambda ordinal, _: [_v("c1", "supported", 1)] if ordinal == 0 else [_v("c1", "unsupported")])

    result = await attribute_answer_claims(
        answer=answer, evidence_ledger=ledger, chat_mdl=model, max_tokens=_max_tokens(budget), require_attribution=True
    )

    assert model.calls == [[0, 1], [2]]
    assert result.verdicts[0].replacement_indices == (1,)
    assert result.answer == f"{claim} [ID:1]."


# --- D13-D16, D18-D20, D22-D25: packing, reduction, failures, budget ---------------------------------------


@pytest.mark.asyncio
async def test_a1d_single_call_packs_whole_units():
    """D13: a ledger that fits one call goes whole, records uncut, in one call."""
    texts = [f"Record {n}: " + " ".join(f"term{n}x{k}" for k in range(150)) + "." for n in range(3)]
    ledger = _ledger(*texts)
    model = _ScriptedChatModel(lambda ordinal, _: [_v("c1", "supported", 0)])

    await attribute_answer_claims(
        answer="Record zero holds terms [ID:0].", evidence_ledger=ledger, chat_mdl=model, max_tokens=8192,
        require_attribution=True, unit_of_record={0: "g", 1: "g"},
    )

    assert model.calls == [[0, 1, 2]]
    assert all(text in model.prompts[0] for text in texts)


@pytest.mark.asyncio
async def test_a1d_units_that_do_not_fit_go_to_consecutive_calls_every_call_every_claim(char_tokens):
    """D14: a unit that does not fit the open call starts the next one whole; every call carries every claim."""
    ledger = _ledger(R_OTHER, R_WEAK, R_STRONG)
    answer = f"{_CLAIM} [ID:1]. Rain falls on hills [ID:0]."
    budget = max(_request(answer, ledger, [0, 1]), _request(answer, ledger, [1, 2]))
    assert _request(answer, ledger, [0, 1, 2]) > budget
    model = _ScriptedChatModel(lambda ordinal, _: [_v("c1", "unsupported")])

    await attribute_answer_claims(
        answer=answer, evidence_ledger=ledger, chat_mdl=model, max_tokens=_max_tokens(budget),
        require_attribution=True, unit_of_record={1: "g", 2: "g"},
    )

    assert model.calls == [[0], [1, 2]]  # without the unit, [0, 1] then [2]
    for prompt in model.prompts:
        assert '"claim_id": "c1"' in prompt and '"claim_id": "c2"' in prompt


def test_a1d_supported_wins_then_ambiguous_then_unsupported():
    """D15: supported in any call wins; else ambiguous; else unsupported."""
    calls = [
        (ClaimAttributionVerdict("c1", "unsupported", (), "a"), ClaimAttributionVerdict("c2", "unsupported", (), "a")),
        (ClaimAttributionVerdict("c1", "ambiguous", (), "b"), ClaimAttributionVerdict("c2", "ambiguous", (), "b")),
        (ClaimAttributionVerdict("c1", "supported", (2,), "c"), ClaimAttributionVerdict("c3", "unsupported", (), "c")),
    ]
    positions = [frozenset({0}), frozenset({1}), frozenset({2})]

    verdicts, views = citation_attribution._reduce_attribution_verdicts(calls, positions, {0: 0, 1: 1, 2: 2}, positions)

    assert [(v.claim_id, v.status) for v in verdicts] == [("c1", "supported"), ("c2", "ambiguous"), ("c3", "unsupported")]
    assert views == {"c1": frozenset({2}), "c2": frozenset({0, 1}), "c3": frozenset({2})}


def test_a1d_tie_break_fragment_ordinal_then_package_index():
    """D16: the supporting call holding the highest-ranked unit wins; on a tie (one split unit) the lower call
    ordinal, then the lower package index."""
    split_unit = {4: 0, 5: 0, 9: 1}
    tie = [
        (ClaimAttributionVerdict("c1", "supported", (5,), "first call"),),
        (ClaimAttributionVerdict("c1", "supported", (4,), "second call"),),
    ]
    verdicts, views = citation_attribution._reduce_attribution_verdicts(
        tie, [frozenset({1}), frozenset({0})], split_unit, [frozenset({5}), frozenset({4})]
    )
    assert verdicts[0].replacement_indices == (5,)
    assert views == {"c1": frozenset({1})}

    by_rank = [
        (ClaimAttributionVerdict("c1", "supported", (9,), "lower-ranked unit"),),
        (ClaimAttributionVerdict("c1", "supported", (4,), "higher-ranked unit"),),
    ]
    verdicts, _ = citation_attribution._reduce_attribution_verdicts(
        by_rank, [frozenset({2}), frozenset({0})], split_unit, [frozenset({9}), frozenset({4})]
    )
    assert verdicts[0].replacement_indices == (4,)


@pytest.mark.asyncio
async def test_a1d_supported_index_outside_its_call_is_dropped(char_tokens, caplog):
    """Review F1: replacement indices come from the supporting call. A ledger index the call did not carry is
    dropped; a supported verdict left with none counts as ambiguous for that call."""
    ledger = _ledger(R_WEAK, R_OTHER)
    answer = f"{_CLAIM} [ID:0]."
    script = {0: [_v("c1", "supported", 1)], 1: [_v("c1", "unsupported")]}
    model = _ScriptedChatModel(lambda ordinal, _: script[ordinal])

    with caplog.at_level(logging.WARNING):
        result = await attribute_answer_claims(
            answer=answer, evidence_ledger=ledger, chat_mdl=model,
            max_tokens=_max_tokens(_one_record_per_call_budget(answer, ledger)), require_attribution=True,
        )

    assert model.calls == [[0], [1]]
    assert (result.verdicts[0].status, result.verdicts[0].replacement_indices) == ("ambiguous", ())
    assert result.answer == f"{_CLAIM} [ID:0]."
    assert "unit:attribution_out_of_call" in caplog.text


def test_a1d_out_of_call_downgrade_loses_to_a_real_supported():
    """Review round 2 (R2): a call whose only support is out of call is ambiguous; a real supported verdict in
    another call still wins, even though the dropped index was the higher-ranked one."""
    calls = [
        (ClaimAttributionVerdict("c1", "supported", (0,), "cites a record of the other call"),),
        (ClaimAttributionVerdict("c1", "supported", (1,), "in call"),),
    ]
    verdicts, views = citation_attribution._reduce_attribution_verdicts(
        calls, [frozenset({2}), frozenset({0, 1})], {0: 0, 1: 1, 2: 2}, [frozenset({2}), frozenset({0, 1})]
    )

    assert (verdicts[0].status, verdicts[0].replacement_indices) == ("supported", (1,))
    assert views == {"c1": frozenset({0, 1})}


def test_a1d_verdicts_keep_response_order():
    """Review F2: one call's verdicts come back in the model's response order, as before C1."""
    response = (
        ClaimAttributionVerdict("c2", "unsupported", (), "r"),
        ClaimAttributionVerdict("c1", "supported", (0,), "r"),
    )
    verdicts, _ = citation_attribution._reduce_attribution_verdicts(
        [response], [frozenset({0, 1})], {0: 0, 1: 1}, [frozenset({0, 1})]
    )

    assert verdicts == response


@pytest.mark.asyncio
async def test_a1d_all_failed_today_failure_path(char_tokens, monkeypatch):
    """D18: every call failed → today's lexical fallback, run once."""
    ledger = _ledger(R_WEAK, R_STRONG, R_OTHER)
    answer = f"{_CLAIM} {{{{CLAIM:c1}}}}."
    runs = []
    lexical = citation_attribution._lexical_indices_for_claim_records

    def _counting(claims, evidence_ledger):
        runs.append(1)
        return lexical(claims, evidence_ledger)

    monkeypatch.setattr(citation_attribution, "_lexical_indices_for_claim_records", _counting)
    model = _ScriptedChatModel(lambda ordinal, _: RuntimeError("down"))

    result = await attribute_answer_claims(
        answer=answer, evidence_ledger=ledger, chat_mdl=model,
        max_tokens=_max_tokens(_one_record_per_call_budget(answer, ledger)), require_attribution=True,
    )

    assert len(model.calls) == 3
    assert runs == [1]
    assert result.fallback_used is True
    assert result.answer == f"{_CLAIM} [ID:1]."


@pytest.mark.asyncio
async def test_a1d_overflow_lexical_fallback_once_and_logged(char_tokens, caplog):
    """D19: claims and template alone over the request budget → no model call, lexical fallback,
    `unit:attribution_overflow` logged."""
    ledger = _ledger(R_WEAK, R_STRONG)
    answer = f"{_CLAIM} [ID:0]."
    model = _ScriptedChatModel(lambda ordinal, _: [_v("c1", "supported", 0)])

    with caplog.at_level(logging.WARNING):
        result = await attribute_answer_claims(
            answer=answer, evidence_ledger=ledger, chat_mdl=model,
            max_tokens=_max_tokens(_request(answer, ledger, []) - 1), require_attribution=True,
        )

    assert model.calls == []
    assert result.fallback_used is True
    assert result.answer == align_citations_to_claims(answer, ledger).answer
    assert caplog.text.count("unit:attribution_overflow") == 1


@pytest.mark.asyncio
async def test_trim_evidence_for_prompt_is_not_called():
    """D20: no record is prefix-cut: the trim helper is gone and records the old half-budget per-record trim would
    have cut go whole."""
    from common.token_utils import num_tokens_from_string

    texts = [" ".join(f"word{n}k{k}" for k in range(700)) + "." for n in range(3)]
    old_per_record_budget = 8192 // 2 // len(texts)
    assert all(num_tokens_from_string(text) > old_per_record_budget for text in texts)
    model = _ScriptedChatModel(lambda ordinal, _: [_v("c1", "unsupported")])

    await attribute_answer_claims(
        answer="Words are listed [ID:0].", evidence_ledger=_ledger(*texts), chat_mdl=model, max_tokens=8192,
        require_attribution=True,
    )

    assert not hasattr(citation_attribution, "_trim_evidence_for_prompt")
    sent = "".join(model.prompts)
    assert all(text in sent for text in texts)


@pytest.mark.asyncio
async def test_a1d_exact_fit_and_one_over(char_tokens):
    """D22: a request exactly at the budget is one call; one token over is two."""
    ledger = _ledger(R_OTHER, R_WEAK, R_STRONG)
    answer = f"{_CLAIM} [ID:1]."
    whole = _request(answer, ledger, [0, 1, 2])
    model = _ScriptedChatModel(lambda ordinal, _: [_v("c1", "unsupported")])

    await attribute_answer_claims(answer=answer, evidence_ledger=ledger, chat_mdl=model,
                                  max_tokens=_max_tokens(whole), require_attribution=True)
    assert model.calls == [[0, 1, 2]]

    model.calls.clear()
    await attribute_answer_claims(answer=answer, evidence_ledger=ledger, chat_mdl=model,
                                  max_tokens=_max_tokens(whole - 1), require_attribution=True)
    assert model.calls == [[0, 1], [2]]


def test_unit_map_none_packs_each_record_alone():
    """D23: without a unit map every record is its own unit, even two records of one evidence index."""
    ledger = EvidenceLedger((EvidenceRecord(index=0, text="a"), EvidenceRecord(index=0, text="b"), EvidenceRecord(index=1, text="c")))

    assert citation_attribution._attribution_units(ledger, None) == [[0], [1], [2]]
    assert citation_attribution._attribution_units(ledger, {0: "g"}) == [[0, 1], [2]]
    assert citation_attribution._attribution_units(ledger, {0: "g", 1: "g"}) == [[0, 1, 2]]


@pytest.mark.asyncio
async def test_a1d_unit_over_an_empty_call_goes_record_by_record_whole(char_tokens):
    """D24: a unit larger than an empty call goes record by record, whole, across consecutive calls. The second
    record's short first sentence would fit beside the first record, so splitting a record that fits would show."""
    first = "Ginseng appears. It is common."
    second = "Ginseng helps. " + " ".join(f"Old texts agree on point {k} widely." for k in range(8))
    ledger = _ledger(first, second)
    answer = f"{_CLAIM} [ID:0]."
    budget = max(_request(answer, ledger, [0]), _request(answer, ledger, [1]))
    model = _ScriptedChatModel(lambda ordinal, _: [_v("c1", "unsupported")])

    await asyncio.wait_for(
        attribute_answer_claims(answer=answer, evidence_ledger=ledger, chat_mdl=model, max_tokens=_max_tokens(budget),
                                require_attribution=True, unit_of_record={0: "g", 1: "g"}),
        timeout=10,
    )

    assert model.calls == [[0], [1]]
    assert first in model.prompts[0] and second in model.prompts[1]


@pytest.mark.asyncio
async def test_a1d_record_over_an_empty_call_splits_at_sentences(char_tokens, caplog):
    """D24 (record cell): only a record larger than an empty call is split, at sentences, consecutive sentences in
    one entry per call; a sentence that fits no call is not sent and is logged `unit:member_oversized`."""
    long_sentence = "Overlong " + " ".join(f"filler{k}" for k in range(60)) + "."
    text = f"First point here. Second point here. Third point here. {long_sentence}"
    ledger = _ledger(text)
    answer = "A point is made [ID:0]."
    budget = _request(answer, ledger, [0], {0: "First point here. Second point here."})
    model = _ScriptedChatModel(lambda ordinal, _: [_v("c1", "unsupported")])

    with caplog.at_level(logging.WARNING):
        await attribute_answer_claims(answer=answer, evidence_ledger=ledger, chat_mdl=model,
                                      max_tokens=_max_tokens(budget), require_attribution=True)

    assert model.calls == [[0], [0]]
    assert '"text": "First point here. Second point here."' in model.prompts[0]
    assert '"text": "Third point here."' in model.prompts[1]
    assert "Overlong" not in "".join(model.prompts)
    assert "unit:member_oversized" in caplog.text


@pytest.mark.asyncio
async def test_a1d_budget_counts_the_user_message(char_tokens):
    """D25: the budget counts the whole payload: a system prompt that fits exactly plus the user message is over."""
    ledger = _ledger(R_OTHER, R_WEAK, R_STRONG)
    answer = f"{_CLAIM} [ID:1]."
    claims_json = citation_attribution._attribution_claims_json(citation_attribution._claim_records(answer))
    system_only = len(citation_attribution._attribution_prompt(claims_json, citation_attribution._evidence_records(ledger)))
    model = _ScriptedChatModel(lambda ordinal, _: [_v("c1", "unsupported")])

    await attribute_answer_claims(answer=answer, evidence_ledger=ledger, chat_mdl=model,
                                  max_tokens=_max_tokens(system_only), require_attribution=True)

    assert len(model.calls) == 2


# --- invariant 234 (D3; docs/develop/rfc_answer_scope_and_postprocessing.md §4, §6) -------------------------------


def _one_label_ledger(header_meta: str, text: str) -> EvidenceLedger:
    return EvidenceLedger.from_indexed_evidence(f"[Evidence 0, Page 9 | Identifier: {header_meta}] {text}", [{}])


@pytest.mark.p2
def test_one_label_heading_record_is_labelled_once_in_parentheses():
    """Paid smoke 2026-11-11: record 60 opens with its own heading; the label was inserted bare in every clause."""
    ledger = _one_label_ledger("NOT_APPLICABLE", "Appendix 4\n\nPericardium 6 (Neiguan) lies 2 cun above the wrist crease.")
    out = preserve_artifact_labels("It lies above the wrist [ID:0]. It eases local pain [ID:0].", ledger)
    assert out == "It lies above the wrist (Appendix 4) [ID:0]. It eases local pain [ID:0]."


@pytest.mark.p2
def test_one_label_mid_body_cross_reference_is_not_injected():
    ledger = _one_label_ledger("NOT_APPLICABLE", "Bai Tou Weng 15 g, Huang Bai 12 g; see Table 3 for the full list of doses.")
    out = preserve_artifact_labels("Bai Tou Weng — 15 g [ID:0].", ledger)
    assert out == "Bai Tou Weng — 15 g [ID:0]."


@pytest.mark.p2
def test_one_label_header_identifier_is_injected():
    """G1's image-only path: the label is the grounder's EXPLICIT identifier, not in the body text."""
    ledger = _one_label_ledger("EXPLICIT:Fig. 20", "PC 6 lies between the two tendons above the wrist.")
    out = preserve_artifact_labels("PC 6 lies on the wrist [ID:0].", ledger)
    assert out == "PC 6 lies on the wrist (Fig. 20) [ID:0]."


@pytest.mark.p2
def test_one_label_trailing_caption_is_injected():
    ledger = _one_label_ledger("NOT_APPLICABLE", "The needle enters at a 45 degree angle toward the elbow. Fig. 6.")
    out = preserve_artifact_labels("Insert the needle obliquely [ID:0].", ledger)
    assert out == "Insert the needle obliquely (Fig. 6) [ID:0]."


@pytest.mark.p2
def test_label_variant_in_clause_counts_as_shown_and_other_records_do_not_suppress():
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 0, Page 3 | Identifier: EXPLICIT:Fig. 20] Book A point chart.\n"
        "[Evidence 1, Page 7 | Identifier: EXPLICIT:Fig. 20] Book B point chart.",
        [{}, {}],
    )
    out = preserve_artifact_labels("Figure 20 shows the point [ID:0]. The other chart agrees [ID:1].", ledger)
    assert out == "Figure 20 shows the point [ID:0]. The other chart agrees (Fig. 20) [ID:1]."


def _two_label_ledger() -> EvidenceLedger:
    return EvidenceLedger.from_indexed_evidence(
        "[Evidence 0, Page 245 | Identifier: NOT_APPLICABLE] "
        "Fig. 23. Gui Pi Wan is listed under a separate deficiency pattern. "
        "Fig. 24. Feng Shi Pian is listed as a wind-damp formula.",
        [{}],
    )


@pytest.mark.p2
def test_several_label_record_gets_each_label_once_per_clause_that_selects_it():
    """Sol diff F2: "once" is per (record, label); one label never suppresses the record's other label."""
    out = preserve_artifact_labels(
        "Gui Pi Wan is listed under a separate deficiency pattern [ID:0]. "
        "Feng Shi Pian is listed as a wind-damp formula [ID:0].",
        _two_label_ledger(),
    )
    assert out == (
        "Gui Pi Wan is listed under a separate deficiency pattern (Fig. 23) [ID:0]. "
        "Feng Shi Pian is listed as a wind-damp formula (Fig. 24) [ID:0]."
    )
    shown = preserve_artifact_labels(
        "Feng Shi Pian is shown in Figure 24 [ID:0]. Gui Pi Wan is listed under a separate deficiency pattern [ID:0].",
        _two_label_ledger(),
    )
    assert shown.endswith("separate deficiency pattern (Fig. 23) [ID:0].")
    assert "(Fig. 24)" not in shown


@pytest.mark.p2
@pytest.mark.parametrize("header_meta, text, answer", [
    ("EXPLICIT:Fig. 20", "PC 6 lies between the two tendons.", "PC 6 lies on the wrist [ID:0]."),
    ("NOT_APPLICABLE", "Table 17.1 BL-15 calms the Heart.", "BL-15 helps sleep [ID:0]."),
])
def test_label_preservation_is_idempotent_for_labels_with_periods(header_meta, text, answer):
    """Sol diff F3: the sentence window ends at the period inside `Fig.` / `17.1`; the label shown before the marker
    is still seen, so a second pass (the revision path) adds nothing."""
    ledger = _one_label_ledger(header_meta, text)
    once = preserve_artifact_labels(answer, ledger)
    assert once.count("(") == 1
    assert preserve_artifact_labels(once, ledger) == once


@pytest.mark.p2
def test_a_label_shown_before_a_marker_run_counts_for_every_marker_in_it():
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 0, Page 3 | Identifier: NOT_APPLICABLE] Notes on the point.\n"
        "[Evidence 1, Page 4 | Identifier: EXPLICIT:Fig. 20] Point chart.",
        [{}, {}],
    )
    answer = "Figure 20 shows the point [ID:0] [ID:1]."
    assert preserve_artifact_labels(answer, ledger) == answer


@pytest.mark.p2
def test_a_longer_label_number_does_not_count_as_shown():
    """Sol diff F4: `Table 30` in the answer is not `Table 3`; only whole canonical labels count."""
    ledger = _one_label_ledger("NOT_APPLICABLE", "Table 3 lists Alpha and Beta.")
    out = preserve_artifact_labels("Alpha helps pain [ID:0]. Compare Table 30 [ID:0].", ledger)
    assert out == "Alpha helps pain (Table 3) [ID:0]. Compare Table 30 [ID:0]."


@pytest.mark.p2
@pytest.mark.parametrize("text, label", [
    ("## Appendix 4\n\nPericardium 6 lies above the wrist.", "Appendix 4"),
    ("**Table 3** Doses of herbs: Bai Tou Weng 15 g.", "Table 3"),
])
def test_markdown_caption_record_owns_its_label(text, label):
    """Sol diff F5: heading and emphasis marks around a caption are not text."""
    out = preserve_artifact_labels("It lies above the wrist [ID:0].", _one_label_ledger("NOT_APPLICABLE", text))
    assert out == f"It lies above the wrist ({label}) [ID:0]."
