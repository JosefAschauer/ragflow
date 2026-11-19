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
"""Invariant 231, Commit I: instrumentation without behaviour change.

Call-kind labels (`common/llm_call_kind.py`), the usage sink's kind pass-through, the
packer's per-window record (`partition_evidence_windows(record_out=)`) and the turn-trace
no-op. Each pin's site mutation is listed in plan_evidence_unit.md §4.2. The G10 seam
`_text_only_ground_calls` and its golden were removed with B's R1 code (invariant 231,
B2b-2a, plan §4.4d O-d); they run with the U-A arm at its baseline commit.
"""

import asyncio
from types import SimpleNamespace

import pytest

from common import llm_call_kind as lck
from common import token_utils
from common.llm_call_kind import TurnTrace, call_kind, call_kind_stream, current_call_kind, trace_record, turn_trace


@pytest.mark.p2
def test_default_kind_is_other():
    assert current_call_kind() == "other"


@pytest.mark.p2
def test_scope_nests_and_restores():
    with call_kind("outer"):
        with call_kind("inner", attempt=1):
            assert current_call_kind() == "inner"
            assert lck.llm_call_attrs.get() == {"attempt": 1}
        assert current_call_kind() == "outer"
        assert lck.llm_call_attrs.get() is None
    assert current_call_kind() == "other"


@pytest.mark.p2
def test_gather_children_keep_their_own_kind():
    seen = {}

    async def child(name, delay):
        with call_kind(name):
            await asyncio.sleep(delay)
            seen[name] = current_call_kind()

    async def run():
        # "a" yields first and reads after "b" entered its scope; a shared (non-context) label would read "b".
        with call_kind("parent"):
            await asyncio.gather(child("a", 0.0), child("b", 0.02))
            seen["parent"] = current_call_kind()

    asyncio.run(run())
    assert seen == {"a": "a", "b": "b", "parent": "parent"}


@pytest.mark.p2
def test_scoped_stream_sets_kind_per_step_only():
    async def deltas():
        for i in range(3):
            yield (i, current_call_kind())

    async def run():
        between = []
        got = []
        async for item in call_kind_stream("answer.final.stream", deltas()):
            got.append(item)
            between.append(current_call_kind())
        return got, between

    got, between = asyncio.run(run())
    assert got == [(0, "answer.final.stream"), (1, "answer.final.stream"), (2, "answer.final.stream")]
    assert between == ["other", "other", "other"]


def _word_cost(unit_list):
    return sum(len(unit.split()) for unit in unit_list)


_PACKER_UNITS = ["a b", "c d e", "s1 w. s2 w. s3 w x y.", "  ", "p q r s t u v w"]


@pytest.mark.p2
def test_partition_windows_output_identical_with_and_without_record_out():
    from rag.prompts.generator import partition_evidence_windows

    plain = partition_evidence_windows(list(_PACKER_UNITS), 5, _word_cost)
    record: list = []
    recorded = partition_evidence_windows(list(_PACKER_UNITS), 5, _word_cost, record_out=record)
    assert recorded == plain
    assert plain == ([["a b", "c d e"], ["s1 w. s2 w."], ["s3 w x y."]], ["p q r s t u v w"])


@pytest.mark.p2
def test_partition_windows_record_names_source_units():
    from rag.prompts.generator import partition_evidence_windows

    record: list = []
    partition_evidence_windows(list(_PACKER_UNITS), 5, _word_cost, record_out=record)
    assert record == [
        {"window": 0, "units": [0, 1], "chars": 8, "tokens": 5, "omitted": False},
        {"window": 1, "units": [2], "chars": 11, "tokens": 4, "omitted": False},
        {"window": 2, "units": [2], "chars": 9, "tokens": 4, "omitted": False},
        {"window": None, "units": [4], "chars": 15, "tokens": 8, "omitted": True},
    ]


def _canvas_sink():
    return {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "calls": 0}


@pytest.mark.p2
@pytest.mark.parametrize("kind", [None, "other", "answer.final"])
def test_record_usage_sink_keys_unchanged_for_every_kind(kind):
    sink = _canvas_sink()
    token = token_utils.token_usage_sink.set(sink)
    try:
        token_utils.record_run_token_usage(3, 4, 7, kind=kind)
    finally:
        token_utils.token_usage_sink.reset(token)
    assert sink == {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7, "calls": 1}


@pytest.mark.p2
def test_record_usage_counts_by_kind_only_when_sink_opts_in():
    sink = {**_canvas_sink(), "by_kind": {}}
    token = token_utils.token_usage_sink.set(sink)
    try:
        token_utils.record_run_token_usage(3, 4, 7, kind="grounder.image_batch")
        token_utils.record_run_token_usage(1, 1, 2, kind="grounder.image_batch")
        token_utils.record_run_token_usage(0, 0, 5)
    finally:
        token_utils.token_usage_sink.reset(token)
    assert sink["by_kind"] == {"grounder.image_batch": {"prompt_tokens": 4, "completion_tokens": 5, "total_tokens": 9, "calls": 2}}
    assert sink["calls"] == 3


@pytest.mark.p2
def test_report_usage_passes_the_current_kind(monkeypatch):
    from api.db.services import llm_service

    captured = []
    monkeypatch.setattr(llm_service, "record_run_token_usage", lambda *a, **k: captured.append((a, k)))
    bundle = llm_service.LLMBundle.__new__(llm_service.LLMBundle)
    bundle.mdl = SimpleNamespace(last_usage={"prompt_tokens": 2, "completion_tokens": 3, "total_tokens": 5})
    with call_kind("answer.final"):
        split = bundle._report_usage(5)
    bundle._report_usage(5)
    assert split == {"input": 2, "output": 3, "total": 5}
    assert captured == [((2, 3, 5), {"kind": "answer.final"}), ((2, 3, 5), {"kind": "other"})]


@pytest.mark.p2
def test_turn_trace_noop_when_not_installed():
    assert turn_trace.get() is None
    trace_record("route", route="R2")  # no sink: nothing to raise, nothing kept
    trace = TurnTrace()
    token = turn_trace.set(trace)
    try:
        trace_record("route", route="R2")
    finally:
        turn_trace.reset(token)
    trace_record("route", route="R4")
    assert trace.records == [{"type": "route", "route": "R2"}]
