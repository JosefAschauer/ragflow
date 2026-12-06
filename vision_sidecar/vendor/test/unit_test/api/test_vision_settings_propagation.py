"""Pins: enabling vision on a dataset must reach its unparsed documents.

A document's `parser_config` is deep-copied from the dataset at upload
(`document_api.py:590`) and never updated afterwards. Enabling vision later is
PERMITTED while the dataset has no chunks — the guard only blocks it once chunks
exist — but the documents kept `enable_vision_rag: false`, and
`_effective_vision_parser_config` honours an explicit document-level `false` as
an opt-out. Result, measured live: the dataset reported vision as enabled while
all 25 of 25 documents ingested text-only, producing no vision collection at all,
with no error and no warning. One document in an established corpus was in the
same state.
"""

from unittest.mock import patch

from api.apps.services import dataset_api_service


def _docs(*rows):
    return list(rows), len(rows)


def test_unparsed_documents_receive_the_datasets_vision_settings():
    updates = {}
    docs = _docs(
        {"id": "d1", "chunk_num": 0, "parser_config": {"enable_vision_rag": False, "vision_retrieval_id": None}},
        {"id": "d2", "chunk_num": 0, "parser_config": {}},
    )
    with (
        patch.object(dataset_api_service.DocumentService, "get_by_kb_id", return_value=docs),
        patch.object(dataset_api_service.DocumentService, "update_parser_config", side_effect=lambda i, c: updates.__setitem__(i, c)),
    ):
        dataset_api_service._propagate_vision_settings_to_unparsed_documents(
            "kb", {"enable_vision_rag": True, "vision_retrieval_id": "jina@HF"}
        )
    assert updates["d1"]["enable_vision_rag"] is True
    assert updates["d1"]["vision_retrieval_id"] == "jina@HF"
    assert updates["d2"]["enable_vision_rag"] is True


def test_a_parsed_document_is_left_alone():
    """Its stored vectors were produced under the old setting; silently changing
    the snapshot would make config and index disagree. That one needs a re-parse,
    which is the operator's call."""
    updates = {}
    docs = _docs({"id": "parsed", "chunk_num": 42, "parser_config": {"enable_vision_rag": False}})
    with (
        patch.object(dataset_api_service.DocumentService, "get_by_kb_id", return_value=docs),
        patch.object(dataset_api_service.DocumentService, "update_parser_config", side_effect=lambda i, c: updates.__setitem__(i, c)),
    ):
        dataset_api_service._propagate_vision_settings_to_unparsed_documents("kb", {"enable_vision_rag": True})
    assert updates == {}


def test_documents_already_in_sync_are_not_rewritten():
    updates = {}
    docs = _docs({"id": "d1", "chunk_num": 0, "parser_config": {"enable_vision_rag": True}})
    with (
        patch.object(dataset_api_service.DocumentService, "get_by_kb_id", return_value=docs),
        patch.object(dataset_api_service.DocumentService, "update_parser_config", side_effect=lambda i, c: updates.__setitem__(i, c)),
    ):
        dataset_api_service._propagate_vision_settings_to_unparsed_documents("kb", {"enable_vision_rag": True})
    assert updates == {}


def test_a_failure_to_read_documents_does_not_break_the_update(caplog):
    with (
        patch.object(dataset_api_service.DocumentService, "get_by_kb_id", side_effect=RuntimeError("db down")),
        caplog.at_level("ERROR"),
    ):
        dataset_api_service._propagate_vision_settings_to_unparsed_documents("kb", {"enable_vision_rag": True})
    assert caplog.records, "the failure was swallowed silently"


