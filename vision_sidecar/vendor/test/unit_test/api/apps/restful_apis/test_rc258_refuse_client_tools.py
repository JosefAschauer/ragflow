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
"""Pin invariant 260 (RC-258): the chat REST routes refuse a body carrying `tools` or `toolcall_session`.

`async_chat` binds tools from its keyword arguments, and `session_completion` / `chatbot_completions` splat the
client's body into it. The refusal is the first statement after the body is read, whatever the value.

Both routes turn any `Exception` into an error result, so recorders here only set flags; every cell asserts the
flags after the call and that the refusal message names the key (design `rc258_design_20261124.md`, sol r1 F3).
"""

import asyncio
import inspect
from types import SimpleNamespace

import pytest

from api.apps import backward_compat
from api.apps.restful_apis import bot_api, chat_api
from api.utils import api_utils
from api.utils.chat_request_refusals import CLIENT_REFUSED_CHAT_KEYS, refused_client_chat_keys

_KEY_SETS = [("tools",), ("toolcall_session",), ("tools", "toolcall_session")]
_VALUES = {
    "tools": [[{"type": "function", "function": {"name": "f"}}], None, [], False, 0],
    "toolcall_session": ["session", None, {}, False, 0],
}
_E1_MODES = [{"stream": True}, {"stream": True, "legacy": True}, {"stream": False}]
_E2_MODES = [{"stream": True}, {"stream": False}]
_MESSAGES = [{"role": "user", "content": "hello"}]


def _bodies():
    for keys in _KEY_SETS:
        for index in range(len(_VALUES["tools"])):
            yield keys, {key: _VALUES[key][index] for key in keys}


_BODY_CASES = [pytest.param(keys, values, id=f"{'+'.join(keys)}={values!r}") for keys, values in _bodies()]


class _Recorder:
    def __init__(self):
        self.entered = []

    def flag(self, name, result=None, wrapped=None):
        def record(*args, **kwargs):
            self.entered.append(name)
            if wrapped is not None:
                return wrapped(*args, **kwargs)
            return result

        return record

    def async_flag(self, name, result=None):
        async def record(*args, **kwargs):
            self.entered.append(name)
            return result

        return record

    def async_gen_flag(self, name):
        async def record(*args, **kwargs):
            self.entered.append(name)
            yield {"answer": "x", "final": True}

        return record


@pytest.fixture
def plain_results(monkeypatch):
    # The result helpers jsonify inside an app context; return the payload dict instead.
    monkeypatch.setattr(api_utils, "_safe_jsonify", lambda response: response)


def _body_reader(monkeypatch, module, body):
    async def get_request_json():
        return dict(body)

    monkeypatch.setattr(module, "get_request_json", get_request_json)


def _instrument_chat_api(monkeypatch, recorder, *, owned_chat=False):
    monkeypatch.setattr(
        chat_api,
        "_normalize_completion_messages",
        recorder.flag("normalize", wrapped=chat_api._normalize_completion_messages),
    )
    monkeypatch.setattr(chat_api, "_ensure_owned_chat", recorder.async_flag("ensure_owned_chat", result=owned_chat))
    dialog = SimpleNamespace(tenant_id="tenant-1", llm_id="m", tenant_llm_id=None, llm_setting={}, prompt_config={})
    monkeypatch.setattr(chat_api.DialogService, "get_by_id", recorder.flag("dialog_get_by_id", result=(True, dialog)))
    # Outside a request context `current_user` raises; stub it so a refusal moved below the session write is
    # observed by the create_session recorder, not hidden behind a RuntimeError (sol code r1 F1).
    monkeypatch.setattr(chat_api, "_effective_session_user_id", recorder.flag("effective_user", result="user-1"))
    monkeypatch.setattr(chat_api, "_build_default_completion_dialog", recorder.flag("default_dialog", result=dialog))
    session = SimpleNamespace(id="sess-1", message=[], reference=[], dialog_id="cid")
    monkeypatch.setattr(chat_api, "_create_session_for_completion", recorder.async_flag("create_session", result=session))
    monkeypatch.setattr(chat_api, "async_chat", recorder.async_gen_flag("async_chat"))
    monkeypatch.setattr(chat_api, "rag_agent", recorder.async_gen_flag("rag_agent"))


def _instrument_bot_api(monkeypatch, recorder, *, dialog_found=False):
    monkeypatch.setattr(bot_api.DialogService, "get_by_id", recorder.flag("dialog_get_by_id", result=(dialog_found, None)))
    monkeypatch.setattr(bot_api, "iframe_completion", recorder.async_gen_flag("iframe_completion"))


def _assert_refused(result, keys):
    assert isinstance(result, dict), result
    assert result["code"] != 0
    for key in keys:
        assert f"`{key}`" in result["message"], result["message"]


# ---- P1: session_completion (E1a-c) --------------------------------------------------------------------------


