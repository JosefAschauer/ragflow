"""RC-417 control: the fork's naive.chunk on the fixture, DeepDOC, the fork dataset's parser_config; per-stage box dumps."""
import hashlib, json, os, sys, unicodedata
HERE = os.environ.get("TREE", "/sidecar")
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
import deepdoc.parser.pdf_parser as pp
import deepdoc.parser.landscape as ls
from rag.utils.page_orientation import sideways_line_structure as _sls
_orig_up = ls.upright_sideways_raster
def _up(im, lg):
    sw, rv, cv = _sls(im)
    print("SIDEWAYS", im.size, sw, "row_var=%.0f col_var=%.0f" % (rv, cv))
    return im if os.environ.get("NO_SIDEWAYS") else _orig_up(im, lg)
ls.upright_sideways_raster = _up
src = pp.__file__
print("PARSER", src, hashlib.md5(open(src, "rb").read()).hexdigest())
P = pp.RAGFlowPdfParser
log = []

def script(ch):
    if ch.isspace(): return "space"
    n = unicodedata.name(ch, "?").split()[0]
    return {"CJK": "Han", "THAI": "Thai", "LATIN": "Latin"}.get(n, n if n in ("FULLWIDTH", "IDEOGRAPHIC", "DIGIT") else "other")

def snap(self, stage):
    boxes = [{k: (round(v, 1) if isinstance(v, float) else v) for k, v in b.items() if k in
              ("page_number", "x0", "x1", "top", "bottom", "layout_type", "layoutno", "text")} for b in (self.boxes or [])
             if isinstance(b, dict)]
    for b in boxes:
        b["text"] = (b.get("text") or "")[:80]
    rec = {"stage": stage, "n": len(boxes), "boxes": boxes[:60],
           "table_rotations": {str(k): str(v)[:200] for k, v in (getattr(self, "table_rotations", None) or {}).items()}}
    if stage == "__images__":
        pcs = getattr(self, "page_chars", None) or []
        rec["page_chars"] = [{"n": len(pc), "scripts": {s: sum(1 for c in pc for ch in c.get("text", "") if script(ch) == s)
                              for s in ("Latin", "Han", "Thai", "other")},
                              "upright": sum(1 for c in pc if c.get("upright", True))} for pc in pcs]
        rec["page_sources"] = [str(x)[:300] for x in (getattr(self, "page_sources", None) or [])]
        print("PAGE_SOURCES", rec["page_sources"])
        rec["page_wh"] = [(im.size if hasattr(im, "size") else None) for im in (getattr(self, "page_images", None) or [])]
        rec["box_keys"] = sorted(set(k for b in (self.boxes or []) for bb in (b if isinstance(b, list) else [b]) for k in bb))
        rec["boxes_raw"] = [[{k: (round(v, 1) if isinstance(v, float) else v) for k, v in bb.items()
                              if k in ("x0", "x1", "top", "bottom", "text", "txt_source", "source")}
                             for bb in (pg if isinstance(pg, list) else [pg])][:40] for pg in (self.boxes or [])]
    log.append(rec)

for name in ("__images__", "_layouts_rec", "_table_transformer_job", "_text_merge", "_extract_table_figure",
             "_naive_vertical_merge", "_concat_downward"):
    orig = getattr(P, name)
    def wrap(self, *a, _o=orig, _n=name, **k):
        r = _o(self, *a, **k)
        try:
            snap(self, _n)
        except Exception as e:
            log.append({"stage": _n, "snap_error": repr(e)})
        return r
    setattr(P, name, wrap)

from rag.app import naive
pdf = open(sys.argv[1], "rb").read()
cfg = {"layout_recognize": "DeepDOC", "enable_vision_rag": False, "auto_keywords": 0, "auto_questions": 0,
       "chunk_token_num": 512, "delimiter": "\n!?。；！？"}
res = naive.chunk("rc408_wraps.pdf", binary=pdf, from_page=0, to_page=100000, lang="English",
                  callback=lambda *a, **k: None, parser_config=cfg)
out = {"chunks": [{"content": c.get("content_with_weight"), "positions": c.get("position_int")} for c in res], "stages": log}
json.dump(out, open(sys.argv[2], "w"), ensure_ascii=False, indent=1, default=float)
for c in out["chunks"]:
    print("CHUNK", json.dumps(c, ensure_ascii=False, default=float)[:600])
