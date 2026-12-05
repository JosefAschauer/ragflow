"""Pinning tests (RC-49): every embedded EPUB image becomes its own image chunk, in
reading order between the text chunks; text chunks carry no picture."""

import io
import logging
import zipfile

import pytest
from PIL import Image

from deepdoc.parser import epub_parser
from deepdoc.parser.epub_parser import RAGFlowEpubParser
from rag.app import naive
from rag.nlp import naive_merge, tokenize_chunks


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


def _png_bytes(color=(200, 0, 0), size=(40, 30)) -> bytes:
    img = Image.new("RGB", size, color)
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def _body(inner: str) -> str:
    return f"<html><head><title>Item title</title></head><body>{inner}</body></html>"


def _chunk(epub: bytes, **config):
    """naive.chunk on an EPUB: chunks in reading order and the callback messages."""
    messages = []

    def callback(prog=None, msg=""):
        messages.append(msg)

    parser_config = {"chunk_token_num": 512, "delimiter": "\n", **config}
    res = naive.chunk("book.epub", binary=epub, callback=callback, lang="English", parser_config=parser_config)
    res = sorted(res, key=lambda d: d["page_num_int"][0])
    return res, messages


def _kinds(res):
    return [("image" if d.get("doc_type_kwd") == "image" else "text", d["content_with_weight"]) for d in res]


@pytest.mark.p1
def test_c1_image_with_alt_is_its_own_chunk_between_text_chunks():
    epub = _make_epub(
        {"ch1.xhtml": _body('<p>Intro paragraph about the figure.</p><img src="pic.png" alt="A red square"/>'
                            "<p>Following paragraph.</p>")},
        {"pic.png": _png_bytes()},
    )
    res, _ = _chunk(epub)
    kinds = _kinds(res)
    assert [k for k, _ in kinds] == ["text", "image", "text"], kinds
    assert "Intro paragraph" in kinds[0][1] and "Following paragraph" in kinds[2][1]
    assert kinds[1][1] == "A red square"
    assert isinstance(res[1]["image"], Image.Image) and res[1]["image"].size == (40, 30)
    assert "image" not in res[0] and "image" not in res[2]


@pytest.mark.p1
def test_c2_text_free_plate_item_keeps_its_image_in_order():
    epub = _make_epub(
        {"ch1.xhtml": _body("<p>Chapter one text.</p>"),
         "plate.xhtml": _body('<div><img src="plate.png" alt="Plate one"/></div>'),
         "ch2.xhtml": _body("<p>Chapter two text.</p>")},
        {"plate.png": _png_bytes()},
    )
    res, _ = _chunk(epub)
    assert _kinds(res) == [("text", "\nChapter one text."), ("image", "Plate one"), ("text", "\nChapter two text.")]


@pytest.mark.p1
def test_c3_an_item_with_130_images_gives_130_image_chunks():
    imgs = "".join(f'<img src="pic.png" alt="figure {i}"/>' for i in range(130))
    epub = _make_epub({"ch1.xhtml": _body(f"<p>Gallery.</p>{imgs}")}, {"pic.png": _png_bytes()})
    res, _ = _chunk(epub)
    images = [d for d in res if d.get("doc_type_kwd") == "image"]
    assert [d["content_with_weight"] for d in images] == [f"figure {i}" for i in range(130)]


@pytest.mark.p1
def test_c4_nine_images_in_one_gap_are_nine_unstacked_chunks():
    imgs = "".join(f'<img src="p{i}.png" alt="figure {i}"/>' for i in range(9))
    epub = _make_epub({"ch1.xhtml": _body(f"<p>Before.</p>{imgs}<p>After.</p>")},
                      {f"p{i}.png": _png_bytes((20 * i, 0, 0), (40 + i, 30)) for i in range(9)})
    res, _ = _chunk(epub)
    images = [d for d in res if d.get("doc_type_kwd") == "image"]
    assert [d["image"].size for d in images] == [(40 + i, 30) for i in range(9)]
    assert [k for k, _ in _kinds(res)] == ["text"] + ["image"] * 9 + ["text"]


