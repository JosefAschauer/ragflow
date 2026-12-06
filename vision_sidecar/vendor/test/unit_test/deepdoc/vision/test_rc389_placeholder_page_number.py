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
"""RC-389 pins: DeepDOC placeholder figure/equation boxes carry the OCR base.

OCR boxes carry a window-local 1-based ``page_number``. The placeholder boxes
``LayoutRecognizer.__call__`` (W1) and ``AscendLayoutRecognizer.__call__`` (W2)
create for text-less figure/equation regions must use the same base, or
``_layouts_rec`` adds the wrong page's cumulative height and
``_extract_table_figure`` groups, captions and crops them on the wrong page.

The recognizers run their real ``__call__``; only the model output below it is
stubbed (W1: ``client.predict``; W2: ``preprocess`` / ``session.infer`` /
``postprocess``). The chain pins run the real ``_layouts_rec``,
``_extract_table_figure`` and ``_filter_forpages`` on a fake multi-page document
whose page images have distinct fills.
"""

import importlib
import sys
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

W, H = 200, 300
FILLS = [(250, 0, 0), (0, 250, 0), (0, 0, 250)]
_REAL_PREFIXES = ("deepdoc.parser", "rag.app", "rag.llm.ocr_model")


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
def real():
    """Import the real parser modules, isolated from the lightweight pdf_parser stub
    other unit-test packages install, and restore ``sys.modules`` afterwards."""
    restore = _isolated_modules()
    try:
        yield SimpleNamespace(
            pdf_parser=importlib.import_module("deepdoc.parser.pdf_parser"),
            layout=importlib.import_module("deepdoc.vision.layout_recognizer"),
            nlp=importlib.import_module("rag.nlp"),
        )
    finally:
        restore()


def _lt(ty, x0, top, x1, bottom, score=0.9):
    return {"type": ty, "bbox": [x0, top, x1, bottom], "score": score}


def _ocr(text, x0, top, x1, bottom):
    return {"text": text, "x0": x0, "x1": x1, "top": top, "bottom": bottom}


def _w1(real, layouts):
    rec = real.layout.LayoutRecognizer.__new__(real.layout.LayoutRecognizer)
    rec.client = SimpleNamespace(predict=lambda images: [[dict(b) for b in page] for page in layouts])
    rec.garbage_layouts = ["footer", "header", "reference"]
    return rec


def _w2(real, layouts):
    rec = real.layout.AscendLayoutRecognizer.__new__(real.layout.AscendLayoutRecognizer)
    rec.garbage_layouts = ["footer", "header", "reference"]
    pages = iter(layouts)
    rec.preprocess = lambda batch: [{"image": img} for img in batch]
    rec.session = SimpleNamespace(infer=lambda feeds, mode: [feeds[0]])
    rec.postprocess = lambda out, ins, thr: [dict(b) for b in next(pages)]
    return rec


def _pages(n):
    return [Image.new("RGB", (W, H), FILLS[i]) for i in range(n)]


def _ocr_pages(pages):
    return [[dict(b, page_number=pn + 1) for b in page] for pn, page in enumerate(pages)]


def _placeholders(boxes):
    return [b for b in boxes if b.get("layout_type") == "figure" and b.get("text") == ""]


# --------------------------------------------------------------------------- #
# W1 / W2: the placeholder copy
# --------------------------------------------------------------------------- #


@pytest.mark.p1
def test_p1_w1_textless_figure_placeholders_carry_ocr_base(real):
    layouts = [[_lt("figure", 20, 40, 180, 140)], [_lt("figure", 20, 40, 180, 140)]]
    ocr = _ocr_pages([[_ocr("one", 20, 10, 180, 20)], [_ocr("two", 20, 10, 180, 20)]])

    boxes, page_layout = _w1(real, layouts)(_pages(2), ocr, scale_factor=1)

    assert [b["page_number"] for b in _placeholders(boxes)] == [1, 2]
    assert [b["page_number"] for b in boxes if b["text"]] == [1, 2]
    # The layout copy keeps its own 0-based page index.
    assert [lts[0]["page_number"] for lts in page_layout] == [0, 1]


