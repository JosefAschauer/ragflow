"""RC-285 (fork invariant 286): the text-layer space rule, one predicate on both sides of the boundary.

Design: docs/develop/audits/rc329_rc285_space_20261128/design.md (U1). Two Go files under
`internal/deepdoc/parser/pdf/layout` are read beside this directory (in the lab-runtime suite they are mounted
read-only at `/internal/deepdoc/parser/pdf/layout`, README "Lab-runtime test suite"):

- `text_layer_space_classes.json`, the classes Go's `KeepsTextLayerSpace` decides with, must equal what
  `gen_text_layer_space_classes.py` derives from this runtime's `str.isspace`, `unicodedata` and `regex` (a Python or
  `regex` upgrade that moves a class fails here until the file is regenerated);
- `testdata/text_layer_space_cells.json` (the fork pin's 56 vectors and six lab cells, also run by Go's
  `TestKeepsTextLayerSpaceCells`) must hold for the vendored `RAGFlowPdfParser._keeps_text_layer_space`, imported
  through the verified vendor tree in a fresh process.
"""
import json
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
LAYOUT = HERE.parent / "internal" / "deepdoc" / "parser" / "pdf" / "layout"
CLASSES = LAYOUT / "text_layer_space_classes.json"
CELLS = LAYOUT / "testdata" / "text_layer_space_cells.json"
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()

SCRIPT = r'''
import json, os, sys
sys.path[:0] = [HERE, HERE + "/vendor"]
os.environ.update(HOME="/tmp", TMPDIR="/tmp", HF_HUB_OFFLINE="1", HF_HOME="/lab-hf", DEVICE="cpu", CUDA_VISIBLE_DEVICES="",
                  NLTK_DATA="/lab-assets/nltk_data:/lab-assets/ragflow_deps/nltk_data")
import canonical_bootstrap
canonical_bootstrap.write_inert_config()
from lab_imports import activate, VENDOR
activate(resource_base="/lab-assets")
os.chdir(VENDOR)
import logging
logging.disable(logging.WARNING)
from deepdoc.parser.pdf_parser import RAGFlowPdfParser
cells = json.load(open(CELLS, encoding="utf-8"))["cells"]
print("RESULT" + json.dumps({"pattern": RAGFlowPdfParser._UNSPACED_SCRIPT_CHAR.pattern,
                             "keep": [RAGFlowPdfParser._keeps_text_layer_space(c["prev"]) for c in cells]}))
'''


@unittest.skipUnless(LAB_RUNTIME, "needs the lab runtime's Python, regex and the vendored fork")
class TextLayerSpaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cells = json.loads(CELLS.read_text(encoding="utf-8"))["cells"]
        proc = subprocess.run([sys.executable, "-B", "-c", "HERE = %r\nCELLS = %r\n" % (str(HERE), str(CELLS)) + SCRIPT],
                              capture_output=True, text=True, timeout=600)
        line = [x for x in proc.stdout.splitlines() if x.startswith("RESULT")]
        if proc.returncode or not line:
            raise AssertionError("vendored helper process failed:\n" + proc.stdout[-3000:] + proc.stderr[-6000:])
        cls.vendored = json.loads(line[-1][len("RESULT"):])

    def test_committed_classes_equal_the_live_derivation(self):
        import gen_text_layer_space_classes as gen
        self.assertEqual(json.loads(CLASSES.read_text(encoding="utf-8")), json.loads(gen.render(gen.derive())))

    def test_generator_derives_with_the_vendored_pattern(self):
        import gen_text_layer_space_classes as gen
        self.assertEqual(self.vendored["pattern"], gen.UNSPACED_PATTERN)

    def test_cells_hold_for_the_vendored_helper(self):
        self.assertEqual(len(self.cells), 62)
        # 35 fork keeps + the lone ZWJ + a space reached after a mark, narrow punctuation after a mark, a lone wide comma
        self.assertEqual(sum(c["keep"] for c in self.cells), 39)
        for cell, got in zip(self.cells, self.vendored["keep"], strict=True):
            with self.subTest(prev=ascii(cell["prev"])):
                self.assertIs(got, cell["keep"])


if __name__ == "__main__":
    unittest.main()
