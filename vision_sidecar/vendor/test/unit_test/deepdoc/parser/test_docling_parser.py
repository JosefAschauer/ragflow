from __future__ import annotations

from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest

from deepdoc.parser import docling_parser


class _FakeConversionResult:
    def __init__(self, pages: int = 1, status: str = "success", errors=None):
        self.document = SimpleNamespace(num_pages=pages)
        self.status = SimpleNamespace(value=status)  # docling ConversionStatus is a str enum
        self.errors = errors or []


def _prepare_parser(monkeypatch):
    parser = docling_parser.DoclingParser()
    monkeypatch.setattr(parser, "check_installation", lambda docling_server_url=None: True)
    monkeypatch.setattr(parser, "__images__", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        docling_parser,
        "resolve_ocr_language",
        lambda **kwargs: docling_parser.OcrResolution(
            language=None,
            tesseract_languages=(),
            source="test-disabled",
            confidence=1.0,
            script=None,
            force_full_page_ocr=False,
            do_ocr=False,
        ),
    )
    monkeypatch.setattr(parser, "_transfer_to_sections", lambda doc, parse_method="raw", skip_keys=None: ["section"])
    monkeypatch.setattr(parser, "_transfer_to_tables", lambda doc, extra_headers=None: [])
    return parser


def test_parse_pdf_retries_original_path_after_invalid_normalized_pdf(tmp_path, monkeypatch):
    parser = _prepare_parser(monkeypatch)
    src_path = tmp_path / "manualofastrologyRAPHAEL.pdf"
    src_path.write_bytes(b"%PDF-1.4\noriginal")
    rotated_path = tmp_path / "manualofastrologyRAPHAEL.portrait.pdf"
    rotated_path.write_bytes(b"%PDF-1.4\nrotated")

    monkeypatch.setattr(
        docling_parser,
        "normalize_landscape_pages",
        lambda path, logger: rotated_path,
    )

    calls: list[str] = []

    class _FakeConverter:
        def convert(self, source, page_range=None):
            calls.append(str(source))
            if str(source) == str(rotated_path):
                raise RuntimeError(f"Input document {rotated_path.name} is not valid.")
            return _FakeConversionResult()

    monkeypatch.setattr(docling_parser, "DocumentConverter", _FakeConverter)

    sections, tables = parser.parse_pdf(filepath=src_path)

    assert sections == ["section"]
    assert tables == []
    assert calls == [str(rotated_path), str(src_path)]


def test_parse_pdf_rerenders_page_images_when_convert_falls_back_to_original(tmp_path, monkeypatch):
    parser = _prepare_parser(monkeypatch)
    src_path = tmp_path / "jung.pdf"
    src_path.write_bytes(b"%PDF-1.4\noriginal")
    rotated_path = tmp_path / "jung.portrait.pdf"
    rotated_path.write_bytes(b"%PDF-1.4\nrotated")
    monkeypatch.setattr(
        docling_parser,
        "normalize_landscape_pages",
        lambda path, logger: rotated_path,
    )
    image_sources: list[str] = []
    monkeypatch.setattr(
        parser,
        "__images__",
        lambda fnm, **kwargs: image_sources.append(str(fnm)),
    )

    class _FakeConverter:
        def convert(self, source, page_range=None):
            if str(source) == str(rotated_path):
                raise RuntimeError(f"Input document {rotated_path.name} is not valid.")
            return _FakeConversionResult()

    monkeypatch.setattr(docling_parser, "DocumentConverter", _FakeConverter)
    parser.parse_pdf(filepath=src_path)
    assert image_sources[0] == str(rotated_path)
    assert image_sources[-1] == str(src_path)


def test_cropout_rotates_portrait_raster_to_match_landscape_bbox():
    from PIL import Image as PILImage
    from PIL import ImageDraw

    parser = docling_parser.DoclingParser()
    parser.page_from = 0
    # Portrait raster (100x200) with a green mark at the visual top-left.
    page = PILImage.new("RGB", (100, 200), (255, 255, 255))
    ImageDraw.Draw(page).rectangle([0, 0, 20, 20], fill=(0, 255, 0))
    parser.page_images = [page]
    # Landscape layout box wider than the portrait raster — convert() used
    # the un-normalized page, __images__ used the normalized one.
    crop, pos = parser.cropout_docling_table(1, (10.0, 20.0, 180.0, 80.0))
    assert crop is not None
    assert crop.size[0] > crop.size[1] or crop.size[0] >= 100
    assert pos and pos[0][0] == 0


def test_parse_pdf_retries_document_stream_after_invalid_temp_pdf(tmp_path, monkeypatch):
    parser = _prepare_parser(monkeypatch)
    monkeypatch.setattr(
        docling_parser,
        "normalize_landscape_pages",
        lambda path, logger: None,
    )

    calls: list[object] = []

    class _FakeConverter:
        def convert(self, source, page_range=None):
            calls.append(source)
            if isinstance(source, str):
                raise RuntimeError("Input document manualofastrologyRAPHAEL.pdf is not valid.")
            return _FakeConversionResult()

    monkeypatch.setattr(docling_parser, "DocumentConverter", _FakeConverter)

    sections, tables = parser.parse_pdf(
        filepath="manualofastrologyRAPHAEL.pdf",
        binary=BytesIO(b"%PDF-1.4\nstream"),
        output_dir=str(tmp_path),
    )

    assert sections == ["section"]
    assert tables == []
    assert isinstance(calls[0], str)
    assert Path(calls[0]).name == "manualofastrologyRAPHAEL.pdf"
    assert isinstance(calls[1], docling_parser.DocumentStream)
    assert calls[1].name == "manualofastrologyRAPHAEL.pdf"
    assert calls[1].stream.getvalue() == b"%PDF-1.4\nstream"


