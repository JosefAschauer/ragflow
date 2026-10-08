import sys, json, threading, asyncio, types, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
LOG = []
DIM = 2048
def coll_info():
    return json.load(open("/tmp/qwire/collinfo.json"))
def _unused():
    return {"status": "green", "points_count": 3, "config": {"params": {
        "vectors": {"dense": {"size": DIM, "distance": "Cosine"}},
        "sparse_vectors": {"sparse": {"modifier": "idf"}, "text_lexical": {"modifier": "idf"}}},
        "hnsw_config": {"m": 16}, "optimizer_config": {}, "wal_config": {}}, "payload_schema": {}}
POINTS = [{"id": i, "version": 1, "score": 0.9 - i*0.1, "payload": {"id": f"c{i}", "doc_id": "d1", "kb_id": "kb1",
           "docnm_kwd": "a.pdf", "content_with_weight": f"text {i}", "content_ltks": f"text {i}", "available_int": 1,
           "page_num_int": [1], "position_int": [[1,0,10,0,10]], "top_int": [0], "img_id": ""}} for i in range(3)]
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _do(self, method):
        n = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(n) if n else b""
        try: parsed = json.loads(body) if body else None
        except Exception: parsed = body.decode("utf-8", "replace")
        LOG.append({"method": method, "path": self.path, "body": parsed})
        p = self.path.split("?")[0]
        if p.endswith("/exists"): res = {"exists": True}
        elif "/points/query" in p:
            res = {"points": POINTS} if not p.endswith("/batch") else [{"points": POINTS}]
        elif "/points/scroll" in p: res = {"points": [{k: v for k, v in pt.items() if k != "score"} for pt in POINTS], "next_page_offset": None}
        elif "/points/count" in p: res = {"count": 3}
        elif p.rstrip("/").endswith("/points") and method == "POST": res = [{k: v for k, v in pt.items() if k != "score"} for pt in POINTS]
        elif "/collections/" in p and method == "GET": res = json.load(open("/tmp/qwire/vcollinfo.json")) if "_vision" in p else coll_info()
        elif p.rstrip("/") == "/collections": res = {"collections": [{"name": "ragflow_t1"}]}
        else: res = {}
        out = json.dumps({"result": res, "status": "ok", "time": 0}).encode()
        self.send_response(200); self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(out))); self.end_headers(); self.wfile.write(out)
    def do_GET(self): self._do("GET")
    def do_POST(self): self._do("POST")
    def do_PUT(self): self._do("PUT")
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()

sys.path.insert(0, "/sidecar")
import canonical_bootstrap as cb
cb.isolate("index")
cb.allow_endpoint("127.0.0.1", port)
import peewee
peewee.Database.connect = cb.deny
from lab_imports import activate
activate(resource_base="/lab-assets")
from common import settings
settings.DOC_ENGINE_QDRANT = True
settings.QDRANT = {"sparse_model": "token", "sparse_vocab_size": 4294967296, "text_index_tokenizer": "multilingual"}
import canonical_index as ci
conn = ci.qdrant_connection(f"http://127.0.0.1:{port}")
from rag.nlp import search
dealer = search.Dealer(conn)
from api.db.services.knowledgebase_service import KnowledgebaseService
KB = types.SimpleNamespace(id="kb1", tenant_id="t1", parser_config={}, embd_id="e", name="kb")
KnowledgebaseService.get_by_ids = staticmethod(lambda ids: [KB])
KnowledgebaseService.get_by_id = staticmethod(lambda i: (True, KB))
from api.db.services.document_service import DocumentService
class Rows(list):
    def dicts(self): return self
DocumentService.get_by_ids = staticmethod(lambda ids: Rows([{"id": i} for i in ids if i == "d1"]))
import numpy as np
from rag.llm.embedding_model import Base
class E(Base):
    max_length = 8192; llm_name = "stub"
    def __init__(self): pass
    def encode(self, texts): return np.ones((len(texts), DIM)) / DIM**0.5, len(texts)
    def encode_queries(self, text): return np.ones(DIM) / DIM**0.5, 1
VPC = json.load(open("/tmp/qwire/kbpc.json"))
class VB:
    def encode_visual_query(self, q): return [[0.1]*128 for _ in range(12)], 1
    def pool_multivector(self, mv): return [0.1]*128
from rag.utils.sparse_vector import SparseVector
class SP:
    def encode_queries(self, q): return SparseVector(indices=[5, 77, 1001], values=[0.4, 0.3, 0.2]), 1
async def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "text"
    if mode == "vision":
        KB.parser_config = VPC
        async def rvc(kb_ids): return VPC, VB(), SP()
        dealer._resolve_vision_context = rvc
    r = await dealer.retrieval("what is cold herb", E(), ["t1"], ["kb1"], 1, 6, similarity_threshold=0.2, vector_similarity_weight=0.3, top=1024)
    return r
try:
    r = asyncio.run(main())
    print("RESULT keys", sorted(r.keys()), "chunks", len(r.get("chunks", [])), "chunk keys", sorted(r["chunks"][0].keys()) if r.get("chunks") else None)
except BaseException as e:
    tb = e.__traceback__
    while tb: print("  at", tb.tb_frame.f_code.co_filename, tb.tb_lineno); tb = tb.tb_next
    print("FAIL", type(e).__name__, e)
def shrink(o):
    if isinstance(o, list) and len(o) > 8 and all(isinstance(v, (int, float)) for v in o): return f"<{len(o)} numbers>"
    if isinstance(o, list): return [shrink(v) for v in o]
    if isinstance(o, dict): return {k: shrink(v) for k, v in o.items()}
    return o
for x in LOG:
    print("REQ", x["method"], x["path"], json.dumps(shrink(x["body"]))[:3000] if x["body"] is not None else "")
