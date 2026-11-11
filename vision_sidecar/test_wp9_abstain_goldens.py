"""WP9 U11 goldens (harness/wp9_abstain_goldens.py): the committed files still equal what the generator prints.
`indent` is pure CPython json and runs anywhere; the sections over vendored functions run in the lab runtime."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
GENERATOR = HERE / "harness" / "wp9_abstain_goldens.py"
REPO = HERE.parent
GOLDENS = {"indent": REPO / "internal" / "pyvalue" / "testdata" / "indent_goldens.json",
           "merge": REPO / "internal" / "forkeval" / "abstain" / "testdata" / "merge_goldens.json",
           "writes": REPO / "internal" / "forkeval" / "abstain" / "testdata" / "write_goldens.json",
           "commands": REPO / "internal" / "forkeval" / "abstain" / "testdata" / "command_goldens.json"}
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()


def generate(section):
    done = subprocess.run([sys.executable, "-B", str(GENERATOR), section], capture_output=True, timeout=300,
                          cwd=str(HERE))
    if done.returncode != 0:
        raise AssertionError(done.stderr.decode()[-2000:])
    return done.stdout.decode("utf-8")


@unittest.skipUnless(GOLDENS["indent"].is_file(), "the Go testdata is outside this checkout")
class IndentGoldenTests(unittest.TestCase):
    def test_the_generator_prints_the_committed_golden(self):
        self.assertEqual(generate("indent"), GOLDENS["indent"].read_text(encoding="utf-8"))

    def test_every_cell_has_both_forms(self):
        cells = json.loads(GOLDENS["indent"].read_text(encoding="utf-8"))["cells"]
        self.assertGreaterEqual(len(cells), 20)
        for cell in cells:
            self.assertEqual(set(cell), {"input", "ascii", "unicode"})


@unittest.skipUnless(LAB_RUNTIME and GOLDENS["merge"].is_file(), "the vendored merge imports only in the lab runtime")
class MergeGoldenTests(unittest.TestCase):
    def test_the_generator_prints_the_committed_golden(self):
        self.assertEqual(json.loads(generate("merge")), json.loads(GOLDENS["merge"].read_text(encoding="utf-8")))

    def test_fix_and_parity_cells_both_present(self):
        cells = json.loads(GOLDENS["merge"].read_text(encoding="utf-8"))["cells"]
        self.assertTrue(any(c["parity"] for c in cells) and any(not c["parity"] for c in cells))



@unittest.skipUnless(GOLDENS["commands"].is_file(), "the Go testdata is outside this checkout")
class CommandGoldenTests(unittest.TestCase):
    def test_the_generator_prints_the_committed_golden(self):
        self.assertEqual(generate("commands"), GOLDENS["commands"].read_text(encoding="utf-8"))


@unittest.skipUnless(LAB_RUNTIME and GOLDENS["writes"].is_file(), "the vendored writers import only in the lab runtime")
class WriteGoldenTests(unittest.TestCase):
    def test_the_generator_prints_the_committed_golden(self):
        self.assertEqual(json.loads(generate("writes")), json.loads(GOLDENS["writes"].read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