def test_parse_pdf_converts_only_the_tasks_page_range(tmp_path, monkeypatch):
    """PINNING (R0, 2026-07-02): local docling converts MUST be page-scoped.

    Without page_range docling runs layout+OCR+tables over the ENTIRE document
    for every 1-2-page task and the bbox filter discards the rest — measured
    268s/task vs 0.3-5s on a 447-page book (~200 whole-book converts per book).
    Our 0-based [from_page, to_page) maps to docling's 1-based inclusive
    (from_page+1, to_page). An upstream rewrite that drops the kwarg silently
    restores the whole-book convert, so this test locks the call shape.
    """
    parser = _prepare_parser(monkeypatch)
    monkeypatch.setattr(
        docling_parser,
        "normalize_landscape_pages",
        lambda path, logger: None,
    )

    seen_ranges: list[tuple[int, int]] = []

    class _FakeConverter:
        def convert(self, source, page_range=None):
            seen_ranges.append(page_range)
            return _FakeConversionResult()

    monkeypatch.setattr(docling_parser, "DocumentConverter", _FakeConverter)

    src_path = tmp_path / "book.pdf"
    src_path.write_bytes(b"%PDF-1.4\ncontent")

    parser.parse_pdf(filepath=src_path, from_page=205, to_page=206)
    assert seen_ranges == [(206, 206)], "task pages [205,206) must convert 1-based page 206 only"

    seen_ranges.clear()
    parser.parse_pdf(filepath=src_path)  # defaults from_page=0, to_page=10_000
    assert seen_ranges == [(1, 10_000)], "default full-window parse maps to (1, 10000); end overshoot clamps in docling"


def test_parse_pdf_passes_explicit_russian_ocr_without_changing_page_scope(
    tmp_path,
    monkeypatch,
):
    parser = _prepare_parser(monkeypatch)
    monkeypatch.setattr(
        docling_parser,
        "normalize_landscape_pages",
        lambda path, logger: None,
    )
    monkeypatch.setattr(
        docling_parser,
        "resolve_ocr_language",
        lambda **kwargs: docling_parser.OcrResolution(
            language="ru",
            tesseract_languages=("rus", "eng"),
            source="explicit",
            confidence=1.0,
            script="Cyrillic",
            force_full_page_ocr=True,
            do_ocr=True,
        ),
    )

    class _FakePipelineOptions:
        pass

    seen_ocr_options = []

    class _FakeTesseractOptions:
        def __init__(self, **kwargs):
            seen_ocr_options.append(kwargs)

    class _FakePdfFormatOption:
        def __init__(self, *, pipeline_options):
            self.pipeline_options = pipeline_options

    seen_ranges = []

    class _FakeConverter:
        def __init__(self, *, format_options):
            assert format_options["pdf"].pipeline_options.do_ocr is True

        def convert(self, source, page_range=None):
            seen_ranges.append(page_range)
            return _FakeConversionResult()

    monkeypatch.setattr(docling_parser, "PdfPipelineOptions", _FakePipelineOptions)
    monkeypatch.setattr(docling_parser, "TesseractCliOcrOptions", _FakeTesseractOptions)
    monkeypatch.setattr(docling_parser, "PdfFormatOption", _FakePdfFormatOption)
    monkeypatch.setattr(docling_parser, "InputFormat", SimpleNamespace(PDF="pdf"))
    monkeypatch.setattr(docling_parser, "DocumentConverter", _FakeConverter)

    src_path = tmp_path / "russian-scan.pdf"
    src_path.write_bytes(b"%PDF-1.4\ncontent")

    parser.parse_pdf(
        filepath=src_path,
        from_page=12,
        to_page=13,
        ocr_config={
            "mode": "explicit",
            "languages": ["ru"],
            "scan_policy": "force",
        },
    )

    assert seen_ocr_options == [
        {
            "lang": ["rus", "eng"],
            "force_full_page_ocr": True,
            "tesseract_cmd": "tesseract",
        }
    ]
    assert seen_ranges == [(13, 13)]


def test_parse_pdf_keeps_invalid_error_when_all_retries_fail(tmp_path, monkeypatch):
    parser = _prepare_parser(monkeypatch)
    monkeypatch.setattr(
        docling_parser,
        "normalize_landscape_pages",
        lambda path, logger: None,
    )

    class _AlwaysInvalidConverter:
        def convert(self, source, page_range=None):
            raise RuntimeError("Input document manualofastrologyRAPHAEL.pdf is not valid.")

    monkeypatch.setattr(docling_parser, "DocumentConverter", _AlwaysInvalidConverter)

    try:
        parser.parse_pdf(
            filepath="manualofastrologyRAPHAEL.pdf",
            binary=BytesIO(b"%PDF-1.4\nstream"),
            output_dir=str(tmp_path),
        )
    except RuntimeError as exc:
        assert "is not valid" in str(exc)
    else:
        raise AssertionError("parse_pdf() should surface the final invalid-input error")


