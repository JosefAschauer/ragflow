import json
import re
from pathlib import Path

import pytest

from deepdoc.parser import paddleocr_parser
from deepdoc.parser.paddleocr_parser import (
    PaddleOCRConfig,
    PaddleOCRParser,
    SUPPORTED_PADDLEOCR_ALGORITHMS,
)


REPO_ROOT = Path(__file__).resolve().parents[4]


def test_ppocrv6_is_supported_as_paddleocr_algorithm():
    config = PaddleOCRConfig.from_dict({"algorithm": "PP-OCRv6"})

    assert config.algorithm == "PP-OCRv6"
    assert "PP-OCRv6" in SUPPORTED_PADDLEOCR_ALGORITHMS
    # v0.27.2 maps pipeline fields uniformly for every algorithm (no per-algorithm
    # table whose missing entry silently dropped PP-OCRv6's configured fields).
    parser = PaddleOCRParser(base_url="https://example.test/api", algorithm="PP-OCRv6")
    payload = parser._build_payload(
        PaddleOCRConfig.from_dict({"algorithm": "PP-OCRv6", "algorithm_config": {"use_doc_unwarping": True}})
    )
    assert payload.get("useDocUnwarping") is True


def test_unknown_paddleocr_algorithm_is_rejected():
    with pytest.raises(ValueError, match="Unsupported algorithm: PP-OCRv7"):
        PaddleOCRConfig.from_dict({"algorithm": "PP-OCRv7"})


def test_ppocrv6_uses_existing_layout_response_adapter(monkeypatch):
    # Signature and tag format follow the async-Job-API parser (#15967+):
    # base_url kwarg, integer floor-scaled bbox tags.
    parser = PaddleOCRParser(base_url="https://example.test/api", algorithm="PP-OCRv6")

    result = {
        "layoutParsingResults": [
            {
                "prunedResult": {
                    "parsing_res_list": [
                        {
                            "block_content": "Invoice total <img src=\"ignored.png\"/>",
                            "block_label": "text",
                            "block_bbox": [20, 40, 120, 80],
                        }
                    ]
                }
            }
        ]
    }

    monkeypatch.setattr(paddleocr_parser, "extract_pdf_outlines", lambda _: [])
    monkeypatch.setattr(PaddleOCRParser, "__images__", lambda *args, **kwargs: None)
    monkeypatch.setattr(PaddleOCRParser, "_send_request", lambda *args, **kwargs: result)

    sections, tables = parser.parse_pdf("ignored.pdf", binary=b"%PDF", parse_method="raw")

    assert tables == []
    # _normalize_bbox yields floats, so floor division keeps float form here.
    # v0.27.2 (#19011) strips block content after removing <img> tags.
    assert sections == [("Invoice total", "@@1\t10.0\t60.0\t20.0\t40.0##")]


def test_ppocrv6_uses_paddlex_ocr_response_adapter(monkeypatch):
    """PP-OCRv6 responds with ocrResults (text recognition only); the parser
    must fall back to that shape. The fallback emits (text, tag) 2-tuples for
    every parse_method under the async-Job-API parser — pin the current
    upstream contract."""
    parser = PaddleOCRParser(base_url="https://example.test/ocr", algorithm="PP-OCRv6")

    result = {
        "ocrResults": [
            {
                "prunedResult": {
                    "rec_texts": ["Invoice", "total"],
                    "rec_boxes": [[20, 40, 120, 80], [130, 40, 200, 80]],
                }
            }
        ]
    }

    monkeypatch.setattr(paddleocr_parser, "extract_pdf_outlines", lambda _: [])
    monkeypatch.setattr(PaddleOCRParser, "__images__", lambda *args, **kwargs: None)
    monkeypatch.setattr(PaddleOCRParser, "_send_request", lambda *args, **kwargs: result)

    sections, tables = parser.parse_pdf("ignored.pdf", binary=b"%PDF", parse_method="pipeline")

    assert tables == []
    assert sections == [
        ("Invoice", "@@1\t10\t60\t20\t40##"),
        ("total", "@@1\t65\t100\t20\t40##"),
    ]


def test_ppocrv6_is_exposed_in_paddleocr_catalogs_and_ui_options():
    paddleocr_catalog = json.loads((REPO_ROOT / "conf/models/paddleocr.json").read_text())
    baidu_catalog = json.loads((REPO_ROOT / "conf/models/baidu.json").read_text())
    provider_modal = (
        REPO_ROOT
        / "web/src/pages/user-setting/setting-model/provider-schema/field-config/provider-config-map.ts"
    ).read_text()
    parser_options = (REPO_ROOT / "web/src/components/paddleocr-options-form-field.tsx").read_text()

    paddleocr_model = next(model for model in paddleocr_catalog["models"] if model["name"] == "PP-OCRv6")
    baidu_model = next(model for model in baidu_catalog["models"] if model["name"] == "PP-OCRv6")

    assert [model["name"] for model in paddleocr_catalog["models"]].count("PP-OCRv6") == 1
    assert paddleocr_model["model_types"] == ["ocr"]
    assert baidu_model["model_types"] == ["ocr"]
    assert re.search(r"\{\s*label:\s*['\"]PP-OCRv6['\"],\s*value:\s*['\"]PP-OCRv6['\"]\s*\}", provider_modal)
    assert re.search(r"buildOptions\(\[[^\]]*['\"]PaddleOCR-VL['\"][^\]]*['\"]PP-OCRv6['\"]", parser_options, re.DOTALL)
