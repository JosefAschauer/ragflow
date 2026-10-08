"""Gate T: one lab document's text points in qdrant-go (read-only), for the failure matrix and the lifecycle runs.
    lab_doc_state.py <tenant_id> <doc_id>   -> JSON: points, toc points (id, available_int, entries, page_num_int), availability histogram
Runs in a container on the lab network."""
import json
import sys
import urllib.error
import urllib.request

tenant, doc = sys.argv[1:3]
body = {"filter": {"must": [{"key": "doc_id", "match": {"value": doc}}]}, "limit": 256, "with_payload": True, "with_vector": False}
points, offset = [], None
while True:
    if offset is not None:
        body["offset"] = offset
    request = urllib.request.Request(f"http://qdrant-go:6333/collections/ragflow_{tenant}/points/scroll", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
    try:
        result = json.loads(urllib.request.urlopen(request, timeout=60).read())["result"]
    except urllib.error.HTTPError as error:
        print(json.dumps({"error": error.code}))
        sys.exit(0)
    points += result["points"]
    offset = result.get("next_page_offset")
    if offset is None:
        break
toc = [p for p in points if p["payload"].get("toc_kwd") == "toc"]
hist = {}
for p in points:
    key = str(p["payload"].get("available_int"))
    hist[key] = hist.get(key, 0) + 1
print(json.dumps({"points": len(points), "available_int": hist,
                  "toc": [{"chunk_id": p["payload"].get("id"), "available_int": p["payload"].get("available_int"),
                           "page_num_int": p["payload"].get("page_num_int"), "entries": len(json.loads(p["payload"]["content_with_weight"]))} for p in toc]},
                 sort_keys=True))
