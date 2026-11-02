"""Offline: the vendored naive.chunk with Docling on a page range, printing every progress callback."""
import os, sys, traceback
os.makedirs("/tmp/cfg", exist_ok=True); os.makedirs("/tmp/docling", exist_ok=True)
open("/tmp/cfg/service_conf.yaml", "w").write("mysql:\n  name: canonical_isolated\n  host: 127.0.0.1\n  port: 1\n  user: denied\n  password: ''\nredis: {}\n")
os.environ.update(RAGFLOW_CONFIG="/tmp/cfg/service_conf.yaml", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HOME="/lab-hf",
                  DOCLING_OUTPUT_DIR="/tmp/docling", CUDA_VISIBLE_DEVICES="", DEVICE="cpu", DB_TYPE="mysql",
                  NLTK_DATA="/lab-assets/nltk_data:/lab-assets/ragflow_deps/nltk_data", LITELLM_LOCAL_MODEL_COST_MAP="True",
                  OMP_NUM_THREADS="2", TOKENIZERS_PARALLELISM="false")
sys.path.insert(0, "/sidecar")
import lab_imports  # noqa: E402
lab_imports.activate("/lab-assets")
from rag.app import naive  # noqa: E402

def cb(prog=None, msg=""):
    print("CB", prog, str(msg)[:2000], flush=True)

data = open(sys.argv[1], "rb").read()
f, t = int(sys.argv[2]), int(sys.argv[3])
try:
    res = naive.chunk("stux_p138-161.pdf", binary=data, from_page=f, to_page=t, lang="English", callback=cb,
                      parser_config={"chunk_token_num": 0, "children_delimiter": "", "layout_recognize": "Docling",
                                     "delimiter": "\n", "artifact_enrichment_enabled": True, "ocr": {"mode": "explicit", "languages": ["en"], "scan_policy": "auto"}})
    print("CHUNKS", len(res), "with ordinals", sum(1 for c in res if "chunk_order_int" in c))
except Exception:
    traceback.print_exc()
