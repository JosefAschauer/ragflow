"""Source-PDF region provenance, independent of parser preview images.

Unknown is deliberately retained by indexing. Only positive native evidence
may exclude prose; a selectable OCR layer is never proof of native text.
Coordinates are top-left PDF points, as in parser ``position_int``.
"""

from __future__ import annotations

from io import BytesIO


def inspect_pdf_regions(binary: bytes, page_numbers: set[int]) -> dict[int, dict]:
    """Inspect every requested page, including text inside Form XObjects.

    PDFMiner applies the complete graphics/text transform before creating
    LTChar/LTImage boxes. Nonstandard crop/rotation frames are explicitly
    unresolved rather than compared against a different parser coordinate frame.
    No document sampling, font-count threshold or image-area heuristic is used.
    """
    from pdfminer.converter import PDFPageAggregator
    from pdfminer.layout import LTChar, LTImage
    from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
    from pdfminer.pdfpage import PDFPage

    class ProvenanceDevice(PDFPageAggregator):
        def render_string(self, textstate, seq, ncs, graphicstate):
            self.text_render_mode = textstate.render
            return super().render_string(textstate, seq, ncs, graphicstate)

        def render_char(self, *args, **kwargs):
            advance = super().render_char(*args, **kwargs)
            self.cur_item._objs[-1].source_render_mode = self.text_render_mode
            return advance

    manager = PDFResourceManager()
    device = ProvenanceDevice(manager)
    interpreter = PDFPageInterpreter(manager, device)
    result = {}
    try:
        for page_num, page in enumerate(PDFPage.get_pages(BytesIO(binary)), 1):
            if page_num not in page_numbers:
                continue
            if page.rotate or tuple(page.cropbox) != tuple(page.mediabox) or tuple(page.mediabox[:2]) != (0, 0):
                result[page_num] = {"status": "unknown", "reason": "noncanonical_coordinate_frame"}
                continue
            try:
                interpreter.process_page(page)
                layout = device.get_result()
                height = layout.height
                glyphs, images = [], []

                def visit(item):
                    if isinstance(item, (LTChar, LTImage)):
                        x0, y0, x1, y1 = item.bbox
                        box = (x0, height - y1, x1, height - y0)
                        if isinstance(item, LTImage):
                            images.append(box)
                        elif item.get_text().strip():
                            glyphs.append((box, item.source_render_mode))
                    elif hasattr(item, "__iter__"):
                        for child in item:
                            visit(child)

                visit(layout)
                result[page_num] = {"status": "measured", "glyphs": glyphs, "images": images}
            except Exception as exc:
                result[page_num] = {"status": "unknown", "reason": type(exc).__name__}
    finally:
        device.close()
    return result


def region_provenance(pages: dict[int, dict], positions: list) -> dict:
    """Return measured region classification and auditable observation counts."""
    visible = invisible = images = 0
    unresolved = not positions
    for pos in positions:
        if not isinstance(pos, (list, tuple)) or len(pos) < 5:
            unresolved = True
            continue
        page_num, left, right, top, bottom = pos[:5]
        page = pages.get(int(page_num), {})
        if page.get("status") != "measured" or right <= left or bottom <= top:
            unresolved = True
            continue

        def overlaps(box):
            x0, y0, x1, y1 = box
            return min(right, x1) > max(left, x0) and min(bottom, y1) > max(top, y0)

        for box, mode in page["glyphs"]:
            if overlaps(box):
                if mode in {3, 7}:  # invisible and clipping-only
                    invisible += 1
                else:
                    visible += 1
        images += sum(overlaps(box) for box in page["images"])
    if unresolved:
        kind = "unknown"
    elif visible and invisible:
        kind = "mixed"
    elif invisible or (images and not visible):
        kind = "ocr"
    elif visible and not images:
        kind = "native"
    else:
        # Visible glyphs over a raster may be OCR or genuine publisher text.
        kind = "unknown"
    return {"kind": kind, "visible_glyphs": visible, "invisible_glyphs": invisible,
            "source_images": images, "unresolved": unresolved, "version": 1}


def page_provenance(pages: dict[int, dict], page_num: int) -> dict:
    return region_provenance(pages, [(page_num, float("-inf"), float("inf"), float("-inf"), float("inf"))])
