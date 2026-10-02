"""Doc-type-aware element grouping (inv-147, finding #3): chunk_token_num==0 (atomic /
grouping mode) must only survive for a document that will actually be grouped — a Docling PDF
that stamped reading-order ordinals. Every text-born type, and any non-Docling PDF parse
(MinerU/PaddleOCR, incl. a Docling->OCR fallback), must fall back to a real chunk size so it
is not fragmented into un-regroupable atoms.

See docs/develop/vision_rag_grouping_doctype_aware_DESIGN.md.
"""
import sys
import types

import pytest

sys.modules.setdefault("xgboost", types.ModuleType("xgboost"))

from rag.app import naive

DEFAULT = naive.DEFAULT_NONGROUPING_CHUNK_TOKEN_NUM


def test_default_is_the_product_chunk_size():
    # Pins the fallback value: the pre-grouping UI default, not the 128 programmatic default.
    assert DEFAULT == 512


# --- text-born clamp -------------------------------------------------------------------

@pytest.mark.parametrize("name", ["book.epub", "notes.txt", "paper.docx", "legacy.doc", "page.html", "page.htm", "guide.md", "data.json", "data.jsonl"])
def test_textborn_zero_is_clamped(name):
    cfg = {"chunk_token_num": 0}
    naive._clamp_nongrouping_chunk_token_num(cfg, name)
    assert cfg["chunk_token_num"] == DEFAULT, f"{name}: atomic 0 would fragment a text-born doc"


def test_textborn_negative_is_clamped():
    cfg = {"chunk_token_num": -1}
    naive._clamp_nongrouping_chunk_token_num(cfg, "book.epub")
    assert cfg["chunk_token_num"] == DEFAULT


def test_textborn_normal_size_is_untouched():
    cfg = {"chunk_token_num": 256}
    naive._clamp_nongrouping_chunk_token_num(cfg, "book.epub")
    assert cfg["chunk_token_num"] == 256


def test_textborn_missing_key_is_untouched():
    # Missing key is the legacy programmatic default (128), a different case from an
    # explicit atomic 0; the clamp must not invent a value where none was set.
    cfg = {}
    naive._clamp_nongrouping_chunk_token_num(cfg, "book.epub")
    assert "chunk_token_num" not in cfg


@pytest.mark.parametrize("name", ["scan.pdf", "table.csv", "sheet.xlsx", "sheet.xls"])
def test_pdf_and_spreadsheet_zero_is_left_for_their_branch(name):
    # PDF is resolved on real parse output; csv/xlsx set 0 themselves for table atomization.
    cfg = {"chunk_token_num": 0}
    naive._clamp_nongrouping_chunk_token_num(cfg, name)
    assert cfg["chunk_token_num"] == 0


# --- PDF atomic gate on real parse output ----------------------------------------------

class _ParserWithOrdinals:
    section_flow_ords = [0, 1, 2]


class _ParserEmptyOrdinals:
    section_flow_ords = []


class _ParserNoOrdinals:
    """A non-Docling parser (MinerU/PaddleOCR fallback) — no section_flow_ords attribute."""


def test_pdf_zero_survives_only_with_docling_ordinals():
    cfg = {"chunk_token_num": 0}
    naive._resolve_pdf_atomic_chunk_token_num(cfg, _ParserWithOrdinals())
    assert cfg["chunk_token_num"] == 0


def test_pdf_zero_without_ordinals_is_clamped():
    # Docling->MinerU/PaddleOCR fallback, or DeepDOC: no ordinals stamped, nothing to regroup.
    cfg = {"chunk_token_num": 0}
    naive._resolve_pdf_atomic_chunk_token_num(cfg, _ParserNoOrdinals())
    assert cfg["chunk_token_num"] == DEFAULT


def test_pdf_zero_with_empty_ordinals_is_clamped():
    cfg = {"chunk_token_num": 0}
    naive._resolve_pdf_atomic_chunk_token_num(cfg, _ParserEmptyOrdinals())
    assert cfg["chunk_token_num"] == DEFAULT


def test_pdf_normal_size_is_untouched_regardless_of_parser():
    for parser in (_ParserWithOrdinals(), _ParserNoOrdinals()):
        cfg = {"chunk_token_num": 512}
        naive._resolve_pdf_atomic_chunk_token_num(cfg, parser)
        assert cfg["chunk_token_num"] == 512
