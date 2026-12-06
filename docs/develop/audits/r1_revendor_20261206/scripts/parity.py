import os, sys
HERE = "/tree"; sys.path[:0] = [HERE, HERE + "/vendor"]
os.environ.update(HOME="/tmp", TMPDIR="/tmp", HF_HUB_OFFLINE="1", DEVICE="cpu")
import canonical_bootstrap; canonical_bootstrap.write_inert_config()
from lab_imports import activate, VENDOR; activate(resource_base="/lab-assets"); os.chdir(VENDOR)
import numpy as np, pdfplumber
from rag.utils import page_orientation as po
from deepdoc.parser.landscape import upright_sideways_raster
from rag.utils.pdf_render_isolated import _page_geometry
import logging
def comp(img):
    b = (np.array(img.convert("L"), dtype=np.float32) < 180.0).astype(np.float32)
    r, c = b.sum(axis=1), b.sum(axis=0)
    return bool(r.var() < c.var()), round(po._edges_per_ink(c), 5), round(po._edges_per_ink(r), 5)
with pdfplumber.open(HERE + "/testdata/rc417/rc408_wraps.pdf") as pdf:
    p = pdf.pages[0]
    for dpi in (216, 648):
        im = p.to_image(resolution=dpi, antialias=True).annotated
        for name, r in (("upright", im), ("turned", im.rotate(90, expand=True)), ("turned270", im.rotate(270, expand=True))):
            print(dpi, name, r.size, po.sideways_line_structure(r)[0], comp(r), upright_sideways_raster(r, logging.getLogger("x")).size)
    print("geometry216", _page_geometry(p, 216)["sideways"])
