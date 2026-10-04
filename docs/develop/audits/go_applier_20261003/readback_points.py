"""Read a lab collection back over Qdrant REST (run inside the lab network)."""
import json
import sys
import urllib.request
BASE = "http://qdrant-go:6333"
def call(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=30))["result"]
coll = sys.argv[1]
info = call("GET", f"/collections/{coll}")
params = info["config"]["params"]
print("vectors", json.dumps(params["vectors"]), "sparse", json.dumps(params.get("sparse_vectors")))
print("payload_schema", sorted((k, v["data_type"]) for k, v in info["payload_schema"].items()))
print("points_count", info["points_count"])
points = call("POST", f"/collections/{coll}/points/scroll", {"limit": 100, "with_payload": True, "with_vector": True})["points"]
out = []
for p in points:
    v = p["vector"]
    out.append({"id": p["id"], "payload": p["payload"],
                "dense_len": len(v.get("dense", [])), "dense_head": v.get("dense", []),
                "sparse": v.get("sparse"), "text_lexical_nnz": len(v.get("text_lexical", {}).get("indices", [])),
                "text_lexical": v.get("text_lexical")})
json.dump(out, open("/out/readback-points.json", "w"))
print("scrolled", len(out))
