"""PINNING (2026-09-23): SystemSettingsService lookups must materialize their query
INSIDE the ``@DB.connection_context()`` they are decorated with.

Returning the lazy peewee query let it execute later via autoconnect on the caller's
thread, outside any context, so the pooled connection was never returned. The Qdrant
text-write fence check runs that lookup on a fresh ``thread_pool_exec`` thread per
write, which leaked one connection per write until the 900-slot pool was exhausted
(task executor, 2026-09-22 22:48). A DB-free AST pin: each lookup must ``return list(...)``.
"""

import ast
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[5] / "api" / "db" / "services" / "system_settings_service.py"


def _returns(method_name):
    tree = ast.parse(SOURCE.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == method_name:
            return [n.value for n in ast.walk(node) if isinstance(n, ast.Return)]
    raise AssertionError(f"{method_name} not found")


def _is_list_call(expr):
    return isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name) and expr.func.id == "list"


def test_get_by_name_materializes_inside_connection_context():
    returns = _returns("get_by_name")
    assert returns and all(_is_list_call(r) for r in returns)


def test_get_by_name_prefix_materializes_inside_connection_context():
    returns = _returns("get_by_name_prefix")
    assert returns and all(_is_list_call(r) for r in returns)
