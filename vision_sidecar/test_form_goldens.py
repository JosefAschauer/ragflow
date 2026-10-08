"""Gate Q1 form decoding goldens: testdata/q1_form_goldens.json is what Quart's FormDataParser (werkzeug's
MultipartDecoder) and werkzeug's parse_options_header answer in this runtime. A Quart or werkzeug bump that changes
form decoding fails here; the Go route shell's port (internal/forkquery/route/decode.go) is pinned against the same
file. The generator runs in a child interpreter, as the other golden generators do."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()
GOLDEN = HERE / "testdata" / "q1_form_goldens.json"
GENERATOR = HERE / "harness" / "gen_form_goldens.py"


class FormGoldenTests(unittest.TestCase):
    def test_committed_shape(self):
        golden = json.loads(GOLDEN.read_bytes())
        self.assertEqual(golden["python"].split(".")[:2], ["3", "13"])
        self.assertGreaterEqual(len(golden["forms"]), 400)
        self.assertGreaterEqual(len(golden["options"]), 300)
        self.assertTrue(any(f["want"].get("form") for f in golden["forms"]))

    @unittest.skipUnless(LAB_RUNTIME, "the lab runtime holds the production venv's Quart and werkzeug")
    def test_regenerated_equals_committed(self):
        out = subprocess.run([sys.executable, "-B", str(GENERATOR)], cwd=HERE, capture_output=True, check=True,
                             timeout=300).stdout
        self.assertEqual(json.loads(out), json.loads(GOLDEN.read_bytes()))


if __name__ == "__main__":
    unittest.main()
