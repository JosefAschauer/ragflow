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
import builtins
import logging
import sys
import types

import pytest

from rag.utils import vision_rag


@pytest.fixture(autouse=True)
def reset_toolkit_cache():
    vision_rag._toolkit_checked = False
    vision_rag._toolkit_available = False
    yield
    vision_rag._toolkit_checked = False
    vision_rag._toolkit_available = False


def test_toolkit_availability_warns_once_when_import_is_missing(monkeypatch, caplog):
    monkeypatch.delitem(sys.modules, "visual_rag", raising=False)
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "visual_rag":
            raise ImportError("No module named visual_rag")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    caplog.set_level(logging.WARNING, logger=vision_rag.__name__)

    assert vision_rag.is_toolkit_available() is False
    assert "visual-rag-toolkit is enabled but cannot be imported" in caplog.text
    assert "built-in row-mean pooling and 2-stage search" in caplog.text

    caplog.clear()
    assert vision_rag.is_toolkit_available() is False
    assert caplog.text == ""


def test_toolkit_availability_accepts_supported_version(monkeypatch, caplog):
    monkeypatch.setitem(sys.modules, "visual_rag", types.SimpleNamespace(__version__="0.2.0"))
    caplog.set_level(logging.INFO, logger=vision_rag.__name__)

    assert vision_rag.is_toolkit_available() is True
    assert "visual-rag-toolkit 0.2.0 available" in caplog.text


def test_toolkit_availability_warns_for_untested_version(monkeypatch, caplog):
    monkeypatch.setitem(sys.modules, "visual_rag", types.SimpleNamespace(__version__="0.3.0"))
    caplog.set_level(logging.WARNING, logger=vision_rag.__name__)

    assert vision_rag.is_toolkit_available() is False
    assert "outside tested range [0.2.0, 0.3.0)" in caplog.text


def test_is_vision_enabled_for_doc_precedence():
    """SSoT for the per-doc vision-enable precedence (gates the vision-only
    all-or-nothing hard-fail): KB is the enable source of truth, but an explicit
    doc opt-out (False) wins; a doc cannot force vision on in a non-vision KB."""
    from rag.utils.vision_rag import is_vision_enabled_for_doc

    # doc opt-out wins over KB-on (the backdoor)
    assert is_vision_enabled_for_doc({"enable_vision_rag": False}, {"enable_vision_rag": True}) is False
    # doc cannot force vision on when KB is off
    assert is_vision_enabled_for_doc({"enable_vision_rag": True}, {"enable_vision_rag": False}) is False
    # KB-on, doc unset -> enabled
    assert is_vision_enabled_for_doc({}, {"enable_vision_rag": True}) is True
    # KB unset, doc-on -> enabled (doc value used when KB has no opinion)
    assert is_vision_enabled_for_doc({"enable_vision_rag": True}, {}) is True
    # both unset / non-vision -> disabled (upstream behavior preserved)
    assert is_vision_enabled_for_doc({}, {}) is False
    assert is_vision_enabled_for_doc(None, None) is False


def test_is_artifact_enrichment_enabled_for_doc_precedence():
    """RFC §9 (slice 3b-1) SSoT: KB is the enable source of truth, an explicit
    doc opt-out (False) wins, a doc cannot force enrichment on in a KB that is
    off/unset, absent everywhere -> off by default."""
    from rag.utils.vision_rag import is_artifact_enrichment_enabled_for_doc as f

    assert f({"artifact_enrichment_enabled": False}, {"artifact_enrichment_enabled": True}) is False
    assert f({"artifact_enrichment_enabled": True}, {"artifact_enrichment_enabled": False}) is False
    assert f({}, {"artifact_enrichment_enabled": True}) is True
    assert f({"artifact_enrichment_enabled": True}, {}) is True
    assert f({}, {}) is False
    assert f(None, None) is False


def test_artifact_enrichment_enabled_key_is_in_vision_parser_config_keys():
    """RFC §9: the gate must live in the shared VISION_PARSER_CONFIG_KEYS set (not
    a sibling frozenset) so snapshot propagation + chunk-method-change preserve
    it — the exact drop that once silently disabled vision_adaptive_scope."""
    from rag.utils.vision_rag import VISION_PARSER_CONFIG_KEYS

    assert "artifact_enrichment_enabled" in VISION_PARSER_CONFIG_KEYS


def test_sdk_parser_config_does_not_default_artifact_enrichment_enabled():
    """RFC §9: NEITHER SDK ParserConfig may carry an instance default for the
    gate — a `= False`/`= None` default makes read-modify-write emit an explicit
    value on every save. `ragflow_sdk` is not importable in the test env, so pin
    by reading the source of both ParserConfig classes directly."""
    from pathlib import Path

    repo = Path(__file__).resolve().parents[4]
    sdk_files = [
        repo / "sdk" / "python" / "ragflow_sdk" / "modules" / "dataset.py",
        repo / "sdk" / "python" / "ragflow_sdk" / "modules" / "document.py",
    ]
    for f in sdk_files:
        text = f.read_text()
        assert f.exists(), f"SDK module missing: {f}"
        assert "artifact_enrichment_enabled" not in text, (
            f"{f.name} references artifact_enrichment_enabled — an SDK instance default "
            "makes read-modify-write emit it on every save (RFC §9); leave it undeclared"
        )


def test_vision_token_pool_resolver_and_pooling():
    import numpy as np

    from rag.utils.vision_rag import pool_multivector_tokens, vision_token_pool

    # resolver: default none, case-insensitive, unknown -> none
    assert vision_token_pool(None) == "none"
    assert vision_token_pool({"vision_token_pool": "MEAN_2"}) == "mean_2"
    assert vision_token_pool({"vision_token_pool": "bogus"}) == "none"

    vecs = np.arange(32, dtype=np.float32).reshape(8, 4)  # 8 tokens x 4 dims
    # none -> returned unchanged (same object)
    assert pool_multivector_tokens(vecs, "none") is vecs
    # mean_2 -> 4 tokens, per-token dim preserved, group 0 = mean(rows 0,1)
    p2 = pool_multivector_tokens(vecs, "mean_2")
    assert p2.shape == (4, 4)
    assert np.allclose(p2[0], vecs[0:2].mean(axis=0))
    # mean_4 -> 2 tokens
    assert pool_multivector_tokens(vecs, "mean_4").shape == (2, 4)
    # too few tokens to pool -> unchanged
    tiny = np.ones((2, 4), dtype=np.float32)
    assert pool_multivector_tokens(tiny, "mean_4") is tiny
