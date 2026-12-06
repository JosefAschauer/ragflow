#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#
"""RC-394 pins: figure/table context sections are normalized to the media base.

Media positions are global 0-based (G0). ``append_context2table_image4pdf``
adds one ``section_page_offset`` to the section pages; every caller passes the
offset the parser object that produced the sections declares through
``context_section_page_offset(from_page)`` (never the parser name). Manual
builds a separate context view (text shifted, media rows taken from the media,
the all-zero sentinel left out) and passes offset 0.

Each call-site pin drives the real call site into the real reader; only the
vision model, ``VisionFigureParser`` and the tokenizers are stubbed. The
expected contexts come from the real reader fed with the same text placed on
its true G0 pages (the oracle), so a pin fails when any page base is off.
The reader pins also hold it to one context per media item.
"""

import importlib
import sys
from types import SimpleNamespace

import pytest
from PIL import Image

CTX = 4
_REAL_PREFIXES = ("deepdoc.parser", "rag.app", "rag.llm.ocr_model")


class _Stop(BaseException):
    """Ends a chunk() run once the context call has been observed."""


_MISSING = object()


def _matches(key):
    return any(key == p or key.startswith(p + ".") for p in _REAL_PREFIXES)


def _isolated_modules():
    """Purge the real-module prefixes; return a restore() that puts back ``sys.modules``
    and the submodule attributes of the packages that were not purged."""
    saved = {k: v for k, v in sys.modules.items() if _matches(k)}
    parent_attrs = {}
    for key in saved:
        parent, _, attr = key.rpartition(".")
        if parent in sys.modules and not _matches(parent):
            parent_attrs[(parent, attr)] = getattr(sys.modules[parent], attr, _MISSING)
    for key in saved:
        del sys.modules[key]

    def restore():
        fresh = [k for k in sys.modules if _matches(k)]
        for key in fresh:
            del sys.modules[key]
        sys.modules.update(saved)
        for key in set(fresh) | set(saved):
            parent, _, attr = key.rpartition(".")
            if _matches(parent) or parent not in sys.modules:
                continue
            before = parent_attrs.get((parent, attr), _MISSING)
            if before is _MISSING:
                if hasattr(sys.modules[parent], attr):
                    delattr(sys.modules[parent], attr)
            else:
                setattr(sys.modules[parent], attr, before)

    return restore


@pytest.fixture
def real(monkeypatch):
    """Import the real parser modules, isolated from the lightweight pdf_parser stub
    ``test/unit_test/rag/conftest.py`` installs, and restore ``sys.modules`` afterwards."""
    restore = _isolated_modules()
    try:
        ns = SimpleNamespace(
            nlp=importlib.import_module("rag.nlp"),
            naive=importlib.import_module("rag.app.naive"),
            manual=importlib.import_module("rag.app.manual"),
            paper=importlib.import_module("rag.app.paper"),
            book=importlib.import_module("rag.app.book"),
            figure_parser=importlib.import_module("deepdoc.parser.figure_parser"),
            pdf_parser=importlib.import_module("deepdoc.parser.pdf_parser"),
            mineru=importlib.import_module("deepdoc.parser.mineru_parser"),
            docling=importlib.import_module("deepdoc.parser.docling_parser"),
            ocr_model=importlib.import_module("rag.llm.ocr_model"),
        )
        monkeypatch.setattr(ns.nlp.rag_tokenizer, "tokenize", lambda text: str(text))
        monkeypatch.setattr(ns.nlp.rag_tokenizer, "fine_grained_tokenize", lambda text: str(text))
        yield ns
    finally:
        restore()


@pytest.fixture
def vision(real, monkeypatch):
    """Stub the vision model and VisionFigureParser behind the real wrapper; record contexts."""
    rec = SimpleNamespace(calls=[], kwargs=[], stop=False)
    fp = real.figure_parser
    monkeypatch.setattr(fp, "get_tenant_default_model_by_type", lambda *a, **k: object())
    monkeypatch.setattr(fp, "LLMBundle", lambda *a, **k: object())

    class _FakeVisionFigureParser:
        def __init__(self, vision_model, figures_data, figure_contexts, context_size, lang, **kwargs):
            rec.calls.append(list(figure_contexts))
            rec.kwargs.append(kwargs)
            self.figures = figures_data
            if rec.stop:
                raise _Stop()

        def __call__(self, callback=None):
            return self.figures

    monkeypatch.setattr(fp, "VisionFigureParser", _FakeVisionFigureParser)
    return rec