@pytest.mark.p1
def test_c5_image_only_book_keeps_captionless_images_and_reports_them():
    epub = _make_epub({"ch1.xhtml": _body('<img src="a.png"/><img src="b.png" alt="b.png"/>')},
                      {"a.png": _png_bytes(), "b.png": _png_bytes((0, 0, 200))})
    res, messages = _chunk(epub)
    assert _kinds(res) == [("image", ""), ("image", "")]
    assert all(isinstance(d["image"], Image.Image) for d in res)
    assert "2 of 2 stored images have no text (retrievable by vision only)" in messages


@pytest.mark.p1
@pytest.mark.parametrize(
    "tag, expected",
    [
        ('<img src="pic.png" alt="Alt text" title="Title text"/>', "Alt text"),
        ('<img src="pic.png" title="Title text"/>', "Title text"),
        ('<figure><img src="pic.png"/><figcaption>Figure caption</figcaption></figure>', "Figure caption"),
        ('<img src="pic.png" alt="pic.png"/>', "Preceding section."),
        ('<img src="pic.png" alt="PIC" title=" "/>', "Preceding section."),
        ('<img src="pic.png"/>', "Preceding section."),
        ('<figure><img src="pic.png"/><figcaption>Pic</figcaption></figure>', "Pic"),
    ],
)
def test_c6_caption_sources_in_order(tag, expected):
    html = _body(f"<p>Preceding section.</p>{tag}<p>Following section.</p>")
    epub = _make_epub({"ch1.xhtml": html}, {"pic.png": _png_bytes()})
    res, _ = _chunk(epub)
    images = [d["content_with_weight"] for d in res if d.get("doc_type_kwd") == "image"]
    assert images == [expected]


@pytest.mark.p1
def test_c6_a_leading_captionless_image_takes_the_following_section_never_a_name():
    epub = _make_epub({"ch1.xhtml": _body('<img src="cover.png"/><p>Following section.</p>')},
                      {"cover.png": _png_bytes()})
    res, _ = _chunk(epub)
    assert _kinds(res) == [("image", "Following section."), ("text", "\nFollowing section.")]


@pytest.mark.p1
def test_r2_3_a_leading_image_context_starts_below_the_following_section():
    epub = _make_epub({"ch1.xhtml": _body('<img src="cover.png"/><p>Following section.</p>'),
                       "ch2.xhtml": _body("<p>Further below.</p>")},
                      {"cover.png": _png_bytes()})
    res, _ = _chunk(epub, image_context_size=64)
    images = [d["content_with_weight"] for d in res if d.get("doc_type_kwd") == "image"]
    assert images == ["Following section.Further below."], images


@pytest.mark.p1
def test_r2_1_prose_that_starts_like_a_table_tag_stays_prose():
    epub = _make_epub({"ch1.xhtml": _body("<p>&lt;table is an incomplete start tag.</p>"),
                       "ch2.xhtml": _body('<img src="a.png"/><p>Next item.</p>')},
                      {"a.png": _png_bytes()})
    res, _ = _chunk(epub)
    images = [d["content_with_weight"] for d in res if d.get("doc_type_kwd") == "image"]
    assert images == ["<table is an incomplete start tag."], images


@pytest.mark.p1
def test_f1_captions_are_read_before_markers_go_in():
    # Images inside a figcaption: the captions must not pick up an earlier image's marker.
    html = _body('<figure><img src="a.png" alt="First"/><figcaption>Caption <img src="b.png"/><img src="c.png"/>'
                 "</figcaption></figure><p>After.</p>")
    epub = _make_epub({"ch1.xhtml": html}, {n: _png_bytes() for n in ("a.png", "b.png", "c.png")})
    entries, _ = RAGFlowEpubParser().parse_with_images("book.epub", binary=epub)
    assert [e[2] for e in entries if e[0] == "image"] == ["First", "Caption", "Caption"]
    res, _ = _chunk(epub)
    assert sum(d.get("doc_type_kwd") == "image" for d in res) == 3
    for d in res:
        for value in d.values():
            for v in value if isinstance(value, list) else [value]:
                if isinstance(v, str):
                    assert epub_parser._MARK_OPEN not in v and epub_parser._MARK_CLOSE not in v, v


