"""F-SET-4 v2: the query worker's copy of check_embedding's verdict (fork_embedding_check.py).

CopyDriftTests read only source and run anywhere: the vendored function's digest is pinned (a re-vendor that changes
it fails here until the copy is re-reviewed), and the copy's helpers and body are the vendored statements.

GoldenTests need numpy and the lab interpreter's stdlib (the vendored common/constants.py needs Python 3.11+): the
copy answers each case of testdata/embedding_check_golden.json as the fork's own function did, and the generator
(harness/gen_embedding_check_golden.py) still prints the committed file."""
import ast
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
VENDOR = HERE / "vendor"
SOURCE = VENDOR / "api" / "apps" / "services" / "dataset_api_service.py"
COPY = HERE / "fork_embedding_check.py"
GOLDEN = HERE / "testdata" / "embedding_check_golden.json"
GENERATOR = HERE / "harness" / "gen_embedding_check_golden.py"
LAB_RUNTIME = sys.version_info >= (3, 11)


def vendored_check():
    source = SOURCE.read_text(encoding="utf-8")
    nodes = [n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == "check_embedding"]
    assert len(nodes) == 1
    return source, nodes[0]


class CopyDriftTests(unittest.TestCase):
    """The copy lives outside the vendor tree, so the manifest's lab_change record (vendored files only) cannot hold
    it: this digest is its record (RouteCopyDriftTests pattern). Digest = sha256 of ast.get_source_segment of the
    vendored check_embedding (dataset_api_service.py:2122-2344 at fork de13f98db)."""

    REVIEWED = "5dd85b99e831be4f2901d8f6f030f72d6fbc38e154fe88ef659a2b536ac46517"

    def test_the_vendored_function_is_the_reviewed_one(self):
        source, node = vendored_check()
        segment = ast.get_source_segment(source, node)
        assert segment is not None
        self.assertEqual(hashlib.sha256(segment.encode()).hexdigest(), self.REVIEWED)

    def test_the_copy_is_the_vendored_statements(self):
        _, fork = vendored_check()
        copy = ast.parse(COPY.read_text(encoding="utf-8"))
        nested = {n.name: n for n in fork.body if isinstance(n, ast.FunctionDef)}
        copied = {n.name: n for n in copy.body if isinstance(n, ast.FunctionDef)}
        self.assertEqual(sorted(copied), ["_clean", "_cos_sim", "_to_1d", "check"])
        for name in ("_to_1d", "_cos_sim", "_clean"):
            self.assertEqual(ast.dump(copied[name]), ast.dump(nested[name]), name)
        first = ast.dump(ast.parse("results, eff_sims = [], []").body[0])
        start = next(i for i, n in enumerate(fork.body) if ast.dump(n) == first)
        self.assertEqual([ast.dump(n) for n in copied["check"].body], [ast.dump(n) for n in fork.body[start:]])
        self.assertEqual([a.arg for a in copied["check"].args.args], ["dataset_id", "embd_id", "emb_mdl", "samples"])
        # The body reads exactly these outside names; the copy's module provides them and nothing else.
        imports = [ast.unparse(n) for n in copy.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        self.assertEqual(imports, ["import logging", "import re", "import numpy as np",
                                   "from common.constants import RetCode"])


class StubBundle:
    """The golden's stub encoder (harness/gen_embedding_check_golden.stub_bundle)."""

    def __init__(self, encoder):
        self.encoder = encoder

    def encode(self, texts):
        import numpy as np
        if "raises" in self.encoder:
            raise RuntimeError(self.encoder["raises"])
        return np.array([np.array(self.encoder["vectors"][t]) for t in texts]), 3 * len(texts)


@unittest.skipUnless(LAB_RUNTIME, "the vendored constants need Python 3.11+ (the lab runtime)")
class GoldenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(VENDOR))
        import fork_embedding_check
        cls.copy = fork_embedding_check
        cls.golden = json.loads(GOLDEN.read_text(encoding="utf-8"))

    def test_the_golden_is_generated_from_the_vendored_file(self):
        self.assertEqual(self.golden["source_sha256"], hashlib.sha256(SOURCE.read_bytes()).hexdigest())

    def test_the_copy_answers_every_case_as_the_fork(self):
        self.assertGreaterEqual(len(self.golden["cases"]), 12)
        for case in self.golden["cases"]:
            with self.subTest(case=case["name"]):
                status, result = self.copy.check(self.golden["dataset_id"], self.golden["embd_id"],
                                                 StubBundle(case["encoder"]), case["samples"])
                self.assertEqual([status, json.loads(json.dumps(result))], case["answer"])

    def test_the_edge_case_sits_on_the_edge(self):
        # E8: the unrounded mean is below 0.9 and rounds to it, so ">= 0.9" is decided on round(mean, 6).
        case = next(c for c in self.golden["cases"] if c["name"].startswith("E8 the 0.9 edge"))
        vector = case["encoder"]["vectors"]["alpha"]
        sim = self.copy._cos_sim(vector, case["samples"][0]["vector"])
        self.assertLess(sim, 0.9)
        self.assertEqual(round(sim, 6), 0.9)
        self.assertIs(case["answer"][0], True)

    def test_the_generator_prints_the_committed_golden(self):
        done = subprocess.run([sys.executable, "-B", str(GENERATOR)], capture_output=True, timeout=300, cwd=str(HERE))
        self.assertEqual(done.returncode, 0, done.stderr.decode()[-2000:])
        self.assertEqual(json.loads(done.stdout), self.golden)


if __name__ == "__main__":
    unittest.main()
