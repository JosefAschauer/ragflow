"""Unit tests for the reconstruction geometry matcher (rag/svr/task_executor_refactor/
enrichment_reconstruction.py). Pure/synthetic — no Docling, no store. Validates the coordinate
normalization round-trip, global 1:1 matching, and the atomicity classifier (incl. the artifact
picture/table path that must NOT require text)."""

import rag.svr.task_executor_refactor.enrichment_reconstruction as er


def _page(**over):
    base = dict(
        page=1, render_width=600, render_height=800, render_scale=1.0,
        coordinate_space_verified=True, native_text_verified=True,
        rotated=False, normalized=False, scanned=False, uncertain=False,
        text_position_path=er.TEXT_POSITION_PATH, artifact_position_path=er.ARTIFACT_POSITION_PATH,
        chunks_complete=True, chunk_ids=frozenset(), elements_complete=True, element_refs=frozenset(),
    )
    base.update(over)
    return er.PageEvidence(**base)


# Docling BOTTOMLEFT bbox (l,t,r,b) with t>b. Normalizer: top=H-t, bottom=H-b (H=800).
PIC_EL = {"flow_ord": 0, "self_ref": "#/pictures/0", "label": "picture",
          "bbox": (100.0, 700.0, 300.0, 500.0), "page": 1, "text": ""}          # -> [1,100,300,100,300]
CAP_EL = {"flow_ord": 1, "self_ref": "#/texts/0", "label": "caption",
          "bbox": (100.0, 480.0, 300.0, 460.0), "page": 1,
          "text": "Figure 1. A test caption about widgets."}                     # -> [1,100,300,320,340]

PIC_CH = {"id": "pic1", "position_int": [[1, 100, 300, 100, 300]], "content_with_weight": "a chart", "doc_type_kwd": "image"}
CAP_CH = {"id": "cap1", "position_int": [[1, 100, 300, 320, 340]],
          "content_with_weight": "Figure 1. A test caption about widgets.", "doc_type_kwd": ""}

PAGES = {1: _page(chunk_ids=frozenset({"pic1", "cap1"}), element_refs=frozenset({"#/pictures/0", "#/texts/0"}))}
ELEMENTS = [PIC_EL, CAP_EL]
CHUNKS = [PIC_CH, CAP_CH]


def test_normalization_round_trip_matches_stored_position():
    assert er.normalize_element_bbox_to_position_space(
        PIC_EL, 800, page_render_width=600, position_path=er.ARTIFACT_POSITION_PATH) == [1, 100, 300, 100, 300]
    assert er.normalize_element_bbox_to_position_space(
        CAP_EL, 800, page_render_width=600, position_path=er.TEXT_POSITION_PATH) == [1, 100, 300, 320, 340]


def test_match_elements_to_chunks_bijection():
    m = er.match_elements_to_chunks(ELEMENTS, CHUNKS, pages=PAGES)
    assert m == {"#/pictures/0": "pic1", "#/texts/0": "cap1"}


def test_classify_atomic_picture_true_without_text():
    # The artifact-atomicity fix: a picture (no text) IS atomic via structure+geometry+no-overlap.
    assert er.classify_atomic(PIC_CH, PIC_EL, ELEMENTS, all_chunks=CHUNKS, pages=PAGES) is True


def test_classify_atomic_caption_true_with_exact_text():
    assert er.classify_atomic(CAP_CH, CAP_EL, ELEMENTS, all_chunks=CHUNKS, pages=PAGES) is True


def test_classify_atomic_caption_false_when_text_differs():
    bad = dict(CAP_CH, id="cap1", content_with_weight="totally different stored text here")
    pages = {1: _page(chunk_ids=frozenset({"pic1", "cap1"}), element_refs=frozenset({"#/pictures/0", "#/texts/0"}))}
    assert er.classify_atomic(bad, CAP_EL, [PIC_EL, CAP_EL], all_chunks=[PIC_CH, bad], pages=pages) is False


def test_classify_atomic_false_on_overlapping_competitor():
    # A second element overlapping the picture's region blocks atomicity.
    overlap_el = {"flow_ord": 2, "self_ref": "#/texts/1", "label": "text",
                  "bbox": (110.0, 690.0, 290.0, 510.0), "page": 1, "text": "overlapping note"}  # overlaps PIC region
    overlap_ch = {"id": "ov1", "position_int": [[1, 110, 290, 110, 290]], "content_with_weight": "overlapping note", "doc_type_kwd": ""}
    pages = {1: _page(chunk_ids=frozenset({"pic1", "cap1", "ov1"}),
                      element_refs=frozenset({"#/pictures/0", "#/texts/0", "#/texts/1"}))}
    els = [PIC_EL, CAP_EL, overlap_el]
    chs = [PIC_CH, CAP_CH, overlap_ch]
    assert er.classify_atomic(PIC_CH, PIC_EL, els, all_chunks=chs, pages=pages) is False


def test_unsafe_page_yields_no_matches():
    pages = {1: _page(chunk_ids=frozenset({"pic1", "cap1"}),
                      element_refs=frozenset({"#/pictures/0", "#/texts/0"}), rotated=True)}
    assert er.match_elements_to_chunks(ELEMENTS, CHUNKS, pages=pages) == {"#/pictures/0": None, "#/texts/0": None}
    assert er.classify_atomic(PIC_CH, PIC_EL, ELEMENTS, all_chunks=CHUNKS, pages=pages) is False
