import hashlib, json, sys, urllib.request
# Phase 8 estimate, read-only prod probe: position extents only, for the given point ids of PRODUCTION Qdrant
# (localhost:6333). Emits [doc_id, area in pt^2, position hash]; the hash dedupes the several image points one figure
# yields (tokenize_table writes one point per 10 rows). Bounded batches; run under `timeout 60`. stdin: JSON id list.
ids = json.load(sys.stdin); out = []
for i in range(0, min(len(ids), 5000), 500):
    body = {"ids": ids[i:i+500], "with_vector": False, "with_payload": ["doc_id", "position_int"]}
    req = urllib.request.Request("http://localhost:6333/collections/ragflow_18ae692a25c011f0b40b0242ac140007/points",
                                 data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    for p in json.load(urllib.request.urlopen(req, timeout=30))["result"]:
        pos = p["payload"].get("position_int") or []
        area = sum(max(0, q[2]-q[1]) * max(0, q[4]-q[3]) for q in pos if len(q) == 5)
        out.append([p["payload"].get("doc_id"), area, hashlib.sha256(json.dumps(pos).encode()).hexdigest()[:16]])
print(json.dumps(out))
