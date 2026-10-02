"""Pins for the destructive metadata purge.

The tool exists because enforcement stops undeclared keys from being written but
cannot un-write the ones a model already invented. It rewrites documents, so the
question "what counts as declared" has to match the executors EXACTLY — an
earlier version recomputed it and dropped `built_in_metadata` for
JSON-Schema-shaped configs, which under --apply would have deleted every
built-in field on the dataset.
"""

import importlib.util
import pathlib
import sys

BUILT_IN = [{"key": "author", "description": "who wrote it"}]


def _module():
    """Import the script without running it (it calls init_settings at import)."""
    path = pathlib.Path("scripts/purge_undeclared_metadata.py")
    spec = importlib.util.spec_from_file_location("purge_undeclared_metadata", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_built_ins_count_as_declared_for_a_list_shaped_config():
    declared = _module().declared_keys({"metadata": [{"key": "domain", "enum": ["TCM"]}], "built_in_metadata": BUILT_IN})
    assert declared == {"domain", "author"}


def test_built_ins_count_as_declared_for_a_json_schema_shaped_config():
    """The shape that made this a Critical: a dict schema with built-ins beside
    it. Recomputing the merge here missed them, so --apply would have deleted
    every built-in field."""
    config = {
        "metadata": {"type": "object", "properties": {"domain": {"type": "string", "enum": ["TCM"]}}, "additionalProperties": False},
        "built_in_metadata": BUILT_IN,
    }
    assert _module().declared_keys(config) == {"domain", "author"}


def test_a_dataset_declaring_nothing_yields_no_declared_keys():
    """`main` refuses to run in this case — with nothing declared, every stored
    key would count as undeclared and be deleted."""
    empty_schema = {"type": "object", "properties": {}, "additionalProperties": False}
    assert _module().declared_keys({"metadata": empty_schema}) == set()
    assert _module().declared_keys({}) == set()


def test_the_outline_is_never_treated_as_an_invented_key():
    assert "outline" in _module().STRUCTURAL_KEYS


def test_this_repo_s_own_structural_fields_are_protected():
    """What actually happened: the historical 955-key mess was already gone, so
    the only undeclared keys left in the store were the five text-provenance
    fields THIS REPO writes (scripts/backfill_text_provenance.py, invariant #63)
    on 55 documents. An --apply run would have deleted them."""
    protected = _module().STRUCTURAL_KEYS
    for key in ("outline", "text_provenance", "text_image_coverage", "text_invisible_ratio", "text_font_variety", "text_pages_sampled"):
        assert key in protected, f"{key} is written by a non-extraction path and must never be purged"


def test_deleting_requires_the_operator_to_name_the_keys():
    """The tool cannot distinguish an invented key from an operator- or
    connector-set one, so --apply alone must not be a licence to delete
    everything undeclared."""
    import subprocess
    import sys

    done = subprocess.run(
        [sys.executable, "scripts/purge_undeclared_metadata.py", "--kb-id", "x", "--apply"],
        capture_output=True,
        text=True,
    )
    assert done.returncode != 0
    assert "--keys" in (done.stdout + done.stderr)


def test_the_purge_fails_closed_when_it_cannot_hold_the_lock():
    """The metadata lock fails OPEN for parsers — a stalled parse is worse than a
    lost merge. This tool DELETES, so the same fail-open would let a concurrent
    writer's key, added after our read, be dropped by the whole-object rewrite
    without the operator ever naming it. Deleting must fail closed.
    """
    import ast
    import pathlib

    source = pathlib.Path("scripts/purge_undeclared_metadata.py").read_text()
    tree = ast.parse(source)
    lock_blocks = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.With) and any("document_metadata_lock" in ast.unparse(item.context_expr) for item in node.items)
    ]
    assert lock_blocks, "the purge no longer takes the metadata lock"
    for block in lock_blocks:
        assert any(item.optional_vars is not None for item in block.items), "the lock result is not captured — a failed lock cannot be detected"
        body = ast.unparse(block)
        assert "not locked" in body and "continue" in body, "a document whose lock was not acquired must be skipped, not rewritten"
