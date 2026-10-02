"""Pins: a metadata schema is a contract on the model's ANSWER, not a hint.

`metadata_schema` already encodes what the operator declared — the keys, their
`enum` of allowed values, `additionalProperties: False` — and that schema is
handed to the model. Nothing checked what came back, so a live config declaring
exactly one key with `enum: ["TCM"]` accepted mojibake and free text under that
key and wrote it to the document: 955 distinct metadata keys accumulated on one
dataset, including strings used as field names.
"""

from copy import deepcopy

from common.metadata_utils import enforce_metadata_schema, metadata_schema, turn2jsonschema

SCHEMA = turn2jsonschema([{"key": "domain", "description": "TCM", "enum": ["TCM"]}])


def test_a_value_outside_the_declared_enum_is_rejected():
    kept, rejected = enforce_metadata_schema({"domain": ["симill根本就不be", "气低"]}, SCHEMA)
    assert kept == {}
    assert rejected == ["domain=['симill根本就不be', '气低']"], "the refused VALUES are named, not just the key"


def test_the_permitted_part_of_a_list_survives():
    """Dropping the whole key would lose a correct value because the model
    added a wrong one beside it."""
    kept, rejected = enforce_metadata_schema({"domain": ["TCM", "Ranolazine"]}, SCHEMA)
    assert kept == {"domain": ["TCM"]}
    assert rejected == ["domain=['Ranolazine']"], "the partial drop is still reported"


def test_a_permitted_scalar_passes_through():
    kept, rejected = enforce_metadata_schema({"domain": "TCM"}, SCHEMA)
    assert kept == {"domain": "TCM"} and rejected == []


def test_undeclared_keys_are_rejected_when_the_schema_closes_the_object():
    """`additionalProperties: False` is what the operator declared; honouring it
    is how 900-odd invented field names stop being written."""
    assert metadata_schema([{"key": "domain", "enum": ["TCM"]}])["additionalProperties"] is False
    kept, rejected = enforce_metadata_schema({"domain": "TCM", "invented": "x"}, SCHEMA)
    assert kept == {"domain": "TCM"}
    assert rejected == ["invented (undeclared)"]


def test_a_key_without_an_enum_keeps_its_free_text():
    """Only the declared constraints are enforced — an operator who asked for a
    free-text key still gets free text."""
    schema = turn2jsonschema([{"key": "author", "description": "who wrote it"}])
    kept, rejected = enforce_metadata_schema({"author": "Bensky"}, schema)
    assert kept == {"author": "Bensky"} and rejected == []


def test_an_empty_schema_is_not_a_licence_to_drop_everything():
    """No declared properties means nothing to enforce; silently discarding the
    model's output there would be a different bug."""
    meta = {"anything": "goes"}
    assert enforce_metadata_schema(meta, {}) == (meta, [])
    assert enforce_metadata_schema(meta, {"type": "object", "properties": {}}) == (meta, [])


def test_the_runtime_shape_is_a_json_string():
    """`gen_metadata` returns the model's answer as a STRING and the cache may
    return str/bytes. An earlier version of this guard only accepted dicts and
    therefore discarded ALL metadata on both executor paths — a total outage
    that reads as success, because the 955-key symptom disappears along with
    the feature. This test previously asserted that broken behaviour."""
    assert enforce_metadata_schema('{"domain": "TCM"}', SCHEMA) == ({"domain": "TCM"}, [])
    assert enforce_metadata_schema(b'{"domain": "TCM"}', SCHEMA) == ({"domain": "TCM"}, [])


def test_an_unreadable_answer_is_reported_not_swallowed():
    """json_repair returns "" rather than raising, so an except-clause never
    fires; a non-empty answer we cannot read must still be visible."""
    kept, refused = enforce_metadata_schema("not json at all", SCHEMA)
    assert kept == {} and refused == ["<unreadable model answer>"]


def test_nothing_to_do_is_not_reported_as_a_failure():
    assert enforce_metadata_schema(None, SCHEMA) == ({}, [])
    assert enforce_metadata_schema("", SCHEMA) == ({}, [])


def test_refusals_name_the_values_not_just_the_key():
    """A partially-filtered list KEEPS the key, so logging the key alone reads
    as though the whole field was lost."""
    _kept, refused = enforce_metadata_schema({"domain": ["TCM", "Ranolazine"]}, SCHEMA)
    assert refused == ["domain=['Ranolazine']"]


def test_enum_matching_is_exact():
    """Deliberate: the enum is a contract, so near-misses are refused rather
    than coerced. Recorded as a decision because it visibly costs coverage when
    a model answers 'tcm' for enum ['TCM']."""
    assert enforce_metadata_schema({"domain": "tcm"}, SCHEMA)[0] == {}
    assert enforce_metadata_schema({"domain": " TCM"}, SCHEMA)[0] == {}


def test_a_fresh_extraction_corrects_a_stale_declared_value():
    """Declared keys take the fresh value — otherwise a re-parse can never
    correct a value written before the schema existed."""
    from common.metadata_utils import enforce_declared_keys

    stored = {"domain": ["симill根本就不be"], "outline": [{"t": "Chapter 1"}], "author": "operator"}
    merged = enforce_declared_keys(stored, {"domain": "TCM"}, SCHEMA)
    assert merged["domain"] == "TCM"


def test_undeclared_stored_fields_are_never_touched():
    """The PDF outline and operator-set fields are not part of an extraction
    schema; enforcing the whole merged object against it would delete them."""
    from common.metadata_utils import enforce_declared_keys

    stored = {"outline": [{"t": "Chapter 1"}], "author": "operator"}
    merged = enforce_declared_keys(stored, {"domain": "TCM"}, SCHEMA)
    assert merged["outline"] == [{"t": "Chapter 1"}]
    assert merged["author"] == "operator"


def test_annotating_the_prompt_does_not_edit_the_operators_schema():
    """`gen_metadata` appends a strict-match sentence to every enum key's
    description. `turn2jsonschema` hands back the operator's OWN dict when
    parser_config already holds a JSON schema, so annotating in place re-appended
    that sentence once per chunk and stripped declared enums for later callers.
    """
    import asyncio

    from rag.prompts.generator import gen_metadata

    # An EMPTY enum is what triggers the in-place `del`; a populated one is here
    # so a future annotation of populated enums cannot slip past this pin either.
    schema = {
        "type": "object",
        "properties": {
            "domain": {"type": "string", "description": "d", "enum": ["TCM"]},
            "era": {"type": "string", "description": "e", "enum": []},
        },
    }
    before = deepcopy(schema)

    class _Model:
        llm_name = "x"
        max_length = 8192

        async def async_chat(self, *_args, **_kwargs):
            return '{"domain": "TCM"}'

    for _chunk in range(3):
        asyncio.run(gen_metadata(_Model(), schema, "content"))
    assert schema == before, "the schema handed in must come back untouched"
