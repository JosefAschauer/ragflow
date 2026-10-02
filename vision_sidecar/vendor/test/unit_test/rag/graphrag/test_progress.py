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
import json

from rag.graphrag.progress import GRAPHRAG_PROGRESS_PREFIX, GraphRAGProgress, latest_graphrag_progress


def test_progress_snapshot_is_machine_readable_and_tracks_real_work():
    updates = []
    progress = GraphRAGProgress(lambda **kwargs: updates.append(kwargs), ["cached", "pending", "empty"])
    progress.mark_full_checkpoint("cached")
    progress.register_pending("pending", 2)
    progress.mark_skipped("empty")
    progress.mark_active("pending")
    progress.mark_chunk_done("pending")

    snapshot = progress.emit("extract")

    assert snapshot["documents"] == {
        "total": 3,
        "completed": 2,
        "active": 1,
        "failed": 0,
        "skipped": 1,
        "full_checkpoint_hits": 1,
    }
    assert snapshot["chunks"]["completed"] == 1
    assert 0 < updates[-1]["prog"] < 1
    assert json.loads(updates[-1]["msg"].removeprefix(GRAPHRAG_PROGRESS_PREFIX)) == snapshot


def test_latest_progress_skips_malformed_older_or_newer_lines():
    first = {"stage": "prepared", "documents": {"completed": 1}}
    latest = {"stage": "extract", "documents": {"completed": 2}}
    log = "\n".join(
        [
            "ordinary message",
            GRAPHRAG_PROGRESS_PREFIX + json.dumps(first),
            GRAPHRAG_PROGRESS_PREFIX + "not-json",
            "12:34:56 " + GRAPHRAG_PROGRESS_PREFIX + json.dumps(latest),
            GRAPHRAG_PROGRESS_PREFIX + "{broken",
        ]
    )

    assert latest_graphrag_progress(log) == latest