@pytest.mark.p1
def test_f3_the_fallback_skips_a_table_that_ends_the_previous_item():
    epub = _make_epub({"ch1.xhtml": _body("<p>Prose one.</p><table><tr><td>cell</td></tr></table>"),
                       "ch2.xhtml": _body('<img src="a.png"/><p>Next item.</p>')},
                      {"a.png": _png_bytes()})
    for config, expected in (({}, "Prose one."), ({"image_context_size": 64}, "Prose one.Next item.")):
        res, _ = _chunk(epub, **config)
        assert [d["content_with_weight"] for d in res if d.get("doc_type_kwd") == "image"] == [expected], config


@pytest.mark.p1
def test_f4_context_does_not_repeat_the_fallback_section():
    # Two prose entries above (two items), the nearer one taken as the image's text.
    epub = _make_epub({"ch1.xhtml": _body("<p>Far above.</p>"),
                       "ch2.xhtml": _body('<p>Just above.</p><img src="a.png"/><p>Below.</p>')},
                      {"a.png": _png_bytes()})
    res, _ = _chunk(epub, image_context_size=64)
    images = [d["content_with_weight"] for d in res if d.get("doc_type_kwd") == "image"]
    assert images == ["Far above.Just above.Below."], images


@pytest.mark.p1
def test_r2_3_in_a_captionless_run_only_the_first_image_takes_the_preceding_text():
    imgs = '<img src="a.png"/><img src="b.png"/><img src="c.png"/>'
    epub = _make_epub({"ch1.xhtml": _body(f"<p>Preceding section.</p>{imgs}<p>Following section.</p>")},
                      {n: _png_bytes() for n in ("a.png", "b.png", "c.png")})
    res, messages = _chunk(epub)
    assert _kinds(res) == [("text", "\nPreceding section."), ("image", "Preceding section."), ("image", ""),
                           ("image", ""), ("text", "\nFollowing section.")]
    assert "2 of 3 stored images have no text (retrievable by vision only)" in messages


@pytest.mark.p1
def test_c7_an_image_inside_one_merged_section_splits_it():
    # chunk_block merges these blocks into one section around the marker.
    html = _body('<p>Alpha one.</p><p>Beta two <img src="pic.png" alt="X"/> gamma three.</p><p>Delta four.</p>')
    epub = _make_epub({"ch1.xhtml": html}, {"pic.png": _png_bytes()})
    assert len(RAGFlowEpubParser()("book.epub", binary=epub)) == 1
    res, _ = _chunk(epub, delimiter="")
    assert _kinds(res) == [("text", "\nAlpha one.\nBeta two"), ("image", "X"), ("text", "\ngamma three.\nDelta four.")]


@pytest.mark.p1
def test_c8_one_reading_order_ordinal_per_chunk():
    imgs = '<img src="a.png" alt="A"/><img src="b.png" alt="B"/>'
    epub = _make_epub({"ch1.xhtml": _body(f"<p>One.</p><p>Two.</p>{imgs}<p>Three.</p>"),
                       "ch2.xhtml": _body('<img src="a.png" alt="C"/><p>Four.</p>')},
                      {"a.png": _png_bytes(), "b.png": _png_bytes()})
    res, _ = _chunk(epub, chunk_token_num=1)
    pages = [d["page_num_int"] for d in res]
    assert pages == [[p] for p in range(1, len(res) + 1)]
    assert all(d["position_int"] == [(p[0], p[0] - 1, p[0] - 1, p[0] - 1, p[0] - 1)] for d, p in zip(res, pages))
    assert [k for k, _ in _kinds(res)] == ["text", "text", "image", "image", "text", "image", "text"]


@pytest.mark.p1
def test_c8_children_share_their_parent_ordinal():
    html = _body('<p>First part; second part.</p><img src="a.png" alt="A"/><p>Third part.</p>')
    epub = _make_epub({"ch1.xhtml": html}, {"a.png": _png_bytes()})
    res, _ = _chunk(epub, children_delimiter=";")
    pages = [(d.get("doc_type_kwd") == "image", d["page_num_int"][0]) for d in res]
    assert pages == [(False, 1), (False, 1), (True, 2), (False, 3)], pages