def _cb(*_args, **_kwargs):
    return None


def _txt(page):
    return f"words that sit on global page {page} here."


def _fig(page, cap="Figure cap words"):
    return ((Image.new("RGB", (4, 4)), [cap]), [(page, 20.0, 180.0, 40.0, 140.0)])


def _tag(page):
    return f"@@{page}\t20.0\t180.0\t10.0\t20.0##"


def _sections(shape, pages, from_page):
    """Sections for text on the given G0 pages, in the shape a parser produces."""
    out = []
    for p in pages:
        local1 = p - from_page + 1
        if shape == "tag_l1":  # DeepDOC naive/book, MinerU
            out.append((_txt(p), _tag(local1)))
        elif shape == "tag_g1":  # Docling, OpenDataLoader
            out.append((_txt(p), _tag(p + 1)))
        elif shape == "list_l1":  # DeepDOC manual (get_position)
            out.append((_txt(p), "", [(local1, 20.0, 180.0, 10.0, 20.0)]))
        elif shape == "paper_l1":  # DeepDOC paper: tag inside the text
            out.append((_txt(p) + _tag(local1), "text-0"))
        else:
            raise ValueError(shape)
    return out


def _oracle(real, pages, figs, rows=()):
    """Contexts the real reader gives when every section sits on its true G0 page."""
    truth = [(_txt(p), "", [(p, 20.0, 180.0, 10.0, 20.0)]) for p in pages]
    truth += [(cap, -1, [(page, 20.0, 180.0, 40.0, 140.0)]) for cap, page in rows]
    contexts = real.nlp.append_context2table_image4pdf(truth, figs, CTX, return_context=True)
    assert len(contexts) == len(figs)
    return contexts


def _pages_around(g):
    return [g - 1, g, g + 1]


def _deepdoc_cls(base, result):
    return type(
        "Fake" + base.__name__,
        (base,),
        {"__init__": lambda self: None, "__call__": lambda self, *a, **k: result},
    )


def _obj(cls):
    return cls.__new__(cls)


# --------------------------------------------------------------------------- #
# by_deepdoc (naive.py:174): rows 9, 10, 11
# --------------------------------------------------------------------------- #


def _by_deepdoc(real, vision, base, shape, from_page):
    g = from_page + 1
    sections = _sections(shape, _pages_around(g), from_page)
    cls = _deepdoc_cls(base, (sections, [_fig(g)]))
    real.naive.by_deepdoc(
        filename="x.pdf",
        binary=b"%PDF-1.4",
        from_page=from_page,
        to_page=from_page + 3,
        lang="English",
        callback=_cb,
        pdf_cls=cls,
        tenant_id="tenant",
        parser_config={"image_context_size": CTX},
    )
    assert len(vision.calls) == 1
    return vision.calls[0], _oracle(real, _pages_around(g), [_fig(g)])


@pytest.mark.p1
@pytest.mark.parametrize("from_page", [0, 12])
def test_p13_row9_by_deepdoc_naive_tags_land_on_figure_page(real, vision, from_page):
    contexts, expected = _by_deepdoc(real, vision, real.naive.Pdf, "tag_l1", from_page)
    assert contexts == expected
    assert expected[0][0] == _txt(from_page + 1)


@pytest.mark.p1
@pytest.mark.parametrize("from_page", [0, 12])
def test_p14_row10_by_deepdoc_manual_lists_land_on_figure_page(real, vision, from_page):
    contexts, expected = _by_deepdoc(real, vision, real.manual.Pdf, "list_l1", from_page)
    assert contexts == expected
    assert expected[0][0] == _txt(from_page + 1)


@pytest.mark.p1
def test_p15_row11_by_deepdoc_book_tags_land_on_figure_page(real, vision):
    contexts, expected = _by_deepdoc(real, vision, real.book.Pdf, "tag_l1", 12)
    assert contexts == expected


# --------------------------------------------------------------------------- #
# naive.chunk (naive.py:1303): rows 1, 2, 3/4, Docling->MinerU fallback, P22
# --------------------------------------------------------------------------- #


