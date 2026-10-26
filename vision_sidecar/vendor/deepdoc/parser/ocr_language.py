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

"""Fail-closed OCR language resolution for Docling PDF conversion.

Native text is preferred when it passes a conservative quality gate. Scanned
pages are classified from their pixels with Tesseract OSD before any
language-specific OCR is selected. A bounded OCR probe plus language ID is
used only to distinguish languages sharing one script. Ambiguous results raise
``OcrLanguageReviewRequired`` before Docling conversion, so garbage OCR is not
silently indexed.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import unicodedata
from dataclasses import asdict, dataclass
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Any, Iterable

import pdfplumber
from PIL import Image


class OcrLanguageReviewRequired(RuntimeError):
    """Automatic OCR cannot make a sufficiently safe language decision."""


CANONICAL_TO_TESSERACT = {
    "en": "eng",
    "zh-Hans": "chi_sim",
    "zh-Hant": "chi_tra",
    "ru": "rus",
    "uk": "ukr",
    "bg": "bul",
    "id": "ind",
    "es": "spa",
    "vi": "vie",
    "ja": "jpn",
    "ko": "kor",
    "pt-BR": "por",
    "de": "deu",
    "fr": "fra",
    "it": "ita",
    "el": "ell",
    "hi": "hin",
    "ar": "ara",
    "tr": "tur",
    "nl": "nld",
}

LANGUAGE_ALIASES = {
    "english": "en",
    "chinese": "zh-Hans",
    "simplified chinese": "zh-Hans",
    "traditional chinese": "zh-Hant",
    "russian": "ru",
    "ukrainian": "uk",
    "bulgarian": "bg",
    "indonesian": "id",
    "indonesia": "id",
    "spanish": "es",
    "vietnamese": "vi",
    "japanese": "ja",
    "korean": "ko",
    "portuguese": "pt-BR",
    "portuguese br": "pt-BR",
    "german": "de",
    "french": "fr",
    "italian": "it",
    "greek": "el",
    "hindi": "hi",
    "arabic": "ar",
    "turkish": "tr",
    "dutch": "nl",
}

LANGUAGE_SCRIPT = {
    "en": "Latin",
    "zh-Hans": "Han",
    "zh-Hant": "Han",
    "ru": "Cyrillic",
    "uk": "Cyrillic",
    "bg": "Cyrillic",
    "id": "Latin",
    "es": "Latin",
    "vi": "Latin",
    "ja": "Japanese",
    "ko": "Korean",
    "pt-BR": "Latin",
    "de": "Latin",
    "fr": "Latin",
    "it": "Latin",
    "el": "Greek",
    "hi": "Devanagari",
    "ar": "Arabic",
    "tr": "Latin",
    "nl": "Latin",
}

SCRIPT_CANDIDATES = {
    "Latin": ("en", "id", "es", "vi", "pt-BR", "de", "fr", "it", "tr", "nl"),
    "Cyrillic": ("ru", "uk", "bg"),
    "Greek": ("el",),
    "Arabic": ("ar",),
    "Devanagari": ("hi",),
    "Han": ("zh-Hans", "zh-Hant"),
    "Japanese": ("ja",),
    "Korean": ("ko",),
}

LANGID_CODE = {
    "pt-BR": "pt",
    "zh-Hans": "zh",
    "zh-Hant": "zh",
}

OSD_SCRIPT_ALIASES = {
    "latin": "Latin",
    "cyrillic": "Cyrillic",
    "greek": "Greek",
    "arabic": "Arabic",
    "han": "Han",
    "han simplified": "Han",
    "han traditional": "Han",
    "japanese": "Japanese",
    "korean": "Korean",
    "devanagari": "Devanagari",
}


@dataclass(frozen=True)
class OcrResolution:
    language: str | None
    tesseract_languages: tuple[str, ...]
    source: str
    confidence: float
    script: str | None
    force_full_page_ocr: bool
    do_ocr: bool
    sampled_pages: tuple[int, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def normalize_language(language: Any) -> str | None:
    if not isinstance(language, str):
        return None
    value = language.strip()
    if not value:
        return None
    if value in CANONICAL_TO_TESSERACT:
        return value
    lower = value.lower().replace("_", "-")
    for canonical in CANONICAL_TO_TESSERACT:
        if canonical.lower() == lower:
            return canonical
    return LANGUAGE_ALIASES.get(lower)


def dataset_language_hint(language_hint: Any) -> str | None:
    """The OCR hint taken from a dataset's UI language.

    Fork (F-OCR-3): "Chinese" names no variant, so it must not settle simplified vs
    traditional; the alias maps it to zh-Hans, which skipped OCR_REVIEW_REQUIRED for
    every Han document of a Chinese dataset. An explicit OCR language still does.
    """
    if isinstance(language_hint, str) and language_hint.strip().lower() == "chinese":
        return None
    return normalize_language(language_hint)


def _stratified_indices(length: int, limit: int = 3) -> tuple[int, ...]:
    if length <= 0:
        return ()
    if length <= limit:
        return tuple(range(length))
    candidates = (0, length // 2, length - 1)
    return tuple(dict.fromkeys(candidates))[:limit]


def _unicode_script(char: str) -> str | None:
    codepoint = ord(char)
    if 0x3040 <= codepoint <= 0x30FF:
        return "Japanese"
    if 0xAC00 <= codepoint <= 0xD7AF or 0x1100 <= codepoint <= 0x11FF:
        return "Korean"
    if 0x4E00 <= codepoint <= 0x9FFF or 0x3400 <= codepoint <= 0x4DBF:
        return "Han"
    if 0x0400 <= codepoint <= 0x052F:
        return "Cyrillic"
    if 0x0370 <= codepoint <= 0x03FF or 0x1F00 <= codepoint <= 0x1FFF:
        return "Greek"
    if (
        0x0600 <= codepoint <= 0x06FF
        or 0x0750 <= codepoint <= 0x077F
        or 0x08A0 <= codepoint <= 0x08FF
    ):
        return "Arabic"
    if 0x0900 <= codepoint <= 0x097F:
        return "Devanagari"
    if char.isalpha() and "LATIN" in unicodedata.name(char, ""):
        return "Latin"
    return None


def detect_text_script(text: str) -> tuple[str | None, float]:
    counts: dict[str, int] = {}
    for char in text:
        script = _unicode_script(char)
        if script:
            counts[script] = counts.get(script, 0) + 1
    if not counts:
        return None, 0.0
    total = sum(counts.values())
    script, count = max(counts.items(), key=lambda item: item[1])
    # Hiragana/Katakana or Hangul is decisive even when Han characters coexist.
    if counts.get("Japanese", 0) >= 3:
        script, count = "Japanese", counts["Japanese"] + counts.get("Han", 0)
    elif counts.get("Korean", 0) >= 3:
        script, count = "Korean", counts["Korean"] + counts.get("Han", 0)
    return script, min(1.0, count / max(total, 1))


def _usable_text_layer(text: str) -> bool:
    compact = "".join(char for char in text if not char.isspace())
    if len(compact) < 40:
        return False
    replacement_count = compact.count("\ufffd") + compact.count("\x00")
    if replacement_count / len(compact) > 0.01:
        return False
    alnum = sum(char.isalnum() for char in compact)
    if alnum / len(compact) < 0.55:
        return False
    letters = [char.casefold() for char in compact if char.isalpha()]
    if len(letters) < 30 or len(set(letters)) < 8:
        return False
    return True


def _extract_native_text(
    pdf_path: Path,
    from_page: int,
    to_page: int,
) -> tuple[str, tuple[int, ...]]:
    try:
        with pdfplumber.open(pdf_path) as pdf:
            start = max(0, from_page)
            stop = min(len(pdf.pages), max(start, to_page))
            page_indices = tuple(start + index for index in _stratified_indices(stop - start))
            texts = []
            for page_index in page_indices:
                text = pdf.pages[page_index].extract_text() or ""
                if text.strip():
                    texts.append(text)
            return "\n".join(texts), tuple(page + 1 for page in page_indices)
    except Exception:
        return "", ()


@lru_cache(maxsize=16)
def _language_identifier(candidates: tuple[str, ...]):
    try:
        from py3langid.langid import LanguageIdentifier, MODEL_FILE
    except ImportError as exc:
        raise OcrLanguageReviewRequired(
            "OCR_REVIEW_REQUIRED: py3langid is unavailable; select an explicit "
            "per-document OCR language."
        ) from exc

    langid_candidates = tuple(dict.fromkeys(LANGID_CODE.get(item, item) for item in candidates))
    identifier = LanguageIdentifier.from_pickled_model(MODEL_FILE, norm_probs=True)
    identifier.set_languages(list(langid_candidates))
    return identifier


def _classify_language(
    text: str,
    script: str,
    language_hint: str | None,
) -> tuple[str, float]:
    candidates = SCRIPT_CANDIDATES.get(script, ())
    if not candidates:
        raise OcrLanguageReviewRequired(
            f"OCR_REVIEW_REQUIRED: detected script {script!r} has no configured OCR profile."
        )
    if len(candidates) == 1:
        return candidates[0], 1.0

    if script == "Han":
        if language_hint in candidates:
            return language_hint, 0.95
        raise OcrLanguageReviewRequired(
            "OCR_REVIEW_REQUIRED: Han script was detected, but simplified and "
            "traditional Chinese cannot be distinguished safely. Select a "
            "per-document OCR language."
        )

    identifier = _language_identifier(tuple(candidates))
    detected, confidence = identifier.classify(text)
    matches = [
        candidate
        for candidate in candidates
        if LANGID_CODE.get(candidate, candidate) == detected
    ]
    if not matches:
        raise OcrLanguageReviewRequired(
            f"OCR_REVIEW_REQUIRED: language detector returned unsupported language {detected!r}."
        )
    if len(matches) > 1:
        if language_hint in matches:
            return language_hint, float(confidence)
        raise OcrLanguageReviewRequired(
            "OCR_REVIEW_REQUIRED: Chinese script variant is ambiguous; select "
            "a per-document OCR language."
        )

    threshold = float(os.environ.get("RAGFLOW_OCR_LANGUAGE_MIN_CONFIDENCE", "0.70"))
    if float(confidence) < threshold:
        if language_hint == matches[0] and float(confidence) >= threshold * 0.8:
            return matches[0], float(confidence)
        raise OcrLanguageReviewRequired(
            "OCR_REVIEW_REQUIRED: automatic language confidence "
            f"{float(confidence):.3f} is below {threshold:.3f}; select a "
            "per-document OCR language."
        )
    return matches[0], float(confidence)


def _prepare_probe_image(image: Image.Image) -> Image.Image:
    probe = image.convert("RGB")
    if probe.width < 1600:
        scale = 1600 / max(probe.width, 1)
        probe = probe.resize(
            (1600, max(1, int(probe.height * scale))),
            Image.Resampling.LANCZOS,
        )
    return probe


def _run_tesseract(image: Image.Image, arguments: Iterable[str]) -> tuple[str, str]:
    command = os.environ.get("TESSERACT_CMD", "tesseract")
    if not shutil.which(command):
        raise OcrLanguageReviewRequired(
            "OCR_REVIEW_REQUIRED: Tesseract CLI is unavailable; select an "
            "explicit language after installing the configured OCR runtime."
        )

    image_buffer = BytesIO()
    _prepare_probe_image(image).save(image_buffer, format="PNG")
    try:
        completed = subprocess.run(
            [command, "stdin", "stdout", *arguments],
            input=image_buffer.getvalue(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=float(os.environ.get("RAGFLOW_OCR_PROBE_TIMEOUT_SECONDS", "90")),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise OcrLanguageReviewRequired(
            f"OCR_REVIEW_REQUIRED: Tesseract probe failed: {exc}"
        ) from exc

    stdout = completed.stdout.decode("utf-8", errors="replace")
    stderr = completed.stderr.decode("utf-8", errors="replace")
    if completed.returncode != 0:
        raise OcrLanguageReviewRequired(
            "OCR_REVIEW_REQUIRED: Tesseract probe failed: "
            + (stderr.strip() or f"exit status {completed.returncode}")
        )
    return stdout, stderr


def _detect_image_script(
    images: list[Image.Image],
) -> tuple[str, float, tuple[int, ...]]:
    sampled = _stratified_indices(len(images))
    votes: dict[str, float] = {}
    confidences: dict[str, list[float]] = {}

    for image_index in sampled:
        try:
            stdout, stderr = _run_tesseract(images[image_index], ("--psm", "0"))
        except OcrLanguageReviewRequired:
            continue
        report = f"{stdout}\n{stderr}"
        script_match = re.search(r"Script:\s*([^\r\n]+)", report, re.IGNORECASE)
        confidence_match = re.search(
            r"Script confidence:\s*([0-9.]+)",
            report,
            re.IGNORECASE,
        )
        if not script_match:
            continue
        script = OSD_SCRIPT_ALIASES.get(script_match.group(1).strip().lower())
        if not script:
            continue
        confidence = float(confidence_match.group(1)) if confidence_match else 0.0
        weight = max(confidence, 0.1)
        votes[script] = votes.get(script, 0.0) + weight
        confidences.setdefault(script, []).append(confidence)

    if not votes:
        raise OcrLanguageReviewRequired(
            "OCR_REVIEW_REQUIRED: no script could be detected from the sampled "
            "pages; select a per-document OCR language."
        )

    ranked = sorted(votes.items(), key=lambda item: item[1], reverse=True)
    top_script, top_weight = ranked[0]
    if len(ranked) > 1 and ranked[1][1] / max(top_weight, 0.1) >= 0.35:
        raise OcrLanguageReviewRequired(
            "OCR_REVIEW_REQUIRED: sampled pages contain conflicting scripts "
            f"({top_script}, {ranked[1][0]}); select a per-document language."
        )

    confidence = sum(confidences[top_script]) / len(confidences[top_script])
    threshold = float(os.environ.get("RAGFLOW_OCR_SCRIPT_MIN_CONFIDENCE", "0.50"))
    if confidence < threshold:
        raise OcrLanguageReviewRequired(
            "OCR_REVIEW_REQUIRED: script confidence "
            f"{confidence:.3f} is below {threshold:.3f}; select a per-document "
            "OCR language."
        )
    return top_script, confidence, tuple(index + 1 for index in sampled)


def _render_document_samples(
    pdf_path: Path,
) -> tuple[list[Image.Image], tuple[int, ...]]:
    """Render independent high-resolution document samples for OCR detection.

    RAGFlow parses PDFs in small page tasks, and a task can contain only a
    sparse cover page. These images are deliberately separate from the parser's
    page slice: they improve document-level language detection without changing
    region detection, crop geometry, or ``page_images``.
    """

    try:
        configured_resolution = int(
            os.environ.get("RAGFLOW_OCR_DETECTION_DPI", "240")
        )
    except ValueError:
        configured_resolution = 240
    resolution = max(150, min(400, configured_resolution))
    try:
        with pdfplumber.open(pdf_path) as pdf:
            indices = _stratified_indices(len(pdf.pages))
            images = [
                pdf.pages[index]
                .to_image(resolution=resolution, antialias=True)
                .original.copy()
                for index in indices
            ]
            return images, tuple(index + 1 for index in indices)
    except Exception as exc:
        raise OcrLanguageReviewRequired(
            "OCR_REVIEW_REQUIRED: high-resolution document samples could not "
            f"be rendered for script detection: {exc}"
        ) from exc


def _detect_document_script(
    *,
    pdf_path: Path,
    page_images: list[Image.Image],
    from_page: int,
) -> tuple[
    str,
    float,
    list[Image.Image],
    tuple[int, ...],
    tuple[int, ...],
]:
    """Detect script locally, then fall back to stratified document samples.

    Returns the script/confidence, the images used, relative 1-based indices
    into those images, and absolute 1-based PDF page numbers.
    """

    try:
        script, confidence, relative_pages = _detect_image_script(page_images)
        absolute_pages = tuple(
            from_page + relative_page for relative_page in relative_pages
        )
        return (
            script,
            confidence,
            page_images,
            relative_pages,
            absolute_pages,
        )
    except OcrLanguageReviewRequired:
        document_images, document_pages = _render_document_samples(pdf_path)
        script, confidence, relative_pages = _detect_image_script(document_images)
        absolute_pages = tuple(
            document_pages[relative_page - 1] for relative_page in relative_pages
        )
        return (
            script,
            confidence,
            document_images,
            relative_pages,
            absolute_pages,
        )


def _probe_text_for_script(
    images: list[Image.Image],
    sampled_pages: tuple[int, ...],
    script: str,
    language_hint: str | None,
) -> str:
    candidates = SCRIPT_CANDIDATES[script]
    probe_language = (
        language_hint
        if language_hint in candidates
        else candidates[0]
    )
    tesseract_language = CANONICAL_TO_TESSERACT[probe_language]
    texts = []
    for page_no in sampled_pages:
        stdout, _ = _run_tesseract(
            images[page_no - 1],
            ("-l", tesseract_language, "--psm", "6"),
        )
        if stdout.strip():
            texts.append(stdout)
    text = "\n".join(texts)
    if not _usable_text_layer(text):
        raise OcrLanguageReviewRequired(
            "OCR_REVIEW_REQUIRED: the script probe did not produce enough "
            "stable text to identify a language; select a per-document OCR language."
        )
    return text


def _ocr_mean_confidence(
    images: list[Image.Image],
    sampled_pages: tuple[int, ...],
    language: str,
) -> float:
    """Mean Tesseract word confidence of the sampled pages read as ``language`` alone.

    Fork (F-OCR-1): the comparative signal for an image-script override. Pages read
    in the language they are really written in score clearly higher than the same
    pages read in a wrong script's model.
    """
    tesseract_language = CANONICAL_TO_TESSERACT[language]
    confidences: list[float] = []
    for page_no in sampled_pages:
        stdout, _ = _run_tesseract(images[page_no - 1], ("-l", tesseract_language, "--psm", "6", "tsv"))
        for line in stdout.splitlines()[1:]:
            fields = line.split("\t")
            if len(fields) < 12 or not fields[11].strip():
                continue
            try:
                confidence = float(fields[10])
            except ValueError:
                continue
            if confidence >= 0:
                confidences.append(confidence)
    return sum(confidences) / len(confidences) if confidences else 0.0


def _tesseract_languages(language: str) -> tuple[str, ...]:
    primary = CANONICAL_TO_TESSERACT[language]
    if primary == "eng":
        return (primary,)
    return (primary, "eng")


def resolve_ocr_language(
    *,
    pdf_path: str | Path,
    page_images: list[Image.Image],
    config: dict[str, Any] | None,
    language_hint: str | None,
    from_page: int,
    to_page: int,
) -> OcrResolution:
    """Resolve a Docling OCR profile without changing page images or geometry."""

    normalized_config = config if isinstance(config, dict) else {}
    mode = str(normalized_config.get("mode") or "auto").lower()
    scan_policy = str(normalized_config.get("scan_policy") or "auto").lower()
    hint = dataset_language_hint(language_hint)

    if scan_policy == "never":
        return OcrResolution(
            language=None,
            tesseract_languages=(),
            source="disabled",
            confidence=1.0,
            script=None,
            force_full_page_ocr=False,
            do_ocr=False,
        )

    if mode == "explicit":
        languages = normalized_config.get("languages") or []
        language = normalize_language(languages[0] if languages else None)
        if not language:
            raise OcrLanguageReviewRequired(
                "OCR_REVIEW_REQUIRED: explicit OCR mode requires a supported "
                "per-document language."
            )
        return OcrResolution(
            language=language,
            tesseract_languages=_tesseract_languages(language),
            source="explicit",
            confidence=1.0,
            script=LANGUAGE_SCRIPT[language],
            force_full_page_ocr=scan_policy == "force",
            do_ocr=True,
        )

    native_text, sampled_pages = _extract_native_text(
        Path(pdf_path),
        from_page,
        to_page,
    )
    if _usable_text_layer(native_text):
        text_script, text_script_confidence = detect_text_script(native_text)
        if not text_script:
            raise OcrLanguageReviewRequired(
                "OCR_REVIEW_REQUIRED: the PDF text layer is present but its "
                "script is not supported; select a per-document OCR language."
            )
        text_language, text_language_confidence = _classify_language(
            native_text,
            text_script,
            hint,
        )

        # A corrupt pre-existing OCR layer can look statistically valid while
        # containing Latin lookalikes for Cyrillic or Greek glyphs. Compare it
        # with the rendered page itself before trusting it. If OSD cannot make a
        # decision, the high-quality native layer remains the conservative
        # fallback; a decisive script mismatch forces image OCR.
        image_detection = None
        if page_images:
            try:
                image_detection = _detect_document_script(
                    pdf_path=Path(pdf_path),
                    page_images=page_images,
                    from_page=from_page,
                )
            except OcrLanguageReviewRequired:
                image_detection = None
        if image_detection and image_detection[0] != text_script:
            (
                image_script,
                image_script_confidence,
                detection_images,
                relative_samples,
                absolute_samples,
            ) = image_detection
            candidates = SCRIPT_CANDIDATES.get(image_script, ())
            if len(candidates) == 1:
                image_language = candidates[0]
                image_language_confidence = 1.0
            elif image_script == "Han" and hint in candidates:
                image_language, image_language_confidence = hint, 0.95
            elif image_script == "Han":
                raise OcrLanguageReviewRequired(
                    "OCR_REVIEW_REQUIRED: Han script was detected, but "
                    "simplified and traditional Chinese cannot be distinguished "
                    "safely. Select a per-document OCR language."
                )
            else:
                probe_text = _probe_text_for_script(
                    detection_images,
                    relative_samples,
                    image_script,
                    hint,
                )
                image_language, image_language_confidence = _classify_language(
                    probe_text,
                    image_script,
                    hint,
                )
            # Fork (F-OCR-1): OSD alone named Arabic on English books (confidence >= 1.0 on
            # one sample) and discarded a correct text layer. The override needs a second,
            # comparative signal: the sampled pages must read better in the detected
            # language than in the text layer's language.
            try:
                claimed_quality = _ocr_mean_confidence(detection_images, relative_samples, image_language)
                native_quality = _ocr_mean_confidence(detection_images, relative_samples, text_language)
            except OcrLanguageReviewRequired as exc:
                claimed_quality, native_quality = 0.0, 0.0
                logging.warning("OCR: image-script override could not be corroborated (%s); keeping the text layer", exc)
            if claimed_quality > native_quality:
                return OcrResolution(
                    language=image_language,
                    tesseract_languages=_tesseract_languages(image_language),
                    source="image_script_override",
                    confidence=min(
                        image_script_confidence,
                        image_language_confidence,
                    ),
                    script=image_script,
                    force_full_page_ocr=True,
                    do_ocr=True,
                    sampled_pages=absolute_samples,
                )
            logging.warning(
                "OCR: OSD named %s (confidence %.2f, pages %s) but the pages read better as %s "
                "(word confidence %.1f vs %.1f as %s); keeping the text layer",
                image_script, image_script_confidence, absolute_samples, text_language,
                native_quality, claimed_quality, image_language,
            )

        return OcrResolution(
            language=text_language,
            tesseract_languages=_tesseract_languages(text_language),
            source="native_text",
            confidence=min(text_script_confidence, text_language_confidence),
            script=text_script,
            force_full_page_ocr=scan_policy == "force",
            do_ocr=True,
            sampled_pages=sampled_pages,
        )

    if not page_images:
        raise OcrLanguageReviewRequired(
            "OCR_REVIEW_REQUIRED: scanned pages could not be rendered for "
            "automatic script detection; select a per-document OCR language."
        )

    (
        script,
        script_confidence,
        detection_images,
        relative_samples,
        absolute_samples,
    ) = _detect_document_script(
        pdf_path=Path(pdf_path),
        page_images=page_images,
        from_page=from_page,
    )
    if len(SCRIPT_CANDIDATES.get(script, ())) == 1:
        language = SCRIPT_CANDIDATES[script][0]
        language_confidence = 1.0
    elif script == "Han" and hint in SCRIPT_CANDIDATES[script]:
        language, language_confidence = hint, 0.95
    elif script == "Han":
        raise OcrLanguageReviewRequired(
            "OCR_REVIEW_REQUIRED: Han script was detected, but simplified and "
            "traditional Chinese cannot be distinguished safely. Select a "
            "per-document OCR language."
        )
    else:
        probe_text = _probe_text_for_script(
            detection_images,
            relative_samples,
            script,
            hint,
        )
        language, language_confidence = _classify_language(
            probe_text,
            script,
            hint,
        )

    return OcrResolution(
        language=language,
        tesseract_languages=_tesseract_languages(language),
        source="image_script",
        confidence=min(script_confidence, language_confidence),
        script=script,
        force_full_page_ocr=True,
        do_ocr=True,
        sampled_pages=absolute_samples,
    )