@pytest.mark.p1
def test_c9_images_that_cannot_be_stored_are_counted_by_reason(caplog):
    epub = _make_epub(
        {"ch1.xhtml": _body('<p>Text.</p><img src="ghost.png"/><img src="bad.png"/><img src=""/>'
                            '<img src="a.png" alt="A"/><image xlink:href="b.png"/>')},
        {"bad.png": b"not an image", "a.png": _png_bytes(), "b.png": _png_bytes()},
    )
    with caplog.at_level(logging.WARNING):
        res, messages = _chunk(epub)
    # One message: the drop counts, then the captionless count (the SVG image follows a captionless one).
    expected = "3 of 5 images not stored: not found x1, unreadable x1, empty src x1"
    assert expected + "; 1 of 2 stored images have no text (retrievable by vision only)" in messages
    assert any(expected in r.getMessage() and r.levelno == logging.WARNING for r in caplog.records)
    assert [k for k, _ in _kinds(res)] == ["text", "image", "image"]


@pytest.mark.p1
def test_r2_4_a_zero_size_image_is_not_stored(monkeypatch):
    epub = _make_epub({"ch1.xhtml": _body('<p>Text.</p><img src="a.png" alt="A"/>')}, {"a.png": _png_bytes()})
    monkeypatch.setattr(epub_parser.Image, "open", lambda _stream: Image.new("RGB", (0, 30)))
    entries, report = RAGFlowEpubParser().parse_with_images("book.epub", binary=epub)
    assert [e[0] for e in entries] == ["text"]
    assert report == {"images": 1, "not_stored": {"empty image": 1}, "message": "1 of 1 images not stored: empty image x1"}


@pytest.mark.p1
def test_r2_7_an_image_outside_the_body_is_counted():
    epub = _make_epub({"ch1.xhtml": '<html><head><img src="a.png"/></head><body><p>Text.</p></body></html>'},
                      {"a.png": _png_bytes()})
    entries, report = RAGFlowEpubParser().parse_with_images("book.epub", binary=epub)
    assert entries == [("text", "Text.")]
    assert report == {"images": 1, "not_stored": {"outside body": 1}, "message": "1 of 1 images not stored: outside body x1"}


@pytest.mark.p1
def test_r2_7_a_marker_glued_to_loose_text_survives_a_tiny_budget():
    # An oversized atom is cut into character windows; the spaces around the marker keep it its own atom.
    epub = _make_epub({"ch1.xhtml": '<html><body><img src="a.png" alt="A"/>' + "x" * 40 + "</body></html>"},
                      {"a.png": _png_bytes()})
    entries, report = RAGFlowEpubParser().parse_with_images("book.epub", binary=epub, chunk_token_num=1)
    assert [e[0] for e in entries][:1] == ["image"] and report["not_stored"] == {}
    assert "".join(e[1] for e in entries if e[0] == "text") == "x" * 40


@pytest.mark.p1
def test_c12_an_image_free_book_chunks_exactly_as_the_section_path():
    html = _body("<h1>Title</h1><p>First paragraph &amp; more.</p><pre>  kept\n  lines</pre>"
                 "<table><tr><td>cell</td></tr></table><p>Last.</p>")
    epub = _make_epub({"ch1.xhtml": html, "ch2.xhtml": _body("<p>Second item.</p>")}, {})
    res, _ = _chunk(epub, chunk_token_num=4)
    sections = [(s, "") for s in RAGFlowEpubParser()("book.epub", binary=epub, chunk_token_num=4) if s]
    doc = {"docnm_kwd": "book.epub", "title_tks": naive.rag_tokenizer.tokenize("book")}
    doc["title_sm_tks"] = naive.rag_tokenizer.fine_grained_tokenize(doc["title_tks"])
    expected = tokenize_chunks(naive_merge(sections, 4, "\n", 0), doc, True, None, child_delimiters_pattern="", language="English")
    assert len(res) > 3 and res == expected


