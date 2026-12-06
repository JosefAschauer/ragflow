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
"""RC-255: each `LLMBundle.describe_with_prompt` call is one unit of silent work and reports when it ends.

`expand_vision_hits` makes up to two such calls one after another, each in a `thread_pool_exec` worker (which
copies the producer's context), after retrieval has made its own end report.
Record: docs/develop/audits/prodbug_round4_20261025/rc255_describe_liveness_20261128.md.
"""

import asyncio
import threading
from types import SimpleNamespace

import pytest

from api.db.services import vision_pipeline
from api.db.services.llm_service import LLMBundle
from common import liveness
from common.misc_utils import thread_pool_exec

pytestmark = pytest.mark.p1


class _Cv:
    def __init__(self, fail=False, events=None):
        self.fail, self.events = fail, events
        self.calls = 0

    def describe_with_prompt(self, image, prompt):
        self.calls += 1
        if self.events is not None:
            self.events.append("call")
        if self.fail:
            raise RuntimeError("vlm failed")
        return f"Figure {self.calls} shows the labelled structure.", 5


def _bundle(mdl):
    bundle = LLMBundle.__new__(LLMBundle)
    bundle.mdl = mdl
    bundle.langfuse = None
    bundle.model_config = {"llm_name": "vlm-test"}
    return bundle


def test_d1_a_call_reports_once_when_it_returns():
    events = []
    with liveness.liveness_reporter(lambda: events.append("report")):
        txt = _bundle(_Cv(events=events)).describe_with_prompt(b"img", "describe")
    assert txt.startswith("Figure 1")
    assert events == ["call", "report"]


def test_d2_a_failed_call_reports_and_raises():
    reports = []
    with liveness.liveness_reporter(lambda: reports.append(1)):
        with pytest.raises(RuntimeError, match="vlm failed"):
            _bundle(_Cv(fail=True)).describe_with_prompt(b"img", "describe")
    assert reports == [1]


def test_d3_the_report_crosses_the_thread_pool_hop():
    reports = []

    async def run():
        with liveness.liveness_reporter(lambda: reports.append(threading.get_ident())):
            return await thread_pool_exec(_bundle(_Cv()).describe_with_prompt, b"img", "describe")

    main = threading.get_ident()
    assert asyncio.run(run()).startswith("Figure 1")
    assert len(reports) == 1 and reports[0] != main


def test_d4_expand_vision_hits_reports_per_call(monkeypatch):
    """The production caller: two vision hits -> two describe calls -> two reports, from worker threads."""
    cv = _Cv()
    reports = []

    class _Image:
        def close(self):
            pass

    monkeypatch.setattr(vision_pipeline, "get_tenant_default_model_by_type", lambda tenant_id, kind: {"llm_name": "vlm-test"})
    monkeypatch.setattr(vision_pipeline, "LLMBundle", lambda tenant_id, config: _bundle(cv))
    monkeypatch.setattr(vision_pipeline, "id2image", lambda image_id, getter: _Image())
    monkeypatch.setattr(vision_pipeline.settings, "STORAGE_IMPL", SimpleNamespace(get=lambda *a, **k: b""), raising=False)
    chunks = [
        {"image_id": "kb-img1", "doc_id": "doc1", "modality": "vision", "content_with_weight": "page one"},
        {"image_id": "kb-img2", "doc_id": "doc2", "modality": "vision", "content_with_weight": "page two"},
    ]

    async def run():
        with liveness.liveness_reporter(lambda: reports.append(threading.get_ident())):
            await vision_pipeline.expand_vision_hits("what is shown?", chunks, "tenant", max_hits=2)

    main = threading.get_ident()
    asyncio.run(asyncio.wait_for(run(), timeout=10))
    assert cv.calls == 2
    assert len(reports) == 2 and all(t != main for t in reports)
    assert all(c.get("vision_expansion") for c in chunks)
