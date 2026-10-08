"""Gate Q1 route goldens (slice Q1-a2): testdata/q1_retrieval_goldens.json is what the vendored
`POST /api/v1/retrieval` answers. A vendor bump that changes the route, its decorators, the request
decoding or the error handlers fails here; the Go route shell is pinned against the same file.

The generator runs in a child interpreter, as the other fork-oracle fixtures do (TocOracleFixtureTests):
it installs process-wide state that cannot be undone inside this test process (the bootstrap's audit hook,
alarm and resource limits, socket and ORM guards, ~1,000 rewrapped service methods)."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()
GOLDEN = HERE / "testdata" / "q1_retrieval_goldens.json"


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class RetrievalGoldenTests(unittest.TestCase):
    def test_goldens_are_what_the_vendored_route_answers(self):
        env = dict(os.environ, PYTHONHASHSEED="0")
        process = subprocess.run([sys.executable, "-B", str(HERE / "harness" / "gen_retrieval_goldens.py")],
                                 capture_output=True, timeout=900, env=env)
        self.assertEqual(process.returncode, 0, process.stderr.decode(errors="replace")[-3000:])
        fresh = json.loads(process.stdout)
        committed = json.loads(GOLDEN.read_bytes())
        self.assertEqual([c["name"] for c in fresh["cases"]], [c["name"] for c in committed["cases"]])
        for new, old in zip(fresh["cases"], committed["cases"]):
            with self.subTest(case=old["name"]):
                self.assertEqual(new, old)
        self.assertEqual(fresh, committed)

    def test_committed_goldens_cover_the_required_rows(self):
        committed = json.loads(GOLDEN.read_bytes())
        by_name = {c["name"]: c for c in committed["cases"]}
        status = {name: (c["response"]["http_status"], c["response"]["json"].get("code")) for name, c in by_name.items()}
        self.assertEqual(status["unauthenticated (no user; session path)"], (401, 401))
        self.assertEqual(status["page_size 101 (ValueError before the try)"], (200, 100))
        self.assertEqual(status["in-try not_found"], (200, 102))
        self.assertEqual(status["in-try exception with code 401"], (401, 401))
        self.assertEqual(status["T1 text, one dataset"], (200, 0))  # the auth fixture ran: an owner request succeeds
        self.assertEqual({c["name"] for c in committed["cases"] if not c["exact"]},
                         {"highlight string true", "T5 highlight", "T2 with equal scores across tenants (F-Q-10)",
                          "team + children (F-Q-10)"})
        for c in committed["cases"]:
            self.assertNotIn("unmapped", c, c["name"])


if __name__ == "__main__":
    unittest.main()
