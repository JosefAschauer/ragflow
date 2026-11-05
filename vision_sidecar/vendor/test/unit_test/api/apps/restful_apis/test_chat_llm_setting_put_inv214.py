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
"""Invariant 214 (RC-37, RC-38): a chat PUT merges ``llm_setting`` over the stored row (null
removes a key; a submitted model pair replaces the stored pair whole; a submitted value drops a
stored ``<key>_enabled``), and ``rerank_blend_alpha`` has no server default.

``chat_api.py`` cannot be imported alone (route decorators, Redis at import), so, like
``test_chat_completions_sanitize_floats.py``, the functions under test are extracted from its
AST and run with stubbed model lookups; ``update_chat``'s call order is checked on its AST."""

from __future__ import annotations

import ast
import asyncio
import logging
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

_SRC = Path(__file__).resolve().parents[5] / "api" / "apps" / "restful_apis" / "chat_api.py"
_TREE = ast.parse(_SRC.read_text())
_NAMES = {
    "_VISION_MODEL_PAIRS",
    "_merge_put_llm_setting",
    "_normalize_model_pair",
    "_normalize_vision_model_pairs",
    "_DEFAULT_LLM_SETTING",
    "_DEFAULT_CHAT_FIELDS",
    "_DEFAULT_RERANK_MODELS",
    "_apply_llm_setting_defaults",
    "_validate_retrieval_window",
}

MODELS = {"m1": "id-m1", "m2": "id-m2"}  # name -> tenant model id


class _Missing(LookupError):
    pass


def _get_model_config_by_id(_tenant, _type, model_id):
    if model_id not in MODELS.values():
        raise _Missing(model_id)
    return {"id": model_id}


def _resolve_model_id(_tenant, _type, name):
    if name not in MODELS:
        raise _Missing(name)
    return MODELS[name]


def _composite_name(model_id):
    return {v: k for k, v in MODELS.items()}[model_id]


async def _thread_pool_exec(fn, *a, **k):
    return fn(*a, **k)


def _namespace():
    ns = {
        "deepcopy": deepcopy,
        "logging": logging,
        "LLMType": SimpleNamespace(VISION_RERANK="vision_rerank", IMAGE2TEXT="image2text"),
        "thread_pool_exec": _thread_pool_exec,
        "get_model_config_by_id": _get_model_config_by_id,
        "resolve_model_id": _resolve_model_id,
        "get_composite_model_name_by_id": _composite_name,
        "DialogService": SimpleNamespace(model=SimpleNamespace(rerank_candidates_count=SimpleNamespace(default=64))),
    }
    nodes = []
    for node in _TREE.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in _NAMES:
            nodes.append(node)
        elif isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in _NAMES for t in node.targets):
            nodes.append(node)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(_SRC), "exec"), ns)
    missing = _NAMES - set(ns)
    assert not missing, f"not found in chat_api.py: {missing}"
    return ns


NS = _namespace()


def _put(stored, submitted):
    """update_chat's llm_setting path: merge, then normalize the submitted pairs."""
    req = {"llm_setting": NS["_merge_put_llm_setting"](stored, submitted)}
    err = asyncio.run(NS["_normalize_vision_model_pairs"](req, "t1", submitted=submitted))
    return err, req["llm_setting"]


# ---- merge rules (M*) ----


def test_m1_undeclared_stored_key_survives():
    _, out = _put({"rerank_window": 40, "temperature": 0.1}, {"temperature": 0.3})
    assert out == {"rerank_window": 40, "temperature": 0.3}


def test_m2_m3_m4_override_null_removes_null_absent_adds_nothing():
    _, out = _put({"temperature": 0.1, "max_tokens": 512}, {"temperature": 0.5, "max_tokens": None, "top_p": None})
    assert out == {"temperature": 0.5}


def test_m8_false_zero_and_empty_string_are_values_not_removals():
    _, out = _put({"a": 1, "b": 1, "c": 1}, {"a": False, "b": 0, "c": ""})
    assert out == {"a": False, "b": 0, "c": ""}


def test_m5_retrieval_window_is_validated_on_the_merged_map():
    stored = {"rerank_window": 64}
    merged = NS["_merge_put_llm_setting"](stored, {"temperature": 0.2})
    err = NS["_validate_retrieval_window"]({"rerank_candidates_count": 32, "top_n": 6, "llm_setting": merged}, {"llm_setting": stored})
    assert err and "rerank_window" in err


# ---- model pairs (P*) ----

STORED_PAIR = {"vision_grounding_id": "m1", "tenant_vision_grounding_id": "id-m1"}


def test_p1_name_only_resolves_its_id():
    err, out = _put(dict(STORED_PAIR), {"vision_grounding_id": "m2"})
    assert err is None and (out["vision_grounding_id"], out["tenant_vision_grounding_id"]) == ("m2", "id-m2")


def test_p2_id_only_derives_its_name_not_the_stored_one():
    err, out = _put(dict(STORED_PAIR), {"tenant_vision_grounding_id": "id-m2"})
    assert err is None and (out["vision_grounding_id"], out["tenant_vision_grounding_id"]) == ("m2", "id-m2")


