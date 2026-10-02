"""Test-only overlay generation; no Go parser or runtime is executed."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import prepare_go_capture as prepare


class OverlayTests(unittest.TestCase):
    def test_prepares_fresh_overlay_without_editing_original(self):
        repo = Path(__file__).resolve().parents[3]
        original = repo / "internal/ingestion/task/vision_seam_capture_test.go"
        before = hashlib.sha256(original.read_bytes()).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "overlay"
            path = prepare.prepare(repo, output)
            replacement = Path(json.loads(path.read_text())["Replace"][str(original)])
            source = replacement.read_text()
            self.assertIn('"internal_defaults_resolved": false', source)
            self.assertIn('"parser_output":', source)
            self.assertIn('"chunkconstruction_output":', source)
            self.assertIn('generalParams["chunk_token_size"] = 128', source)
            self.assertIn('generalParams["delimiters"] = []string{"\\n"}', source)
            with self.assertRaises(FileExistsError):
                prepare.prepare(repo, output)
        self.assertEqual(before, hashlib.sha256(original.read_bytes()).hexdigest())

    def test_source_drift_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "source changed"):
            prepare.replace_once("different source", "expected", "replacement")


if __name__ == "__main__":
    unittest.main()
