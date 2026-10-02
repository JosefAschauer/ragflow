from rag.utils.ocr_config import (
    document_ocr_override_changed,
    merge_ocr_parser_config_from_kb,
    resolve_ocr_config,
)


def test_document_ocr_override_wins_without_mutating_persisted_configs():
    document = {
        "layout_recognize": "Docling",
        "ocr": {"mode": "auto", "languages": [], "scan_policy": "auto"},
        "ocr_override": {
            "mode": "explicit",
            "languages": ["ru"],
            "scan_policy": "force",
        },
    }
    dataset = {
        "ocr": {
            "mode": "explicit",
            "languages": ["zh-Hans"],
            "scan_policy": "auto",
        }
    }

    resolved = resolve_ocr_config(document, dataset)

    assert resolved == {
        "mode": "explicit",
        "languages": ["ru"],
        "scan_policy": "force",
        "source": "document_override",
    }
    assert document["ocr"]["mode"] == "auto"
    assert dataset["ocr"]["languages"] == ["zh-Hans"]


def test_inherit_uses_current_dataset_config_before_document_snapshot():
    task = {
        "parser_config": {
            "ocr": {
                "mode": "explicit",
                "languages": ["en"],
                "scan_policy": "auto",
            },
            "ocr_override": {
                "mode": "inherit",
                "languages": [],
                "scan_policy": "auto",
            },
        },
        "kb_parser_config": {
            "ocr": {
                "mode": "explicit",
                "languages": ["el"],
                "scan_policy": "force",
            }
        },
    }

    merged = merge_ocr_parser_config_from_kb(task)

    assert merged["ocr"] == {
        "mode": "explicit",
        "languages": ["el"],
        "scan_policy": "force",
        "source": "dataset",
    }
    assert task["parser_config"]["ocr"]["languages"] == ["en"]


def test_absent_ocr_configuration_defaults_to_fail_closed_auto_mode():
    assert resolve_ocr_config({}, {}) == {
        "mode": "auto",
        "languages": [],
        "scan_policy": "auto",
        "source": "default",
    }


def test_document_override_change_requires_reparse_but_initial_inherit_does_not():
    old = {"layout_recognize": "Docling"}
    inherit = {
        "layout_recognize": "Docling",
        "ocr_override": {
            "mode": "inherit",
            "languages": [],
            "scan_policy": "auto",
        },
    }
    russian = {
        "ocr_override": {
            "mode": "explicit",
            "languages": ["ru"],
            "scan_policy": "force",
        }
    }

    assert document_ocr_override_changed(old, inherit) is False
    assert document_ocr_override_changed(old, russian) is True
    assert document_ocr_override_changed(russian, russian) is False
    assert document_ocr_override_changed(russian, {"chunk_token_num": 512}) is False
