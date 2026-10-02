import ast
from pathlib import Path


SOURCE = (
    Path(__file__).resolve().parents[5]
    / "api/apps/restful_apis/provider_api.py"
).read_text(encoding="utf-8")
FUNCTIONS = {
    node.name: node
    for node in ast.parse(SOURCE).body
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
}


def _route(function: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[str, tuple[str, ...]]:
    for decorator in function.decorator_list:
        if not isinstance(decorator, ast.Call):
            continue
        if not isinstance(decorator.func, ast.Attribute) or decorator.func.attr != "route":
            continue
        path = ast.literal_eval(decorator.args[0])
        methods = next(
            keyword.value
            for keyword in decorator.keywords
            if keyword.arg == "methods"
        )
        return path, tuple(ast.literal_eval(methods))
    raise AssertionError(f"{function.name} has no route decorator")


def _contains_await(function: ast.FunctionDef | ast.AsyncFunctionDef, call: str) -> bool:
    return any(
        isinstance(node, ast.Await) and call in ast.unparse(node)
        for node in ast.walk(function)
    )


def test_legacy_patch_instance_endpoint_stays_separate_from_refactored_put():
    legacy_patch = FUNCTIONS["patch_provider_instance"]
    assert _route(legacy_patch) == (
        "/providers/<provider_name>/instances/<instance_name>",
        ("PATCH",),
    )
    assert "update_provider_instance_metadata" in ast.unparse(legacy_patch)

    refactored_put = FUNCTIONS["update_provider_instance"]
    assert _route(refactored_put) == (
        "/providers/<provider_id_or_name>/instances/<instance_id_or_name>",
        ("PUT",),
    )
    assert _contains_await(refactored_put, "provider_api_service.update_provider_instance")


def test_refactored_instance_model_operations_remain_async():
    expected_operations = {
        "list_instance_models": "provider_api_service.list_instance_models",
        "delete_models_from_instance": "provider_api_service.delete_models_from_instance",
    }
    for name, service_call in expected_operations.items():
        operation = FUNCTIONS[name]
        assert isinstance(operation, ast.AsyncFunctionDef)
        assert _contains_await(operation, service_call)

    alter_model = FUNCTIONS["alter_model"]
    assert _route(alter_model)[1] == ("PATCH",)
    assert "provider_api_service.update_model" in ast.unparse(alter_model)
