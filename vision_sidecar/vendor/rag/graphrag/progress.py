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
from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field

GRAPHRAG_PROGRESS_PREFIX = "[GraphRAG progress] "


def latest_graphrag_progress(progress_msg: str | None) -> dict | None:
    """Return the newest machine-readable GraphRAG snapshot in a task log."""
    for line in reversed((progress_msg or "").splitlines()):
        marker = line.find(GRAPHRAG_PROGRESS_PREFIX)
        if marker < 0:
            continue
        payload = line[marker + len(GRAPHRAG_PROGRESS_PREFIX) :].strip()
        try:
            parsed = json.loads(payload)
        except (TypeError, ValueError):
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


@dataclass
class GraphRAGProgress:
    """Track resumable GraphRAG work without inventing progress from elapsed time."""

    callback: Callable
    doc_ids: list[str]
    started_at: float = field(default_factory=time.monotonic)
    chunk_totals: dict[str, int] = field(default_factory=dict)
    chunk_done: dict[str, int] = field(default_factory=dict)
    completed_docs: set[str] = field(default_factory=set)
    skipped_docs: set[str] = field(default_factory=set)
    failed_docs: set[str] = field(default_factory=set)
    full_checkpoint_docs: set[str] = field(default_factory=set)
    active_docs: set[str] = field(default_factory=set)
    extraction_checkpoint_hits: int = 0
    last_activity_at: float = field(default_factory=time.monotonic)

    def touch(self) -> None:
        self.last_activity_at = time.monotonic()

    def register_pending(self, doc_id: str, chunks: int) -> None:
        self.chunk_totals[doc_id] = max(1, int(chunks))
        self.chunk_done.setdefault(doc_id, 0)
        self.touch()

    def mark_full_checkpoint(self, doc_id: str) -> None:
        self.full_checkpoint_docs.add(doc_id)
        self.completed_docs.add(doc_id)
        self.touch()

    def mark_skipped(self, doc_id: str) -> None:
        self.skipped_docs.add(doc_id)
        self.completed_docs.add(doc_id)
        self.touch()

    def mark_active(self, doc_id: str) -> None:
        self.active_docs.add(doc_id)
        self.touch()

    def mark_chunk_done(self, doc_id: str) -> None:
        total = self.chunk_totals.get(doc_id, 1)
        self.chunk_done[doc_id] = min(total, self.chunk_done.get(doc_id, 0) + 1)
        self.touch()

    def mark_document_done(self, doc_id: str) -> None:
        self.active_docs.discard(doc_id)
        self.failed_docs.discard(doc_id)
        self.completed_docs.add(doc_id)
        if doc_id in self.chunk_totals:
            self.chunk_done[doc_id] = self.chunk_totals[doc_id]
        self.touch()

    def mark_document_failed(self, doc_id: str) -> None:
        self.active_docs.discard(doc_id)
        self.failed_docs.add(doc_id)
        self.touch()

    def note_checkpoint_hit(self) -> None:
        self.extraction_checkpoint_hits += 1
        self.touch()

    def _document_fraction(self) -> float:
        if not self.doc_ids:
            return 1.0
        progress = 0.0
        for doc_id in self.doc_ids:
            if doc_id in self.completed_docs:
                progress += 1.0
                continue
            total = self.chunk_totals.get(doc_id)
            if total:
                # Reserve the final 20% of a document for entity/relationship
                # merging and durable subgraph persistence after extraction.
                progress += 0.8 * self.chunk_done.get(doc_id, 0) / total
        return min(1.0, progress / len(self.doc_ids))

    def snapshot(self, stage: str) -> dict:
        return {
            "stage": stage,
            "documents": {
                "total": len(self.doc_ids),
                "completed": len(self.completed_docs),
                "active": len(self.active_docs),
                "failed": len(self.failed_docs),
                "skipped": len(self.skipped_docs),
                "full_checkpoint_hits": len(self.full_checkpoint_docs),
            },
            "chunks": {
                "total": sum(self.chunk_totals.values()),
                "completed": sum(self.chunk_done.values()),
                "checkpoint_hits": self.extraction_checkpoint_hits,
            },
            "elapsed_seconds": round(time.monotonic() - self.started_at, 1),
        }

    def emit(self, stage: str, *, progress: float | None = None) -> dict:
        self.touch()
        snapshot = self.snapshot(stage)
        if progress is None:
            progress = 0.03 + 0.72 * self._document_fraction()
        self.callback(
            prog=max(0.0, min(0.99, float(progress))),
            msg=GRAPHRAG_PROGRESS_PREFIX + json.dumps(snapshot, sort_keys=True, separators=(",", ":")),
        )
        return snapshot