def test_crop_shifts_absolute_page_index_into_relative_slice():
    """Regression: a from_page>0 task (e.g. pages 13~25) must not raise
    'list index out of range' while chunking.

    extract_positions yields ABSOLUTE page indices (the @@page## tag carries
    bbox.page_no), but self.page_images is the RELATIVE slice for the task, so crop
    must subtract page_from before indexing. Pre-fix, crop did page_images[24] on a
    13-image slice and crashed.
    """
    from PIL import Image as PILImage

    parser = docling_parser.DoclingParser()
    # "pages 13~25": 13 loaded page images, page_from = 12.
    parser.page_images = [PILImage.new("RGB", (100, 200), (255, 255, 255)) for _ in range(13)]
    parser.page_from = 12

    # Absolute page 25 = the last page of the slice (relative index 12).
    pic, positions = parser.crop("region @@25\t10.0\t90.0\t20.0\t40.0##", need_position=True)
    assert pic is not None
    # Returned position is absolute 0-based: rel 12 + page_from 12 = 24.
    assert positions and positions[0][0] == 24

    # A position outside the loaded slice (degenerate region) is dropped, not crashed.
    assert parser.crop("region @@99\t10.0\t90.0\t20.0\t40.0##", need_position=True) == (None, None)


def test_relative_page_index_is_the_single_absolute_to_relative_seam():
    """Seam contract (Tier-1): the absolute->relative page-index shift lives in
    ONE place, _relative_page_index, and every page_images-indexing site routes
    through it. If an upstream crop rewrite re-derives the shift inline and drifts,
    this fails loudly.
    """
    from PIL import Image as PILImage

    parser = docling_parser.DoclingParser()
    parser.page_from = 12

    # The helper applies exactly the page_from shift on an absolute 0-based index.
    assert parser._relative_page_index(24) == 12
    assert parser._relative_page_index(12) == 0

    # _make_line_tag flips y-coords only when the (shifted) page is in the slice.
    parser.page_images = [PILImage.new("RGB", (100, 200), (255, 255, 255))]  # rel idx 0 only
    bbox = docling_parser._BBox(page_no=13, x0=10.0, y0=20.0, x1=90.0, y1=40.0)  # abs->rel 0
    tag = parser._make_line_tag(bbox)
    assert tag.startswith("@@13\t")            # tag still carries the ABSOLUTE page_no
    assert "\t180.0\t160.0##" in tag           # 200-20, 200-40 -> in-slice height flip applied

    # cropout_docling_table indexes the same shifted slice.
    crop, pos = parser.cropout_docling_table(13, (10.0, 20.0, 90.0, 40.0))
    assert crop is not None and pos and pos[0][0] == 12  # absolute 0-based page (13-1)


def test_crop_of_zero_width_region_is_one_pixel_column_not_empty():
    # Regression pin (2026-09-23): Docling reported zero-width text bboxes (a lone
    # "." / single glyph, l == r). crop() produced a 0-wide image, the fail-closed
    # image encoder rejected it, and the whole 12-page parse task failed.
    from PIL import Image as PILImage

    parser = docling_parser.DoclingParser()
    parser.page_images = [PILImage.new("RGB", (400, 800), (255, 255, 255))]
    parser.page_from = 0

    pic, positions = parser.crop("dot @@1\t132.0\t132.0\t613.0\t614.0##", need_position=True)

    assert pic is not None and pic.size[0] > 0 and pic.size[1] > 0
    assert positions[0][1:3] == (132, 133)


def test_iter_doc_items_yields_5_tuples_with_self_ref_and_formulas_once():
    # Regression pin (2026-07-10): upstream #16645 added an inline formula
    # yield as a 3-TUPLE while the fork's R5-leg-2 contract was 4-tuples; the
    # v0.26.3 merge folded BOTH in, so any Docling-detected formula crashed
    # _transfer_to_sections AND duplicated the equation.
    # Slice-2 (RFC §3a, 2026-09-11): the contract is now a 5-TUPLE
    # (typ, payload, bbox, label, self_ref) so the reading-order walk can map
    # each item to its iterate_items flow ordinal by self_ref. Formulas must
    # still be yielded exactly once.
    parser = docling_parser.DoclingParser()
    body_parent = SimpleNamespace(cref="#/body")
    doc = SimpleNamespace(
        texts=[
            SimpleNamespace(label="text", text="prose", parent=body_parent, prov=[], self_ref="#/texts/0"),
            SimpleNamespace(label="formula", text="E = mc^2", orig="", parent=body_parent, prov=[], self_ref="#/texts/1"),
            SimpleNamespace(label="FORMULA", text="", orig="a^2 + b^2", parent=body_parent, prov=[], self_ref="#/texts/2"),
        ]
    )

    items = list(parser._iter_doc_items(doc))

    assert all(len(item) == 5 for item in items), items
    formulas = [item for item in items if item[0] == docling_parser.DoclingContentType.EQUATION.value]
    assert [f[1] for f in formulas] == ["E = mc^2", "a^2 + b^2"]
    assert all(f[3] == "formula" for f in formulas)
    texts = [item for item in items if item[0] == docling_parser.DoclingContentType.TEXT.value]
    assert [t[1] for t in texts] == ["prose"]
    # 5th element is the Docling self_ref, carried for the flow-ord lookup.
    assert texts[0][4] == "#/texts/0"
    assert {f[4] for f in formulas} == {"#/texts/1", "#/texts/2"}


