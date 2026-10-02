"""Pins for text-provenance detection, driven through real PDFs.

A usable text layer is not trustworthy text: a scanned book whose PUBLISHER ran
OCR carries an invisible text layer over a page image, and reads fine to every
text-quality heuristic. The separating signal is structural — PDF text render
mode 3 — and it has to be read from tokenized OPERATORS, because the same
characters occur inside string literals and the operand may be a real number.

Every case below is built as an actual PDF and pushed through ``classify_pdf``;
an earlier version of these tests re-implemented the rules in the test file and
kept passing while the production rules were disabled.
"""

import tempfile
from pathlib import Path

import pytest

from deepdoc.parser.text_provenance import classify_pdf, invisible_text_ratio


def _pdf(content: bytes, *, form: bytes | None = None, image: bool = False, pages: int = 4) -> Path:
    """Write a small PDF whose page stream is *content*.

    ``form`` puts a Form XObject on the page and draws it — how scanner output
    actually wraps its text. ``image`` adds a full-bleed image so coverage-based
    rules can be exercised too.
    """
    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject

    writer = PdfWriter()
    for _ in range(pages):
        page = writer.add_blank_page(width=612, height=792)
        stream = DecodedStreamObject()
        stream.set_data(content)
        page[NameObject("/Contents")] = writer._add_object(stream)
        resources = DictionaryObject()
        if form is not None:
            form_stream = DecodedStreamObject()
            form_stream.set_data(form)
            form_stream[NameObject("/Subtype")] = NameObject("/Form")
            form_stream[NameObject("/BBox")] = ArrayObject([NumberObject(0), NumberObject(0), FloatObject(612), FloatObject(792)])
            resources[NameObject("/XObject")] = DictionaryObject({NameObject("/Fm0"): writer._add_object(form_stream)})
        if image:
            img = DecodedStreamObject()
            img.set_data(b"\x00" * 16)
            img[NameObject("/Subtype")] = NameObject("/Image")
            img[NameObject("/Width")] = NumberObject(8)
            img[NameObject("/Height")] = NumberObject(8)
            existing = resources.get(NameObject("/XObject")) or DictionaryObject()
            existing[NameObject("/Im0")] = writer._add_object(img)
            resources[NameObject("/XObject")] = existing
        page[NameObject("/Resources")] = resources
    handle = tempfile.NamedTemporaryFile(suffix=".pdf", delete=False)
    writer.write(handle)
    handle.close()
    return Path(handle.name)


VISIBLE = b"BT /F1 12 Tf 72 720 Td 0 Tr (typeset words here) Tj ET"
INVISIBLE = b"BT /F1 12 Tf 72 720 Td 3 Tr (scanned words here) Tj ET"


def test_invisible_text_layer_is_detected_as_ocr():
    path = _pdf(INVISIBLE)
    try:
        result = classify_pdf(path)
    finally:
        path.unlink(missing_ok=True)
    assert result["provenance"] == "ocr"
    assert result["invisible_text_ratio"] == 1.0


def test_invisible_text_inside_a_form_xobject_is_still_detected():
    """Scanner output wraps the page in a Form XObject, so the page stream is
    just `/Fm0 Do`. Reading only the page's own stream misses every real scan
    — the exact false negative this detector exists to prevent."""
    path = _pdf(b"q /Fm0 Do Q", form=INVISIBLE)
    try:
        result = classify_pdf(path)
    finally:
        path.unlink(missing_ok=True)
    assert result["provenance"] == "ocr"


def test_the_characters_n_Tr_inside_a_string_are_not_a_render_mode():
    """Native PDFs mostly set no render mode at all, so a single stray token
    read out of a string literal becomes 100% of the sample and flips the
    verdict. Only real operators count."""
    path = _pdf(b"BT /F1 12 Tf 72 720 Td (see figure 3 Tr for details) Tj ET")
    try:
        result = classify_pdf(path)
    finally:
        path.unlink(missing_ok=True)
    assert result["provenance"] == "native"
    assert result["invisible_text_ratio"] == 0.0


