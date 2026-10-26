"""Conftest for knowledge compile unit tests.

Stubs only modules that can't be imported due to the test-directory
namespace conflict or deep dependency chains.  For loadable modules
(e.g. common.doc_store.doc_store_base), imports the real module so
other test suites are not affected.

The stubs are SCOPED to this directory: they are installed in ``sys.modules``
only while one of this directory's test modules is imported/collected and while
one of its tests runs, and the previous ``sys.modules`` entries are restored
afterwards.  Installed at import time they used to replace ``rag``,
``rag.utils``, ``api`` ... for the whole session, so any sibling tree collected
after this one (``test/unit_test/rag/advanced_rag/test_*.py``,
``test/unit_test/rag/svr/...``) failed with "'rag' is not a package".
"""

import asyncio
import os
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest


@pytest.fixture(autouse=True)
def _mock_disabled_document_lookup(monkeypatch):
    """Keep knowledge-compile unit tests independent of the MySQL database."""
    try:
        from api.db.services.document_service import DocumentService
    except ModuleNotFoundError:
        module = types.ModuleType("api.db.services.document_service")
        module.DocumentService = type(
            "DocumentService",
            (),
            {"get_disabled_doc_ids_by_kb_id": MagicMock(return_value=set())},
        )
        monkeypatch.setitem(sys.modules, "api.db.services.document_service", module)
        return

    monkeypatch.setattr(DocumentService, "get_disabled_doc_ids_by_kb_id", MagicMock(return_value=set()))


async def _fake_thread_pool_exec(fn, *args, **kwargs):
    """Execute the function directly (no actual thread pool)."""
    if asyncio.iscoroutinefunction(fn):
        return await fn(*args, **kwargs)
    result = fn(*args, **kwargs)
    if asyncio.iscoroutine(result) or asyncio.isfuture(result):
        return await result
    return result


async def _encode(embd_mdl, texts: list):
    """Mirror of ``_common.encode``: run the model in the pool, drop the token
    count. Bound late so the conftest's ``thread_pool_exec`` stub is honoured."""
    if not texts:
        return []
    embeddings, _ = await _fake_thread_pool_exec(embd_mdl.encode, texts)
    return list(embeddings)


def _env_int(name: str, default: int, *, minimum: int | None = None) -> int:
    """Mirror of ``_common.env_int``: integer environment override with a floor."""
    raw = os.getenv(name)
    try:
        value = int(raw) if raw is not None and raw.strip() else default
    except ValueError:
        value = default
    if minimum is not None and value < minimum:
        value = minimum
    return value


# ---- Scoped stub installation ----------------------------------------------
_HERE = Path(__file__).resolve().parent
_KC_PREFIX = "rag.advanced_rag.knowlege_compile"
_KC_DIR = os.path.normpath(os.path.join(str(_HERE), "../../../../../rag/advanced_rag/knowlege_compile"))
_ABSENT = object()

# Modules that can't be imported (deep dependency chains): bare stubs when absent.
_STUB_ONLY = [
    "common.settings",
    "common.exceptions",
    "rag.nlp.search",
    "rag.llm",
    "rag.llm.chat_model",
    "rag.utils.redis_conn",
    "api.db.services.llm_service",
    "rag.prompts",
    "rag.prompts.generator",
]
# Stubs that MUST exist for wiki_incremental.py import.
_MUST_EXIST = [
    "rag",
    "rag.nlp",
    "rag.utils",
    "api",
    "api.db",
    "api.db.services",
    "rag.advanced_rag",
    _KC_PREFIX,
    _KC_PREFIX + ".structure",
    _KC_PREFIX + "._common",
]
# Fallback stubs for modules that are used as the real module when importable.
_FALLBACK_NAMES = [
    "common.doc_store.doc_store_base",
    "common.connection_utils",
    "common.misc_utils",
    "api.db.services.task_service",
]
_SCOPED_NAMES = _STUB_ONLY + _MUST_EXIST + _FALLBACK_NAMES

