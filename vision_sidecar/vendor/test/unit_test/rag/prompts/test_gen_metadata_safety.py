"""Regression tests for the metadata-generation crash that surfaced as
`KeyError: 'properties'` in task_executor's metadata stage.

Trigger: a parser_config metadata/built_in_metadata list containing entries
without a usable `key`. `turn2jsonschema` rejects the list as malformed and
returns `{}`, then `gen_metadata` indexes `schema["properties"]` and crashes
the entire parse. The fix downgrades that to a logged warning + skip so the
document still parses.
"""

import asyncio
import importlib.util
import logging
from pathlib import Path


def _load_generator_module():
    path = Path(__file__).resolve().parents[4] / 'rag/prompts/generator.py'
    spec = importlib.util.spec_from_file_location('ragflow_p1_generator_meta', path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class _StubChat:
    llm_name = 'stub-chat'
    max_length = 32000

    def __init__(self):
        self.calls = []

    async def async_chat(self, prompt, history):
        self.calls.append((prompt, history))
        return 'unused'


def _install_minimal_stubs(monkeypatch):
    # gen_metadata calls message_fit_in/form_message which pull from common
    # token utils — the real ones work fine, no stubbing needed. Keep this
    # function as a hook for future deferred-import stubs.
    return None


def test_gen_metadata_skips_when_schema_has_no_properties(monkeypatch, caplog):
    _install_minimal_stubs(monkeypatch)
    generator = _load_generator_module()

    chat = _StubChat()
    with caplog.at_level(logging.WARNING):
        result = asyncio.run(generator.gen_metadata(chat, {}, 'some chunk text'))

    assert result == ''
    assert chat.calls == [], 'must not call the LLM when schema is empty'
    assert any(
        'metadata schema has no usable `properties`' in record.message
        for record in caplog.records
    ), 'expected a warning explaining why metadata generation was skipped'


def test_gen_metadata_skips_when_properties_dict_is_empty(monkeypatch, caplog):
    _install_minimal_stubs(monkeypatch)
    generator = _load_generator_module()

    chat = _StubChat()
    with caplog.at_level(logging.WARNING):
        result = asyncio.run(
            generator.gen_metadata(chat, {'type': 'object', 'properties': {}}, 'chunk')
        )

    assert result == ''
    assert chat.calls == []


def test_turn2jsonschema_logs_when_input_is_malformed(caplog):
    from common.metadata_utils import turn2jsonschema

    # built_in_metadata-shaped entry missing the required `key` field — exactly
    # the production trigger for the KeyError.
    malformed = [{'type': 'string'}]

    with caplog.at_level(logging.WARNING):
        result = turn2jsonschema(malformed)

    assert result == {}
    assert any(
        'not a recognized JSON schema or metadata list' in record.message
        for record in caplog.records
    )


def test_turn2jsonschema_passes_well_formed_built_in_entry():
    from common.metadata_utils import turn2jsonschema

    schema = turn2jsonschema([{'key': 'author', 'description': 'who wrote it'}])

    assert schema['type'] == 'object'
    assert 'author' in schema['properties']


def test_task_executor_dict_shaped_metadata_passes_through_to_schema():
    """parser_config["metadata"] may be authored as a dict-form JSON schema
    (UI metadata schema editor) instead of a built_in_metadata-style list.

    Older `task_executor.gen_metadata_task` did `list(metadata_field)`, which
    extracts the dict's KEYS ('additionalProperties', 'properties', 'type')
    and made `turn2jsonschema` reject the shape. Result: metadata generation
    was silently skipped for every chunk in the document.

    Lock in the resolution rule: if `metadata` is a dict, pass it through to
    `turn2jsonschema` directly; if it is a list, concatenate with
    `built_in_metadata` as before.
    """
    from common.metadata_utils import turn2jsonschema

    metadata_field = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "domain": {
                "description": "TCM",
                "enum": ["TCM"],
                "type": "string",
            },
        },
    }
    built_in_field: list = []

    if isinstance(metadata_field, dict):
        metadata_conf = metadata_field
    else:
        metadata_conf = list(metadata_field or []) + list(built_in_field)

    schema = turn2jsonschema(metadata_conf)
    assert schema.get("type") == "object"
    assert "domain" in schema.get("properties", {})

    list_field = [{"key": "author", "description": "who wrote it"}]
    if isinstance(list_field, dict):
        metadata_conf = list_field
    else:
        metadata_conf = list(list_field or []) + list(built_in_field)
    schema_from_list = turn2jsonschema(metadata_conf)
    assert "author" in schema_from_list.get("properties", {})


def test_task_executor_metadata_merge_tolerates_missing_metadata_obj():
    """Mirror the merge loop in task_executor.build_chunks: when gen_metadata
    skipped a chunk (empty schema, cancellation, or empty cached value), the
    chunk dict will not have a `metadata_obj` key. Older code did
    `doc["metadata_obj"]` and crashed the parse with `KeyError: 'metadata_obj'`.
    The fix is to pop defensively and skip falsy values.
    """
    from common.metadata_utils import update_metadata_to

    docs = [
        {"content_with_weight": "chunk-a", "metadata_obj": {"author": "Ada"}},
        {"content_with_weight": "chunk-b"},  # gen_metadata skipped this one
        {"content_with_weight": "chunk-c", "metadata_obj": ""},  # empty cache
        {"content_with_weight": "chunk-d", "metadata_obj": {"year": "1843"}},
    ]

    metadata = {}
    for doc in docs:
        obj = doc.pop("metadata_obj", None)
        if obj:
            metadata = update_metadata_to(metadata, obj)

    assert metadata == {"author": "Ada", "year": "1843"}
    assert all("metadata_obj" not in doc for doc in docs)
