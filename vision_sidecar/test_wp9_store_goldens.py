"""WP9 U6 store goldens (testdata/wp9_store_goldens.json): the fork's own store services' answers, which the Go
stores (internal/forkeval/store) are pinned against. Lab runtime: the generator (harness/wp9_store_goldens.py) still
prints the committed file."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
GOLDEN = HERE / "testdata" / "wp9_store_goldens.json"
GENERATOR = HERE / "harness" / "wp9_store_goldens.py"
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()


class CommittedGoldenTests(unittest.TestCase):
    def test_every_section_has_cells(self):
        golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
        for section, minimum in (("r9", 25), ("r10", 12), ("journal_line", 2), ("gold", 15), ("write_managed", 2),
                                 ("abstain", 8)):
            self.assertGreaterEqual(len(golden[section]), minimum, section)


@unittest.skipUnless(LAB_RUNTIME, "the vendored services import only in the lab runtime")
class GeneratorTests(unittest.TestCase):
    def test_the_generator_prints_the_committed_golden(self):
        done = subprocess.run([sys.executable, "-B", str(GENERATOR)], capture_output=True, timeout=300, cwd=str(HERE))
        self.assertEqual(done.returncode, 0, done.stderr.decode()[-2000:])
        self.assertEqual(json.loads(done.stdout), json.loads(GOLDEN.read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
