"""Record the request bodies qdrant-client 1.18 sends for the fork vision collection (testdata/vision_qdrant_bodies.json).
Run in the lab image like gen_unit_ids.py: python -B gen_vision_bodies.py with the sidecar at /sidecar and /out writable."""
import json, sys, threading, http.server
sys.path.insert(0, "/sidecar/vendor")
import qdrant_client
from qdrant_client import QdrantClient, models
log = []
class H(http.server.BaseHTTPRequestHandler):
    def _do(self):
        n = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(n) if n else b""
        log.append({"method": self.command, "path": self.path, "body": json.loads(body) if body else None})
        out = b'{"result":true,"status":"ok","time":0.0}'
        self.send_response(200); self.send_header("content-type","application/json"); self.send_header("content-length", str(len(out))); self.end_headers(); self.wfile.write(out)
    do_PUT = do_POST = do_PATCH = do_GET = do_DELETE = _do
    def log_message(self,*a): pass
srv = http.server.HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
def T(f,*a,**k):
    try: f(*a,**k)
    except Exception: pass
c = QdrantClient(url=f"http://127.0.0.1:{srv.server_port}", prefer_grpc=False, check_compatibility=False)
import ast, textwrap
src=open("/sidecar/vendor/rag/utils/qdrant_conn.py").read()
tree=ast.parse(src)
cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="QdrantConnection")
want={"_vision_quantization_config","_vision_vectors_config","_sparse_vector_params"}
fns=[n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name in want]
assert len(fns)==3
newcls=ast.ClassDef(name="Q",bases=[],keywords=[],body=fns,decorator_list=[])
mod=ast.fix_missing_locations(ast.Module([newcls],[]))
ns={"models":models,"VISION_DENSE_VECTOR_NAME":"vision_dense","VISION_LATE_VECTOR_NAME":"vision_late","VISION_GLOBAL_VECTOR_NAME":"vision_global"}
ns["QdrantConnection"]=None
exec(compile(mod,"q","exec"),ns)
Q=ns["Q"]; ns["QdrantConnection"]=Q
out = {"qdrant_client": qdrant_client.__version__ if hasattr(qdrant_client,"__version__") else "?"}
cases = {}
for q in ("none","int8","binary"):
    for g in (0, 7):
        del log[:]
        T(c.create_collection,collection_name="ragflow_t_k_vision",
            vectors_config=Q._vision_vectors_config(128, 64, global_vector_size=g, quantization=q),
            sparse_vectors_config={"sparse": Q._sparse_vector_params()}, on_disk_payload=True)
        cases[f"create_{q}_g{g}"] = list(log)
del log[:]
T(c.update_collection,collection_name="ragflow_t_k_vision", sparse_vectors_config={"sparse": Q._sparse_vector_params()})
cases["sparse_patch"] = list(log)
del log[:]
T(c.upsert,collection_name="ragflow_t_k_vision", wait=True, points=[models.PointStruct(id="2b1c0a7e-0000-5000-8000-000000000000", vector={"vision_dense":[[0.1,0.2]],"vision_late":[[0.1,0.2]],"sparse":models.SparseVector(indices=[1],values=[0.5])}, payload={"id":"x","a":1})])
cases["upsert"] = list(log)
del log[:]
T(c.delete,collection_name="ragflow_t_k_vision", points_selector=models.PointIdsList(points=["2b1c0a7e-0000-5000-8000-000000000000"]), wait=True)
cases["delete"] = list(log)
del log[:]
T(c.collection_exists,"ragflow_t_k_vision"); T(c.get_collection,"ragflow_t_k_vision")
cases["reads"] = list(log)
out["cases"] = cases
json.dump(out, open("/out/out.json","w"), indent=1, sort_keys=True)
print(qdrant_client.__file__, list(cases))
