"""Pins for the eval's tolerant doc-identity matching.

Live defect (2026-07-18): captured gold cases store the chat DISPLAY name
("Neurobiology of Acupuncture.pdf") while the store's docnm_kwd is the
library filename ("neurobiology of acupuncture_ in - zeng, bai-yun.pdf",
truncated titles included) — exact equality scored a rank-1 hit as 0%
recall. Matching must accept ids, exact names, and normalized-title
prefixes in either direction.
"""

from api.apps.restful_apis.evaluation_api import _doc_identity_match, _score_retrieval


def test_display_name_matches_library_filename_prefix():
    assert _doc_identity_match(
        "neurobiology of acupuncture.pdf",
        "neurobiology of acupuncture_ in - zeng, bai-yun.pdf",
        "d1",
    )
    # truncated stored title, gold is longer
    assert _doc_identity_match(
        "acupuncture therapy for neurological diseases.pdf",
        "acupuncture therapy for neurolo - xia, ying.pdf",
        "d2",
    )
    assert _doc_identity_match("d3", "some name.pdf", "d3")  # id match
    assert not _doc_identity_match("cardiology atlas.pdf", "tcm formulas.pdf", "d4")
    assert not _doc_identity_match("", "x.pdf", "d5")


def test_score_uses_tolerant_identity_end_to_end():
    case = {"question": "q", "gold_citations": [{"doc": "Neurobiology of Acupuncture.pdf", "page": 241}]}
    retrieved = [
        {"label": "neurobiology of acupuncture_ in - zeng, bai-yun.pdf", "name": "neurobiology of acupuncture_ in - zeng, bai-yun.pdf", "doc_id": "d1"},
        {"label": "other.pdf", "name": "other.pdf", "doc_id": "d2"},
    ]
    score = _score_retrieval(case, retrieved)
    # This pins IDENTITY tolerance (invariant #51.16), which is a document-tier
    # property: the gold names a page but these fixtures carry none, so the page
    # tier cannot judge them. Unjudgeable is scored as a miss rather than
    # credited — a gate must never pass on evidence it could not verify — and
    # the counter says why.
    assert score["doc_recall"] == 1.0
    assert score["recall"] == 0.0 and score["retrieved_without_pages"] == 1

    with_pages = [dict(retrieved[0], pages=[241]), retrieved[1]]
    scored = _score_retrieval(case, with_pages)
    assert scored["recall"] == 1.0 and scored["mrr"] == 1.0