@pytest.mark.p1
def test_p2_w1_textless_equation_placeholder_carries_ocr_base(real):
    layouts = [[_lt("text", 20, 10, 180, 20)], [_lt("equation", 20, 40, 180, 140)]]
    ocr = _ocr_pages([[_ocr("one", 20, 10, 180, 20)], [_ocr("two", 20, 200, 180, 210)]])

    boxes, _ = _w1(real, layouts)(_pages(2), ocr, scale_factor=1)

    eq = _placeholders(boxes)
    assert [b["layoutno"] for b in eq] == ["equation-0"]
    assert [b["page_number"] for b in eq] == [2]


@pytest.mark.p1
def test_p3_w1_figure_overlapped_by_text_gets_no_placeholder(real):
    layouts = [[_lt("figure", 20, 40, 180, 140)], [_lt("figure", 20, 40, 180, 140)]]
    ocr = _ocr_pages([[_ocr("label one", 30, 60, 170, 80)], [_ocr("label two", 30, 60, 170, 80)]])

    boxes, _ = _w1(real, layouts)(_pages(2), ocr, scale_factor=1)

    assert _placeholders(boxes) == []
    assert [(b["text"], b["layout_type"], b["page_number"]) for b in boxes] == [
        ("label one", "figure", 1),
        ("label two", "figure", 2),
    ]


@pytest.mark.p1
def test_p4_w2_ascend_textless_figure_placeholder_carries_ocr_base(real):
    layouts = [[_lt("text", 20, 10, 180, 20)], [_lt("figure", 20, 40, 180, 140)]]
    ocr = _ocr_pages([[_ocr("one", 20, 10, 180, 20)], [_ocr("two", 20, 200, 180, 210)]])
    images = [np.zeros((H, W, 3), dtype=np.uint8) for _ in range(2)]

    boxes, page_layout = _w2(real, layouts)(images, ocr, scale_factor=1)

    assert [b["page_number"] for b in _placeholders(boxes)] == [2]
    assert [lts[0]["page_number"] for lts in page_layout] == [0, 1]


# --------------------------------------------------------------------------- #
# Parser chain: real W1 code -> _layouts_rec -> _extract_table_figure
# --------------------------------------------------------------------------- #


def _parser(real, layouts, ocr_pages, page_from=0):
    mod = real.pdf_parser
    parser = mod.RAGFlowPdfParser.__new__(mod.RAGFlowPdfParser)
    parser.layouter = _w1(real, layouts)
    parser.page_images = _pages(len(ocr_pages))
    parser.boxes = _ocr_pages(ocr_pages)
    parser.page_cum_height = np.cumsum([0] + [H] * len(ocr_pages))
    parser.page_from = page_from
    parser.mean_height = [10] * len(ocr_pages)
    parser.is_english = True
    return parser


def _figures(parser):
    parser._layouts_rec(1)
    return parser._extract_table_figure(True, 1, True, True)


