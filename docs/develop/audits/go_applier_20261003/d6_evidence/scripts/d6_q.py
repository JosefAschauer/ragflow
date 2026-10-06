"""Scenario helper (scratchpad only): snap <tenant> <doc> prints "<payload id>\t<sha256 of content_with_weight>"
per text point, sorted; count <tenant> <doc> prints the exact point count. Never prints content."""
import hashlib, json, sys, urllib.request as u

def post(path, body):
    r = u.Request("http://qdrant-go:6333" + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
    return json.loads(u.urlopen(r, timeout=60).read())["result"]

cmd, tenant, doc = sys.argv[1], sys.argv[2], sys.argv[3]
flt = {"must": [{"key": "doc_id", "match": {"value": doc}}]}
col = f"/collections/ragflow_{tenant}/points"
if cmd == "count":
    print(post(col + "/count", {"exact": True, "filter": flt})["count"])
else:
    rows, offset = [], None
    while True:
        body = {"limit": 256, "with_payload": ["id", "content_with_weight"], "with_vector": False, "filter": flt}
        if offset is not None:
            body["offset"] = offset
        res = post(col + "/scroll", body)
        for p in res["points"]:
            pl = p["payload"]
            content = pl.get("content_with_weight") or ""
            if not isinstance(content, str):
                content = json.dumps(content, sort_keys=True, ensure_ascii=False)
            rows.append(f"{pl.get('id')}\t{hashlib.sha256(content.encode()).hexdigest()}")
        offset = res.get("next_page_offset")
        if offset is None:
            break
    print("\n".join(sorted(rows)))
