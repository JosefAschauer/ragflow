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
"""Invariant 162, step (a): the persisted outline carries PAGES; the error-reporting extractor tells
"no outline" from "unreadable"; the legacy extractor contract is unchanged for page-dependent callers."""
import pytest


class _Node(dict):
    pass


class _FakePdf:
    def __init__(self, outline, pages):
        self.outline = outline
        self._pages = pages

    def get_destination_page_number(self, node):
        return self._pages[node["/Title"]]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _patch(monkeypatch, outline, pages, fail=False):
    import deepdoc.parser.utils as u

    def reader(src):
        if fail:
            raise OSError("broken pdf")
        return _FakePdf(outline, pages)
    monkeypatch.setattr(u, "pdf2_read", reader)
    return u


def test_outline_entries_keep_title_depth_and_page():
    from common.metadata_utils import outline_entries

    assert outline_entries([("Decoctions", 2, 20), ("Preparation", 3, 20), ("Broken", 1, None)]) == [
        {"ord": 0, "title": "Decoctions", "depth": 2, "page": 20}, {"ord": 1, "title": "Preparation", "depth": 3, "page": 20},
        {"ord": 2, "title": "Broken", "depth": 1}]
    # same title, depth AND page (siblings under 5.2 / 5.3) stay distinct: the store de-duplicates identical items
    same = outline_entries([("Preparation", 3, 21), ("Applications", 3, 21), ("Preparation", 3, 21)])
    assert len({tuple(sorted(e.items())) for e in same}) == 3


def test_or_raise_keeps_a_partial_outline_and_raises_on_read_errors(monkeypatch):
    part1, broken = _Node({"/Title": "Part I"}), _Node({"/Title": "Lost"})
    u = _patch(monkeypatch, [part1, [broken]], {"Part I": 9, "Lost": None})
    assert u.extract_pdf_outlines_or_raise(b"%PDF") == [("Part I", 0, 10), ("Lost", 1, None)]
    u = _patch(monkeypatch, [], {}, fail=True)
    with pytest.raises(OSError):
        u.extract_pdf_outlines_or_raise(b"%PDF")


def test_legacy_extractor_contract_is_unchanged(monkeypatch):
    part1, broken = _Node({"/Title": "Part I"}), _Node({"/Title": "Lost"})
    u = _patch(monkeypatch, [part1, [broken]], {"Part I": 9, "Lost": None})
    assert u.extract_pdf_outlines(b"%PDF") == []          # a page-less bookmark → [] as before
    u = _patch(monkeypatch, [part1], {"Part I": 9})
    assert u.extract_pdf_outlines(b"%PDF") == [("Part I", 0, 10)]
    u = _patch(monkeypatch, [], {}, fail=True)
    assert u.extract_pdf_outlines(b"%PDF") == []          # read error → [] as before
