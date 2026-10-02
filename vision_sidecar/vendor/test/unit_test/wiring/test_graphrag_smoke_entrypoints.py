import ast
from pathlib import Path

import pytest


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _call_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return ""


@pytest.mark.parametrize(
    "script_path",
    [
        Path("rag/graphrag/light/smoke.py"),
        Path("rag/graphrag/general/smoke.py"),
    ],
)
def test_graphrag_smoke_entrypoint_invokes_main_coroutine(script_path):
    tree = ast.parse(script_path.read_text(encoding="utf-8"))

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "run":
            continue
        if not isinstance(node.func.value, ast.Name) or node.func.value.id != "asyncio":
            continue
        first_arg = node.args[0] if node.args else None
        if isinstance(first_arg, ast.Call) and isinstance(first_arg.func, ast.Name) and first_arg.func.id == "main":
            return

    pytest.fail(f"{script_path} must call asyncio.run(main()) in its __main__ entrypoint")


@pytest.mark.parametrize(
    "script_path",
    [
        Path("rag/benchmark.py"),
        Path("rag/graphrag/search.py"),
        Path("rag/graphrag/light/smoke.py"),
        Path("rag/graphrag/general/smoke.py"),
    ],
)
def test_standalone_retrieval_entrypoints_preserve_tenant_embedding_id_fallback(script_path):
    tree = ast.parse(script_path.read_text(encoding="utf-8"))

    for node in ast.walk(tree):
        if not isinstance(node, ast.If):
            continue
        if "tenant_embd_id" not in ast.unparse(node.test):
            continue
        body_calls = {
            _call_name(call.func)
            for child in node.body
            for call in ast.walk(child)
            if isinstance(call, ast.Call)
        }
        else_calls = {
            _call_name(call.func)
            for child in node.orelse
            for call in ast.walk(child)
            if isinstance(call, ast.Call)
        }
        if (
            "get_model_config_by_id" in body_calls
            and not {"get_model_config_from_provider_instance", "resolve_model_config"} & body_calls
            and "get_model_config_from_provider_instance" in else_calls
        ):
            return

    pytest.fail(
        f"{script_path} must prefer kb.tenant_embd_id via get_model_config_by_id "
        "and use provider-instance lookup only when no tenant model ID exists"
    )
