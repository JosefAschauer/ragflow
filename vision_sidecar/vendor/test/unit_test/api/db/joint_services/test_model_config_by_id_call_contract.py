import ast
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[5]


def test_all_runtime_model_id_lookups_include_tenant_and_model_type():
    invalid_calls = []
    for source_root in (REPO_ROOT / "api", REPO_ROOT / "rag"):
        for path in source_root.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                if not isinstance(node.func, ast.Name) or node.func.id != "get_model_config_by_id":
                    continue
                keyword_names = {keyword.arg for keyword in node.keywords}
                if len(node.args) >= 3 or {"tenant_id", "model_type", "model_id"} <= keyword_names:
                    continue
                invalid_calls.append(f"{path.relative_to(REPO_ROOT)}:{node.lineno}")

    assert invalid_calls == [], (
        "get_model_config_by_id requires tenant_id, model_type, and model_id; "
        f"invalid calls: {invalid_calls}"
    )