def test_a_document_that_is_mid_parse_is_left_alone():
    """`chunk_num` is incremented at the END of parsing, so a document being
    parsed right now still reads 0. Rewriting its snapshot would put the config
    out of step with vectors already being written for it."""
    updates = {}
    docs = _docs({"id": "running", "chunk_num": 0, "progress": 0.4, "parser_config": {"enable_vision_rag": False}})
    with (
        patch.object(dataset_api_service.DocumentService, "get_by_kb_id", return_value=docs),
        patch.object(dataset_api_service.DocumentService, "update_parser_config", side_effect=lambda i, c: updates.__setitem__(i, c)),
    ):
        dataset_api_service._propagate_vision_settings_to_unparsed_documents("kb", {"enable_vision_rag": True})
    assert updates == {}, "a document that has started parsing must not have its snapshot rewritten"


def test_a_failed_document_does_receive_the_new_settings():
    """It has nothing indexed and needs a re-parse regardless, so withholding the
    dataset's settings would only make that re-parse produce the old behaviour."""
    updates = {}
    docs = _docs({"id": "failed", "chunk_num": 0, "progress": -1, "parser_config": {"enable_vision_rag": False}})
    with (
        patch.object(dataset_api_service.DocumentService, "get_by_kb_id", return_value=docs),
        patch.object(dataset_api_service.DocumentService, "update_parser_config", side_effect=lambda i, c: updates.__setitem__(i, c)),
    ):
        dataset_api_service._propagate_vision_settings_to_unparsed_documents("kb", {"enable_vision_rag": True})
    assert updates["failed"]["enable_vision_rag"] is True


def test_the_propagated_keys_are_the_executors_own_list():
    """Two copies of this allowlist drift — one already lost
    `vision_adaptive_scope` once. The service must use the executor's set."""
    from rag.utils.vision_rag import VISION_PARSER_CONFIG_KEYS

    updates = {}
    kb_config = {key: f"v-{key}" for key in VISION_PARSER_CONFIG_KEYS}
    docs = _docs({"id": "d1", "chunk_num": 0, "progress": 0, "parser_config": {}})
    with (
        patch.object(dataset_api_service.DocumentService, "get_by_kb_id", return_value=docs),
        patch.object(dataset_api_service.DocumentService, "update_parser_config", side_effect=lambda i, c: updates.__setitem__(i, c)),
    ):
        dataset_api_service._propagate_vision_settings_to_unparsed_documents("kb", kb_config)
    assert set(updates["d1"]) == set(VISION_PARSER_CONFIG_KEYS)


def test_changing_the_chunk_method_keeps_the_datasets_vision_settings():
    """A parser_id-only update replaced the whole parser_config with defaults,
    silently resetting enable_vision_rag AND slipping past the vision guard,
    which runs earlier in the request."""
    import ast
    import pathlib

    source = pathlib.Path("api/apps/services/dataset_api_service.py").read_text()
    tree = ast.parse(source)
    branch = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.If) and "parser_id" in ast.unparse(node.test) and "kb.parser_id" in ast.unparse(node.test)
    )
    body = ast.unparse(branch)
    assert "VISION_PARSER_CONFIG_KEYS" in body, "the chunk-method change no longer preserves the dataset's vision settings"


def test_the_dataset_update_propagates_after_persistence():
    """Pins the WIRING precisely: the helper must be called INSIDE update_dataset,
    and with the RELOADED row's config — calling it with the request payload
    would propagate values that were never persisted."""
    import ast
    import pathlib

    tree = ast.parse(pathlib.Path("api/apps/services/dataset_api_service.py").read_text())
    func = next(
        node for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "update_dataset"
    )
    calls = [
        node for node in ast.walk(func)
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_propagate_vision_settings_to_unparsed_documents"
    ]
    assert calls, "update_dataset does not propagate vision settings to its documents"
    argument = ast.unparse(calls[0].args[1])
    assert argument.startswith("k."), f"propagating {argument!r} rather than the persisted dataset config"
    # The change-detection baseline must be the PRE-update row (`kb`, fetched
    # before `update_by_id`), never the reloaded row — passing the persisted
    # config twice would compare every key equal and propagate nothing (codex
    # review round 2026-08-10; the one-letter variable names are the trap,
    # which is why the call passes the baseline by keyword).
    previous_args = [ast.unparse(kw.value) for kw in calls[0].keywords if kw.arg == "previous_parser_config"]
    assert previous_args, "update_dataset does not pass the pre-update config for change detection"
    baseline = previous_args[0]
    if baseline == "previous_parser_config":
        # RC-267: the pre-update config is the row-locked one the save merged onto (unlocked `kb.` as fallback).
        assigns = [ast.unparse(n.value) for n in ast.walk(func) if isinstance(n, ast.Assign)
                   and any(getattr(t, "id", "") == "previous_parser_config" for t in n.targets)]
        assert assigns == ["locked_state.get('old_parser_config', kb.parser_config or {})"], assigns
    else:
        assert baseline.startswith("kb."), f"change detection compares against {baseline!r} rather than the pre-update dataset config"


