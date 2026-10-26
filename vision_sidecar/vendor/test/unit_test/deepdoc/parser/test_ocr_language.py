from PIL import Image
import pytest

from deepdoc.parser import ocr_language


def _image():
    return Image.new("RGB", (800, 1100), "white")


def test_explicit_russian_resolution_needs_no_detection(monkeypatch, tmp_path):
    monkeypatch.setattr(
        ocr_language,
        "_extract_native_text",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("explicit language must bypass automatic detection")
        ),
    )

    resolved = ocr_language.resolve_ocr_language(
        pdf_path=tmp_path / "scan.pdf",
        page_images=[_image()],
        config={
            "mode": "explicit",
            "languages": ["ru"],
            "scan_policy": "force",
        },
        language_hint="English",
        from_page=0,
        to_page=1,
    )

    assert resolved.language == "ru"
    assert resolved.tesseract_languages == ("rus", "eng")
    assert resolved.force_full_page_ocr is True
    assert resolved.source == "explicit"


def test_scanned_cyrillic_uses_osd_then_language_id(monkeypatch, tmp_path):
    monkeypatch.setattr(
        ocr_language,
        "_extract_native_text",
        lambda *args, **kwargs: ("", ()),
    )
    monkeypatch.setattr(
        ocr_language,
        "_detect_image_script",
        lambda images: ("Cyrillic", 0.94, (1,)),
    )
    monkeypatch.setattr(
        ocr_language,
        "_probe_text_for_script",
        lambda *args, **kwargs: "Это достаточно длинный русский текст для определения языка.",
    )
    monkeypatch.setattr(
        ocr_language,
        "_classify_language",
        lambda text, script, hint: ("ru", 0.91),
    )

    resolved = ocr_language.resolve_ocr_language(
        pdf_path=tmp_path / "scan.pdf",
        page_images=[_image()],
        config={"mode": "auto", "languages": [], "scan_policy": "auto"},
        language_hint="English",
        from_page=12,
        to_page=13,
    )

    assert resolved.language == "ru"
    assert resolved.script == "Cyrillic"
    assert resolved.source == "image_script"
    assert resolved.sampled_pages == (13,)
    assert resolved.force_full_page_ocr is True


def test_ambiguous_han_without_dataset_hint_fails_closed(monkeypatch, tmp_path):
    monkeypatch.setattr(
        ocr_language,
        "_extract_native_text",
        lambda *args, **kwargs: ("", ()),
    )
    monkeypatch.setattr(
        ocr_language,
        "_detect_image_script",
        lambda images: ("Han", 0.96, (1,)),
    )

    with pytest.raises(
        ocr_language.OcrLanguageReviewRequired,
        match="simplified and traditional Chinese",
    ):
        ocr_language.resolve_ocr_language(
            pdf_path=tmp_path / "scan.pdf",
            page_images=[_image()],
            config={"mode": "auto", "languages": [], "scan_policy": "auto"},
            language_hint="English",
            from_page=0,
            to_page=1,
        )


def test_conflicting_sampled_scripts_fail_closed(monkeypatch):
    reports = iter(
        [
            ("Script: Cyrillic\nScript confidence: 4.0", ""),
            ("Script: Arabic\nScript confidence: 3.0", ""),
            ("Script: Cyrillic\nScript confidence: 4.0", ""),
        ]
    )
    monkeypatch.setattr(
        ocr_language,
        "_run_tesseract",
        lambda image, arguments: next(reports),
    )

    with pytest.raises(
        ocr_language.OcrLanguageReviewRequired,
        match="conflicting scripts",
    ):
        ocr_language._detect_image_script([_image(), _image(), _image()])


def test_detection_never_mutates_region_source_images(monkeypatch, tmp_path):
    image = _image()
    original_bytes = image.tobytes()
    monkeypatch.setattr(
        ocr_language,
        "_extract_native_text",
        lambda *args, **kwargs: (
            "Αυτό είναι ένα αρκετά μεγάλο ελληνικό κείμενο για ασφαλή αναγνώριση γλώσσας.",
            (1,),
        ),
    )

    resolved = ocr_language.resolve_ocr_language(
        pdf_path=tmp_path / "greek.pdf",
        page_images=[image],
        config={"mode": "auto", "languages": [], "scan_policy": "auto"},
        language_hint="Greek",
        from_page=0,
        to_page=1,
    )

    assert resolved.language == "el"
    assert image.tobytes() == original_bytes


