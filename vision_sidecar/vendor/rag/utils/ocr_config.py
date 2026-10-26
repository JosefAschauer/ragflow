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

"""Resolve dataset OCR defaults and document-scoped overrides.

OCR configuration is deliberately independent of a concrete OCR engine.
Engine-specific language names are resolved only inside the selected parser.
This keeps persisted parser configuration portable across Docling and future
OCR-capable parsers.
"""

from __future__ import annotations

import logging
from copy import deepcopy
from typing import Any


DEFAULT_OCR_CONFIG: dict[str, Any] = {
    "mode": "auto",
    "languages": [],
    "scan_policy": "auto",
}


def normalize_ocr_config(config: Any) -> dict[str, Any]:
    """Return the stable engine-neutral OCR configuration shape."""

    raw = config if isinstance(config, dict) else {}
    mode = str(raw.get("mode") or "auto").strip().lower()
    if mode not in {"auto", "explicit", "inherit"}:
        # Fork (F-OCR-4): a stored or API-supplied value the validator never saw (legacy
        # rows) still falls back to auto, but visibly.
        logging.warning("OCR config: unknown mode %r treated as 'auto'", raw.get("mode"))
        mode = "auto"

    languages = raw.get("languages")
    if not isinstance(languages, list):
        languages = []
    normalized_languages: list[str] = []
    for language in languages:
        if not isinstance(language, str):
            continue
        language = language.strip()
        if language and language not in normalized_languages:
            normalized_languages.append(language)

    scan_policy = str(raw.get("scan_policy") or "auto").strip().lower()
    if scan_policy not in {"auto", "force", "never"}:
        logging.warning("OCR config: unknown scan_policy %r treated as 'auto'", raw.get("scan_policy"))
        scan_policy = "auto"

    return {
        "mode": mode,
        "languages": normalized_languages,
        "scan_policy": scan_policy,
    }


def resolve_ocr_config(
    document_parser_config: Any,
    dataset_parser_config: Any = None,
) -> dict[str, Any]:
    """Resolve document override -> dataset default -> document snapshot.

    Documents historically snapshot the complete dataset parser configuration
    at upload time. ``ocr_override`` is therefore a separate field: without it,
    an old snapshot would be indistinguishable from an intentional per-document
    choice and later dataset OCR changes could never take effect.
    """

    document_config = document_parser_config if isinstance(document_parser_config, dict) else {}
    dataset_config = dataset_parser_config if isinstance(dataset_parser_config, dict) else {}

    override = document_config.get("ocr_override")
    if isinstance(override, dict):
        normalized_override = normalize_ocr_config(override)
        if normalized_override["mode"] != "inherit":
            normalized_override["source"] = "document_override"
            return normalized_override

    dataset_ocr = dataset_config.get("ocr")
    if isinstance(dataset_ocr, dict):
        normalized_dataset = normalize_ocr_config(dataset_ocr)
        if normalized_dataset["mode"] == "inherit":
            normalized_dataset["mode"] = "auto"
        normalized_dataset["source"] = "dataset"
        return normalized_dataset

    snapshot_ocr = document_config.get("ocr")
    if isinstance(snapshot_ocr, dict):
        normalized_snapshot = normalize_ocr_config(snapshot_ocr)
        if normalized_snapshot["mode"] == "inherit":
            normalized_snapshot["mode"] = "auto"
        normalized_snapshot["source"] = "document_snapshot"
        return normalized_snapshot

    resolved = deepcopy(DEFAULT_OCR_CONFIG)
    resolved["source"] = "default"
    return resolved


def merge_ocr_parser_config_from_kb(
    task: dict[str, Any],
    parser_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Attach the effective OCR config to the runtime parser snapshot.

    The input task and both persisted parser configurations remain untouched.
    """

    document_config = task.get("parser_config") or {}
    runtime_config = dict(parser_config if parser_config is not None else document_config)
    runtime_config["ocr"] = resolve_ocr_config(
        document_config,
        task.get("kb_parser_config") or {},
    )
    return runtime_config


def document_ocr_override_changed(
    old_parser_config: Any,
    submitted_parser_config: Any,
) -> bool:
    """Return whether a submitted document override changes parse output.

    An absent historical override is semantically the same as ``inherit``.
    The submitted parser config is intentionally inspected only when it
    contains ``ocr_override`` so unrelated parser edits do not force a reparse.
    """

    new_config = submitted_parser_config if isinstance(submitted_parser_config, dict) else {}
    if "ocr_override" not in new_config:
        return False

    old_config = old_parser_config if isinstance(old_parser_config, dict) else {}
    inherited = {"mode": "inherit", "languages": [], "scan_policy": "auto"}
    old_override = old_config.get("ocr_override")
    new_override = new_config.get("ocr_override")
    return normalize_ocr_config(
        old_override if isinstance(old_override, dict) else inherited
    ) != normalize_ocr_config(
        new_override if isinstance(new_override, dict) else inherited
    )
