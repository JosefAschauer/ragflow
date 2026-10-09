"""Gate Q1 authentication goldens: testdata/q1_auth_goldens.json is what this runtime's itsdangerous answers for the
tokens `harness/gen_auth_goldens.py` mints and crafts. An itsdangerous bump that changes `loads` fails here; the Go
route shell's port (internal/forkquery/route/auth.go) is pinned against the same file. The generator runs in a child
interpreter, as the other golden generators do."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()
GOLDEN = HERE / "testdata" / "q1_auth_goldens.json"
GENERATOR = HERE / "harness" / "gen_auth_goldens.py"


class AuthGoldenTests(unittest.TestCase):
    def test_committed_shape(self):
        golden = json.loads(GOLDEN.read_bytes())
        self.assertEqual(golden["python"].split(".")[:2], ["3", "13"])
        self.assertEqual(golden["itsdangerous"], "2.2.0")
        names = [c["name"] for c in golden["cases"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertGreaterEqual(len(names), 50)
        self.assertTrue(any(c["want"]["ok"] for c in golden["cases"]))
        self.assertTrue(any(not c["want"]["ok"] for c in golden["cases"]))

    @unittest.skipUnless(LAB_RUNTIME, "the lab runtime holds the production venv's itsdangerous")
    def test_regenerated_equals_committed(self):
        # Fresh tokens carry the minting time; compare everything but the tokens' timestamps by decoding both.
        out = subprocess.run([sys.executable, "-B", str(GENERATOR)], cwd=HERE, capture_output=True, check=True,
                             timeout=300).stdout
        fresh = json.loads(out)
        committed = json.loads(GOLDEN.read_bytes())
        self.assertEqual([(c["name"], c["want"]) for c in fresh["cases"]],
                         [(c["name"], c["want"]) for c in committed["cases"]])
        self.assertEqual({k: v for k, v in fresh.items() if k != "cases"},
                         {k: v for k, v in committed.items() if k != "cases"})


if __name__ == "__main__":
    unittest.main()
