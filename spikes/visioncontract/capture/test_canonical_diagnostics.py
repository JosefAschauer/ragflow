"""Offline observations only: no parser models, database, sockets or fork runtime."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

import canonical_diagnostics as diagnostic


class DiagnosticsTests(unittest.TestCase):
    def test_preserves_content_positions_presence_and_structural_fields(self):
        a = [{"id": "a", "content_with_weight": "body", "position_int": [[1, 0, 9, 0, 52]],
              "display_position_int": None, "source_blocks_json": "[]"}]
        b = [{"id": "b", "content_with_weight": "\nbody", "position_int": [[1, 0, 9, 0, 51]],
              "img_id": "kb-b", "display_position_int": [], "source_blocks_json": "[ ]",
              "artifact_relation": "GROUP"}]
        before = copy.deepcopy((a, b))
        report = diagnostic.compare_rows(a, b)
        paths = {d["path"] for d in report["differences"]}
        self.assertEqual({"/0/id", "/0/content_with_weight", "/0/position_int/0/4", "/0/img_id",
                          "/0/display_position_int", "/0/source_blocks_json", "/0/artifact_relation"}, paths)
        self.assertEqual(before, (a, b))
        self.assertFalse(report["exact_equal"])
        self.assertFalse(report["paired_parser_parity"])

    def test_absent_empty_null_and_numeric_types_differ(self):
        diff = diagnostic.exact_differences({}, {"img_id": "", "source_blocks_json": None})
        self.assertEqual(2, len(diff))
        self.assertTrue(all(not d["a_present"] for d in diff))
        self.assertTrue(diagnostic.exact_differences(1, 1.0))
        self.assertTrue(diagnostic.exact_differences(True, 1))

    def test_identical_rows_do_not_claim_pipeline_parity(self):
        report = diagnostic.compare_rows([{"id": "a"}], [{"id": "a"}])
        self.assertTrue(report["exact_equal"])
        self.assertFalse(report["paired_parser_parity"])

    def test_unequal_counts_and_order_are_not_remapped(self):
        self.assertFalse(diagnostic.compare_rows([{"id": "a"}], []) ["exact_equal"])
        self.assertFalse(diagnostic.compare_rows([{"id": "a"}, {"id": "b"}],
                                                [{"id": "b"}, {"id": "a"}])["exact_equal"])

    def test_snapshot_is_immutable_and_binary_is_described(self):
        value = {"raw": "\nα", "positions": [[1, 2.7, 3, 4, 5]], "binary": b"abc"}
        captured = diagnostic.bounded_snapshot(value)
        value["positions"][0][1] = 99
        assert isinstance(captured, dict)
        positions = captured["positions"]
        assert isinstance(positions, list)
        position = positions[0]
        assert isinstance(position, list)
        self.assertEqual(2.7, position[1])
        self.assertEqual("\nα", captured["raw"])
        binary = captured["binary"]
        assert isinstance(binary, dict)
        description = binary["$binary"]
        assert isinstance(description, dict)
        self.assertEqual(hashlib.sha256(b"abc").hexdigest(), description["sha256"])

    def test_sequence_string_and_depth_bounds_fail(self):
        for value in ([None] * 33, "x" * (diagnostic.LIMIT + 1)):
            with self.assertRaises(diagnostic.DiagnosticOverflow):
                diagnostic.bounded_snapshot(value)
        value = None
        for _ in range(26):
            value = [value]
        with self.assertRaises(diagnostic.DiagnosticOverflow):
            diagnostic.bounded_snapshot(value)

    def test_observer_returns_original_and_records_before_later_mutation(self):
        result = {"image": None, "text": "\nbody"}
        def original(text, enabled=True):
            return result
        owner = SimpleNamespace(parse=original)
        records = []
        with diagnostic.observe_calls([(owner, "parse", "fixture.parse")], records):
            returned = owner.parse("raw")
            self.assertIs(result, returned)
            result["text"] = "mutated"
        self.assertIs(original, owner.parse)
        self.assertEqual("\nbody", records[0]["output"]["text"])
        self.assertEqual(True, records[0]["inputs"]["enabled"])

    def test_observer_restores_inherited_method_on_exception(self):
        class Parent:
            def crop(self, text):
                raise ValueError("actual failure")
        class Parser(Parent):
            pass
        records = []
        with self.assertRaisesRegex(ValueError, "actual failure"):
            with diagnostic.observe_calls([(Parser, "crop", "fixture.crop")], records):
                Parser().crop("text")
        self.assertNotIn("crop", vars(Parser))
        self.assertEqual("ValueError", records[0]["error_type"])

    def test_observer_rolls_back_partial_installation(self):
        owner = SimpleNamespace(parse=lambda: None)
        original = owner.parse
        with self.assertRaises(AttributeError):
            with diagnostic.observe_calls([(owner, "parse", "parse"), (owner, "missing", "missing")], []):
                pass
        self.assertIs(original, owner.parse)

    def test_recorded_trial_retains_all_observed_divergences(self):
        root = Path(__file__).resolve().parents[3]
        report = json.loads((root / "docs/develop/audits/vision_copy_20261002/trial-b.json").read_text())
        a, b = [report[k]["chunks_pre_sidecar"] for k in ("trial_A", "trial_B")]
        result = diagnostic.compare_rows(a, b)
        paths = {d["path"] for d in result["differences"]}
        self.assertTrue({"/0/content_with_weight", "/0/id", "/0/position_int/0/4", "/0/img_id",
                         "/0/source_blocks_json"}.issubset(paths))
        self.assertNotIn("source_region_provenance", a[0])
        self.assertNotIn("source_region_provenance", b[0])

    def test_actual_fork_identity_reproduces_recorded_id_and_depends_on_where(self):
        # Import the complete pure helper, not extracted function text or a fake implementation.
        root = Path(__file__).resolve().parents[3]
        source = root / "vision_sidecar/vendor/rag/utils/chunk_identity.py"
        spec = importlib.util.spec_from_file_location("offline_fork_chunk_identity", source)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        report = json.loads((root / "docs/develop/audits/vision_copy_20261002/trial-b.json").read_text())
        row = report["trial_B"]["chunks_pre_sidecar"][0]
        ordinal = f'{report["task"]["from_page"]}:0'
        identity = module.parse_chunk_id(row, row["doc_id"], ordinal)
        self.assertEqual(row["id"], identity)
        self.assertNotEqual(identity, module.parse_chunk_id(row, row["doc_id"], "0:1"))
        moved = copy.deepcopy(row)
        moved["position_int"][0][4] += 1
        self.assertNotEqual(identity, module.parse_chunk_id(moved, row["doc_id"], ordinal))


if __name__ == "__main__":
    unittest.main()
