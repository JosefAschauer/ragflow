import json, sys, urllib.request
# read-only: position extents only for given ids of PRODUCTION qdrant (localhost:6333)
ids = json.load(sys.stdin); out = []
for i in range(0, min(len(ids), 5000), 500):
    body = {"ids": ids[i:i+500], "with_vector": False, "with_payload": ["doc_id", "position_int"]}
    req = urllib.request.Request("http://localhost:6333/collections/ragflow_18ae692a25c011f0b40b0242ac140007/points", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    for p in json.load(urllib.request.urlopen(req, timeout=30))["result"]:
        pos = p["payload"].get("position_int") or []
        out.append([p["payload"].get("doc_id"), sum(max(0, q[2]-q[1]) * max(0, q[4]-q[3]) for q in pos if len(q) == 5)])
print(json.dumps(out))