@pytest.mark.p1
def test_r2_9_an_image_free_item_in_a_book_with_images_parses_as_today():
    plain = _body("<p>Plain &amp; simple, caf\u00e9.</p><p>Second &nbsp;line \u2014 na\u00efve.</p>")
    epub = _make_epub({"ch1.xhtml": plain, "ch2.xhtml": _body('<p>With image.</p><img src="a.png" alt="A"/>')},
                      {"a.png": _png_bytes()})
    entries, _ = RAGFlowEpubParser().parse_with_images("book.epub", binary=epub)
    alone = RAGFlowEpubParser()("book.epub", binary=_make_epub({"ch1.xhtml": plain}, {}))
    assert entries[: len(alone)] == [("text", s) for s in alone]


@pytest.mark.p1
def test_c16_context_reaches_every_image_of_a_run():
    imgs = '<img src="a.png" alt="CapA"/><img src="b.png" alt="CapB"/><img src="c.png" alt="CapC"/>'
    epub = _make_epub({"ch1.xhtml": _body(f"<p>Above the run.</p>{imgs}<p>Below the run.</p>")},
                      {n: _png_bytes() for n in ("a.png", "b.png", "c.png")})
    res, _ = _chunk(epub, image_context_size=16)
    images = [d["content_with_weight"] for d in res if d.get("doc_type_kwd") == "image"]
    assert images == [f"Above the run.Cap{x}Below the run." for x in "ABC"]


@pytest.mark.p1
def test_c17_an_image_in_a_table_precedes_the_intact_table():
    epub = _make_epub({"ch1.xhtml": _body('<p>Intro.</p><table><tr><td><img src="a.png" alt="In cell"/></td>'
                                          "<td>cell text</td></tr></table><p>Outro.</p>")},
                      {"a.png": _png_bytes()})
    res, _ = _chunk(epub, chunk_token_num=1)
    kinds = _kinds(res)
    assert [k for k, _ in kinds] == ["text", "image", "text", "text"], kinds
    assert kinds[1][1] == "In cell"
    table = kinds[3][1]
    assert table.strip().startswith("<table>") and table.strip().endswith("</table>")
    assert '<img alt="In cell" src="a.png"/>' in table and epub_parser._MARK_OPEN not in table


@pytest.mark.p1
def test_r2_7_no_marker_leaks_into_any_chunk_field():
    # Every marker placement: inline in a paragraph, loose body text sharing the marker's
    # line, heading, list, figure, SVG image, table cell, consecutive images; the real
    # tokenizer, child delimiters and a small chunk size.
    html = ('<html><body>loose text <img src="a.png"/> more loose'
            '<h2>Title <img src="a.png" alt="H"/> tail</h2><ul><li>one <img src="a.png"/></li><li>two</li></ul>'
            '<figure><img src="a.png"/><figcaption>Cap</figcaption></figure>'
            '<div><svg><image xlink:href="a.png"/></svg></div><p>See <a><span><img src="a.png"/></span></a> here</p>'
            '<table><tr><td><img src="a.png"/></td></tr></table><p>A</p><img src="a.png"/><img src="a.png"/><p>B</p>'
            "</body></html>")
    epub = _make_epub({"ch1.xhtml": html}, {"a.png": _png_bytes()})
    for config in ({}, {"children_delimiter": "e"}, {"chunk_token_num": 2}):
        res, _ = _chunk(epub, **config)
        assert sum(d.get("doc_type_kwd") == "image" for d in res) == 9
        for d in res:
            for key, value in d.items():
                for v in value if isinstance(value, list) else [value]:
                    if isinstance(v, str):
                        assert epub_parser._MARK_OPEN not in v and epub_parser._MARK_CLOSE not in v, (key, v)


# P2b (p2b_crowding_design.md section 4): where vision indexes the document (the derived key the chunk-time merge
# attaches, task_executor.merge_vision_indexes_parser_config), a captionless image keeps empty text; its region
# vision unit makes it retrievable. The fallback tests above are the off half (key absent).
ON = {"epub_vision_indexes": True}


def _images(res):
    return [d["content_with_weight"] for d in res if d.get("doc_type_kwd") == "image"]