def test_flow_ord_map_includes_captions_parented_under_a_picture_but_not_linked():
    # Regression pin (2026-09-23): Docling's default iterate_items() skips a
    # picture's children unless linked in picture.captions. A photo grid
    # (Medical Herbology p.28: one picture, 15 per-photo captions, captions=[])
    # left 356 caption chunks without ordinals, which ungrouped the whole book.
    # Uses a REAL DoclingDocument so the Docling traversal itself is exercised.
    from docling_core.types.doc.document import DoclingDocument
    from docling_core.types.doc.labels import DocItemLabel

    doc = DoclingDocument(name="grid")
    before = doc.add_text(label=DocItemLabel.TEXT, text="before")
    picture = doc.add_picture()
    caption = doc.add_text(label=DocItemLabel.CAPTION, text="Herb A", parent=picture)
    after = doc.add_text(label=DocItemLabel.TEXT, text="after")
    assert picture.captions == []  # unlinked: the case default traversal drops

    flow = docling_parser.DoclingParser._flow_ord_by_self_ref(doc)

    assert caption.self_ref in flow
    assert flow[before.self_ref] < flow[picture.self_ref] < flow[caption.self_ref] < flow[after.self_ref]


def test_layout_flow_traverses_pictures_with_parser_identical_ordinals(monkeypatch):
    # docling_layout_flow (reconstruction dry-run) must see the same items, with the same
    # ordinals, as the parser's flow-ord map — including a caption parented under a picture.
    from docling_core.types.doc.document import DoclingDocument
    from docling_core.types.doc.labels import DocItemLabel

    doc = DoclingDocument(name="grid")
    doc.add_text(label=DocItemLabel.TEXT, text="before")
    picture = doc.add_picture()
    caption = doc.add_text(label=DocItemLabel.CAPTION, text="Herb A", parent=picture)
    doc.add_text(label=DocItemLabel.TEXT, text="after")
    monkeypatch.setattr(
        docling_parser, "DocumentConverter",
        lambda **_kwargs: SimpleNamespace(convert=lambda _source: SimpleNamespace(document=doc)),
    )

    flow = docling_parser.docling_layout_flow(b"%PDF-stub")

    by_ref = {e["self_ref"]: e for e in flow}
    assert caption.self_ref in by_ref and by_ref[caption.self_ref]["parent"] == picture.self_ref
    assert {e["self_ref"]: e["flow_ord"] for e in flow} == docling_parser.DoclingParser._flow_ord_by_self_ref(doc)


def _prov(page_no, left, top, right, bottom):
    return [SimpleNamespace(page_no=page_no, bbox=SimpleNamespace(l=float(left), t=float(top), r=float(right), b=float(bottom)))]


def test_table_caption_and_adjacent_header_join_the_table_region():
    """A table header belongs to the same Docling region as the table body.

    Magnoliae Flos sitting one line above a 2-cell indication row must not
    become its own structural vision crop.
    """
    body_parent = SimpleNamespace(cref="#/body")
    header = SimpleNamespace(
        label="section_header",
        text="Magnoliae Flos (xin yi hua)",
        parent=body_parent,
        prov=_prov(1, 10, 80, 200, 70),
    )
    caption = SimpleNamespace(
        label="caption",
        text="Single herbs",
        parent=SimpleNamespace(cref="#/tables/0"),
        prov=_prov(1, 10, 88, 200, 82),
    )
    table = SimpleNamespace(
        captions=[caption],
        prov=_prov(1, 10, 68, 200, 40),
        export_to_html=lambda doc=None: "<table><tr><td>Disperses wind</td><td>sinusitis</td></tr></table>",
        caption_text=lambda doc=None: "Single herbs",
    )
    prose = SimpleNamespace(
        label="text",
        text="A later paragraph on the same page.",
        parent=body_parent,
        prov=_prov(1, 10, 20, 200, 10),
    )
    doc = SimpleNamespace(texts=[header, caption, prose], tables=[table], pictures=[])

    extras, skip = docling_parser._absorbed_table_headers(doc)
    assert any("Magnoliae Flos" in companion.text for companion in extras[0])
    assert docling_parser._text_item_key(header) in skip
    assert docling_parser._text_item_key(caption) in skip
    assert docling_parser._text_item_key(prose) not in skip

    parser = docling_parser.DoclingParser()
    parser.page_from = 0
    parser.page_to = 10_000
    parser.page_images = [__import__("PIL").Image.new("RGB", (220, 100), (255, 255, 255))]
    sections = parser._transfer_to_sections(doc, "raw", skip_keys=skip)
    tables = parser._transfer_to_tables(doc, extra_headers=extras)
    section_texts = [sec[0] for sec in sections]
    assert "Magnoliae Flos (xin yi hua)" not in section_texts
    assert "A later paragraph on the same page." in section_texts
    assert tables
    html = tables[0][0][1]
    assert "Magnoliae Flos" not in html
    assert "Disperses wind" in html
    metadata = tables[0][2]
    assert metadata["artifact_label"] == "Single herbs\nMagnoliae Flos (xin yi hua)"
    assert metadata["display_image"].size[1] > tables[0][0][0].size[1]
    # Canonical positions remain the table-only evaluation identity.
    poss = tables[0][1]
    assert poss
    _page, left, right, top, bott = poss[0]
    assert left <= 10 and right >= 200
    # cropout flips PDF y against page height 100: header t=80 → y=20, table b=40 → y=60
    assert top >= 30 and bott >= 55
    assert min(p[3] for p in metadata["display_positions"]) <= 20