# One stub object per name for the whole session, so the module objects a test module
# bound at collection time are the very ones installed again when its tests run.
_stubs: dict = {}
_fallbacks: dict | None = None
_carry: dict = {}
_scope: dict = {"active": False, "before": {}}


def _stub(name):
    if name not in _stubs:
        _stubs[name] = types.ModuleType(name)
    return _stubs[name]


def _resolve_fallbacks():
    """Probe once which fallback modules are really importable; stub only the rest."""
    global _fallbacks
    if _fallbacks is not None:
        return _fallbacks
    found = {}
    try:
        import common.doc_store.doc_store_base  # noqa: F401
    except ImportError:
        stub = types.ModuleType("common.doc_store.doc_store_base")
        stub.OrderByExpr = type("OrderByExpr", (), {})
        stub.MatchDenseExpr = type("MatchDenseExpr", (), {})
        found["common.doc_store.doc_store_base"] = stub
    try:
        import common.connection_utils  # noqa: F401
    except ImportError:
        stub = types.ModuleType("common.connection_utils")
        stub.timeout = lambda *a, **kw: lambda fn: fn  # stub-only: never patch the real module
        found["common.connection_utils"] = stub
    try:
        import common.misc_utils  # noqa: F401
    except ImportError:
        found["common.misc_utils"] = types.ModuleType("common.misc_utils")
    try:
        import api.db.services.task_service  # noqa: F401
    except ImportError:
        stub = types.ModuleType("api.db.services.task_service")
        stub.has_canceled = lambda *a, **kw: False  # stub-only: never patch the real module
        found["api.db.services.task_service"] = stub
    _fallbacks = found
    return found


def _install_scope():
    if _scope["active"]:
        return
    fallbacks = _resolve_fallbacks()
    names = set(_SCOPED_NAMES) | {n for n in sys.modules if n.startswith(_KC_PREFIX)} | set(_carry)
    _scope["before"] = {n: sys.modules.get(n, _ABSENT) for n in names}
    _scope["active"] = True

    # Real knowledge-compile modules another tree imported are hidden for the scope, so
    # these tests see the same stubbed package here as when they run alone (the real
    # package would also win a string-path ``patch`` over the module bound at collection).
    for name in names:
        if name.startswith(_KC_PREFIX):
            sys.modules.pop(name, None)

    for name in _STUB_ONLY:
        if name not in sys.modules:
            sys.modules[name] = _stub(name)

    # dataset_nav imports RedisDistributedLock at module level but only exercises it
    # on the build/upsert paths, so a no-op class is enough to import the search half.
    redis_mod = sys.modules["rag.utils.redis_conn"]
    if not hasattr(redis_mod, "RedisDistributedLock"):

        class _NoOpLock:
            def __init__(self, *args, **kwargs):
                pass

            async def spin_acquire(self):
                return True

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def release(self):
                return True

        redis_mod.RedisDistributedLock = _NoOpLock

    # message_fit_in is imported by wiki_incremental at module level
    generator_mod = sys.modules["rag.prompts.generator"]
    if not hasattr(generator_mod, "message_fit_in"):
        generator_mod.message_fit_in = lambda *args, **kwargs: True
    if not hasattr(generator_mod, "gen_json"):
        generator_mod.gen_json = MagicMock(return_value={})

    for name, stub in fallbacks.items():
        if name not in sys.modules:
            sys.modules[name] = stub

    for name in _MUST_EXIST:
        if name not in sys.modules:
            sys.modules[name] = _stub(name)

    # wiki_incremental.py uses relative imports (from ._common import ...), so
    # rag.advanced_rag.knowlege_compile MUST be a proper package with __path__
    # pointing at the real source directory, otherwise those imports fail.
    kc_pkg = sys.modules[_KC_PREFIX]
    kc_pkg.__path__ = [_KC_DIR]
    kc_pkg.__package__ = _KC_PREFIX

    # _common.py symbols used by wiki / wiki_incremental at import time
    # (the stub objects live for the whole session: set once, so shared state persists)
    common_mod = sys.modules[_KC_PREFIX + "._common"]
    if not hasattr(common_mod, "stable_row_id"):
        common_mod.build_chunk_batches = lambda *a, **k: ([], {})
        common_mod.bulk_dedup_items = lambda items, *a, **k: items
        common_mod.ensure_llm_bundle = lambda model: model
        common_mod.knowledge_compile_gen_conf = lambda *a, **k: {}
        common_mod.run_chunked_pipeline = MagicMock(return_value={})
        common_mod.stable_row_id = lambda *a, **k: ""
        common_mod.env_int = _env_int
        common_mod.encode = _encode

    # ---- Test helper constants (same values as structure.py) ----
    structure_mod = sys.modules[_KC_PREFIX + ".structure"]
    if not hasattr(structure_mod, "CONCEPT_MIN_CLAIMS"):
        structure_mod.CONCEPT_MIN_CLAIMS = 3
        structure_mod.CONCEPT_MIN_SOURCES = 2
        structure_mod._struct_get = lambda *a, **k: None
        structure_mod._struct_localize = lambda value, *a, **k: value

    # Modules this directory's tests loaded earlier (bound to the stubs above) come back
    # so a test sees the same module objects its test module imported at collection.
    for name, module in _carry.items():
        sys.modules[name] = module