@pytest.mark.p1
def test_p1_a_captionless_image_keeps_empty_text_where_vision_indexes():
    epub = _make_epub({"ch1.xhtml": _body('<p>Preceding.</p><img src="pic.png"/><p>Following.</p>')},
                      {"pic.png": _png_bytes()})
    res, messages = _chunk(epub, **ON)
    assert _kinds(res) == [("text", "\nPreceding."), ("image", ""), ("text", "\nFollowing.")]
    assert "1 of 1 stored images have no text (retrievable by vision only)" in messages


LONG = ("Alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima. "
        "Mike november oscar papa quebec romeo sierra tango uniform victor whiskey. "
        "Xray yankee zulu one two three four five six seven eight nine ten.")
FOLLOW = ("Eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty. "
          "Thirty forty fifty sixty seventy eighty ninety hundred thousand million billion.")


@pytest.mark.p1
def test_p2_context_on_a_captionless_image_takes_the_neighbouring_sentences_only():
    epub = _make_epub({"ch1.xhtml": _body(f'<p>{LONG}</p><img src="pic.png"/><p>{FOLLOW}</p>')},
                      {"pic.png": _png_bytes()})
    res, _ = _chunk(epub, image_context_size=8, **ON)
    [text] = _images(res)
    assert "Xray yankee zulu one two three four five six seven eight nine ten." in text, text
    assert "Eleven twelve thirteen" in text, text
    assert "Alpha bravo" not in text and "Thirty forty" not in text, text


ONE = "Onesentence " + " ".join(f"word{i}" for i in range(28)) + " end."
TAIL = "Following words " + " ".join(f"tail{i}" for i in range(12)) + " stop."


@pytest.mark.p1
def test_p2b_a_one_sentence_section_is_repeated_whole_into_every_image_of_a_run():
    # Fact 3, recorded not fixed: the context walk adds a whole split part before checking the budget.
    epub = _make_epub({"ch1.xhtml": _body(f'<p>{ONE}</p><img src="a.png"/><img src="b.png"/><p>{TAIL}</p>')},
                      {n: _png_bytes() for n in ("a.png", "b.png")})
    assert naive.num_tokens_from_string(ONE) >= 30
    res, _ = _chunk(epub, image_context_size=8, **ON)
    assert _images(res) == [ONE + TAIL, ONE + TAIL]


@pytest.mark.p1
def test_p3_every_image_of_a_captionless_run_keeps_empty_text():
    imgs = '<img src="a.png"/><img src="b.png"/><img src="c.png"/>'
    epub = _make_epub({"ch1.xhtml": _body(f"<p>Preceding section.</p>{imgs}<p>Following section.</p>")},
                      {n: _png_bytes() for n in ("a.png", "b.png", "c.png")})
    res, messages = _chunk(epub, **ON)
    assert _kinds(res) == [("text", "\nPreceding section."), ("image", ""), ("image", ""), ("image", ""),
                           ("text", "\nFollowing section.")]
    assert "3 of 3 stored images have no text (retrievable by vision only)" in messages


@pytest.mark.p1
def test_p3b_a_table_between_two_captionless_images_leaves_both_empty():
    # R2-2 shape: P, image, table, image (the table is a text entry of its own item).
    table = "<table><tr><td>cell</td></tr></table>"
    epub = _make_epub({"ch1.xhtml": _body('<p>Prose paragraph.</p><img src="a.png"/>'), "ch2.xhtml": _body(table),
                       "ch3.xhtml": _body('<img src="b.png"/>')},
                      {n: _png_bytes() for n in ("a.png", "b.png")})
    res, _ = _chunk(epub, **ON)
    kinds = _kinds(res)
    assert [k for k, _ in kinds] == ["text", "image", "text", "image"], kinds
    assert kinds[1][1] == "" and kinds[3][1] == ""
    assert kinds[2][1].strip().startswith("<table>") and kinds[2][1].strip().endswith("</table>")


