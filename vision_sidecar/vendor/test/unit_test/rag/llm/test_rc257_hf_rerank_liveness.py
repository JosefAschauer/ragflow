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
"""RC-257: `HuggingfaceRerank.post` reports liveness after each batch request.

The batches go out one after another inside retrieval, which reports only when it ends; each request is now its own
unit of silent work. Retrieval runs the rerank in a `thread_pool_exec` worker, which copies the producer's context.
Record: docs/develop/audits/prodbug_round4_20261025/rc257_hf_rerank_liveness_20261128.md.
"""

import asyncio
import threading

import pytest
import requests

from common import liveness
from common.misc_utils import thread_pool_exec
from rag.llm import rerank_model
from rag.llm.rerank_model import HuggingfaceRerank

pytestmark = pytest.mark.p1


class _Res:
    def __init__(self, n, fail):
        self.n, self.fail = n, fail

    def raise_for_status(self):
        if self.fail:
            raise requests.HTTPError("503")

    def json(self):
        return [{"index": i, "score": 0.5} for i in range(self.n)]


@pytest.fixture
def _post(monkeypatch):
    def install(events, fail_batches=()):
        calls = []

        def post(endpoint, headers=None, json=None, timeout=None):
            calls.append(len(json["texts"]))
            events.append("request")
            return _Res(len(json["texts"]), len(calls) in fail_batches)

        monkeypatch.setattr(rerank_model.requests, "post", post)
        return calls

    return install


def test_r1_a_report_after_each_batch(_post):
    events = []
    calls = _post(events)
    with liveness.liveness_reporter(lambda: events.append("report")):
        scores = HuggingfaceRerank.post("q", [f"t{i}" for i in range(20)], "http://rerank.test")
    assert calls == [8, 8, 4]
    assert events == ["request", "report"] * 3
    assert list(scores) == [0.5] * 20


def test_r2_a_failed_batch_still_reports_and_the_error_is_raised_at_the_end(_post):
    events = []
    calls = _post(events, fail_batches=(2,))
    with liveness.liveness_reporter(lambda: events.append("report")):
        with pytest.raises(requests.HTTPError):
            HuggingfaceRerank.post("q", [f"t{i}" for i in range(20)], "http://rerank.test")
    assert calls == [8, 8, 4]
    assert events == ["request", "report"] * 3


def test_r2b_a_request_that_raises_before_any_response_still_reports(monkeypatch):
    """A timeout or connection error is raised by `requests.post` itself, before there is a response to check."""
    events = []

    def post(endpoint, headers=None, json=None, timeout=None):
        events.append("request")
        raise requests.Timeout("read timed out")

    monkeypatch.setattr(rerank_model.requests, "post", post)
    with liveness.liveness_reporter(lambda: events.append("report")):
        with pytest.raises(requests.Timeout):
            HuggingfaceRerank.post("q", [f"t{i}" for i in range(10)], "http://rerank.test")
    assert events == ["request", "report"] * 2


def test_r3_reports_cross_the_thread_pool_hop(_post):
    events = []
    _post(events)
    reports = []
    model = HuggingfaceRerank("x", "BAAI/bge-reranker-v2-m3", base_url="http://rerank.test")

    async def run():
        with liveness.liveness_reporter(lambda: reports.append(threading.get_ident())):
            return await thread_pool_exec(model.similarity, "q", [f"t{i}" for i in range(17)])

    main = threading.get_ident()
    asyncio.run(asyncio.wait_for(run(), timeout=10))
    assert len(reports) == 3 and all(t != main for t in reports)