def _remove_scope():
    if not _scope["active"]:
        return
    before = _scope["before"]
    names = set(before) | {n for n in sys.modules if n.startswith(_KC_PREFIX)}
    for name in names:
        original = before.get(name, _ABSENT)
        current = sys.modules.get(name, _ABSENT)
        if current is original:
            continue
        if current is not _ABSENT:
            _carry[name] = current
        if original is _ABSENT:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = original
    _scope["active"] = False
    _scope["before"] = {}


def _in_scope(path) -> bool:
    try:
        return _HERE in Path(str(path)).resolve().parents
    except (OSError, ValueError):
        return False


@pytest.hookimpl(wrapper=True)
def pytest_make_collect_report(collector):
    """Install the stubs while a test module of this directory is imported."""
    if not isinstance(collector, pytest.Module) or not _in_scope(collector.path):
        return (yield)
    _install_scope()
    try:
        return (yield)
    finally:
        _remove_scope()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item):
    """Install the stubs for the tests of this directory."""
    _install_scope()
    return (yield)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item, nextitem):
    """Restore sys.modules once the last test of this directory has finished."""
    try:
        return (yield)
    finally:
        if nextitem is None or not _in_scope(nextitem.path):
            _remove_scope()


# ---- Test seams on whatever module won (real or stub) ----
# Applied per test via monkeypatch and RESTORED afterwards. These used to be set at collection time
# on the REAL modules and leaked into every later test in the session (e.g. index_name returning
# "test_index" broke test_document_service_purge in-suite only).
@pytest.fixture(autouse=True)
def _knowledge_compile_seams(monkeypatch):
    monkeypatch.setattr(sys.modules["common.misc_utils"], "thread_pool_exec", _fake_thread_pool_exec, raising=False)
    monkeypatch.setattr(sys.modules["rag.nlp.search"], "index_name", MagicMock(return_value="test_index"), raising=False)
    monkeypatch.setattr(sys.modules["common.settings"], "docStoreConn", MagicMock(), raising=False)
    # Modules under test bound `thread_pool_exec` at import (`from common.misc_utils import ...`).
    for name, module in list(sys.modules.items()):
        if name.startswith("rag.advanced_rag.knowlege_compile.") and hasattr(module, "thread_pool_exec"):
            monkeypatch.setattr(module, "thread_pool_exec", _fake_thread_pool_exec)
