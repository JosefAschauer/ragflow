"""Mandatory JSON Schema checks for every published synthetic v1 envelope."""

import copy
import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator


ROOT = Path(__file__).parent
ENVELOPES = json.loads((ROOT / "fixtures/envelopes.v1.json").read_text())


class SchemaTests(unittest.TestCase):
    def test_complete_messages_validate(self):
        pairs = (
            ("ingestion-mutation.v1.schema.json", "ingestion_request"),
            ("ingestion-mutation.v1.schema.json", "ingestion_result"),
            ("query-stream.v1.schema.json", "query_request"),
            ("query-stream.v1.schema.json", "terminal_event"),
        )
        for schema_name, fixture_name in pairs:
            with self.subTest(fixture=fixture_name):
                schema = json.loads((ROOT / schema_name).read_text())
                Draft202012Validator.check_schema(schema)
                Draft202012Validator(schema).validate(ENVELOPES[fixture_name])

    def test_closed_nested_objects_reject_unknown_fields(self):
        cases = (
            ("ingestion-mutation.v1.schema.json", "ingestion_request", ("source_object",)),
            ("ingestion-mutation.v1.schema.json", "ingestion_result", ("commit_group",)),
            ("query-stream.v1.schema.json", "query_request", ("snapshot",)),
            ("query-stream.v1.schema.json", "query_request", ("history",)),
            ("query-stream.v1.schema.json", "terminal_event", ("retry",)),
        )
        for schema_name, fixture_name, path in cases:
            with self.subTest(fixture=fixture_name, path=path):
                schema = json.loads((ROOT / schema_name).read_text())
                message = copy.deepcopy(ENVELOPES[fixture_name])
                target = message
                for key in path:
                    target = target[key]
                target["unexpected"] = True
                self.assertFalse(Draft202012Validator(schema).is_valid(message))


if __name__ == "__main__":
    unittest.main()
