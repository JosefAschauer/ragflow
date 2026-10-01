"""Mandatory JSON Schema checks for every published synthetic v1 envelope."""

import copy
import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator


ROOT = Path(__file__).parent
ENVELOPES = json.loads((ROOT / "fixtures/envelopes.v1.json").read_text())


class SchemaTests(unittest.TestCase):
    def test_text_chunk_without_image_or_geometry_validates(self):
        schema = json.loads((ROOT / "ingestion-mutation.v1.schema.json").read_text())
        message = copy.deepcopy(ENVELOPES["ingestion_request"])
        chunk = message["canonical_chunks"][0]
        for field in ("img_id", "display_img_id", "display_position_int", "source_blocks_json"):
            chunk.pop(field)
        chunk["content_with_weight"] = "Plain text"
        validator = Draft202012Validator(schema)
        validator.validate(message)
        chunk.pop("position_int")
        validator.validate(message)

    def test_optional_canonical_fields_reject_malformed_values(self):
        schema = json.loads((ROOT / "ingestion-mutation.v1.schema.json").read_text())
        validator = Draft202012Validator(schema)
        for field, value in (("img_id", None), ("img_id", 7), ("img_id", []),
                             ("position_int", "bad"), ("display_img_id", 7),
                             ("display_position_int", "bad"), ("artifact_group_id", [])):
            with self.subTest(field=field, value=value):
                message = copy.deepcopy(ENVELOPES["ingestion_request"])
                message["canonical_chunks"][0][field] = value
                self.assertFalse(validator.is_valid(message))

    def test_required_identity_scope_and_content_remain_required(self):
        schema = json.loads((ROOT / "ingestion-mutation.v1.schema.json").read_text())
        validator = Draft202012Validator(schema)
        cases = (("canonical_chunks", ("id", "doc_id", "kb_id", "content_with_weight")),
                 ("identity", ("tenant_id", "dataset_id", "document_id", "task_id", "generation")),
                 ("authorized_document", ("tenant_id", "dataset_id", "document_id", "authorization_epoch")))
        for section, fields in cases:
            for field in fields:
                with self.subTest(section=section, field=field):
                    message = copy.deepcopy(ENVELOPES["ingestion_request"])
                    target = message[section][0] if section == "canonical_chunks" else message[section]
                    del target[field]
                    self.assertFalse(validator.is_valid(message))

    def test_arbitrary_canonical_fields_and_existing_image_are_preserved(self):
        schema = json.loads((ROOT / "ingestion-mutation.v1.schema.json").read_text())
        message = copy.deepcopy(ENVELOPES["ingestion_request"])
        chunk = message["canonical_chunks"][0]
        chunk["source_region_provenance"] = {"unknown": [1, {"native": False}]}
        chunk["arbitrary_parser_field"] = {"nested": [None, 3.5, "exact"]}
        original = copy.deepcopy(message)
        Draft202012Validator(schema).validate(message)
        self.assertEqual(message, original)
        self.assertEqual(json.loads(json.dumps(message)), original)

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
