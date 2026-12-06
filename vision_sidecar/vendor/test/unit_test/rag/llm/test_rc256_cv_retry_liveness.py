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
"""RC-256: the vision `Base.async_chat` in-body retry reports liveness around its back-off.

As in the chat models' `_exceptions_async`, the failed attempt and its back-off are two units of silent work, so a
retried call is not one unit as long as all its attempts together.
Record: docs/develop/audits/prodbug_round4_20261025/rc256_cv_retry_liveness_20261128.md.
"""

import asyncio
from types import SimpleNamespace

import pytest

from common import liveness
from rag.llm import chat_model, cv_model

pytestmark = pytest.mark.p1


def _ok():
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=" fine "))], usage=SimpleNamespace(total_tokens=9))


def _in_body_error():
    return SimpleNamespace(choices=[], usage=None)


class _Completions:
    def __init__(self, replies, events):
        self.replies, self.events = list(replies), events

    async def create(self, **kwargs):
        self.events.append("attempt")
        return self.replies.pop(0)


def _model(replies, events, max_retries=3):
    model = cv_model.GptV4("k", "vlm", base_url="https://example.test/v1")
    model.max_retries = max_retries
    model.async_client = SimpleNamespace(chat=SimpleNamespace(completions=_Completions(replies, events)))
    return model


@pytest.fixture
def _policy(monkeypatch):
    def install(events, retryable=True):
        monkeypatch.setattr(chat_model, "provider_reply_error", lambda response: RuntimeError("upstream 503"))
        # The real policy's shape: a delay while attempts remain, None at the last one (no final sleep).
        monkeypatch.setattr(cv_model, "_transient_retry_delay",
                            lambda model, error, attempt: 0.01 if retryable and attempt < model.max_retries else None)

        real_sleep = asyncio.sleep

        async def sleep(delay, *a, **k):
            if delay == 0.01:
                events.append("sleep")
            return await real_sleep(0)

        monkeypatch.setattr(cv_model.asyncio, "sleep", sleep)

    return install


def _call(model, events):
    async def run():
        with liveness.liveness_reporter(lambda: events.append("report")):
            return await model.async_chat("sys", [{"role": "user", "content": "q"}], {})

    return asyncio.run(asyncio.wait_for(run(), timeout=10))


def test_c1_one_retry_reports_before_and_after_the_back_off(_policy):
    events = []
    _policy(events)
    out = _call(_model([_in_body_error(), _ok()], events), events)
    assert out == ("fine", 9)
    assert events == ["attempt", "report", "sleep", "report", "attempt"]


def test_c2_two_retries_report_around_each_back_off(_policy):
    events = []
    _policy(events)
    out = _call(_model([_in_body_error(), _in_body_error(), _ok()], events), events)
    assert out == ("fine", 9)
    assert events == ["attempt", "report", "sleep", "report", "attempt", "report", "sleep", "report", "attempt"]


def test_c3_a_non_retryable_error_does_not_sleep_or_report_here(_policy):
    """The give-up returns the house "**ERROR**" reply; the bundle's own end report covers it."""
    events = []
    _policy(events, retryable=False)
    out = _call(_model([_in_body_error()], events), events)
    assert out == ("**ERROR**: upstream 503", 0)
    assert events == ["attempt"]


def test_c4_retries_exhausted_end_without_a_final_sleep(_policy):
    events = []
    _policy(events)
    out = _call(_model([_in_body_error(), _in_body_error()], events, max_retries=1), events)
    assert out == ("**ERROR**: upstream 503", 0)
    assert events == ["attempt", "report", "sleep", "report", "attempt"]
