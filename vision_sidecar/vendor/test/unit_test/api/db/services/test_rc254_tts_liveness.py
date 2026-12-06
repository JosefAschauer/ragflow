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
"""RC-254: speech synthesis reports liveness per audio chunk received and when each provider call ends.

A finished answer is spoken one provider call per sentence (RC-242) inside one `to_thread` hop (`_tts_async`); the
reporter ContextVar reaches the worker because `to_thread` copies the context.
Record: docs/develop/audits/prodbug_round4_20261025/rc254_tts_liveness_20261128.md.
"""

import asyncio
import threading

import pytest

from api.db.services import dialog_service
from api.db.services.llm_service import LLMBundle
from common import liveness
from rag.utils import tts_cache

pytestmark = pytest.mark.p1


class _Mdl:
    def __init__(self, chunks=(b"a", b"b", b"c"), fail_at=None, events=None, sentinel=True):
        self.chunks, self.fail_at, self.events, self.sentinel = list(chunks), fail_at, events, sentinel
        self.calls = []

    def tts(self, text):
        self.calls.append(text)
        for i, chunk in enumerate(self.chunks):
            if self.fail_at is not None and i == self.fail_at:
                raise RuntimeError("provider failed")
            if self.events is not None:
                self.events.append("chunk")
            yield chunk
        if self.sentinel:
            yield 7  # the token count, as some providers end their stream (HTTP-based ones just end)


def _bundle(mdl):
    bundle = LLMBundle.__new__(LLMBundle)
    bundle.mdl = mdl
    bundle.langfuse = None
    bundle.model_config = {"llm_name": "tts-test"}
    return bundle


class _NoRedis:
    def get(self, *a, **k):
        raise AssertionError("the TTS cache must not be reached in this test")

    set = get


@pytest.fixture(autouse=True)
def _no_cache(monkeypatch):
    monkeypatch.setattr(tts_cache, "_build_key", lambda *a, **k: None)
    monkeypatch.setattr(tts_cache, "REDIS_CONN", _NoRedis())


def test_t1_audio_received_is_progress_and_the_call_reports_when_it_ends():
    """Each audio chunk reports (a long sentence that keeps streaming is not one silent unit), the token-count
    sentinel does not, and the call's end does."""
    events = []
    with liveness.liveness_reporter(lambda: events.append("report")):
        audio = list(_bundle(_Mdl(events=events)).tts("Hello."))
    assert audio == [b"a", b"b", b"c"]
    assert events == ["chunk", "report", "chunk", "report", "chunk", "report", "report"]


def test_t1c_a_stream_that_just_ends_reports_its_end():
    """HTTP-based providers end by exhausting the iterator, with no token sentinel (sol code r1 RC-254-PIN)."""
    events = []
    with liveness.liveness_reporter(lambda: events.append("report")):
        audio = list(_bundle(_Mdl(chunks=(b"a",), events=events, sentinel=False)).tts("Hello."))
    assert audio == [b"a"]
    assert events == ["chunk", "report", "report"]


def test_t1b_a_call_with_no_audio_still_reports_its_end():
    events = []
    with liveness.liveness_reporter(lambda: events.append("report")):
        audio = list(_bundle(_Mdl(chunks=(), events=events)).tts("Hello."))
    assert audio == []
    assert events == ["report"]


def test_t2_a_failed_call_reports_and_raises():
    reports = []
    with liveness.liveness_reporter(lambda: reports.append(1)):
        with pytest.raises(RuntimeError, match="provider failed"):
            list(_bundle(_Mdl(fail_at=1)).tts("Hello."))
    assert reports == [1, 1]  # the one chunk received, then the failed call's end


def test_t3_a_spoken_answer_reports_per_sentence_from_the_worker_thread():
    """The producer path: `_tts_async` -> to_thread -> synthesize_text -> one LLMBundle.tts per sentence."""
    mdl = _Mdl()
    reports = []

    async def run():
        with liveness.liveness_reporter(lambda: reports.append(threading.get_ident())):
            return await dialog_service._tts_async(_bundle(mdl), "One point. Two points. Three points.")

    main = threading.get_ident()
    audio = asyncio.run(asyncio.wait_for(run(), timeout=10))
    assert audio and len(mdl.calls) == 3
    assert len(reports) == 3 * (3 + 1)  # per sentence: three audio chunks and the call's end
    assert all(t != main for t in reports)


def test_t4_no_reporter_same_audio():
    plain = list(_bundle(_Mdl()).tts("Hello."))
    with liveness.liveness_reporter(lambda: None):
        reported = list(_bundle(_Mdl()).tts("Hello."))
    assert plain == reported == [b"a", b"b", b"c"]
