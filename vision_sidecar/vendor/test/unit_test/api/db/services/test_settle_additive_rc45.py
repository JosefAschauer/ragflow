"""PINNING (RC-45): a -1 on an ADDITIVE (non-ingestion) task row must not FAIL or wipe a parsed document.

`_sync_progress` excluded only artifact_enrichment rows, so a per-document RAPTOR row at -1 next to a complete parse
stamped FAIL and purged the chunks, against `TaskService.update_progress`'s own rule. Now, when every ingestion row
is complete:
- the document is not cancelled -> DONE, progress 1, no purge;
- the document is cancelled -> it stays CANCEL (a stop or a pending delete may already have discarded the parse),
  and only the purge is skipped, as B3 already did for enrichment.
A failed ingestion row, or a cancel with no additive row, still purges. A document with no ingestion row is
unchanged. Design: docs/develop/audits/prodbug_round4_20261025/design_RC45.md (Grok design review: cancel half
narrowed to "stay CANCEL").
"""
from datetime import datetime
from types import SimpleNamespace

import pytest

from test_document_service_purge import _install_settle_harness


def _row(progress, task_type):
    return SimpleNamespace(progress=progress, progress_msg=f"{task_type or 'chunk'} {progress}", priority=0,
                           task_type=task_type)


def _settle(monkeypatch, run, tsks):
    from api.db.services.document_service import DocumentService

    doc = SimpleNamespace(id="doc-1", kb_id="kb-1", run=run, progress=0.9, chunk_num=9)
    updates = _install_settle_harness(monkeypatch, doc, tsks)
    purges = []
    monkeypatch.setattr(DocumentService, "_purge_document_chunks", lambda d, t: purges.append(d.id) or True)
    DocumentService._sync_progress([{"id": "doc-1", "kb_id": "kb-1", "process_begin_at": datetime.now()}])
    return updates[-1], purges


RUNNING, CANCEL, DONE, FAIL = "1", "2", "3", "4"


@pytest.mark.parametrize("cell,run,rows,status,progress,purged", [
    # flipped cells
    ("A1 parse done + raptor -1", RUNNING, [_row(1.0, ""), _row(1.0, ""), _row(-1, "raptor")], DONE, 1, False),
    ("F9 parse done + raptor -1 + enrichment -1", RUNNING,
     [_row(1.0, ""), _row(-1, "raptor"), _row(-1, "artifact_enrichment")], DONE, 1, False),
    ("A2 cancel, parse done + raptor -1", CANCEL, [_row(1.0, ""), _row(-1, "raptor")], CANCEL, None, False),
    ("A6 cancel, parse done + raptor 1.0", CANCEL, [_row(1.0, ""), _row(1.0, "raptor")], CANCEL, None, False),
    # unchanged neighbours
    ("B3 cancel, parse done + enrichment in flight", CANCEL, [_row(1.0, ""), _row(0.5, "artifact_enrichment")],
     CANCEL, None, False),
    ("parse -1 + raptor 1.0", RUNNING, [_row(1.0, ""), _row(-1, ""), _row(1.0, "raptor")], FAIL, -1, True),
    ("cancel, parse -1 + raptor 1.0", CANCEL, [_row(-1, ""), _row(1.0, "raptor")], CANCEL, None, True),
    ("cancel, parse done, no additive row", CANCEL, [_row(1.0, ""), _row(1.0, "")], CANCEL, None, True),
    ("dataflow -1 + raptor 1.0", RUNNING, [_row(-1, "dataflow"), _row(1.0, "raptor")], FAIL, -1, True),
    ("raptor only, -1", RUNNING, [_row(-1, "raptor")], FAIL, -1, False),
])
def test_additive_row_outcome(monkeypatch, cell, run, rows, status, progress, purged):
    from common.constants import TaskStatus

    assert {RUNNING, CANCEL, DONE, FAIL} == {TaskStatus.RUNNING.value, TaskStatus.CANCEL.value,
                                             TaskStatus.DONE.value, TaskStatus.FAIL.value}
    last, purges = _settle(monkeypatch, run, rows)
    assert last["run"] == status, cell
    # A cancelled settle writes progress 0, which the settle leaves out of the update.
    assert last.get("progress") == progress, cell
    assert (purges == ["doc-1"]) is purged, cell