@pytest.mark.parametrize(
    "submitted",
    [
        {"vision_grounding_id": None},
        {"vision_grounding_id": ""},
        {"tenant_vision_grounding_id": None},
        {"vision_grounding_id": None, "tenant_vision_grounding_id": None},
    ],
)
def test_p3_p4_p5_a_cleared_pair_is_not_re_derived_from_the_stored_id(submitted):
    err, out = _put(dict(STORED_PAIR), submitted)
    assert err is None and (out["vision_grounding_id"], out["tenant_vision_grounding_id"]) == ("", None)


def test_p6_web_shape_keeps_an_unset_rerank_pair_unset():
    stored = {"vision_rerank_id": "", "tenant_vision_rerank_id": None}
    err, out = _put(stored, {"vision_rerank_id": "", "tenant_vision_rerank_id": None})
    assert err is None and (out["vision_rerank_id"], out["tenant_vision_rerank_id"]) == ("", None)


def test_p7_an_omitted_pair_stays_and_is_not_re_resolved():
    stored = {"vision_grounding_id": "deleted-model", "tenant_vision_grounding_id": "id-gone"}
    err, out = _put(stored, {"temperature": 0.5})
    assert err is None and out["vision_grounding_id"] == "deleted-model" and out["tenant_vision_grounding_id"] == "id-gone"


def test_p8_empty_llm_setting_keeps_the_stored_map_and_re_resolves_no_pair():
    # Code review finding 3: `if submitted` instead of `is not None` re-normalized every stored pair on `{}`.
    stored = {"vision_grounding_id": "deleted-model", "tenant_vision_grounding_id": "id-gone", "rerank_window": 40}
    err, out = _put(dict(stored), {})
    assert err is None and out == stored


def test_p9_rerank_pair_name_only_resolves_and_clears_like_grounding():
    stored = {"vision_rerank_id": "m1", "tenant_vision_rerank_id": "id-m1"}
    err, out = _put(dict(stored), {"vision_rerank_id": "m2"})
    assert err is None and (out["vision_rerank_id"], out["tenant_vision_rerank_id"]) == ("m2", "id-m2")
    err, out = _put(dict(stored), {"vision_rerank_id": None})
    assert err is None and (out["vision_rerank_id"], out["tenant_vision_rerank_id"]) == ("", None)


def test_m10_stored_none_is_an_empty_map():
    _, out = _put(None, {"temperature": 0.3})
    assert out == {"temperature": 0.3}


# ---- switch flags (E*) ----


def test_e3_a_switch_flag_sent_alone_is_stored_and_keeps_the_value():
    _, out = _put({"temperature": 0.2}, {"temperature_enabled": False})
    assert out == {"temperature": 0.2, "temperature_enabled": False}


def test_e1_a_submitted_value_drops_a_stored_switch_flag():
    _, out = _put({"temperature": 0.2, "temperature_enabled": False}, {"temperature": 0.8})
    assert out == {"temperature": 0.8}


def test_e2_a_submitted_switch_flag_is_kept():
    _, out = _put({"temperature": 0.2}, {"temperature": 0.8, "temperature_enabled": False})
    assert out == {"temperature": 0.8, "temperature_enabled": False}


# ---- RC-38 alpha (A*) ----


def test_a1_a3_no_alpha_is_filled():
    req = {"llm_setting": {}}
    NS["_apply_llm_setting_defaults"](req)
    assert "rerank_blend_alpha" not in req["llm_setting"]
    assert req["llm_setting"]["vision_grounding_request_timeout_seconds"] == 600  # other defaults still fill


def test_a2_an_explicit_alpha_is_kept():
    req = {"llm_setting": {"rerank_blend_alpha": 0.5}}
    NS["_apply_llm_setting_defaults"](req)
    assert req["llm_setting"]["rerank_blend_alpha"] == 0.5


# ---- update_chat / patch_chat order (source) ----


def _route_source(name):
    for node in _TREE.body:
        if isinstance(node, ast.AsyncFunctionDef) and node.name == name:
            return ast.get_source_segment(_SRC.read_text(), node)
    raise AssertionError(name)


def test_put_merges_before_every_reader_and_normalizes_only_submitted_pairs():
    src = _route_source("update_chat")
    merge = src.index("_merge_put_llm_setting(current_chat.get(\"llm_setting\"), submitted_llm_setting)")
    assert src.index('if "llm_setting" in req:') < merge  # an omitted llm_setting is left as stored
    assert merge < src.index("effective_llm_setting = ") < src.index("_validate_retrieval_window(req, current_chat)")
    assert "_normalize_vision_model_pairs(req, current_user.id, submitted=submitted_llm_setting)" in src
    assert "`llm_setting` should be an object." in src


def test_patch_keeps_its_contract():
    src = _route_source("patch_chat")
    assert 'llm_setting.update(req["llm_setting"])' in src and "_merge_put_llm_setting" not in src