def _fill(img):
    return img.getpixel((img.size[0] // 2, img.size[1] // 2))


def _by_caption(figs, caption):
    found = [f for f in figs if caption in f[0][1][0]]
    assert len(found) == 1, [f[0][1] for f in figs]
    return found[0]


@pytest.mark.p1
def test_p5_chain_c1_each_figure_on_its_own_page(real):
    layouts = [[_lt("figure", 20, 40, 180, 140)], [_lt("figure", 20, 40, 180, 140)]]
    ocr = [
        [_ocr("alpha page one words.", 20, 10, 180, 20), _ocr("Figure 1 first", 20, 145, 180, 155)],
        [_ocr("bravo page two words.", 20, 10, 180, 20), _ocr("Figure 2 second", 20, 145, 180, 155)],
    ]
    parser = _parser(real, layouts, ocr)

    figs = _figures(parser)

    assert len(figs) == 2
    for caption, page in (("Figure 1", 0), ("Figure 2", 1)):
        (img, rows), poss = _by_caption(figs, caption)
        assert rows[0].startswith(caption)
        assert poss[0][0] == page
        assert all(p[0] == page for p in poss)
        assert 0 <= poss[0][3] < poss[0][4] <= H
        assert _fill(img) == FILLS[page]

    sections = [
        ("alpha page one words.", "@@1\t20.0\t180.0\t10.0\t20.0##"),
        ("bravo page two words.", "@@2\t20.0\t180.0\t10.0\t20.0##"),
    ]
    ordered = [_by_caption(figs, "Figure 1"), _by_caption(figs, "Figure 2")]
    contexts = real.nlp.append_context2table_image4pdf(sections, ordered, 4, return_context=True)
    assert [c[0] for c in contexts] == ["alpha page one words.", "bravo page two words."]


@pytest.mark.p1
def test_p6_chain_c2_two_textless_figures_on_one_page_both_kept(real):
    layouts = [[_lt("figure", 20, 30, 180, 100), _lt("figure", 20, 150, 180, 220)]]
    ocr = [[_ocr("Figure 1 upper", 20, 105, 180, 115), _ocr("Figure 2 lower", 20, 225, 180, 235)]]
    parser = _parser(real, layouts, ocr)

    figs = _figures(parser)

    assert len(figs) == 2
    (_, rows1), poss1 = _by_caption(figs, "Figure 1")
    (_, rows2), poss2 = _by_caption(figs, "Figure 2")
    assert "Figure 2" not in rows1[0]
    assert "Figure 1" not in rows2[0]
    assert [p[0] for p in poss1 + poss2] == [0, 0]
    assert poss1[0][3] == 30 and poss2[0][3] == 150


@pytest.mark.p1
def test_p7_r3_same_layoutno_on_two_pages_stays_two_groups(real):
    layouts = [[_lt("figure", 20, 40, 180, 140)], [_lt("figure", 20, 40, 180, 140)]]
    ocr = [
        [_ocr("chart label", 30, 60, 170, 80)],
        [_ocr("Figure 2 textless", 20, 145, 180, 155)],
    ]
    parser = _parser(real, layouts, ocr)

    figs = _figures(parser)

    assert len(figs) == 2
    (img1, _), poss1 = _by_caption(figs, "chart label")
    (img2, _), poss2 = _by_caption(figs, "Figure 2")
    assert [p[0] for p in poss1] == [0]
    assert [p[0] for p in poss2] == [1]
    assert _fill(img1) == FILLS[0]
    assert _fill(img2) == FILLS[1]


@pytest.mark.p1
# _text_merge's column clustering warns on the fixture's few identical x0 values;
# the warning is not part of this cell.
@pytest.mark.filterwarnings("ignore::sklearn.exceptions.ConvergenceWarning")
def test_p8_filter_forpages_follows_each_placeholder_own_page(real):
    layouts = [[_lt("figure", 20, 40, 180, 140)], [_lt("figure", 20, 40, 180, 140)]]
    dots = [_ocr(f"entry {i} ··· {i}", 20, 160 + 12 * i, 180, 170 + 12 * i) for i in range(4)]
    ocr = [
        [_ocr("Figure 1 clean page", 20, 145, 180, 155)],
        [_ocr("Figure 2 dirty page", 20, 145, 180, 155), *dots],
    ]
    parser = _parser(real, layouts, ocr)

    # RAGFlowPdfParser.__call__ order (no table layout, so the table job returns
    # before its detector).
    parser._layouts_rec(1)
    parser._table_transformer_job(1)
    parser._text_merge(1)
    parser._concat_downward()
    parser._filter_forpages()

    kept = _placeholders(parser.boxes)
    assert [b["page_number"] for b in kept] == [1]
    assert [(b["text"], b["page_number"]) for b in parser.boxes] == [("", 1), ("Figure 1 clean page", 1)]


@pytest.mark.p1
def test_p9_page_from_offset_crops_from_local_page(real):
    layouts = [[_lt("text", 20, 10, 180, 20)], [_lt("figure", 20, 40, 180, 140)]]
    ocr = [
        [_ocr("first local page", 20, 10, 180, 20)],
        [_ocr("Figure 9 local two", 20, 145, 180, 155)],
    ]
    parser = _parser(real, layouts, ocr, page_from=3)

    figs = _figures(parser)

    (img, _), poss = _by_caption(figs, "Figure 9")
    assert [p[0] for p in poss] == [4]
    assert 0 <= poss[0][3] < poss[0][4] <= H
    assert _fill(img) == FILLS[1]
