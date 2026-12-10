import json, sys, urllib.request
ip = sys.argv[1]
base = f"http://{ip}:6333"
def post(path, body):
    r = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
    return json.load(urllib.request.urlopen(r, timeout=30))
cols = [c["name"] for c in json.load(urllib.request.urlopen(base + "/collections", timeout=30))["result"]["collections"]]
for c in sorted(cols):
    if c.endswith("_vision") or c.startswith("ragflow_doc_meta_"):
        continue
    total = same = 0; offs = None; keys = set(); stamps = {}
    while True:
        body = {"limit": 1000, "with_payload": True, "with_vector": False}
        if offs is not None: body["offset"] = offs
        res = post(f"/collections/{c}/points/scroll", body)["result"]
        for p in res["points"]:
            pl = p.get("payload") or {}
            total += 1; keys.update(pl.keys())
            if pl.get("doc_id") and pl.get("doc_id") == pl.get("kb_id"): same += 1
            for k in pl:
                if "lexical" in k or "spec" in k:
                    v = pl[k]; stamps[(k, str(v))] = stamps.get((k, str(v)), 0) + 1
        offs = res.get("next_page_offset")
        if offs is None: break
    print(c, "points", total, "doc_id==kb_id", same, "stamps", stamps)
    print("  keys", sorted(k for k in keys)[:60])