def test_an_unrelated_dataset_update_does_not_rewrite_unparsed_documents():
    """Opt-out preservation (codex review 2026-08-10): the settings form echoes
    the whole `parser_config` on every save, so propagation must fire only on a
    real value CHANGE — otherwise any unrelated update silently flips an
    explicit document-level `enable_vision_rag: false` back on."""
    updates = {}
    docs = _docs({"id": "d1", "chunk_num": 0, "parser_config": {"enable_vision_rag": False}})
    unchanged = {"enable_vision_rag": True, "vision_retrieval_id": "jina@HF"}
    with (
        patch.object(dataset_api_service.DocumentService, "get_by_kb_id", return_value=docs),
        patch.object(dataset_api_service.DocumentService, "update_parser_config", side_effect=lambda i, c: updates.__setitem__(i, c)),
    ):
        dataset_api_service._propagate_vision_settings_to_unparsed_documents("kb", dict(unchanged), dict(unchanged))
    assert updates == {}


def test_a_changed_value_still_propagates():
    """The 2026-07-30 contract holds: flipping the dataset's vision setting
    reaches unparsed documents. A key the previous config never held compares
    unequal to any new value, so first-time enablement propagates too."""
    updates = {}
    docs = _docs({"id": "d1", "chunk_num": 0, "parser_config": {"enable_vision_rag": False}})
    with (
        patch.object(dataset_api_service.DocumentService, "get_by_kb_id", return_value=docs),
        patch.object(dataset_api_service.DocumentService, "update_parser_config", side_effect=lambda i, c: updates.__setitem__(i, c)),
    ):
        dataset_api_service._propagate_vision_settings_to_unparsed_documents(
            "kb", {"enable_vision_rag": True}, {"enable_vision_rag": False}
        )
    assert updates["d1"]["enable_vision_rag"] is True

    updates.clear()
    with (
        patch.object(dataset_api_service.DocumentService, "get_by_kb_id", return_value=docs),
        patch.object(dataset_api_service.DocumentService, "update_parser_config", side_effect=lambda i, c: updates.__setitem__(i, c)),
    ):
        dataset_api_service._propagate_vision_settings_to_unparsed_documents("kb", {"enable_vision_rag": True}, {})
    assert updates["d1"]["enable_vision_rag"] is True


def test_overriding_a_document_level_opt_out_is_loud(caplog):
    """A stale snapshot and a deliberate opt-out both read as `false`, and the
    override is right for the snapshot — but it is never silent."""
    import logging

    updates = {}
    docs = _docs({"id": "d1", "chunk_num": 0, "parser_config": {"enable_vision_rag": False}})
    with (
        patch.object(dataset_api_service.DocumentService, "get_by_kb_id", return_value=docs),
        patch.object(dataset_api_service.DocumentService, "update_parser_config", side_effect=lambda i, c: updates.__setitem__(i, c)),
        caplog.at_level(logging.WARNING),
    ):
        dataset_api_service._propagate_vision_settings_to_unparsed_documents(
            "kb", {"enable_vision_rag": True}, {"enable_vision_rag": False}
        )
    assert updates["d1"]["enable_vision_rag"] is True
    assert "overriding document-level enable_vision_rag=false" in caplog.text
