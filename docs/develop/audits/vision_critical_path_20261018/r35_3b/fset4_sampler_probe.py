# Read-only: times the fork check_embedding sampler's filter-only scroll (kb_id + must_not available_int<1,
# limit 256, payload, no vector) over one dataset, as qdrant_conn._scroll_points pages it; reports pages,
# points, seconds and the RSS held by the collected payloads.
import json, sys, time, urllib.request
coll, kb = sys.argv[1], sys.argv[2]
def rss():
    for line in open("/proc/self/status"):
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) // 1024
body = {"filter": {"must": [{"key": "kb_id", "match": {"any": [kb]}}],
                   "must_not": [{"key": "available_int", "range": {"lt": 1}}]},
        "limit": 256, "with_payload": True, "with_vector": False}
r0 = rss(); t0 = time.monotonic(); pages = 0; points = []
offset = None
while True:
    b = dict(body)
    if offset is not None:
        b["offset"] = offset
    req = urllib.request.Request("http://qdrant-go:6333/collections/%s/points/scroll" % coll, data=json.dumps(b).encode(),
                                 headers={"Content-Type": "application/json"})
    res = json.load(urllib.request.urlopen(req, timeout=120))["result"]
    pages += 1; points.extend(res["points"]); offset = res.get("next_page_offset")
    if offset is None:
        break
print(json.dumps({"pages": pages, "points": len(points), "seconds": round(time.monotonic() - t0, 2),
                  "rss_mib_before": r0, "rss_mib_after": rss()}))
