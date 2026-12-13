#!/usr/bin/env python3
"""W snapshot and comparison for A6/A8 (a6_a8_scenario.md, "Comparison key").

snap.py take <collection_url> <out.json>   scroll every point of the collection into a reduced snapshot
snap.py cmp <a.json> <b.json>              exit 0 when the merged rows (doc_id = dataset) are equal on the key
snap.py has <snap.json> <doc_id>           print how many merged rows list doc_id, and how many there are
snap.py avail <snap.json> <doc_id>         print the available_int of doc_id's source chunks (rows without compile_kwd)
Run with python3 -I.
"""
import hashlib
import json
import sys
import urllib.request


def take(url, out):
    rows, offset = [], None
    while True:
        body = {"limit": 500, "with_payload": True, "with_vector": False}
        if offset is not None:
            body["offset"] = offset
        req = urllib.request.Request(url + "/points/scroll", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        res = json.load(urllib.request.urlopen(req, timeout=20))["result"]
        for p in res["points"]:
            pl = p["payload"]
            rows.append({
                "id": str(p["id"]),
                "type_kwd": pl.get("type_kwd"),
                "compile_kwd": pl.get("compile_kwd"),
                "doc_id": pl.get("doc_id"),
                "kb_id": pl.get("kb_id"),
                "available_int": pl.get("available_int"),
                "sources": sorted(pl.get("source_doc_ids") or []),
                "content": hashlib.sha256(str(pl.get("content_with_weight")).encode()).hexdigest()[:12],
            })
        offset = res.get("next_page_offset")
        if offset is None:
            break
    rows.sort(key=lambda r: r["id"])
    json.dump(rows, open(out, "w"), indent=0)
    print("rows", len(rows))


def merged(path):
    rows = json.load(open(path))
    return {r["id"]: r for r in rows if r["kb_id"] and r["doc_id"] == r["kb_id"]}


def cmp(a, b):
    ma, mb = merged(a), merged(b)
    key = lambda r: (r["type_kwd"], r["doc_id"], r["available_int"], tuple(r["sources"]))
    diff = sorted(set(ma) ^ set(mb)) + sorted(i for i in set(ma) & set(mb) if key(ma[i]) != key(mb[i]))
    content = sorted(i for i in set(ma) & set(mb) if ma[i]["content"] != mb[i]["content"])
    print("merged rows a=%d b=%d key_diff=%d content_diff=%d" % (len(ma), len(mb), len(diff), len(content)))
    for i in diff[:20]:
        print("  diff", i, ma.get(i) and key(ma[i]), mb.get(i) and key(mb[i]))
    return 0 if not diff else 1


def has(path, doc):
    m = merged(path)
    print("%d/%d" % (sum(doc in r["sources"] for r in m.values()), len(m)))


def avail(path, doc):
    rows = json.load(open(path))
    print(",".join(str(r["available_int"]) for r in rows if r["doc_id"] == doc and not r["compile_kwd"]) or "none")


if __name__ == "__main__":
    op, args = sys.argv[1], sys.argv[2:]
    if op == "take":
        take(*args)
    elif op == "cmp":
        sys.exit(cmp(*args))
    elif op == "has":
        has(*args)
    elif op == "avail":
        avail(*args)
