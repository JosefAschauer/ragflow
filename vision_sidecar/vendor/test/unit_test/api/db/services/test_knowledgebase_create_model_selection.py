"""Creation must not overwrite explicitly selected indexing models."""
import ast
import copy
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize("config,expected", [
    ({}, {"llm_id": "tenant-default"}),
    ({"llm_id": "chosen"}, {"llm_id": "chosen"}),
    ({"tenant_llm_id": 42}, {"tenant_llm_id": 42}),
])
def test_create_preserves_explicit_model(config, expected):
    source = Path(__file__).resolve().parents[5] / "api/db/services/knowledgebase_service.py"
    tree = ast.parse(source.read_text())
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "KnowledgebaseService")
    method = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "create_with_name")
    method.decorator_list = []
    namespace = {
        "DATASET_NAME_LIMIT": 128, "StatusEnum": SimpleNamespace(VALID=SimpleNamespace(value="1")),
        "duplicate_name": lambda query, **kwargs: kwargs["name"],
        "TenantService": SimpleNamespace(get_by_id=lambda tenant: (True, SimpleNamespace(llm_id="tenant-default"))),
        "get_uuid": lambda: "new-kb", "get_parser_config": lambda method, config: copy.deepcopy(config or {}),
    }
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(source), "exec"), namespace)
    ok, payload = namespace["create_with_name"](SimpleNamespace(query=None), name="fixture", tenant_id="tenant", parser_config=config)
    assert ok and payload["parser_config"] == expected
