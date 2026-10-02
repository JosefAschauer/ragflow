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
"""Pin GraphRAG LLM calls to temperature=0.

GraphRAG must be deterministic: entity/relation extraction (build side) and
query rewriting (retrieval side) both call the LLM with an empty gen_conf,
which otherwise lets the provider default (~1.0) leak in and add noise. The
two chokepoints — `Extractor._async_chat` and `KGSearch._chat` — must inject
temperature=0 when the caller sets none, must NOT override an explicit one,
and do so backend-agnostically (before the model, so it holds for litellm or
direct). Rebase-safety net: an upstream rewrite that drops these must fail here.
"""
import asyncio

import pytest

import rag.graphrag.general.extractor as ex
import rag.graphrag.search as kgsearch
from rag.graphrag.general.extractor import Extractor
from rag.graphrag.search import KGSearch


class _RecordingLLM:
    llm_name = "fake"
    max_length = 8192

    def __init__(self):
        self.seen_conf = None

    async def async_chat(self, system, history, conf):
        self.seen_conf = dict(conf)
        return "ENTITY_RECORD"


@pytest.fixture
def patched(monkeypatch):
    # cache miss + noop set so _async_chat reaches the LLM
    monkeypatch.setattr(ex, "get_llm_cache", lambda *a, **k: "")
    monkeypatch.setattr(ex, "set_llm_cache", lambda *a, **k: None)


def _run(llm, gen_conf):
    ext = Extractor(llm)
    return asyncio.run(ext._async_chat("sys", [{"role": "user", "content": "hi"}], gen_conf, ""))


def test_empty_gen_conf_pins_temperature_zero(patched):
    llm = _RecordingLLM()
    _run(llm, {})
    assert llm.seen_conf["temperature"] == 0


def test_explicit_temperature_is_respected(patched):
    llm = _RecordingLLM()
    _run(llm, {"temperature": 0.7})
    assert llm.seen_conf["temperature"] == 0.7


class _RecordingBundle:
    llm_name = "fake"

    def __init__(self):
        self.seen_conf = None

    async def async_chat(self, system, history, gen_conf):
        self.seen_conf = dict(gen_conf)
        return "KWD1<SEP>KWD2"


@pytest.fixture
def patched_search(monkeypatch):
    monkeypatch.setattr(kgsearch, "get_llm_cache", lambda *a, **k: "")
    monkeypatch.setattr(kgsearch, "set_llm_cache", lambda *a, **k: None)


def _run_kg(bundle, gen_conf):
    kg = KGSearch.__new__(KGSearch)  # bypass Dealer.__init__ (needs a doc store)
    return asyncio.run(kg._chat(bundle, "sys", [{"role": "user", "content": "hi"}], gen_conf))


def test_kgsearch_query_rewrite_pins_temperature_zero(patched_search):
    bundle = _RecordingBundle()
    _run_kg(bundle, {})
    assert bundle.seen_conf["temperature"] == 0


def test_kgsearch_explicit_temperature_is_respected(patched_search):
    bundle = _RecordingBundle()
    _run_kg(bundle, {"temperature": 0.5})
    assert bundle.seen_conf["temperature"] == 0.5
