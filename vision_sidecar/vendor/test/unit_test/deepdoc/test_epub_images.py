"""Pinning tests (user directive 2026-07-05): EPUB parsing must not discard
embedded images — they align with their surrounding sections."""

import io
import zipfile

import pytest
from PIL import Image

from deepdoc.parser.epub_parser import RAGFlowEpubParser


def _make_epub(html_items: dict[str, str], images: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    spine_ids = list(html_items)
    manifest = "".join(
        f'<item id="{i}" href="{name}" media-type="application/xhtml+xml"/>'
        for i, name in enumerate(spine_ids)
    )
    manifest += "".join(
        f'<item id="img{i}" href="{name}" media-type="image/png"/>' for i, name in enumerate(images)
    )
    spine = "".join(f'<itemref idref="{i}"/>' for i in range(len(spine_ids)))
    opf = (
        '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
        f"<manifest>{manifest}</manifest><spine>{spine}</spine></package>"
    )
    container = (
        '<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="content.opf" media-type="application/oebps-package+xml"/>'
        "</rootfiles></container>"
    )
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("META-INF/container.xml", container)
        zf.writestr("content.opf", opf)
        for name, html in html_items.items():
            zf.writestr(name, html)
        for name, data in images.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _png_bytes(color) -> bytes:
    img = Image.new("RGB", (40, 30), color)
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


@pytest.mark.p1
def test_embedded_image_attaches_to_preceding_section():
    epub = _make_epub(
        {"ch1.xhtml": "<html><body><p>Intro paragraph about the figure.</p>"
                      '<img src="pic.png"/>'
                      "<p>Following paragraph.</p></body></html>"},
        {"pic.png": _png_bytes((200, 0, 0))},
    )
    sections, images = RAGFlowEpubParser().parse_with_images("book.epub", binary=epub)
    assert sections, "text sections must survive"
    assert len(sections) == len(images)
    assert any(img is not None for img in images), "the embedded image must not be discarded"
    # image attaches to the section carrying the preceding text
    attached_idx = next(i for i, img in enumerate(images) if img is not None)
    assert "Intro paragraph" in sections[attached_idx]


@pytest.mark.p1
def test_leading_image_attaches_to_first_following_section():
    epub = _make_epub(
        {"ch1.xhtml": '<html><body><img src="cover.png"/><p>First real text.</p></body></html>'},
        {"cover.png": _png_bytes((0, 0, 200))},
    )
    sections, images = RAGFlowEpubParser().parse_with_images("book.epub", binary=epub)
    assert images[0] is not None
    assert "First real text" in sections[0]


@pytest.mark.p1
def test_missing_image_is_skipped_not_fatal():
    epub = _make_epub(
        {"ch1.xhtml": '<html><body><p>Text.</p><img src="ghost.png"/></body></html>'},
        {},
    )
    sections, images = RAGFlowEpubParser().parse_with_images("book.epub", binary=epub)
    assert sections and all(img is None for img in images)


@pytest.mark.p1
def test_legacy_call_unchanged():
    epub = _make_epub({"ch1.xhtml": "<html><body><p>Plain text book.</p></body></html>"}, {})
    sections = RAGFlowEpubParser()("book.epub", binary=epub)
    assert sections and any("Plain text book" in s for s in sections)