def _naive_chunk(real, monkeypatch, name, parser_obj, shape, from_page):
    g = from_page + 1
    sections = _sections(shape, _pages_around(g), from_page) if shape else [("plain line", "")]
    seen = {}

    def fake_parse(**_kwargs):
        return list(sections), [_fig(g)], parser_obj

    def spy(secs, tbls, size, section_page_offset=0, **_kwargs):
        seen["offset"] = section_page_offset
        seen["contexts"] = real.nlp.append_context2table_image4pdf(secs, tbls, size, return_context=True, section_page_offset=section_page_offset)
        raise _Stop()

    monkeypatch.setattr(real.naive, "_dispatch_pdf_parser", lambda *a, **k: (fake_parse, name, "DeepDOC", None, None))
    monkeypatch.setattr(real.naive, "append_context2table_image4pdf", spy)
    with pytest.raises(_Stop):
        real.naive.chunk(
            "x.pdf",
            binary=b"%PDF-1.4",
            from_page=from_page,
            to_page=from_page + 3,
            lang="English",
            callback=_cb,
            parser_config={"layout_recognize": "DeepDOC", "image_context_size": CTX, "chunk_token_num": 128},
            is_root=False,
        )
    seen["expected"] = _oracle(real, _pages_around(g), [_fig(g)])
    return seen


@pytest.mark.p1
@pytest.mark.parametrize("from_page", [0, 12])
def test_p13_row1_naive_chunk_deepdoc_tags_land_on_figure_page(real, monkeypatch, from_page):
    seen = _naive_chunk(real, monkeypatch, "deepdoc", _obj(real.naive.Pdf), "tag_l1", from_page)
    assert seen["offset"] == from_page
    assert seen["contexts"] == seen["expected"]


@pytest.mark.p1
def test_p16_row2_naive_chunk_mineru_offset_by_object(real, monkeypatch):
    seen = _naive_chunk(real, monkeypatch, "mineru", _obj(real.mineru.MinerUParser), "tag_l1", 12)
    assert seen["offset"] == 12
    assert seen["contexts"] == seen["expected"]


@pytest.mark.p1
def test_p16_docling_mineru_fallback_object_under_docling_name(real, monkeypatch):
    seen = _naive_chunk(real, monkeypatch, "docling", _obj(real.ocr_model.MinerUOcrModel), "tag_l1", 12)
    assert seen["offset"] == 12
    assert seen["contexts"] == seen["expected"]


@pytest.mark.p1
@pytest.mark.parametrize(("name", "cls_path"), [("docling", "docling.DoclingParser"), ("opendataloader", "ocr_model.OpenDataLoaderOcrModel")])
def test_p17_rows3_4_naive_chunk_docling_odl_offset_zero(real, monkeypatch, name, cls_path):
    mod, cls = cls_path.split(".")
    seen = _naive_chunk(real, monkeypatch, name, _obj(getattr(getattr(real, mod), cls)), "tag_g1", 12)
    assert seen["offset"] == 0
    assert seen["contexts"] == seen["expected"]


@pytest.mark.p1
def test_p22_parser_without_method_gets_offset_zero(real, monkeypatch):
    plain = real.pdf_parser.PlainParser()
    assert real.nlp.context_section_page_offset(plain, 12) == 0
    assert real.nlp.context_section_page_offset(object(), 12) == 0
    seen = _naive_chunk(real, monkeypatch, "plaintext", plain, None, 12)
    assert seen["offset"] == 0


# --------------------------------------------------------------------------- #
# paper.chunk (paper.py:205): rows 21, 22/24, 23
# --------------------------------------------------------------------------- #


def _paper_chunk(real, monkeypatch, vision, name, layout, from_page, sections, parser_obj=None):
    g = from_page + 1
    vision.stop = True
    monkeypatch.setattr(real.paper, "get_composite_model_name_by_id", lambda raw: raw)
    if name == "deepdoc":
        result = {"title": "t", "authors": " ", "abstract": "", "sections": sections, "tables": [_fig(g)]}
        monkeypatch.setattr(real.paper, "Pdf", _deepdoc_cls(real.paper.Pdf, result))
    else:
        monkeypatch.setitem(real.paper.PARSERS, name, lambda **_kwargs: (list(sections), [_fig(g)], parser_obj))
    with pytest.raises(_Stop):
        real.paper.chunk(
            "x.pdf",
            binary=b"%PDF-1.4",
            from_page=from_page,
            to_page=from_page + 3,
            lang="English",
            callback=_cb,
            parser_config={"layout_recognize": layout, "image_context_size": CTX},
            tenant_id="tenant",
        )
    assert len(vision.calls) == 1
    return vision.calls[0], _oracle(real, _pages_around(g), [_fig(g)])