@pytest.mark.p1
def test_p3c_drops_and_captionless_images_are_both_counted_where_vision_indexes():
    epub = _make_epub(
        {"ch1.xhtml": _body('<p>Text.</p><img src="ghost.png"/><img src="bad.png"/><img src=""/>'
                            '<img src="a.png" alt="A"/><image xlink:href="b.png"/>')},
        {"bad.png": b"not an image", "a.png": _png_bytes(), "b.png": _png_bytes()},
    )
    res, messages = _chunk(epub, **ON)
    assert ("3 of 5 images not stored: not found x1, unreadable x1, empty src x1; "
            "2 of 2 stored images have no text (retrievable by vision only)") in messages


SHORT = "Alpha beta gamma. Delta epsilon zeta. Eta theta iota. Kappa lambda mu. Nu xi omicron."


@pytest.mark.p1
def test_p4_a_leading_captionless_image_takes_no_section_and_bounded_context():
    epub = _make_epub({"ch1.xhtml": _body(f'<img src="cover.png"/><p>{SHORT}</p>')}, {"cover.png": _png_bytes()})
    assert naive.num_tokens_from_string(SHORT) > 16
    res, _ = _chunk(epub, **ON)
    assert _images(res) == [""]
    res, _ = _chunk(epub, image_context_size=8, **ON)
    [text] = _images(res)
    assert text.startswith("Alpha beta gamma.") and "Nu xi omicron." not in text, text


@pytest.mark.p1
def test_p5_a_table_only_item_before_the_image_is_no_context():
    epub = _make_epub({"ch1.xhtml": _body("<table><tr><td>cell</td></tr></table>"),
                       "ch2.xhtml": _body('<img src="a.png"/><p>Next item.</p>')},
                      {"a.png": _png_bytes()})
    res, _ = _chunk(epub, **ON)
    assert _images(res) == [""]
    res, _ = _chunk(epub, image_context_size=64, **ON)
    assert _images(res) == ["Next item."]


@pytest.mark.p1
def test_p5b_prose_that_starts_like_a_table_tag_is_context():
    epub = _make_epub({"ch1.xhtml": _body("<p>&lt;table is an incomplete start tag.</p>"),
                       "ch2.xhtml": _body('<img src="a.png"/><p>Next item.</p>')},
                      {"a.png": _png_bytes()})
    res, _ = _chunk(epub, image_context_size=64, **ON)
    assert _images(res) == ["<table is an incomplete start tag.Next item."]


@pytest.mark.p1
@pytest.mark.parametrize(
    "tag, expected",
    [
        ('<img src="pic.png" alt="Alt text" title="Title text"/>', "Alt text"),
        ('<img src="pic.png" title="Title text"/>', "Title text"),
        ('<figure><img src="pic.png"/><figcaption>Figure caption</figcaption></figure>', "Figure caption"),
        ('<img src="pic.png" alt="pic.png"/>', ""),
    ],
)
def test_p6_captions_are_unchanged_where_vision_indexes(tag, expected):
    epub = _make_epub({"ch1.xhtml": _body(f"<p>Preceding section.</p>{tag}<p>Following section.</p>")},
                      {"pic.png": _png_bytes()})
    res, _ = _chunk(epub, **ON)
    assert _images(res) == [expected]


@pytest.mark.p1
def test_p6_context_reaches_every_captioned_image_of_a_run_where_vision_indexes():
    imgs = '<img src="a.png" alt="CapA"/><img src="b.png" alt="CapB"/><img src="c.png" alt="CapC"/>'
    epub = _make_epub({"ch1.xhtml": _body(f"<p>Above the run.</p>{imgs}<p>Below the run.</p>")},
                      {n: _png_bytes() for n in ("a.png", "b.png", "c.png")})
    res, _ = _chunk(epub, image_context_size=16, **ON)
    assert _images(res) == [f"Above the run.Cap{x}Below the run." for x in "ABC"]


@pytest.mark.p1
def test_p6b_a_captionless_image_with_context_text_is_not_counted_as_textless():
    epub = _make_epub({"ch1.xhtml": _body('<p>Before it.</p><img src="pic.png"/><p>After it.</p>')},
                      {"pic.png": _png_bytes()})
    res, messages = _chunk(epub, image_context_size=8, **ON)
    assert _images(res) == ["Before it.After it."]
    assert not any("stored images have no text" in m for m in messages), messages
