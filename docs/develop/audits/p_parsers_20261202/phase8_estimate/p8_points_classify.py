import json, sys, urllib.request
# Phase 8 estimate, read-only prod probe (2/2b): for the given point ids of production Qdrant's text collection
# (localhost:6333 is PRODUCTION), read content_with_weight and print only structural flags and lengths, never text.
# Bounded: batches of 500, at most 100 batches; run under `timeout 120`. argv: collection; stdin: JSON id list.
coll = sys.argv[1]
ids = json.load(sys.stdin)
url = f"http://localhost:6333/collections/{coll}/points"
out = []
for i in range(0, min(len(ids), 50000), 500):
    body = {"ids": ids[i:i + 500], "with_vector": False,
            "with_payload": ["doc_id", "doc_type_kwd", "content_with_weight", "position_int"]}
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    for p in json.load(urllib.request.urlopen(req, timeout=30))["result"]:
        t = p["payload"].get("content_with_weight") or ""
        pos = p["payload"].get("position_int") or []
        out.append([p["id"], p["payload"].get("doc_id"), p["payload"].get("doc_type_kwd"),
                    int("<table" in t.lower()), len(t), int(t.lstrip().startswith("- ")),
                    len({q[0] for q in pos if isinstance(q, list) and q})])
print(json.dumps(out))
