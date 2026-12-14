import json, sys, urllib.request, collections
Q = "http://172.20.0.2:6333"
def post(path, body):
    r = urllib.request.Request(Q + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(r, timeout=60))["result"]
cols = [c["name"] for c in json.load(urllib.request.urlopen(Q + "/collections", timeout=20))["result"]["collections"]]
for col in sorted(cols):
    if "doc_meta" in col: continue
    stats = collections.Counter(); bad = []
    off = None
    while True:
        body = {"limit": 1000, "with_payload": ["img_id", "kb_id", "doc_id", "display_img_id", "image_id"], "with_vector": False}
        if off is not None: body["offset"] = off
        res = post(f"/collections/{col}/points/scroll", body)
        for p in res["points"]:
            pl = p.get("payload") or {}
            stats["points"] += 1
            kb = pl.get("kb_id")
            if isinstance(kb, list): kb = kb[0] if len(kb) == 1 else ("<multi>" if kb else None)
            for key in ("img_id", "display_img_id", "image_id"):
                v = pl.get(key)
                if not v: continue
                stats[key] += 1
                if kb is None:
                    stats[key + "_nokb"] += 1; continue
                if not isinstance(v, str) or not v.startswith(str(kb) + "-"):
                    stats[key + "_MISMATCH"] += 1
                    if len(bad) < 5: bad.append((key, v, kb, pl.get("doc_id")))
        off = res.get("next_page_offset")
        if off is None: break
    print(col, dict(stats), bad)
