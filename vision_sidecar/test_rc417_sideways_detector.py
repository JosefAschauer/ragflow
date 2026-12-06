"""RC-417 (fork invariant 316): the upright one-column fixture is not called sideways, at the parse's and the frame's dpi.

The vendored `rag/utils/page_orientation.py` `sideways_line_structure` calls a raster sideways only when the column-ink
variance exceeds the row-ink variance AND the column projection has more edges per ink pixel than the row projection.
Before the fix the variance test alone turned `testdata/rc417/rc408_wraps.pdf` (Latin, Han and Thai paragraphs in one
170 pt column) by 90 degrees, and the parse lost the Latin and Thai paragraphs without an error.

The fork's own pin (`vendor/test/unit_test/rag/utils/test_sideways_detector_inv316.py`) reads that PDF from
`fixtures/`, which the vendor allowlist does not take, so its P1 cell runs here against the lab copy (same md5).

RC-478: the vision frame probe decides at 216 dpi (`DEEPDOC_RASTER_DPI`), and `__images__` has a branch that
re-renders at three times the zoom (648 dpi). That branch cannot fire for a document with pages: `self.boxes` holds
one list per page, so `len(self.boxes) == 0` needs an empty window (RC-130, sol r1 finding 1). The 648 dpi cells
therefore pin a property of the detector on the raster, not a path the parse takes. The edge conjunct is
resolution-dependent, so the decision is pinned at both dpi, upright and turned either way. All six cells are
upright: a turned narrow column is a horizontal band, which the variance test already calls upright.

Runs the verified vendor tree in a fresh process (LAB_RUNTIME tier, as `test_rc344_gap_guard`).
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
FIXTURE = HERE / "testdata" / "rc417" / "rc408_wraps.pdf"
FIXTURE_MD5 = "05f44159b97192f090158af50d89e3df"  # the fork pin's _FIXTURE_MD5
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()

SCRIPT = r'''
import json, logging, os, sys
sys.path[:0] = [HERE, HERE + "/vendor"]
os.environ.update(HOME="/tmp", TMPDIR="/tmp", HF_HUB_OFFLINE="1", HF_HOME="/lab-hf", DEVICE="cpu", CUDA_VISIBLE_DEVICES="",
                  NLTK_DATA="/lab-assets/nltk_data:/lab-assets/ragflow_deps/nltk_data")
import canonical_bootstrap
canonical_bootstrap.write_inert_config()
from lab_imports import activate, VENDOR
activate(resource_base="/lab-assets")
os.chdir(VENDOR)
logging.disable(logging.WARNING)
import numpy as np
import pdfplumber
from deepdoc.parser.landscape import upright_sideways_raster
from rag.utils import page_orientation
from rag.utils.pdf_render_isolated import _page_geometry
from rag.utils.vision_frame import DEEPDOC_RASTER_DPI


def components(img):
    binary = (np.array(img.convert("L"), dtype=np.float32) < 180.0).astype(np.float32)
    rows, cols = binary.sum(axis=1), binary.sum(axis=0)
    edges = page_orientation._edges_per_ink
    return [bool(rows.var() < cols.var()), bool(edges(cols) > edges(rows))]


out = {"frame_dpi": DEEPDOC_RASTER_DPI, "cells": {}}
with pdfplumber.open(FIXTURE) as pdf:
    page = pdf.pages[0]
    for dpi in (DEEPDOC_RASTER_DPI, DEEPDOC_RASTER_DPI * 3):
        raster = page.to_image(resolution=dpi, antialias=True).annotated
        for turn in (0, 90, 270):
            img = raster.rotate(turn, expand=True) if turn else raster
            out["cells"]["%d/%d" % (dpi, turn)] = {
                "components": components(img),
                "sideways": page_orientation.sideways_line_structure(img)[0],
                "kept": upright_sideways_raster(img, logging.getLogger("rc417")).size == img.size,
            }
    out["frame_probe_sideways"] = _page_geometry(page, DEEPDOC_RASTER_DPI)["sideways"]
print("RESULT" + json.dumps(out))
'''


class FixtureTests(unittest.TestCase):
    def test_the_lab_copy_is_the_fork_fixture(self):
        self.assertEqual(hashlib.md5(FIXTURE.read_bytes()).hexdigest(), FIXTURE_MD5)


@unittest.skipUnless(LAB_RUNTIME, "needs the lab runtime's Python, pdfplumber and the vendored fork")
class SidewaysDetectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        proc = subprocess.run(
            [sys.executable, "-B", "-c", "HERE = %r\nFIXTURE = %r\n" % (str(HERE), str(FIXTURE)) + SCRIPT],
            capture_output=True, text=True, timeout=600)
        line = [x for x in proc.stdout.splitlines() if x.startswith("RESULT")]
        if proc.returncode or not line:
            raise AssertionError("vendored detector process failed:\n" + proc.stdout[-3000:] + proc.stderr[-6000:])
        cls.got = json.loads(line[-1][len("RESULT"):])

    def test_the_frame_dpi_is_216(self):
        self.assertEqual(self.got["frame_dpi"], 216)

    def test_p1_the_fixture_stays_upright_in_both_callers(self):
        # the fork pin's P1: (variance True, edges False); neither upright_sideways_raster nor the frame probe turns it
        cell = self.got["cells"]["216/0"]
        self.assertEqual(cell["components"], [True, False])
        self.assertIs(cell["sideways"], False)
        self.assertIs(cell["kept"], True)
        self.assertIs(self.got["frame_probe_sideways"], False)

    def test_rc478_the_decision_agrees_at_216_and_648_dpi(self):
        want = {
            "0": {"components": [True, False], "sideways": False, "kept": True},
            "90": {"components": [False, True], "sideways": False, "kept": True},
            "270": {"components": [False, True], "sideways": False, "kept": True},
        }
        for dpi in (216, 648):
            for turn, cell in want.items():
                with self.subTest(dpi=dpi, turn=turn):
                    self.assertEqual(self.got["cells"]["%d/%s" % (dpi, turn)], cell)


if __name__ == "__main__":
    unittest.main()
