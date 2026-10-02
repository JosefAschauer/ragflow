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
"""Pins the ownership gate on POST /eval/citation_feedback.

The direct (self-contained) citation-feedback route appends verdicts into a
dataset's live gold set. Without the `KnowledgebaseService.accessible` check,
any authenticated user could inject "correct"/"wrong" verdicts into ANY
tenant's gold set and silently skew their Evaluation runs (gold-set
poisoning). If a refactor drops the check, these tests fail.
"""
from types import SimpleNamespace

import api.apps as apps
from api.apps.restful_apis import chat_api


def _setup(monkeypatch, accessible: bool, captured: list):
    monkeypatch.setattr(chat_api, "current_user", SimpleNamespace(id="tenant-a"))
    monkeypatch.setattr(
        chat_api.KnowledgebaseService, "accessible",
        lambda kb_id, user_id: accessible,
    )
    monkeypatch.setattr(chat_api, "append_citation_feedback", lambda entry: captured.append(entry) or "/tmp/gold.jsonl")


async def _post(payload):
    async with apps.app.test_request_context("/api/v1/eval/citation_feedback", method="POST", json=payload):
        resp = await chat_api.direct_citation_feedback.__wrapped__()
    if hasattr(resp, "get_json"):
        return await resp.get_json()
    return resp


async def test_foreign_dataset_is_rejected_and_nothing_is_appended(monkeypatch):
    captured: list = []
    _setup(monkeypatch, accessible=False, captured=captured)
    body = await _post({"dataset_id": "someone-elses-kb", "question": "q?", "verdict": "correct", "doc_name": "d.pdf"})
    assert "don't own" in (body.get("message") or "")
    assert captured == []


async def test_missing_dataset_id_is_rejected(monkeypatch):
    captured: list = []
    _setup(monkeypatch, accessible=True, captured=captured)
    body = await _post({"question": "q?", "verdict": "correct", "doc_name": "d.pdf"})
    assert "dataset_id" in (body.get("message") or "")
    assert captured == []


async def test_owned_dataset_is_accepted(monkeypatch):
    captured: list = []
    _setup(monkeypatch, accessible=True, captured=captured)
    body = await _post({"dataset_id": "my-kb", "question": "q?", "verdict": "correct", "doc_name": "d.pdf"})
    assert captured, "entry should be appended for an owned dataset"
    assert (body.get("data") or {}).get("entry_id")