@pytest.mark.parametrize("mode", _E1_MODES, ids=lambda m: "+".join(k for k, v in m.items() if v) or "non-stream")
@pytest.mark.parametrize("keys,values", _BODY_CASES)
def test_p1_session_completion_refuses_before_any_side_effect(monkeypatch, plain_results, keys, values, mode):
    recorder = _Recorder()
    _instrument_chat_api(monkeypatch, recorder)
    _body_reader(monkeypatch, chat_api, {"messages": _MESSAGES, **mode, **values})

    result = asyncio.run(inspect.unwrap(chat_api.session_completion)())

    _assert_refused(result, keys)
    assert recorder.entered == []


@pytest.mark.parametrize("keys,values", _BODY_CASES)
def test_p1_owned_chat_is_refused_before_the_session_row_is_written(monkeypatch, plain_results, keys, values):
    # M5 cell (sol r1 F4): every step up to the session write succeeds, so a refusal moved below it is observable.
    recorder = _Recorder()
    _instrument_chat_api(monkeypatch, recorder, owned_chat=True)
    _body_reader(monkeypatch, chat_api, {"chat_id": "cid", "messages": _MESSAGES, "stream": False, **values})

    result = asyncio.run(inspect.unwrap(chat_api.session_completion)())

    _assert_refused(result, keys)
    assert "create_session" not in recorder.entered
    assert recorder.entered == []


@pytest.mark.parametrize("keys,values", _BODY_CASES)
def test_p1_deprecated_chat_alias_inherits_the_refusal(monkeypatch, plain_results, keys, values):
    # E1d (sol r1 F1): POST /chats/<chat_id>/completions forwards to session_completion(chat_id).
    recorder = _Recorder()
    _instrument_chat_api(monkeypatch, recorder, owned_chat=True)
    monkeypatch.setattr(chat_api, "session_completion", inspect.unwrap(chat_api.session_completion))
    _body_reader(monkeypatch, chat_api, {"messages": _MESSAGES, "stream": False, **values})

    result = asyncio.run(inspect.unwrap(backward_compat.deprecated_chat_completions)("cid"))

    _assert_refused(result, keys)
    assert recorder.entered == []


# ---- P2: chatbot_completions (E2a-b) -------------------------------------------------------------------------


@pytest.mark.parametrize("mode", _E2_MODES, ids=lambda m: "stream" if m["stream"] else "non-stream")
@pytest.mark.parametrize("keys,values", _BODY_CASES)
def test_p2_chatbot_completions_refuses_before_any_side_effect(monkeypatch, plain_results, keys, values, mode):
    recorder = _Recorder()
    _instrument_bot_api(monkeypatch, recorder)
    _body_reader(monkeypatch, bot_api, {"question": "hello", **mode, **values})

    result = asyncio.run(inspect.unwrap(bot_api.chatbot_completions)("dialog-1", tenant_id="tenant-1"))

    _assert_refused(result, keys)
    assert recorder.entered == []


# ---- P3 / P4: controls ---------------------------------------------------------------------------------------


def test_p3_session_completion_without_the_keys_reaches_generation(monkeypatch, plain_results):
    # Design row P3 (sol code r1 F2): a clean body with no chat_id reaches rag_agent once.
    recorder = _Recorder()
    _instrument_chat_api(monkeypatch, recorder)
    _body_reader(monkeypatch, chat_api, {"messages": _MESSAGES, "stream": False})

    asyncio.run(inspect.unwrap(chat_api.session_completion)())

    assert recorder.entered == ["normalize", "default_dialog", "rag_agent"]


def test_p3b_unowned_chat_without_the_keys_stops_at_the_ownership_check(monkeypatch, plain_results):
    recorder = _Recorder()
    _instrument_chat_api(monkeypatch, recorder)
    _body_reader(monkeypatch, chat_api, {"messages": _MESSAGES, "stream": False, "chat_id": "cid"})

    result = asyncio.run(inspect.unwrap(chat_api.session_completion)())

    assert recorder.entered == ["normalize", "ensure_owned_chat"]
    assert result["message"] == "no authorization"


def test_p4_chatbot_completions_without_the_keys_goes_on(monkeypatch, plain_results):
    recorder = _Recorder()
    _instrument_bot_api(monkeypatch, recorder)
    _body_reader(monkeypatch, bot_api, {"question": "hello", "stream": False})

    result = asyncio.run(inspect.unwrap(bot_api.chatbot_completions)("dialog-1", tenant_id="tenant-1"))

    assert recorder.entered == ["dialog_get_by_id"]
    assert "no access to this chatbot" in result["message"]


# ---- P5: the helper ------------------------------------------------------------------------------------------


def test_p5_helper_reports_present_keys_in_constant_order():
    assert CLIENT_REFUSED_CHAT_KEYS == ("tools", "toolcall_session")
    assert refused_client_chat_keys({"toolcall_session": None, "tools": None, "q": 1}) == ["tools", "toolcall_session"]
    assert refused_client_chat_keys({"tools": []}) == ["tools"]
    assert refused_client_chat_keys({"toolcall_session": 0}) == ["toolcall_session"]
    assert refused_client_chat_keys({"question": "x", "tool": 1}) == []
    assert refused_client_chat_keys(None) == []
