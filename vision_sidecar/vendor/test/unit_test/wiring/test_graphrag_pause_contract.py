import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]


def test_pause_uses_one_dataset_owned_request_and_preserves_graph_checkpoints():
    source = (ROOT / "web/src/pages/dataset/dataset/generate-button/hook.ts").read_text(encoding="utf-8")
    pause_block = source[source.index("const { mutateAsync: pauseGenerate }") :]

    assert "cancelDataflow" not in pause_block
    assert "agentService" not in source
    assert "handleUnbindTask" in pause_block
    assert "type === GenerateType.KnowledgeGraph ? false : undefined" in pause_block


def test_backend_pause_sets_durable_state_without_deleting_the_task_row():
    path = ROOT / "api/apps/services/dataset_api_service.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "delete_index")

    source = ast.unparse(function)
    assert "if not cancel_set" in source
    assert "if index_type != 'graph':\n                TaskService.delete_by_id(task_id)" in source
    assert "GraphRAG checkpoints invalidated; rebuilding graph artifacts." in source
    assert "progress=-1" in source
