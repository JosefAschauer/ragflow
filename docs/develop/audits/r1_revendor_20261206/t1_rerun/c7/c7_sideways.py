"""C7: sideways decision on the T1 fixture pages (R1 vendor), upright and turned, at 216 and 648 dpi."""
import os, sys
HERE = "/tree"; sys.path[:0] = [HERE, HERE + "/vendor"]
os.environ.update(HOME="/tmp", TMPDIR="/tmp", HF_HUB_OFFLINE="1", DEVICE="cpu")
import canonical_bootstrap; canonical_bootstrap.write_inert_config()
from lab_imports import activate, VENDOR; activate(resource_base="/lab-assets"); os.chdir(VENDOR)
import logging, pdfplumber
from rag.utils import page_orientation as po
from deepdoc.parser.landscape import upright_sideways_raster
from rag.utils.pdf_render_isolated import _page_geometry
with pdfplumber.open("/in/t1-figures.pdf") as pdf:
    for i, p in enumerate(pdf.pages):
        for dpi in (216, 648):
            im = p.to_image(resolution=dpi, antialias=True).annotated
            for name, r in (("upright", im), ("turned90", im.rotate(90, expand=True))):
                s, rv, cv = po.sideways_line_structure(r)
                print(f"page{i+1} dpi{dpi} {name} size={r.size} sideways={s} row_var={rv:.1f} col_var={cv:.1f} out={upright_sideways_raster(r, logging.getLogger('c7')).size}")
        print(f"page{i+1} geometry216 sideways={_page_geometry(p, 216)['sideways']}")
