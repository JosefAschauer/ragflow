"""PINNING (invariant 147f, 2026-09-23): dataset Element grouping forces a PDF atomic regardless
of its per-document chunk size. The per-document dialog's slider has min 1, so a document copy
of `chunk_token_num = 1` silently opted a PDF out of grouping (Yang: parse would finish with 0
groups and the grouping VLM never called). Text-born documents keep their own chunk size.
"""
import ast
from pathlib import Path

from rag.utils.element_grouping import grouping_effective_parser_config, is_element_grouping_active

GROUPING_KB = {"chunk_token_num": 0, "children_delimiter": ""}
ROOT = Path(__file__).resolve().parents[4]


def test_grouping_mode_mirrors_the_web_toggle():
    assert is_element_grouping_active(GROUPING_KB)
    assert not is_element_grouping_active({"chunk_token_num": 512, "children_delimiter": ""})
    assert not is_element_grouping_active({"chunk_token_num": 0, "children_delimiter": "\n"})
    assert not is_element_grouping_active({})
    assert not is_element_grouping_active(None)


def test_grouping_dataset_forces_a_pdf_atomic_over_its_document_copy():
    doc = {"chunk_token_num": 1, "children_delimiter": "\n", "enable_children": True, "layout_recognize": "Docling"}
    eff = grouping_effective_parser_config(doc, GROUPING_KB, "Yang.PDF")
    assert (eff["chunk_token_num"], eff["children_delimiter"], eff["enable_children"]) == (0, "", False)
    assert eff["layout_recognize"] == "Docling"
    assert doc["chunk_token_num"] == 1, "the persisted document config must not be mutated"


def test_text_documents_keep_their_own_chunk_size():
    doc = {"chunk_token_num": 300, "children_delimiter": ""}
    for name in ("notes.docx", "book.epub", "page.md", "data.txt"):
        assert grouping_effective_parser_config(doc, GROUPING_KB, name)["chunk_token_num"] == 300


def test_non_grouping_dataset_leaves_the_pdf_alone():
    doc = {"chunk_token_num": 256, "children_delimiter": "\n"}
    kb = {"chunk_token_num": 512, "children_delimiter": "\n"}
    assert grouping_effective_parser_config(doc, kb, "x.pdf") == doc


def _calls_helper(path, func_name):
    tree = ast.parse((ROOT / path).read_text())
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == func_name:
            return any(
                isinstance(n, ast.Call) and getattr(n.func, "id", "") == "grouping_effective_parser_config"
                for n in ast.walk(node)
            )
    raise AssertionError(f"{func_name} not found in {path}")


def test_chunking_and_enrichment_gate_read_the_same_effective_config():
    assert _calls_helper("rag/svr/task_executor_refactor/chunk_builder.py", "run_chunking")
    assert _calls_helper("rag/svr/task_executor_refactor/task_handler.py", "_run_artifact_enrichment")