def test_picture_captions_are_not_absorbed_into_a_nearby_table():
    picture_caption = SimpleNamespace(
        label="caption",
        text="Fig. 10 Composition of the formula",
        parent=SimpleNamespace(cref="#/pictures/0"),
        prov=_prov(1, 10, 90, 200, 82),
    )
    table = SimpleNamespace(
        captions=[],
        prov=_prov(1, 10, 68, 200, 40),
        export_to_html=lambda doc=None: "<table></table>",
        caption_text=lambda doc=None: "",
    )
    doc = SimpleNamespace(texts=[picture_caption], tables=[table], pictures=[])
    extras, skip = docling_parser._absorbed_table_headers(doc)
    assert docling_parser._text_item_key(picture_caption) not in skip
    assert extras[0] == []


def test_section_headers_belong_to_the_following_table_not_the_preceding_table():
    body_parent = SimpleNamespace(cref="#/body")
    magnolia = SimpleNamespace(
        label="section_header",
        text="Magnoliae Flos (xin yi hua)",
        parent=body_parent,
        prov=_prov(1, 57, 150, 208, 137),
    )
    tamarix = SimpleNamespace(
        label="section_header",
        text="Tamaricis Cacumen (xi he liu)",
        parent=body_parent,
        prov=_prov(1, 57, 111, 220, 99),
    )
    preceding = SimpleNamespace(captions=[], prov=_prov(1, 41, 190, 549, 154), caption_text=lambda doc=None: "")
    sinusitis = SimpleNamespace(captions=[], prov=_prov(1, 41, 135, 549, 116), caption_text=lambda doc=None: "")
    rash = SimpleNamespace(captions=[], prov=_prov(1, 41, 97, 549, 78), caption_text=lambda doc=None: "")
    doc = SimpleNamespace(texts=[magnolia, tamarix], tables=[preceding, sinusitis, rash], pictures=[])

    extras, _ = docling_parser._absorbed_table_headers(doc)

    assert [c.text for c in extras[0]] == []
    assert [c.text for c in extras[1]] == ["Magnoliae Flos (xin yi hua)"]
    assert [c.text for c in extras[2]] == ["Tamaricis Cacumen (xi he liu)"]


def test_explicit_section_prefix_includes_full_explanatory_paragraph():
    body_parent = SimpleNamespace(cref="#/body")
    header = SimpleNamespace(label="section_header", text="Formula A", parent=body_parent, prov=_prov(1, 10, 90, 200, 82))
    prose = SimpleNamespace(label="text", text="Explanation before the table", parent=body_parent, prov=_prov(1, 10, 80, 200, 72))
    table = SimpleNamespace(parent=body_parent, captions=[], prov=_prov(1, 10, 68, 200, 40), caption_text=lambda doc=None: "")
    doc = SimpleNamespace(
        texts=[header, prose],
        tables=[table],
        pictures=[],
        iterate_items=lambda **_: iter(((header, 1), (prose, 1), (table, 1))),
    )

    extras, skip = docling_parser._absorbed_table_headers(doc)

    assert [companion.text for companion in extras[0]] == [header.text, prose.text]
    assert {companion.relation for companion in extras[0]} == {"section_prefix"}
    assert docling_parser._text_item_key(header) not in skip


def test_linked_caption_does_not_break_header_table_adjacency():
    body_parent = SimpleNamespace(cref="#/body")
    header = SimpleNamespace(label="section_header", text="Formula A", parent=body_parent, prov=_prov(1, 10, 90, 200, 82))
    caption = SimpleNamespace(label="caption", text="Ingredients", parent=SimpleNamespace(cref="#/tables/0"), prov=_prov(1, 10, 80, 200, 72))
    table = SimpleNamespace(captions=[caption], prov=_prov(1, 10, 68, 200, 40), caption_text=lambda doc=None: "Ingredients")
    doc = SimpleNamespace(
        texts=[header, caption],
        tables=[table],
        pictures=[],
        iterate_items=lambda **_: iter(((header, 1), (caption, 2), (table, 1))),
    )

    extras, _ = docling_parser._absorbed_table_headers(doc)

    assert [companion.text for companion in extras[0]] == ["Ingredients", "Formula A"]


def test_reading_order_owns_left_aligned_header_for_narrow_table():
    body_parent = SimpleNamespace(cref="#/body")
    header = SimpleNamespace(label="section_header", text="Related Formula:", parent=body_parent, prov=_prov(1, 10, 90, 80, 82))
    table = SimpleNamespace(captions=[], prov=_prov(1, 79, 78, 240, 40), caption_text=lambda doc=None: "")
    doc = SimpleNamespace(
        texts=[header],
        tables=[table],
        pictures=[],
        iterate_items=lambda **_: iter(((header, 1), (table, 1))),
    )

    extras, skip = docling_parser._absorbed_table_headers(doc)

    assert [companion.text for companion in extras[0]] == ["Related Formula:"]
    assert docling_parser._text_item_key(header) in skip


def test_whole_introducing_paragraph_owns_multiple_tables_without_merging_them():
    owner = SimpleNamespace(label="list_item", text="A full explanatory paragraph\nwith two alternatives:",
                            prov=_prov(1, 10, 95, 200, 75))
    first = SimpleNamespace(prov=_prov(1, 20, 70, 180, 50), captions=[])
    second = SimpleNamespace(prov=_prov(1, 20, 45, 180, 30), captions=[])
    doc = SimpleNamespace(texts=[owner], tables=[first, second], pictures=[],
                          iterate_items=lambda **_: iter(((owner, 1), (first, 1), (second, 1))))
    extras, skip = docling_parser._absorbed_table_headers(doc)
    assert [[c.text for c in row] for row in extras] == [[owner.text], [owner.text]]
    assert all(row[0].relation == "introducing_paragraph" for row in extras)
    assert docling_parser._text_item_key(owner) not in skip


