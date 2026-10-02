import sys
import types

import pytest

sys.modules.setdefault("xgboost", types.ModuleType("xgboost"))

from rag.app import naive


class _FailingDoclingParser:
    def check_installation(self):
        return True

    def parse_pdf(self, **kwargs):
        raise RuntimeError(
            "Input document an Heinz Beilhardt 2012-01-04.pdf is not valid."
        )


class _BoomDoclingParser:
    def check_installation(self):
        return True

    def parse_pdf(self, **kwargs):
        raise RuntimeError("unexpected parser failure")


class _CapturingDoclingParser:
    def __init__(self):
        self.kwargs = None

    def check_installation(self):
        return True

    def parse_pdf(self, **kwargs):
        self.kwargs = kwargs
        return [("ocr", "")], []


def test_by_docling_falls_back_to_mineru(monkeypatch):
    callback_messages = []
    fallback_parser = object()

    monkeypatch.setattr(naive, "DoclingParser", _FailingDoclingParser)

    def _fake_mineru(*args, **kwargs):
        return [("section", "")], [], fallback_parser

    def _fake_paddleocr(*args, **kwargs):
        raise AssertionError("PaddleOCR fallback should not run when MinerU succeeds")

    monkeypatch.setattr(naive, "by_mineru", _fake_mineru)
    monkeypatch.setattr(naive, "by_paddleocr", _fake_paddleocr)

    sections, tables, parser = naive.by_docling(
        "an Heinz Beilhardt 2012-01-04.pdf",
        binary=b"%PDF-1.7",
        tenant_id="tenant-1",
        callback=lambda *args, **kwargs: callback_messages.append((args, kwargs)),
    )

    assert sections == [("section", "")]
    assert tables == []
    assert parser is fallback_parser
    assert any(
        kwargs.get("msg") == "[Docling] PDF rejected as invalid, trying OCR parser fallback..."
        for _, kwargs in callback_messages
    )
    assert any(
        kwargs.get("msg") == "[Docling] Fallback parser engaged: MinerU"
        for _, kwargs in callback_messages
    )


def test_by_docling_falls_back_to_paddleocr_when_mineru_missing(monkeypatch):
    fallback_parser = object()

    monkeypatch.setattr(naive, "DoclingParser", _FailingDoclingParser)
    monkeypatch.setattr(naive, "by_mineru", lambda *args, **kwargs: (None, None, None))
    monkeypatch.setattr(
        naive,
        "by_paddleocr",
        lambda *args, **kwargs: ([("ocr", "")], [], fallback_parser),
    )

    sections, tables, parser = naive.by_docling(
        "scan.pdf",
        binary=b"%PDF-1.7",
        tenant_id="tenant-1",
    )

    assert sections == [("ocr", "")]
    assert tables == []
    assert parser is fallback_parser


def test_by_docling_keeps_non_invalid_errors(monkeypatch):
    monkeypatch.setattr(naive, "DoclingParser", _BoomDoclingParser)

    with pytest.raises(RuntimeError, match="unexpected parser failure"):
        naive.by_docling(
            "scan.pdf",
            binary=b"%PDF-1.7",
            tenant_id="tenant-1",
        )


def test_by_docling_forwards_engine_neutral_ocr_config(monkeypatch):
    parser = _CapturingDoclingParser()
    monkeypatch.setattr(naive, "DoclingParser", lambda: parser)
    ocr = {
        "mode": "explicit",
        "languages": ["ru"],
        "scan_policy": "force",
    }

    sections, tables, returned_parser = naive.by_docling(
        "scan.pdf",
        binary=b"%PDF-1.7",
        lang="Russian",
        parser_config={"ocr": ocr},
    )

    assert sections == [("ocr", "")]
    assert tables == []
    assert returned_parser is parser
    assert parser.kwargs["lang"] == "Russian"
    assert parser.kwargs["ocr_config"] is ocr
