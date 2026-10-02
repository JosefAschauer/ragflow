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
"""The no-knowledge-base chat path (async_chat_solo) applies the same
vision-capability gate as async_chat / rag_agent (upstream #18884, v0.27.2):
a text-only chat model never receives image content blocks."""

import asyncio
from types import SimpleNamespace

import pytest

import test_dialog_service_rag_agent_image_routing  # noqa: F401  (installs the cv2 stub)
from api.db.services import dialog_service


class _Chat:
    def __init__(self):
        self.messages = None

    async def async_chat(self, system, msg, gen_conf, **kwargs):
        self.messages = msg
        return "ok"


def _run(monkeypatch, vision_capable):
    chat = _Chat()
    converted = []
    monkeypatch.setattr(dialog_service, "resolve_model_type", lambda *_a, **_k: ["chat"])
    monkeypatch.setattr(dialog_service, "resolve_model_config", lambda *_a, **_k: {"model_type": "chat", "llm_factory": "X"})
    monkeypatch.setattr(dialog_service, "LLMBundle", lambda *_a, **_k: chat)
    monkeypatch.setattr(dialog_service, "get_files_content", lambda *_a, **_k: ("", ["data:image/png;base64,AAAA"], []))
    monkeypatch.setattr(dialog_service, "dialog_model_vision_capable", lambda _dialog: vision_capable)
    monkeypatch.setattr(dialog_service, "convert_last_user_msg_to_multimodal", lambda msg, images, factory: converted.append(images))
    dialog = SimpleNamespace(tenant_id="t", llm_id="m@X", tenant_llm_id="", llm_setting={}, prompt_config={"system": ""})
    messages = [{"role": "user", "content": "what is in the picture?"}]

    async def _collect():
        return [a async for a in dialog_service.async_chat_solo(dialog, messages, stream=False)]

    asyncio.run(_collect())
    return converted


@pytest.mark.p2
def test_solo_path_embeds_images_for_a_vision_capable_model(monkeypatch):
    assert _run(monkeypatch, vision_capable=True) == [["data:image/png;base64,AAAA"]]


@pytest.mark.p2
def test_solo_path_drops_images_for_a_text_only_model(monkeypatch):
    assert _run(monkeypatch, vision_capable=False) == []