def test_plain_nearby_paragraph_is_not_guessed_as_table_owner():
    owner = SimpleNamespace(label="text", text="Unrelated paragraph.", prov=_prov(1, 10, 95, 200, 75))
    table = SimpleNamespace(prov=_prov(1, 20, 70, 180, 50), captions=[])
    doc = SimpleNamespace(texts=[owner], tables=[table], pictures=[],
                          iterate_items=lambda **_: iter(((owner, 1), (table, 1))))
    assert docling_parser._absorbed_table_headers(doc)[0] == [[]]


def test_introduction_cannot_cross_peer_boundary_or_page():
    owner = SimpleNamespace(label="text", text="The following alternatives：", prov=_prov(1, 10, 95, 200, 75))
    peer = SimpleNamespace(label="text", text="Another paragraph.", prov=_prov(1, 10, 74, 200, 71))
    table = SimpleNamespace(prov=_prov(1, 20, 70, 180, 50), captions=[])
    doc = SimpleNamespace(texts=[owner, peer], tables=[table], pictures=[],
                          iterate_items=lambda **_: iter(((owner, 1), (peer, 1), (table, 1))))
    assert docling_parser._absorbed_table_headers(doc)[0] == [[]]


def test_introduced_subsection_retains_split_rows_until_explicit_peer_boundary():
    parent = SimpleNamespace(cref="#/body")
    owner = SimpleNamespace(self_ref="intro", parent=parent, label="list_item", text="The recommended variation:\nA complete title:",
                            prov=_prov(1, 10, 95, 200, 75))
    table = SimpleNamespace(self_ref="table", label="table", parent=parent, prov=_prov(1, 20, 70, 180, 50), captions=[])
    fragment = SimpleNamespace(parent=parent, label="text", text="A table fragment",
                               prov=_prov(1, 20, 48, 150, 43))
    peer = SimpleNamespace(parent=parent, label="section_header", text="Next subsection",
                           prov=_prov(1, 10, 40, 200, 35))
    flow = [owner, table, fragment, peer]
    doc = SimpleNamespace(texts=[owner, fragment, peer], tables=[table], pictures=[],
                          iterate_items=lambda **_: iter((item, 1) for item in flow))
    extras, _skip = docling_parser._absorbed_table_headers(doc)
    assert [c.text for c in extras[0] if c.text] == [owner.text, fragment.text]
    assert extras[0][1].relation == "introduced_subsection_context"
    assert extras[0][2].boundary["rule"] == "exclusive_peer_heading_boundary"
    table.export_to_html = lambda doc=None: "<table><tr><td>canonical</td></tr></table>"
    parser = docling_parser.DoclingParser()
    parser.page_from, parser.page_to = 0, 1
    parser.page_images = [__import__("PIL").Image.new("RGB", (220, 100), (255, 255, 255))]
    canonical = parser._transfer_to_tables(doc)[0]
    expanded = parser._transfer_to_tables(doc, extra_headers=extras)[0]
    assert canonical[0][1] == expanded[0][1]
    assert canonical[0][0].tobytes() == expanded[0][0].tobytes()
    assert canonical[1] == expanded[1]
    assert expanded[2]["display_positions"][1] == expanded[1][0]
    assert expanded[2]["display_positions"][0][3] < expanded[2]["display_positions"][1][3]
    assert expanded[2]["display_positions"][2][3] > expanded[2]["display_positions"][1][3]
    assert expanded[2]["display_image"].height == 55
    # Without a peer boundary, a trailing paragraph is not guessed to belong.
    flow.pop()
    extras, _skip = docling_parser._absorbed_table_headers(doc)
    assert [c.text for c in extras[0]] == [owner.text]
    table.prov = _prov(2, 20, 70, 180, 50)
    doc.iterate_items = lambda **_: iter(((owner, 1), (table, 1)))
    assert docling_parser._absorbed_table_headers(doc)[0] == [[]]


def test_display_pixel_envelope_preserves_fractional_edge_pixels_without_changing_canonical_crop():
    parser = docling_parser.DoclingParser()
    parser.page_from = 0
    parser.page_images = [__import__("PIL").Image.new("RGB", (10, 10), (255, 255, 255))]
    bbox = (0.2, 9.8, 5.2, 4.8)
    canonical, positions = parser.cropout_docling_table(1, bbox)
    display, display_positions = parser.cropout_docling_table(1, bbox, pixel_envelope=True)
    assert canonical.size == (5, 5)
    assert display.size == (6, 6)
    assert positions == display_positions


def test_list_continuation_uses_transparent_list_parent_and_requires_local_peer_boundary():
    parent = SimpleNamespace(cref="#/body")
    group = SimpleNamespace(label="list", parent=parent)
    list_parent = SimpleNamespace(cref="#/groups/0", resolve=lambda doc: group)
    owner = SimpleNamespace(parent=list_parent, label="list_item", text="An introduction:", prov=_prov(1, 10, 95, 200, 75))
    table = SimpleNamespace(parent=parent, captions=[], prov=_prov(1, 20, 70, 180, 50))
    fragment = SimpleNamespace(parent=list_parent, label="list_item", text="A continuation", prov=_prov(1, 20, 48, 150, 43))
    peer = SimpleNamespace(parent=parent, label="section_header", text="Peer", prov=_prov(1, 10, 40, 200, 35))
    doc = SimpleNamespace(texts=[owner, fragment, peer], tables=[table], pictures=[],
                          iterate_items=lambda **_: iter((item, 1) for item in (owner, table, fragment, peer)))
    extras, _ = docling_parser._absorbed_table_headers(doc)
    assert [c.text for c in extras[0] if c.text] == [owner.text, fragment.text]
    peer.prov = _prov(1, 300, 40, 400, 35)
    extras, _ = docling_parser._absorbed_table_headers(doc)
    assert [c.text for c in extras[0] if c.text] == [owner.text]
    peer.prov = _prov(1, 10, 40, 200, 35)
    fragment.text = "A new introduction:"
    extras, _ = docling_parser._absorbed_table_headers(doc)
    assert [c.text for c in extras[0] if c.text] == [owner.text]


