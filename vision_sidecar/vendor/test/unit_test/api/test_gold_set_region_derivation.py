"""Pins for the gold set derived from citation feedback.

The labeler's verdict covers a crop AND its text, and provenance has always
recorded the crop — only the derived gold dropped it, flattening every flagged
figure to "some chunk on that page". Deriving it on READ recovers the
granularity of verdicts already collected, without re-flagging.
"""


from api.db.services import gold_set_service


def _entry(question, dataset, doc, page, image_id, verdict="correct", gold=None):
    entry = {
        "id": "fb-1",
        "question": question,
        "provenance": {
            "verdict": verdict,
            "citation": {"dataset_id": dataset, "doc_name": doc, "page": page, "image_id": image_id},
        },
    }
    if gold is not None:
        entry["gold_citations"] = gold
    return entry


def _captured(monkeypatch, entries):
    monkeypatch.setattr(gold_set_service, "_iter_captured", lambda: list(entries))
    return gold_set_service.captured_cases_for_dataset("ds1")


def test_the_crop_is_recovered_from_provenance(monkeypatch):
    """Verdicts collected before the crop was persisted into gold must still
    gain region granularity — 35 already-flagged citations depended on this."""
    entries = [_entry("q", "ds1", "book.pdf", 90, "img-7", gold=[{"doc": "book.pdf", "page": 90}])]
    case = _captured(monkeypatch, entries)[0]
    assert case["gold_citations"] == [{"doc": "book.pdf", "page": 90, "region": "img-7"}]


def test_a_stored_region_is_never_overwritten(monkeypatch):
    entries = [_entry("q", "ds1", "book.pdf", 90, "img-9", gold=[{"doc": "book.pdf", "page": 90, "region": "img-7"}])]
    case = _captured(monkeypatch, entries)[0]
    assert case["gold_citations"][0]["region"] == "img-7"


def test_two_crops_on_one_page_are_distinct_evidence(monkeypatch):
    """Flattened to doc+page these merged into a single citation, hiding that
    the labeler had confirmed two different figures."""
    entries = [
        _entry("q", "ds1", "book.pdf", 90, "img-7"),
        _entry("q", "ds1", "book.pdf", 90, "img-8"),
    ]
    case = _captured(monkeypatch, entries)[0]
    assert len(case["gold_citations"]) == 2
    assert {g["region"] for g in case["gold_citations"]} == {"img-7", "img-8"}


def test_the_source_entry_is_not_mutated(monkeypatch):
    """The JSONL is the record of what was actually collected; deriving must
    not rewrite it in memory for anything else that reads the same object."""
    stored = {"doc": "book.pdf", "page": 90}
    entries = [_entry("q", "ds1", "book.pdf", 90, "img-7", gold=[stored])]
    _captured(monkeypatch, entries)
    assert stored == {"doc": "book.pdf", "page": 90}


def test_a_wrong_verdict_becomes_a_negative_carrying_its_crop(monkeypatch):
    entries = [_entry("q", "ds1", "book.pdf", 90, "img-7", verdict="wrong")]
    case = _captured(monkeypatch, entries)[0]
    assert case["gold_citations"] == []
    assert case["negatives"] == [{"doc": "book.pdf", "page": 90, "region": "img-7"}]