@pytest.mark.p1
def test_p20_row21_paper_deepdoc_tags_land_on_figure_page(real, monkeypatch, vision):
    from_page = 22
    sections = _sections("paper_l1", _pages_around(from_page + 1), from_page)
    contexts, expected = _paper_chunk(real, monkeypatch, vision, "deepdoc", "DeepDOC", from_page, sections)
    assert contexts == expected
    assert expected[0][0] == _txt(from_page + 1)


@pytest.mark.p1
def test_p20_row23_paper_docling_mineru_fallback_lands_on_figure_page(real, monkeypatch, vision):
    from_page = 22
    sections = _sections("tag_l1", _pages_around(from_page + 1), from_page)
    contexts, expected = _paper_chunk(real, monkeypatch, vision, "docling", "Docling", from_page, sections, _obj(real.ocr_model.MinerUOcrModel))
    assert contexts == expected


@pytest.mark.p1
@pytest.mark.parametrize(("name", "layout", "cls_path"), [("docling", "Docling", "docling.DoclingParser"), ("opendataloader", "OpenDataLoader", "ocr_model.OpenDataLoaderOcrModel")])
def test_p17_rows22_24_paper_docling_odl_offset_zero(real, monkeypatch, vision, name, layout, cls_path):
    from_page = 22
    mod, cls = cls_path.split(".")
    sections = _sections("tag_g1", _pages_around(from_page + 1), from_page)
    contexts, expected = _paper_chunk(real, monkeypatch, vision, name, layout, from_page, sections, _obj(getattr(getattr(real, mod), cls)))
    assert contexts == expected


# --------------------------------------------------------------------------- #
# manual.chunk (manual.py:285): rows 14-17, the context view
# --------------------------------------------------------------------------- #


def _manual_chunk(real, monkeypatch, name, layout, parser_obj, sections, tables, from_page):
    captured = {}
    monkeypatch.setattr(real.manual, "get_composite_model_name_by_id", lambda raw: raw)
    monkeypatch.setattr(real.manual, "extract_pdf_outlines", lambda *_a, **_k: [])
    monkeypatch.setattr(real.manual, "tokenize_table", lambda *_a, **_k: [])

    def capture_chunks(chunks, *_a, **_k):
        captured["chunks"] = chunks
        return []

    monkeypatch.setattr(real.manual, "tokenize_chunks", capture_chunks)
    monkeypatch.setitem(real.naive.PARSERS, name, lambda **_kwargs: (list(sections), list(tables), parser_obj))
    real.manual.chunk(
        "x.pdf",
        binary=b"%PDF-1.4",
        from_page=from_page,
        to_page=from_page + 3,
        lang="English",
        callback=_cb,
        parser_config={"layout_recognize": layout, "image_context_size": CTX},
        tenant_id="tenant",
    )
    raw = "\n".join(ck.get("raw_text", "") if isinstance(ck, dict) else str(ck) for ck in captured["chunks"])
    return raw


# (name, layout, parser class path, section shape, page of the text tag in manual's own chunks)
_MANUAL_ROWS = [
    ("deepdoc", "DeepDOC", "manual.Pdf", "list_l1", lambda g, f: g - f + 1),  # row 14
    ("docling", "Docling", "docling.DoclingParser", "tag_g1", lambda g, f: g),  # row 15
    ("docling", "Docling", "ocr_model.MinerUOcrModel", "tag_l1", lambda g, f: g - f),  # row 16
    ("opendataloader", "OpenDataLoader", "ocr_model.OpenDataLoaderOcrModel", "tag_g1", lambda g, f: g),  # row 17
]


@pytest.mark.p1
@pytest.mark.parametrize("from_page", [0, 12])
@pytest.mark.parametrize(("name", "layout", "cls_path", "shape", "chunk_page"), _MANUAL_ROWS, ids=["row14_deepdoc", "row15_docling", "row16_mineru_fallback", "row17_odl"])
def test_p18_manual_view_puts_text_and_rows_on_media_page(real, monkeypatch, vision, from_page, name, layout, cls_path, shape, chunk_page):
    g = from_page + 1
    mod, cls = cls_path.split(".")
    parser_obj = _obj(getattr(getattr(real, mod), cls))
    sections = _sections(shape, _pages_around(g), from_page)

    raw = _manual_chunk(real, monkeypatch, name, layout, parser_obj, sections, [_fig(g)], from_page)

    assert len(vision.calls) == 1
    assert vision.calls[0] == _oracle(real, _pages_around(g), [_fig(g)], rows=[("Figure cap words", g)])
    # The chunk path keeps manual's own tags: the text tag as the parser shape gives
    # it, the synthesized media row window-local 1-based.
    assert _tag(chunk_page(g, from_page)) in raw
    assert f"@@{g + 1 - from_page}\t20.0\t180.0\t40.0\t140.0##" in raw