def test_list_paragraph_section_prefix_keeps_full_text_without_merging_artifact_parents():
    parent = SimpleNamespace(cref="#/body")
    group = SimpleNamespace(label="list", parent=parent)
    child_parent = SimpleNamespace(cref="#/groups/0", resolve=lambda doc: group)
    heading = SimpleNamespace(parent=parent, label="section_header", text="Owner", prov=_prov(1, 10, 95, 200, 90))
    paragraph = SimpleNamespace(parent=child_parent, label="list_item", text="An explanatory paragraph.", prov=_prov(1, 10, 88, 200, 75))
    table = SimpleNamespace(parent=parent, captions=[], prov=_prov(1, 20, 70, 180, 50))
    doc = SimpleNamespace(texts=[heading, paragraph], tables=[table], pictures=[],
                          iterate_items=lambda **_: iter((item, 1) for item in (heading, paragraph, table)))
    extras, _ = docling_parser._absorbed_table_headers(doc)
    assert [c.text for c in extras[0]] == [heading.text, paragraph.text]
    group.label = "picture"
    assert docling_parser._absorbed_table_headers(doc)[0] == [[]]


def test_fig14_fig15_linked_caption_regions_keep_the_whole_table():
    """Regression shapes from Chang p54 and Duke p87; no document branches."""
    for page, table_box, caption_box in (
        (54, (55.55, 315.90, 482.20, 206.92), (135.08, 327.03, 403.50, 319.29)),
        (87, (48.53, 436.53, 381.68, 107.67), (62.75, 473.17, 370.63, 451.05)),
    ):
        caption = SimpleNamespace(label="caption", text="Table caption", parent=SimpleNamespace(cref="#/tables/0"),
                                  prov=_prov(page, *caption_box))
        table = SimpleNamespace(captions=[caption], prov=_prov(page, *table_box),
                                caption_text=lambda doc=None: "Table caption",
                                export_to_html=lambda doc=None: "<table><tr><td>Complete artifact</td></tr></table>")
        document = SimpleNamespace(texts=[caption], tables=[table], pictures=[])
        parser = docling_parser.DoclingParser()
        parser.page_from, parser.page_to = page - 1, page
        parser.page_images = [__import__("PIL").Image.new("RGB", (600, 800), "white")]
        extras, skip = docling_parser._absorbed_table_headers(document)
        assert parser._transfer_to_sections(document, "raw", skip_keys=skip) == []
        canonical = parser._transfer_to_tables(document)[0]
        result = parser._transfer_to_tables(document, extra_headers=extras)[0]
        assert result[0][0].tobytes() == canonical[0][0].tobytes()
        assert result[0][1] == canonical[0][1] and result[1] == canonical[1]
        assert result[2]["display_image"].height > result[0][0].height
        assert result[2]["display_positions"][-1] == canonical[1][0]


def test_structural_context_across_columns_uses_disjoint_pixels_and_canonical_identity():
    parent = SimpleNamespace(cref="#/body")
    heading = SimpleNamespace(self_ref="h", parent=parent, label="section_header", text="Actual subsection",
                              prov=_prov(1, 10, 90, 40, 80))
    intro = SimpleNamespace(self_ref="i", parent=parent, label="text", text="Whole explanatory paragraph:",
                            prov=_prov(1, 10, 75, 40, 60))
    table = SimpleNamespace(self_ref="t", parent=parent, label="table", captions=[],
                            prov=_prov(1, 150, 90, 190, 60),
                            export_to_html=lambda doc=None: "<table><tr><td>Canonical</td></tr></table>")
    document = SimpleNamespace(texts=[heading, intro], tables=[table], pictures=[], groups=[],
                               iterate_items=lambda **_: iter((item, 1) for item in (heading, intro, table)))
    parser = docling_parser.DoclingParser()
    parser.page_from, parser.page_to = 0, 1
    image = __import__("PIL").Image.new("RGB", (220, 100), "white")
    # The gutter contains unrelated red pixels: a bounding-union crop leaks it.
    image.paste("red", (60, 0, 140, 100))
    parser.page_images = [image]
    canonical = parser._transfer_to_tables(document)[0]
    extras, skip = docling_parser._absorbed_table_headers(document)
    result = parser._transfer_to_tables(document, extra_headers=extras)[0]
    assert result[2]["artifact_label"] == "Actual subsection\nWhole explanatory paragraph:"
    assert (255, 0, 0) not in set(result[2]["display_image"].getdata())
    assert len(result[2]["display_positions"]) == 3
    assert result[0][0].tobytes() == canonical[0][0].tobytes()
    assert result[0][1] == canonical[0][1] and result[1] == canonical[1]
    assert not skip

    # A lone introduction needs the same disjoint path; no heading/count gate.
    document.texts = [intro]
    document.iterate_items = lambda **_: iter((item, 1) for item in (intro, table))
    extras, _ = docling_parser._absorbed_table_headers(document)
    single = parser._transfer_to_tables(document, extra_headers=extras)[0]
    assert single[2]["artifact_label"] == intro.text
    assert len(single[2]["display_positions"]) == 2
    assert (255, 0, 0) not in set(single[2]["display_image"].getdata())

    # An intro-column fragment/peer cannot prove a continuous span around a
    # different-column table, even though it is below that table on the page.
    fragment = SimpleNamespace(self_ref="f", parent=parent, label="text", text="Other column fragment",
                               prov=_prov(1, 10, 55, 40, 50))
    peer = SimpleNamespace(self_ref="p", parent=parent, label="section_header", text="Peer",
                           prov=_prov(1, 10, 45, 40, 40))
    document.texts = [intro, fragment, peer]
    document.iterate_items = lambda **_: iter((item, 1) for item in (intro, table, fragment, peer))
    extras, _ = docling_parser._absorbed_table_headers(document)
    assert not any(c.relation == "introduced_subsection_extent" for c in extras[0])
    result = parser._transfer_to_tables(document, extra_headers=extras)[0]
    assert (255, 0, 0) not in set(result[2]["display_image"].getdata())


