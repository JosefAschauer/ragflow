#
#  Copyright 2025 The InfiniFlow Authors. All Rights Reserved.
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

"""
Prefer the real rag.llm; fall back to a light stub only when it cannot import.

The real __init__.py dynamically imports ALL model modules (chat_model,
cv_model, ocr_model, etc.), which pull in deepdoc, xgboost, torch, and other
heavy native deps — available in the test container, absent on bare machines.
A hand-written stub drifted from the real module (its SupportedLiteLLMProvider
copy lacked members the code under test referenced → 17 standalone failures,
2026-07-17), so the fallback now AST-extracts the light constants (the enum and
the two provider dicts) from the real source instead of duplicating them.
"""

import ast
import importlib
import logging
import os
import sys
import types
from enum import StrEnum

# Resolve the real path to rag/llm/ so sub-module imports can find files
_RAGFLOW_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
_RAG_LLM_DIR = os.path.join(_RAGFLOW_ROOT, "rag", "llm")

_LIGHT_CONSTANTS = ("FACTORY_DEFAULT_BASE_URL", "LITELLM_PROVIDER_PREFIX")


def _light_namespace_from_source() -> dict:
    """Execute ONLY the enum + provider-dict statements of rag/llm/__init__.py.

    Everything else in that file (the auto-discovery loop above all) is never
    compiled, so no heavy dependency is touched; the extracted values cannot
    drift from the source the way a hand-written copy proved to."""
    with open(os.path.join(_RAG_LLM_DIR, "__init__.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    keep = [
        node
        for node in tree.body
        if (isinstance(node, ast.ClassDef) and node.name == "SupportedLiteLLMProvider")
        or (isinstance(node, ast.Assign) and any(getattr(target, "id", None) in _LIGHT_CONSTANTS for target in node.targets))
    ]
    namespace: dict = {"StrEnum": StrEnum}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "<rag.llm light stub>", "exec"), namespace)
    # Fail LOUDLY if a refactor moves/renames the constants or builds them
    # programmatically (an initial `X = {}` + later .update() would extract
    # empty): a silently hollow stub is worse than no stub.
    if not list(namespace["SupportedLiteLLMProvider"]):
        raise RuntimeError("rag/llm light stub: extracted SupportedLiteLLMProvider is empty — update the extraction")
    for name in _LIGHT_CONSTANTS:
        if not namespace.get(name):
            raise RuntimeError(f"rag/llm light stub: extracted {name} is empty — update the extraction")
    return namespace


def _install_rag_llm_stub():
    """Import the real rag.llm; only when that fails, install the light stub.

    The stub has __path__ pointing to the real rag/llm/ directory so that
    `from rag.llm.embedding_model import X` resolves to the actual file,
    but the __init__.py auto-discovery loop is skipped."""
    if "rag.llm" in sys.modules:
        return
    try:
        importlib.import_module("rag.llm")
        return
    except Exception as exc:
        logging.warning("rag/llm conftest: real import of rag.llm failed (%r) — installing light stub", exc)

    namespace = _light_namespace_from_source()
    llm_pkg = types.ModuleType("rag.llm")
    llm_pkg.__path__ = [_RAG_LLM_DIR]
    llm_pkg.__package__ = "rag.llm"
    # Empty mappings: the auto-discovery loop that fills them is exactly the
    # heavy part the stub exists to skip.
    llm_pkg.EmbeddingModel = {}
    llm_pkg.ChatModel = {}
    llm_pkg.CvModel = {}
    llm_pkg.RerankModel = {}
    llm_pkg.VisionRetrievalModel = {}
    llm_pkg.VisionRerankModel = {}
    llm_pkg.Seq2txtModel = {}
    llm_pkg.TTSModel = {}
    llm_pkg.OcrModel = {}
    llm_pkg.SupportedLiteLLMProvider = namespace["SupportedLiteLLMProvider"]
    for name in _LIGHT_CONSTANTS:
        setattr(llm_pkg, name, namespace[name])
    sys.modules["rag.llm"] = llm_pkg


_install_rag_llm_stub()