@pytest.mark.p1
def test_p18b_manual_odl_view_one_context_per_figure(real, monkeypatch, vision):
    from_page = 12
    a, b = from_page + 1, from_page + 5
    sections = _sections("tag_g1", [b], from_page)
    figs = [_fig(a, cap=""), _fig(b)]

    _manual_chunk(real, monkeypatch, "opendataloader", "OpenDataLoader", _obj(real.ocr_model.OpenDataLoaderOcrModel), sections, figs, from_page)

    fig2_alone = _oracle(real, [b], [_fig(b)], rows=[("Figure cap words", b)])
    assert vision.calls == [[("", ""), fig2_alone[0]]]
    assert fig2_alone[0][0]


@pytest.mark.p1
def test_p18c_view_builder_takes_first_page_of_list_pages(real):
    sections = [("multi tag", 3, [(2, 1.0, 2.0, 3.0, 4.0), ([3], 1.0, 2.0, 5.0, 6.0), ([4, 5], 1.0, 2.0, 7.0, 8.0)])]

    view = real.manual._media_context_sections(sections, [], 12)

    assert view == [("multi tag", 3, [(14, 1.0, 2.0, 3.0, 4.0), (15, 1.0, 2.0, 5.0, 6.0), (16, 1.0, 2.0, 7.0, 8.0)])]


@pytest.mark.p1
def test_p19_view_builder_leaves_out_the_all_zero_sentinel(real):
    sections = [("no page", 0, [[0, 0, 0, 0, 0]]), ("paged", 1, [(2, 1.0, 2.0, 3.0, 4.0)])]

    view = real.manual._media_context_sections(sections, [_fig(9)], 5)

    assert view == [("paged", 1, [(7, 1.0, 2.0, 3.0, 4.0)]), ("Figure cap words", -1, [(9, 20.0, 180.0, 40.0, 140.0)])]


# --------------------------------------------------------------------------- #
# Reader: one context per media item
# --------------------------------------------------------------------------- #


@pytest.mark.p1
def test_p12c_reader_empty_loop_context_is_not_doubled(real):
    sections = [
        ("", "", [(2, 20.0, 180.0, 10.0, 20.0)]),
        ("", "", [(2, 20.0, 180.0, 170.0, 180.0)]),
        (_txt(5), "", [(5, 20.0, 180.0, 10.0, 20.0)]),
    ]
    second_alone = real.nlp.append_context2table_image4pdf(sections, [_fig(5)], CTX, return_context=True)

    contexts = real.nlp.append_context2table_image4pdf(sections, [_fig(2), _fig(5)], CTX, return_context=True)

    assert contexts == [("", ""), second_alone[0]]
    assert second_alone[0][0] == _txt(5)


@pytest.mark.p1
def test_p12d_reader_fallback_runs_per_item(real):
    sections = [(_txt(1), "", [(1, 20.0, 180.0, 10.0, 20.0)]), (_txt(3), "", [(3, 20.0, 180.0, 10.0, 20.0)])]

    contexts = real.nlp.append_context2table_image4pdf(sections, [_fig(1), _fig(4)], CTX, return_context=True)

    assert len(contexts) == 2
    assert contexts[0][0] == _txt(1)
    assert contexts[1] == (_txt(3), "")


# --------------------------------------------------------------------------- #
# Wrapper: explicit parameter
# --------------------------------------------------------------------------- #


@pytest.mark.p1
def test_p21_wrapper_passes_offset_to_reader_not_to_vision_parser(real, monkeypatch, vision):
    seen = {}

    def spy(secs, tbls, size, return_context=False, section_page_offset=0):
        seen["offset"] = section_page_offset
        return [("up", "low")]

    monkeypatch.setattr(real.figure_parser, "append_context2table_image4pdf", spy)

    real.figure_parser.vision_figure_parser_pdf_wrapper(
        tbls=[_fig(9)],
        callback=_cb,
        lang="English",
        section_page_offset=7,
        sections=[(_txt(9), _tag(1))],
        parser_config={"image_context_size": CTX},
        tenant_id="tenant",
    )

    assert seen["offset"] == 7
    assert vision.calls == [[("up", "low")]]
    assert "section_page_offset" not in vision.kwargs[0]
