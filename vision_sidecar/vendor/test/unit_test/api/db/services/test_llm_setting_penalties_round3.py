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
"""Invariant 195 (round 3, S2 C2): a presence/frequency penalty that is switched off or unset is omitted from the
resolved search generation config (no hidden 0.7/0.4 default); temperature and top_p keep their defaults. The
search-app default row stores no penalties, and the dialog path honours a stored `<key>_enabled: False`."""

import pytest

import test_dialog_service_final_answer as fa
from api.db import db_models
from api.db.services import dialog_service, llm_service

pytestmark = pytest.mark.p1

_PENALTIES = ("frequency_penalty", "presence_penalty")


def test_empty_setting_resolves_to_temperature_and_top_p_only():
    for empty in (None, {}):
        assert llm_service.resolve_llm_setting(empty) == {"temperature": 0.1, "top_p": 0.3}


@pytest.mark.parametrize("key", _PENALTIES)
def test_a_switched_off_penalty_is_omitted(key):
    resolved = llm_service.resolve_llm_setting({key: 0.7, f"{key}_enabled": False, "temperature": 0.5})
    assert key not in resolved and resolved["temperature"] == 0.5 and resolved["top_p"] == 0.3


@pytest.mark.parametrize("key", _PENALTIES)
def test_an_unset_penalty_is_omitted(key):
    other = [k for k in _PENALTIES if k != key][0]
    resolved = llm_service.resolve_llm_setting({other: 0.2, f"{other}_enabled": True})
    assert key not in resolved and resolved[other] == 0.2


def test_a_present_penalty_is_sent_with_its_flag_on_or_absent():
    assert llm_service.resolve_llm_setting({"frequency_penalty": 0.3})["frequency_penalty"] == 0.3
    assert llm_service.resolve_llm_setting({"presence_penalty": 0.0, "presence_penalty_enabled": True})["presence_penalty"] == 0


def test_a_none_penalty_is_omitted():
    assert "frequency_penalty" not in llm_service.resolve_llm_setting({"frequency_penalty": None})


def test_temperature_and_top_p_keep_their_defaults_when_off_or_unset():
    resolved = llm_service.resolve_llm_setting({"temperature": 0.9, "temperature_enabled": False, "parameter": "Precise"})
    assert resolved == {"temperature": 0.1, "top_p": 0.3, "parameter": "Precise"}


@pytest.mark.p2
def test_async_ask_sends_no_penalties_when_both_are_switched_off(monkeypatch):
    chat_mdl = fa._drive_async_ask_with_config(monkeypatch, search_config={"llm_setting": {
        "temperature": 1.0, "temperature_enabled": True,
        "frequency_penalty": 0.7, "frequency_penalty_enabled": False,
        "presence_penalty": 0.4, "presence_penalty_enabled": False}})
    assert chat_mdl.gen_conf["temperature"] == 1.0
    assert not any(k in chat_mdl.gen_conf for k in _PENALTIES)


def test_search_app_default_row_stores_no_penalties():
    field = db_models.Search.search_config.default
    row = field() if callable(field) else field
    llm_setting = row["llm_setting"]
    assert set(llm_setting) == {"temperature", "top_p", "frequency_penalty", "presence_penalty", "temperature_enabled",
                                "top_p_enabled", "frequency_penalty_enabled", "presence_penalty_enabled"}
    assert (llm_setting["frequency_penalty"], llm_setting["presence_penalty"]) == (0, 0)
    assert (llm_setting["frequency_penalty_enabled"], llm_setting["presence_penalty_enabled"]) == (False, False)
    assert llm_service.resolve_llm_setting(llm_setting) == {"temperature": 0.1, "top_p": 0.3}


def test_dialog_generation_config_honours_a_stored_disabled_flag():
    config = dialog_service._llm_generation_config({
        "temperature": 0.2, "temperature_enabled": False,
        "top_p": 0.8, "top_p_enabled": True,
        "presence_penalty": 0.4,
        "frequency_penalty": 0.7, "frequency_penalty_enabled": False,
        "vision_multimodal_answer": True,
    })
    assert config == {"top_p": 0.8, "presence_penalty": 0.4}
