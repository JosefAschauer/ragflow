import asyncio

import pytest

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
from api.db.services.follow_up import EvidenceLedger, build_locator_index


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

    assert result == "Gui Pi Wan is listed under a separate deficiency pattern Fig. 23 [ID:1]."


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