def test_failed_context_panel_cannot_silently_become_a_partial_display(monkeypatch):
    import pytest

    table = SimpleNamespace(self_ref="table", prov=_prov(1, 20, 70, 180, 50),
                            export_to_html=lambda doc=None: "<table></table>")
    doc = SimpleNamespace(tables=[table], pictures=[])
    parser = docling_parser.DoclingParser()
    parser.page_from, parser.page_to = 0, 1
    parser.page_images = [__import__("PIL").Image.new("RGB", (220, 100), "white")]
    original = parser.cropout_docling_table

    def fail_display(*args, **kwargs):
        return (None, "") if kwargs.get("pixel_envelope") else original(*args, **kwargs)

    monkeypatch.setattr(parser, "cropout_docling_table", fail_display)
    context = docling_parser._ArtifactCompanion("Source context", docling_parser._BBox(1, 10.0, 90.0, 190.0, 80.0),
                                                "introduced_structural_context")
    with pytest.raises(ValueError, match="refusing an incomplete display companion"):
        parser._transfer_to_tables(doc, extra_headers=[[context]])


def test_document_index_table_keeps_its_navigation_label_and_ordinary_table_does_not():
    """Invariant 160: Docling labels TOC / back-of-book index regions `document_index` (a TableItem).
    The parser keeps that structure on the table metadata; an ordinary table carries none."""
    def _table(label, text, ref):
        return SimpleNamespace(
            label=SimpleNamespace(value=label), self_ref=ref, captions=[],
            prov=_prov(1, 10, 68, 200, 40),
            export_to_html=lambda doc=None, t=text: f"<table><tr><td>{t}</td></tr></table>",
            caption_text=lambda doc=None: "",
        )

    index = _table("document_index", "Decoctions, 11", "#/tables/0")
    data = _table("table", "Huang Lian 6 g", "#/tables/1")
    doc = SimpleNamespace(texts=[], tables=[index, data], pictures=[])
    parser = docling_parser.DoclingParser()
    parser.page_from, parser.page_to = 0, 10_000
    parser.page_images = [__import__("PIL").Image.new("RGB", (220, 100), (255, 255, 255))]

    tables = parser._transfer_to_tables(doc)
    by_ref = {t[2].get("docling_self_ref"): t[2] for t in tables}
    assert by_ref["#/tables/0"]["navigation_kind"] == "document_index"
    assert "navigation_kind" not in by_ref["#/tables/1"]


@pytest.mark.parametrize("status", ["partial_success", "failure"])
def test_a_conversion_that_is_not_complete_fails_the_parse(tmp_path, monkeypatch, status):
    """Invariant 183 (F-D6-1): Docling returns PARTIAL_SUCCESS without raising; the missing pages
    must not be indexed as a complete parse, and the error must not trigger the invalid-input fallback."""
    parser = _prepare_parser(monkeypatch)
    monkeypatch.setattr(docling_parser, "normalize_landscape_pages", lambda path, logger: None)
    error = SimpleNamespace(error_message="std::bad_alloc on page 6")

    class _FakeConverter:
        def convert(self, source, page_range=None):
            return _FakeConversionResult(status=status, errors=[error])

    monkeypatch.setattr(docling_parser, "DocumentConverter", _FakeConverter)
    src_path = tmp_path / "book.pdf"
    src_path.write_bytes(b"%PDF-1.4\ncontent")

    with pytest.raises(RuntimeError, match=f"conversion {status} for pages 6-12: std::bad_alloc on page 6") as raised:
        parser.parse_pdf(filepath=src_path, from_page=5, to_page=12)
    message = str(raised.value).lower()
    assert not any(p in message for p in ("input document", "is not valid", "could not load document"))


def test_a_remote_partial_conversion_fails_the_parse():
    with pytest.raises(RuntimeError, match="conversion partial_success"):
        docling_parser._raise_unless_complete("partial_success", [{"error_message": "x"}], None, None)
    docling_parser._raise_unless_complete("success", [], 0, 1)
    docling_parser._raise_unless_complete(SimpleNamespace(value="SUCCESS"), [], 0, 1)
    with pytest.raises(RuntimeError) as raised:
        docling_parser._raise_unless_complete("partial_success", [{"error_message": "page 3 timed out"}], None, None)
    assert "page 3 timed out" in str(raised.value) and "{" not in str(raised.value)