def test_image_script_overrides_valid_looking_garbage_text_layer(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(
        ocr_language,
        "_extract_native_text",
        lambda *args, **kwargs: (
            "This is deliberately plausible looking but incorrect Latin OCR "
            "text with enough distinct letters to pass the text quality gate.",
            (1,),
        ),
    )
    monkeypatch.setattr(
        ocr_language,
        "_detect_image_script",
        lambda images: ("Cyrillic", 0.97, (1,)),
    )
    monkeypatch.setattr(
        ocr_language,
        "_probe_text_for_script",
        lambda *args, **kwargs: "Это настоящий русский текст на изображении.",
    )
    monkeypatch.setattr(
        ocr_language,
        "_classify_language",
        lambda text, script, hint: (
            ("en", 0.96) if script == "Latin" else ("ru", 0.93)
        ),
    )
    # Invariant 183 (F-OCR-1): the override needs the pages to read better in the detected
    # language; Cyrillic pixels read far better as Russian than as English.
    monkeypatch.setattr(
        ocr_language,
        "_ocr_mean_confidence",
        lambda images, pages, language: {"ru": 88.0, "en": 31.0}[language],
    )

    resolved = ocr_language.resolve_ocr_language(
        pdf_path=tmp_path / "bad-text-layer.pdf",
        page_images=[_image()],
        config={"mode": "auto", "languages": [], "scan_policy": "auto"},
        language_hint="English",
        from_page=0,
        to_page=1,
    )

    assert resolved.language == "ru"
    assert resolved.source == "image_script_override"
    assert resolved.force_full_page_ocr is True


def test_sparse_task_falls_back_to_high_resolution_document_samples(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(
        ocr_language,
        "_extract_native_text",
        lambda *args, **kwargs: ("", ()),
    )
    calls = iter(
        [
            ocr_language.OcrLanguageReviewRequired("sparse task page"),
            ("Cyrillic", 0.95, (2, 3)),
        ]
    )

    def _detect(images):
        result = next(calls)
        if isinstance(result, Exception):
            raise result
        return result

    document_images = [_image(), _image(), _image()]
    monkeypatch.setattr(ocr_language, "_detect_image_script", _detect)
    monkeypatch.setattr(
        ocr_language,
        "_render_document_samples",
        lambda path: (document_images, (1, 72, 143)),
    )
    monkeypatch.setattr(
        ocr_language,
        "_probe_text_for_script",
        lambda *args, **kwargs: "Это достаточно длинный русский текст.",
    )
    monkeypatch.setattr(
        ocr_language,
        "_classify_language",
        lambda text, script, hint: ("ru", 0.92),
    )

    resolved = ocr_language.resolve_ocr_language(
        pdf_path=tmp_path / "sparse-cover.pdf",
        page_images=[_image()],
        config={"mode": "auto", "languages": [], "scan_policy": "auto"},
        language_hint=None,
        from_page=0,
        to_page=1,
    )

    assert resolved.language == "ru"
    assert resolved.source == "image_script"
    assert resolved.sampled_pages == (72, 143)


def test_an_uncorroborated_image_script_keeps_a_correct_text_layer(monkeypatch, tmp_path):
    """Invariant 183 (F-OCR-1): OSD named Arabic on English books (one sample, confidence >= 1.0)
    and forced Arabic OCR over a correct text layer. Pages that read better in the text layer's
    language keep the text layer."""
    monkeypatch.setattr(
        ocr_language,
        "_extract_native_text",
        lambda *args, **kwargs: (
            "The herbal formula is prepared by decoction and taken warm twice a day before meals.",
            (1,),
        ),
    )
    monkeypatch.setattr(ocr_language, "_detect_image_script", lambda images: ("Arabic", 1.4, (1,)))
    monkeypatch.setattr(
        ocr_language,
        "_ocr_mean_confidence",
        lambda images, pages, language: {"ar": 22.0, "en": 91.0}[language],
    )

    resolved = ocr_language.resolve_ocr_language(
        pdf_path=tmp_path / "english-book.pdf",
        page_images=[_image()],
        config={"mode": "auto", "languages": [], "scan_policy": "auto"},
        language_hint="English",
        from_page=0,
        to_page=1,
    )

    assert resolved.language == "en"
    assert resolved.source == "native_text"
    assert resolved.force_full_page_ocr is False


def test_ocr_mean_confidence_reads_tesseract_tsv(monkeypatch):
    tsv = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n" \
          "5\t1\t1\t1\t1\t1\t0\t0\t1\t1\t90\tgood\n5\t1\t1\t1\t1\t2\t0\t0\t1\t1\t70\tword\n4\t1\t1\t1\t1\t0\t0\t0\t1\t1\t-1\t\n"
    seen = []
    monkeypatch.setattr(ocr_language, "_run_tesseract", lambda image, args: seen.append(args) or (tsv, ""))
    assert ocr_language._ocr_mean_confidence([_image()], (1,), "en") == 80.0
    assert seen == [("-l", "eng", "--psm", "6", "tsv")]
