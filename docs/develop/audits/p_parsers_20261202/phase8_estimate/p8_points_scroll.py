import json, sys, urllib.request
# Phase 8 estimate, read-only prod probe (2/2a): scroll production Qdrant's text collection (localhost:6333 is
# PRODUCTION) without vectors, payload doc_id/kb_id/doc_type_kwd only. Writes one JSON line per page to stdout.
# Bounded: page size and a page cap; run under `timeout 120`. argv: collection, [offset json].
coll = sys.argv[1]
offset = json.loads(sys.argv[2]) if len(sys.argv) > 2 else None
url = f"http://localhost:6333/collections/{coll}/points/scroll"
for _ in range(200):
    body = {"limit": 10000, "with_vector": False, "with_payload": ["doc_id", "kb_id", "doc_type_kwd"]}
    if offset is not None:
        body["offset"] = offset
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    res = json.load(urllib.request.urlopen(req, timeout=30))["result"]
    pts = [[p["id"], p["payload"].get("doc_id"), p["payload"].get("kb_id"), p["payload"].get("doc_type_kwd")]
           for p in res["points"]]
    print(json.dumps({"offset": offset, "points": pts}), flush=True)
    offset = res.get("next_page_offset")
    if offset is None:
        break
print(json.dumps({"next": offset}))
