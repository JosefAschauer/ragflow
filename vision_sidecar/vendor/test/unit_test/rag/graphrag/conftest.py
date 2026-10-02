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
Mock heavy dependencies that graphrag/utils.py transitively imports,
so unit tests can run without infrastructure services (Redis, Elasticsearch, etc.).

The real module is always preferred: a MagicMock is installed ONLY when the
real import fails. Unconditional injection poisoned every LATER import of the
same name across the whole test session — conftests are imported at collection
time, so sibling packages' tests that lazily import e.g. `rag.nlp.search` or
`api.db.services.vision_pipeline` inside a test body received a MagicMock and
failed with shapes like `issubclass() arg 1 must be a class` (7 failures when
the symbol suites ran in one invocation, 2026-07-16). Attribute stubs are
applied only to mocks, never to real modules.
"""

import importlib
import logging
import sys
from unittest.mock import MagicMock

_modules_to_mock = [
    "quart",
    "common.connection_utils",
    "common.settings",
    "common.doc_store",
    "common.doc_store.doc_store_base",
    "api.db.services",
    "api.db.services.task_service",
    "rag.graphrag.general.leiden",
    "rag.llm.chat_model",
    "rag.nlp",
    "rag.nlp.search",
    "rag.nlp.rag_tokenizer",
    "rag.utils.redis_conn",
]

for mod_name in _modules_to_mock:
    if mod_name in sys.modules:
        continue
    try:
        importlib.import_module(mod_name)
    except Exception as exc:
        # Broad on purpose: in bare environments these modules fail with
        # heterogeneous exceptions (config reads, native deps), not just
        # ImportError. The warning keeps a genuine import-time regression
        # visible instead of silently testing against a mock.
        logging.warning("graphrag conftest: real import of %s failed (%r) — installing MagicMock", mod_name, exc)
        sys.modules[mod_name] = MagicMock()


def _stub_if_mocked(mod_name: str, attr: str, value) -> None:
    """Attach test stubs to injected mocks only — real modules stay untouched."""
    mod = sys.modules[mod_name]
    if isinstance(mod, MagicMock):
        setattr(mod, attr, value)


# Ensure `from common.connection_utils import timeout` returns a no-op decorator
_stub_if_mocked("common.connection_utils", "timeout", lambda *a, **kw: lambda fn: fn)
_stub_if_mocked("api.db.services.task_service", "has_canceled", lambda *_a, **_kw: False)
_stub_if_mocked("rag.graphrag.general.leiden", "run", lambda *_a, **_kw: {})
_stub_if_mocked("rag.graphrag.general.leiden", "add_community_info2graph", lambda *_a, **_kw: None)
# graphrag only uses ``Base`` as a type alias, so the real class works just as
# well when the real chat_model imported (see rag/llm clobber incident in git
# history of this file).
_stub_if_mocked("rag.llm.chat_model", "Base", object)
