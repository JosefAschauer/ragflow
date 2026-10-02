"""Unit tests for R3 correction capture (citation verdict → R1 eval-seed entry)."""

import json
import os
import stat

import pytest

from api.db.services.eval_feedback_service import (
    append_citation_feedback,
    build_citation_feedback_entry,
)

CONV = {
    "id": "sess1",
    "dialog_id": "chat1",
    "message": [
        {"role": "user", "content": "What helps carpal tunnel?", "id": "u1"},
        {
            "role": "assistant",
            "id": "a1",
            "content": "Wrist rotations help [ID:1].\nAcupuncture at PC 6 also helps [ID:0].",
        },
    ],
    "reference": [
        {
            "chunks": [
                {"doc_id": "d0", "docnm_kwd": "TCM Atlas.pdf", "page_num": [72], "image_id": "img0"},
                {"doc_id": "d1", "document_name": "Breath.pdf", "positions": [[131, 1, 2, 3, 4]]},
            ]
        }
    ],
}


@pytest.mark.p1
def test_correct_verdict_seeds_gold_citation():
    entry = build_citation_feedback_entry(CONV, message_id="a1", verdict="correct", citation_index=0)
    assert entry["question"] == "What helps carpal tunnel?"
    # The crop is part of what the labeler confirmed — evidence is shown as a
    # crop AND its text, and provenance recorded the crop all along while the
    # seeded gold used to drop it.
    assert entry["gold_citations"] == [{"doc": "TCM Atlas.pdf", "page": 72, "region": "img0"}]
    cite = entry["provenance"]["citation"]
    assert cite["image_id"] == "img0" and cite["index"] == 0
    # excerpt is the clause carrying THIS marker, not the whole answer
    assert "[ID:0]" in entry["provenance"]["answer_excerpt"]
    assert "[ID:1]" not in entry["provenance"]["answer_excerpt"]


@pytest.mark.p1
def test_wrong_verdict_keeps_provenance_without_gold():
    entry = build_citation_feedback_entry(CONV, message_id="a1", verdict="wrong", citation_index=1)
    assert "gold_citations" not in entry
    assert entry["provenance"]["verdict"] == "wrong"
    assert entry["provenance"]["citation"]["page"] == 131  # from positions fallback


@pytest.mark.p1
def test_missing_verdict_needs_no_citation_index():
    entry = build_citation_feedback_entry(CONV, message_id="a1", verdict="missing", note="breath book absent")
    assert entry["provenance"]["citation"] == {}
    assert entry["provenance"]["note"] == "breath book absent"
    assert entry["provenance"]["answer_excerpt"].startswith("Wrist rotations")


@pytest.mark.p1
def test_invalid_inputs_raise():
    with pytest.raises(ValueError):
        build_citation_feedback_entry(CONV, message_id="a1", verdict="meh", citation_index=0)
    with pytest.raises(ValueError):
        build_citation_feedback_entry(CONV, message_id="nope", verdict="wrong", citation_index=0)
    with pytest.raises(ValueError):
        build_citation_feedback_entry(CONV, message_id="a1", verdict="wrong", citation_index=9)
    with pytest.raises(ValueError):
        build_citation_feedback_entry(CONV, message_id="a1", verdict="wrong")  # index required


@pytest.mark.p1
def test_append_writes_one_json_line(tmp_path, monkeypatch):
    target = tmp_path / "fb.jsonl"
    monkeypatch.setenv("EVAL_CITATION_FEEDBACK_PATH", str(target))
    entry = build_citation_feedback_entry(CONV, message_id="a1", verdict="correct", citation_index=0)
    path = append_citation_feedback(entry)
    append_citation_feedback(entry)
    assert path == str(target)
    lines = target.read_text().strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["question"] == "What helps carpal tunnel?"


def test_journal_append_syncs_file_then_directory(tmp_path, monkeypatch):
    target = tmp_path / "new-feedback.jsonl"
    monkeypatch.setenv("EVAL_CITATION_FEEDBACK_PATH", str(target))
    synced = []
    original = os.fsync

    def record_sync(fd):
        synced.append("directory" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file")
        original(fd)

    monkeypatch.setattr(os, "fsync", record_sync)
    append_citation_feedback({"id": "first-event"})
    assert synced == ["file", "directory"]
    assert json.loads(target.read_text()) == {"id": "first-event"}


@pytest.mark.p1
def test_figure_tag_produces_figure_targets_gold():
    entry = build_citation_feedback_entry(
        CONV,
        message_id="a1",
        verdict="correct",
        citation_index=0,
        figure_label="Fig. 20",
        figure_subject="Pericardium 6",
    )
    assert entry["figure_targets"] == [{"label": "Fig. 20", "subject": "Pericardium 6"}]
    assert entry["gold_citations"]  # correct verdict still seeds citations


@pytest.mark.p1
def test_figure_tag_requires_both_fields():
    entry = build_citation_feedback_entry(
        CONV, message_id="a1", verdict="correct", citation_index=0, figure_label="Fig. 20"
    )
    assert "figure_targets" not in entry
