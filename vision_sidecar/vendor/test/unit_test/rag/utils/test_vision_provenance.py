from io import BytesIO

import pytest

from rag.utils.vision_provenance import inspect_pdf_regions, page_provenance, region_provenance


def _pdf(mode=0, image=False, rotation=0):
    """Real PDF operators, not mocked parser provenance."""
    from pypdf import PdfWriter
    from pypdf.generic import DictionaryObject, NameObject, NumberObject, DecodedStreamObject

    writer = PdfWriter()
    page = writer.add_blank_page(200, 200)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
    stream = DecodedStreamObject()
    content = f"BT /F1 12 Tf {mode} Tr 10 150 Td (native or OCR) Tj ET\n".encode()
    if image:
        # Separate embedded raster: lower half of the same native-text page.
        content += b"q 80 0 0 60 10 10 cm BI /W 1 /H 1 /CS /RGB /BPC 8 ID \x00\x00\x00 EI Q"
    stream.set_data(content)
    page[NameObject("/Contents")] = writer._add_object(stream)
    if rotation:
        page[NameObject("/Rotate")] = NumberObject(rotation)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


@pytest.mark.parametrize("mode, expected", [(0, "native"), (3, "ocr"), (7, "ocr")])
def test_pdf_render_mode_owns_provenance(mode, expected):
    pages = inspect_pdf_regions(_pdf(mode), {1})
    assert region_provenance(pages, [(1, 0, 150, 30, 60)])["kind"] == expected


def test_embedded_image_does_not_reclassify_separate_native_paragraph():
    pages = inspect_pdf_regions(_pdf(image=True), {1})
    assert region_provenance(pages, [(1, 0, 150, 30, 60)])["kind"] == "native"
    raster = region_provenance(pages, [(1, 10, 90, 130, 190)])
    assert raster["kind"] == "ocr"  # source raster, not parser preview
    assert raster["source_images"] == 1
    assert page_provenance(pages, 1)["kind"] == "unknown"


def test_visible_text_over_raster_is_not_declared_native():
    page = {"status": "measured", "glyphs": [((10, 10, 20, 20), 0)], "images": [(0, 0, 100, 100)]}
    assert region_provenance({1: page}, [(1, 0, 100, 0, 100)])["kind"] == "unknown"


def test_mixed_visible_and_invisible_text_is_preserved():
    page = {"status": "measured", "glyphs": [((10, 10, 20, 20), 0), ((30, 10, 40, 20), 3)], "images": []}
    assert region_provenance({1: page}, [(1, 0, 100, 0, 100)])["kind"] == "mixed"


def test_unmeasured_page_and_rotated_frame_are_explicit_unknown():
    assert region_provenance({}, [(1, 0, 100, 0, 100)])["kind"] == "unknown"
    pages = inspect_pdf_regions(_pdf(rotation=90), {1})
    assert pages[1]["reason"] == "noncanonical_coordinate_frame"
    assert page_provenance(pages, 1)["kind"] == "unknown"


def test_no_glyphs_and_no_source_raster_cannot_prove_native():
    assert region_provenance({1: {"status": "measured", "glyphs": [], "images": []}}, [(1, 0, 100, 0, 100)])["kind"] == "unknown"


def test_transformed_form_xobject_keeps_glyph_modes_and_coordinates():
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject, ArrayObject, NumberObject

    reader = PdfReader(BytesIO(_pdf(mode=3)))
    original = reader.pages[0]
    writer = PdfWriter()
    page = writer.add_blank_page(200, 200)
    form = DecodedStreamObject()
    form.set_data(original.get_contents().get_data())
    form[NameObject("/Subtype")] = NameObject("/Form")
    form[NameObject("/BBox")] = ArrayObject([NumberObject(v) for v in [0, 0, 200, 200]])
    form[NameObject("/Resources")] = original["/Resources"].clone(writer)
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/XObject"): DictionaryObject({NameObject("/F"): writer._add_object(form)})})
    stream = DecodedStreamObject()
    stream.set_data(b"q 0.5 0 0 0.5 100 0 cm /F Do Q")
    page[NameObject("/Contents")] = writer._add_object(stream)
    output = BytesIO()
    writer.write(output)
    pages = inspect_pdf_regions(output.getvalue(), {1})
    assert region_provenance(pages, [(1, 100, 180, 115, 130)])["kind"] == "ocr"
    assert region_provenance(pages, [(1, 0, 80, 30, 60)])["kind"] == "unknown"