def test_a_real_number_operand_still_sets_the_mode():
    """`3.0 Tr` is the same instruction as `3 Tr`, and pypdf re-serializes
    integers as floats, so a byte-level match misses it."""
    path = _pdf(b"BT /F1 12 Tf 72 720 Td 3.0 Tr (scanned) Tj ET")
    try:
        result = classify_pdf(path)
    finally:
        path.unlink(missing_ok=True)
    assert result["provenance"] == "ocr"


def test_visible_text_is_native_even_with_an_image_on_the_page():
    path = _pdf(VISIBLE, image=True)
    try:
        result = classify_pdf(path)
    finally:
        path.unlink(missing_ok=True)
    assert result["provenance"] == "native"
    assert result["invisible_text_ratio"] == 0.0


def test_unreadable_render_modes_are_reported_unknown_not_native():
    """Evidence that could not be read is not evidence of visible text. A scan
    whose stream fails to parse must never be indistinguishable from a genuine
    native document."""
    broken = Path(tempfile.NamedTemporaryFile(suffix=".pdf", delete=False).name)
    source = _pdf(INVISIBLE)
    try:
        data = source.read_bytes()
        broken.write_bytes(data.replace(b"startxref", b"startxrXf"))
        try:
            result = classify_pdf(broken)
        except Exception:
            pytest.skip("reader rejects the file outright; the backfill counts that as an error")
        assert result["provenance"] in {"ocr", "unknown"}
        if result["provenance"] == "unknown":
            assert result["invisible_text_ratio"] is None
    finally:
        source.unlink(missing_ok=True)
        broken.unlink(missing_ok=True)


def test_image_coverage_uses_the_largest_image_not_their_sum():
    """A figure-dense native page carries a dozen small images whose areas sum
    past any threshold; what marks a scan is ONE image covering the page."""
    from deepdoc.parser.text_provenance import _page_image_coverage

    class _Page:
        width, height = 612, 792
        images = [{"x0": 0, "x1": 180, "top": 0, "bottom": 190} for _ in range(12)]

    assert _page_image_coverage(_Page()) < 0.1

    class _Scan:
        width, height = 612, 792
        images = [{"x0": 0, "x1": 612, "top": 0, "bottom": 792}]

    assert _page_image_coverage(_Scan()) == 1.0


def test_render_mode_ratio_defaults_to_visible():
    assert invisible_text_ratio([]) == 0.0
    assert invisible_text_ratio([0, 3]) == 0.5
    assert invisible_text_ratio([3, 3]) == 1.0


def test_the_hf_runtime_passes_its_dtype_on_every_device():
    """Invariant #64, which had no pin: the runtime must set the model dtype
    unconditionally. Skipping it on CPU left the checkpoint's own bfloat16 in
    place, and jina-v4's modeling code ends in `result.numpy()` — numpy has no
    bfloat16, so every CPU request died with "Got unsupported ScalarType
    BFloat16". The default resolves to float32 on CPU, so the assignment is what
    makes the intended dtype take effect.

    Structural rather than executed: the server module imports torch and the
    model stack, which this suite does not load.
    """
    import ast
    import pathlib

    source = pathlib.Path("docker/jina_runtime/server.py").read_text()
    tree = ast.parse(source)
    dtype_writes = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and any(
            isinstance(t, ast.Subscript)
            and getattr(t.value, "id", "") == "MODEL_KWARGS"
            and getattr(getattr(t, "slice", None), "value", None) == "dtype"
            for t in node.targets
        )
    ]
    assert dtype_writes, "docker/jina_runtime/server.py no longer sets MODEL_KWARGS['dtype']"

    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    for write in dtype_writes:
        walker = parents.get(write)
        while walker is not None:
            assert not isinstance(walker, (ast.If, ast.Try)), (
                f"docker/jina_runtime/server.py:{write.lineno} sets the dtype conditionally — it must be passed on EVERY device"
            )
            walker = parents.get(walker)
